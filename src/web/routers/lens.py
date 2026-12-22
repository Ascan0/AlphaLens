"""Loopback-only strategy lab. All state changes require an explicit POST."""

import json
import os
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from agent.llm import get_llm_config
from lens.engine import scan
from lens.ledger import Ledger, compare, fresh, step
from lens.market import market
from lens.rules import FIELDS, Intent, Strategy, Strict, TradePlan, interpret

from .. import api


def guard(request: Request):
    if api._demo_mode() or not api._is_loopback(request.client.host if request.client else ""):
        raise HTTPException(403, "策略工作台仅支持本机非只读模式")
    if request.method == "POST" and (
        request.headers.get("x-lens") != "1" or request.headers.get("sec-fetch-site") == "cross-site"
    ):
        raise HTTPException(403, "请在本地工作台操作")


router = APIRouter(prefix="/api/lens", dependencies=[Depends(guard)])
Source = Literal["demo", "local"]


@contextmanager
def store():
    path = Path(os.environ.get("ALPHALENS_STATE", api.DATA_DIR / "alphalens.db"))
    path.parent.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(path, timeout=15)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS records (id TEXT PRIMARY KEY, kind TEXT, body TEXT)")
        db.execute("BEGIN IMMEDIATE")
        yield db


def put(db, kind, data):
    db.execute(
        "INSERT OR REPLACE INTO records VALUES(?,?,?)",
        (data["id"], kind, json.dumps(data, ensure_ascii=False, allow_nan=False)),
    )


def one(db, kind, key):
    row = db.execute("SELECT body FROM records WHERE id=? AND kind=?", (key, kind)).fetchone()
    if not row:
        raise HTTPException(404, "找不到对应记录")
    return json.loads(row[0])


def key():
    return uuid.uuid4().hex[:12]


@router.get("/library")
def library():
    with store() as db:
        items = db.execute(
            "SELECT kind,body FROM records WHERE kind IN ('account','version') ORDER BY rowid DESC"
        ).fetchall()
    versions = []
    accounts = []
    for kind, raw in items:
        item = json.loads(raw)
        if kind == "account":
            accounts.append(item)
        elif kind == "version":
            versions.append(item)
    return dict(versions=versions, accounts=accounts, model=bool(get_llm_config()["api_key"]), fields=FIELDS)


def panel(source):
    try:
        return market(source, api.db_path)
    except (OSError, sqlite3.Error, ValueError) as e:
        raise HTTPException(422, "行情不可用，请确认已导入完整的 stock_analysis 日线库") from e


def latest(m):
    return 430 if m.source == "demo" else len(m.dates) - 1


@router.get("/data")
def info(source: Source):
    m = panel(source)
    return dict(snapshot=m.sid, dates=m.dates[: latest(m) + 1], codes=m.codes)


@router.post("/interpret")
def parse(req: Intent):
    try:
        return interpret(req)
    except ValueError as e:
        raise HTTPException(422, "解析失败，请检查模型连接或缩短输入，草稿未更改") from e


class Job(Strict):
    source: Source
    strategy: Strategy
    plan: TradePlan
    asof: str
    snapshot: str
    history: int = Field(ge=5, le=1250, default=240)
    name: str = Field(min_length=1, max_length=50)
    parent: str | None = None
    request: str = Field(default="", max_length=5000)


def checked(job):
    m = panel(job.source)
    if job.snapshot != m.sid:
        raise HTTPException(409, "行情快照有变化，请刷新后重新选股")
    if job.plan.slots != job.strategy.count:
        raise HTTPException(422, "请统一持仓数量与选股数量")
    if job.asof not in m.dates[: latest(m) + 1]:
        raise HTTPException(422, "无效观察日")
    return m, m.point(job.asof)


@router.post("/screen")
def screen(job: Job):
    m, t = checked(job)
    try:
        res = scan(m, t, job.strategy, job.plan)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    version = dict(**job.model_dump(mode="json"), id=key(), created=datetime.now().isoformat(timespec="seconds"))
    with store() as db:
        put(db, "version", version)
        put(db, "run", dict(id="screen-" + version["id"], result=res))
    return dict(version=version, result=res)


@router.get("/run/{vid}")
def run(vid: str):
    with store() as db:
        saved = one(db, "run", "screen-" + vid)
        rpt = db.execute("SELECT body FROM records WHERE id=?", ("report-" + vid,)).fetchone()
    return dict(result=saved["result"], report=json.loads(rpt[0])["report"] if rpt else None)


class Version(Strict):
    version: str


def job_for(vid):
    with store() as db:
        record = one(db, "version", vid)
    return Job.model_validate({k: record[k] for k in Job.model_fields})


@router.post("/backtest")
def backtest(req: Version):
    job = job_for(req.version)
    m, t = checked(job)
    try:
        report = compare(m, t, job.strategy, job.plan, job.history)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    with store() as db:
        put(db, "report", dict(id="report-" + req.version, report=report))
    return report


def in_window(day):
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    elapsed = (now.date() - datetime.fromisoformat(day).date()).days
    return (elapsed == 0 and now.hour >= 15) or (elapsed == 1 and now.hour < 9)


class Start(Version):
    mode: Literal["auto", "manual", "review"]
    confirmed: Literal[True]
    nonce: uuid.UUID


@router.post("/start")
def start(req: Start):
    job = job_for(req.version)
    m, t = checked(job)
    if t != latest(m):
        raise HTTPException(409, "历史观察日不能启动模拟，请选择最新行情")
    if job.source == "local" and not in_window(job.asof):
        raise HTTPException(409, "仅允许在行情当日收盘后至次日 09 时前启动本地模拟")
    account = f"paper-{req.nonce}"
    data = fresh(m, t, job.plan)
    data.update(id=account, version=req.version, mode=req.mode, source=job.source, name=job.name, rev=0)
    with store() as db:
        if db.execute("SELECT 1 FROM records WHERE id=?", (account,)).fetchone():
            return one(db, "account", account)
        if req.mode != "manual":
            top = one(db, "run", "screen-" + req.version)["result"]["matches"][: job.strategy.count]
            Ledger(data).propose(m, t, [r["code"] for r in top], job.plan, req.mode)
        put(db, "account", data)
    return data


class Action(Strict):
    id: str
    rev: int
    action: Literal["approve", "reject", "step", "pause", "resume", "stop", "order"]
    codes: list[str] = Field(default_factory=list, max_length=50)
    side: Literal["buy", "sell"] = "buy"
    shares: int = Field(default=100, ge=100, le=10000000, multiple_of=100)


def mutate(d, r, m, p, s):
    action = r.action
    if d["state"] == "stopped":
        raise ValueError("账户已终止")
    if action in ("pause", "stop"):
        d["state"] = "paused" if action == "pause" else "stopped"
        d["events"].extend([{**o, "date": d["date"], "status": "撤销", "filled": 0} for o in d["pending"]])
        d["pending"] = []
        return
    if action == "resume" and d["state"] == "paused":
        if m.source == "local":
            if not in_window(m.at(latest(m))):
                raise ValueError("请在最新行情收盘后恢复")
            d["date"] = m.at(latest(m))
        d["state"] = "active"
        d["last_signal"] = d["date"]
        if d["mode"] != "manual":
            book = Ledger(d)
            t = m.point(d["date"])
            book.propose(m, t, book.targets(m, t, s, p), p, d["mode"])
        return
    if d["state"] != "active":
        raise ValueError("请先恢复账户")
    t = m.point(d["date"])
    if action == "step":
        if m.source == "local" and t + 1 < len(m.dates):
            now = datetime.now(ZoneInfo("Asia/Shanghai"))
            if m.at(t + 1) > now.date().isoformat() or (m.at(t + 1) == now.date().isoformat() and now.hour < 15):
                raise ValueError("等待交易日收盘")
        if t + 1 >= len(m.dates):
            raise ValueError("等待下一个完整交易日行情")
        step(d, m, t + 1, s, p, d["mode"])
        return
    if m.source == "local" and (latest(m) != t or not in_window(d["date"])):
        raise ValueError("该批次已过审批时间，请先同步交易日")
    if action in ("approve", "reject"):
        for order in d["pending"]:
            if order["code"] in r.codes:
                order["status"] = "pending" if action == "approve" else "rejected"
    elif action == "order" and d["mode"] == "manual":
        if len(r.codes) != 1 or r.codes[0] not in m.index:
            raise ValueError("请选择一只有效股票")
        code = r.codes[0]
        if any(o["code"] == code for o in d["pending"]):
            raise ValueError("该标的已有委托")
        if r.side == "sell" and d["positions"].get(code, {}).get("shares", 0) < r.shares:
            raise ValueError("可卖持仓不足")
        d["pending"].append(dict(side=r.side, code=code, shares=r.shares, signal=d["date"], status="pending"))
    else:
        raise ValueError("无效操作")


@router.post("/account")
def act(r: Action):
    with store() as db:
        d = one(db, "account", r.id)
        if d["rev"] != r.rev:
            raise HTTPException(409, "账户已变化，请刷新")
        v = one(db, "version", d["version"])
        try:
            m = panel(d["source"]) if r.action not in ("pause", "stop") else None
            mutate(d, r, m, TradePlan.model_validate(v["plan"]), Strategy.model_validate(v["strategy"]))
        except (KeyError, ValueError) as e:
            raise HTTPException(422, str(e)) from e
        d["rev"] += 1
        put(db, "account", d)
    return d


def sync_paper():
    """Only explicitly authorized local accounts advance, never synthetic demos."""
    if api._demo_mode():
        return
    with store() as db:
        accounts = [json.loads(x[0]) for x in db.execute("SELECT body FROM records WHERE kind='account'")]
    for d in accounts:
        if d["source"] != "local" or d["state"] != "active" or d["mode"] != "auto":
            continue
        try:
            m = panel("local")
            if d["date"] >= m.at(latest(m)) or not in_window(m.at(latest(m))):
                continue
            if m.point(d["date"]) + 1 != latest(m):
                continue
            act(Action(id=d["id"], rev=d["rev"], action="step"))
        except (HTTPException, ValueError):
            api.logger.warning("模拟账户 %s 未能同步，请在工作台复核", d["id"])


class Diagnosis(Strict):
    findings: list[str] = Field(min_length=1, max_length=5)
    hypothesis: str = Field(min_length=1, max_length=600)
    change: str = Field(min_length=1, max_length=300)


@router.post("/diagnosis")
def diagnosis(req: Version):
    """A hypothesis is text for a new draft, never an instruction to place orders."""
    from agent.llm import chat_json

    with store() as db:
        job = one(db, "version", req.version)
        report = one(db, "report", "report-" + req.version)["report"]
        accounts = [json.loads(row[0]) for row in db.execute("SELECT body FROM records WHERE kind='account'")]
    summary = {
        "source": job["source"],
        "rules": job["strategy"]["rules"],
        "rank": job["strategy"]["rank"],
        "interval": job["plan"]["interval"],
        "simulation": [
            {
                "sessions": len(d["curve"]) - 1,
                "drawdown": d["drawdown"],
                "net": d["curve"][-1][1] / job["plan"]["cash"] - 1,
                "mode": d["mode"],
                "orders": len(d["events"]),
                "filled": sum(bool(o["filled"]) for o in d["events"]),
            }
            for d in accounts
            if d["version"] == req.version
        ],
        "baseline": {k: report["a"][k] for k in ("net", "drawdown", "hit", "picked", "evaluated")},
        "experiment": {k: report["b"][k] for k in ("net", "drawdown", "hit", "picked", "evaluated")},
    }
    try:
        result = chat_json(
            [
                {
                    "role": "system",
                    "content": "用中文分析已完成回测和同版虚拟账户汇总。demo是合成数据。没有证据时明确说无法判断。严禁给出交易指令或杜撰收益。findings列事实，hypothesis提出可反驳假设，change只写一项可修改的筛选条件建议，下一步由用户确认。只返回JSON："
                    + json.dumps(Diagnosis.model_json_schema()),
                },
                {"role": "user", "content": json.dumps(summary)},
            ]
        )
        return Diagnosis.model_validate(result)
    except Exception as exc:
        raise HTTPException(422, "无法获取有效的结构化复盘，请检查模型配置") from exc
