"""Loopback-only strategy lab. All state changes require an explicit POST."""

import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import threading
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from agent.llm import get_llm_config
from lens.broad import bar_frame, request_days
from lens.engine import rank, relaxations, scan
from lens.execution import calculate_pnl, manual_order, quote_ticket
from lens.feed_sync import LABELS, ROOT, folder, summary
from lens.ledger import Ledger, compare, fresh, reconcile, research, step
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
Source = Literal["demo", "local", "cn", "hk", "hs300", "ashare", "tushare"]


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
    return dict(
        versions=versions, accounts=accounts, model=bool(get_llm_config()["api_key"]), fields=FIELDS, feeds=feed_list()
    )


def feed_list():
    return {k: info for k in LABELS if (info := summary(k)) is not None}


def panel(source):
    try:
        return market(source, api.db_path)
    except (OSError, sqlite3.Error, ValueError) as e:
        if source in LABELS:
            raise HTTPException(422, "该行情库尚未就绪，请先在数据与模型中同步") from e
        raise HTTPException(422, "行情不可用，请确认已导入完整的 stock_analysis 日线库") from e


def latest(m):
    return 430 if m.source == "demo" else len(m.dates) - 1


@router.get("/data")
def info(source: Source):
    m = panel(source)
    return dict(
        snapshot=m.sid,
        dates=m.dates[: latest(m) + 1],
        codes=m.codes,
        available=int(m.valid[latest(m)].sum()),
        fields=list(m.data),
        names=m.names,
        lots=dict(zip(m.codes, m.lots.tolist(), strict=True)) if source == "hk" else {},
        feed=m.info,
    )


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


def bind_model(db, strategy):
    if strategy.experiment:
        item = one(db, "experiment", strategy.experiment)
        if item["state"] != "done":
            raise ValueError("实验尚未完成")
        strategy._artifact = item["result"]["artifact"]
    return strategy


def checked(job):
    m = panel(job.source)
    if job.snapshot != m.sid:
        raise HTTPException(409, "行情快照有变化，请刷新后重新选股")
    if job.plan.slots != job.strategy.count:
        raise HTTPException(422, "请统一持仓数量与选股数量")
    if job.asof not in m.dates[: latest(m) + 1]:
        raise HTTPException(422, "无效观察日")
    if job.strategy.experiment:
        with store() as db:
            try:
                bind_model(db, job.strategy)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        artifact = job.strategy._artifact
        if (
            artifact["source"] != job.source
            or artifact["interval"] != job.plan.interval
            or job.asof < artifact["valid_from"]
        ):
            raise HTTPException(422, "所选市场、观察日或调仓周期与固定模型不匹配")
    return m, m.point(job.asof)


@router.post("/preview")
def preview(job: Job):
    m, t = checked(job)
    try:
        evidence = {}
        ix, scores, values, masks, counts, _ = rank(m, t, job.strategy, job.plan, evidence=evidence)
        if not counts[0]:
            raise ValueError("没有完整样本，请核对观察日和数据")
        return dict(
            codes=[m.codes[i] for i in ix],
            relax=relaxations(m, t, job.strategy, ix, scores, values, masks),
            coverage=counts[0],
            top=[
                dict(
                    code=m.codes[i],
                    name=m.names.get(m.codes[i]),
                    score=float(scores[i]),
                    price=float(m.prices[t, i]),
                    values=[float(v[i]) if math.isfinite(v[i]) else None for v in values],
                    failed=[j for j, mask in enumerate(masks) if not mask[i]],
                    curve=[],
                    case=dict(
                        positive=float(evidence["positive"][i]),
                        penalty=float(evidence["penalty"][i]),
                        closest=[x.code for x in job.strategy.cases if x.like][evidence["closest"][i]],
                        counter=[x.code for x in job.strategy.cases if not x.like][evidence["counter"][i]]
                        if "counter" in evidence
                        else "",
                    )
                    if job.strategy.cases
                    else None,
                )
                for i in ix[: min(job.strategy.count, 8)]
            ],
        )
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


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


@router.post("/signals")
def signals(req: Version):
    job = job_for(req.version)
    m, t = checked(job)
    try:
        result = research(m, t, job.strategy, job.plan, job.history)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return result


@router.post("/stress")
def stress(req: Version):
    job = job_for(req.version)
    m, t = checked(job)
    p = job.plan
    double = p.model_copy(update={k: 2 * getattr(p, k) for k in ("fee", "floor", "slip", "tax")})
    try:
        return compare(m, t, job.strategy, double, job.history)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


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
    shadow: bool = False
    daily: bool = False


@router.post("/start")
def start(req: Start):
    job = job_for(req.version)
    m, t = checked(job)
    if t != latest(m):
        raise HTTPException(409, "历史观察日不能启动模拟，请选择最新行情")
    if job.source == "hs300" and m.info and m.info["latest"] < 300:
        raise HTTPException(409, "当前成分股日线不完整，暂停启动新账户")
    if job.source != "demo" and not in_window(job.asof):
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
        if req.shadow:
            mirror = fresh(m, t, job.plan)
            book = Ledger(mirror)
            try:
                book.propose(m, t, book.targets(m, t, job.strategy, job.plan, True), job.plan, "auto")
            except ValueError as e:
                raise HTTPException(422, str(e)) from e
            data["shadow"] = mirror
        data["daily"] = req.daily
        for order in data["pending"]:
            order["version"] = req.version
        put(db, "account", data)
    return data


class Practice(Strict):
    source: Source
    asof: str
    snapshot: str
    nonce: uuid.UUID
    confirmed: Literal[True]
    name: str = Field(min_length=1, max_length=50)
    plan: TradePlan


@router.post("/practice")
def practice(req: Practice):
    m = panel(req.source)
    if not req.name.strip() or m.sid != req.snapshot or req.asof not in m.dates[: latest(m) + 1]:
        raise HTTPException(422, "请检查账户名、行情快照及起始日期")
    uid = f"manual-{req.nonce}"
    with store() as db:
        if db.execute("SELECT 1 FROM records WHERE id=? AND kind='account'", (uid,)).fetchone():
            return one(db, "account", uid)
        data = fresh(m, m.point(req.asof), req.plan)
        data.update(
            id=uid,
            version="",
            mode="manual",
            standalone=True,
            plan=req.plan.model_dump(),
            source=req.source,
            name=req.name.strip(),
            rev=0,
            daily=False,
        )
        put(db, "account", data)
        return data


def account_config(db, d):
    if d.get("standalone"):
        return dict(strategy={}, plan=d["plan"])
    return one(db, "version", d["version"])


@router.get("/practice/{uid}")
def portfolio(uid: str, code: str = ""):
    with store() as db:
        d = one(db, "account", uid)
        p = TradePlan.model_validate(account_config(db, d)["plan"])
    m = panel(d["source"])
    try:
        positions = []
        for ticker, position in d["positions"].items():
            row = quote_ticket(d, m, p, ticker)
            value = row["price"] * row["shares"]
            positions.append(
                dict(
                    **row, value=round(value, 2), cost=position["buy_price"], pnl=calculate_pnl(position, row["price"])
                )
            )
        ticket = quote_ticket(d, m, p, code) if code else None
        t = m.point(d["date"])
        return dict(rev=d["rev"], positions=positions, ticket=ticket, remaining=len(m.dates) - 1 - t)
    except (KeyError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/stock")
def stock(source: Source, code: str, day: str = "", account: str = ""):
    m = panel(source)
    end = latest(m)
    if account:
        with store() as db:
            d = one(db, "account", account)
        if d["source"] != source or d["date"] not in m.dates:
            raise HTTPException(422, "请核对账户行情")
        end = m.point(d["date"])
    if code not in m.index or (day and day not in m.dates[: end + 1]):
        raise HTTPException(422, "请核对股票代码和日期范围")
    if day:
        end = m.point(day)
    i = m.index[code]
    bars = [
        dict(date=m.at(t), **{k: float(m.data[k][t, i]) for k in ("open", "high", "low", "close", "volume")})
        for t in range(end + 1)
        if m.valid[t, i] and all(math.isfinite(m.data[k][t, i]) for k in ("open", "high", "low", "close", "volume"))
    ]
    if not bars:
        raise HTTPException(422, "所选日期前未找到有效行情")
    with store() as db:
        row = db.execute("SELECT body FROM records WHERE kind='chart' AND id=?", (f"chart-{source}-{code}",)).fetchone()
    if row:
        bars = [x for x in json.loads(row[0])["bars"] if x["date"] < bars[0]["date"]] + bars
    extra = {
        k: float(m.data[k][end, i])
        for k in ("pe", "cap", "roe", "turnover_rate", "rsi")
        if k in m.data and math.isfinite(m.data[k][end, i])
    }
    return dict(
        code=code, name=m.names.get(code), asof=m.at(end), snapshot=m.sid, lot=int(m.lots[i]), extra=extra, bars=bars
    )


class Earlier(Strict):
    source: Literal["cn", "hk", "hs300", "ashare", "tushare"]
    code: str = Field(pattern=r"^[0-9]{5,6}$")
    day: str
    confirmed: Literal[True]


@router.post("/stock/earlier")
def earlier(req: Earlier):
    source, code = req.source, req.code
    detail = stock(source, code, req.day)
    if source == "hk" and len(code) == 5:
        symbol = "hk" + code
    elif source != "hk" and re.fullmatch(r"(?:60|68|00|30|92)\d{4}", code):
        symbol = ("sh" if code.startswith("6") else "bj" if code.startswith("92") else "sz") + code
    else:
        raise HTTPException(422, "该股票暂不支持补充历史")
    first = detail["bars"][0]["date"]
    try:
        raw, _ = request_days(symbol, first, 500)
        dates = {str(r[0]) for r in raw if datetime.strptime(str(r[0]), "%Y-%m-%d").date().isoformat() < first}
        values = bar_frame(symbol, {"bars": [[*r[:6], None] for r in raw], "snapshots": {}}, dates)
        new = {
            day: dict(date=day, open=o, close=c, high=h, low=l, volume=v)
            for day, _, o, c, h, l, v, *_ in values
            if all(math.isfinite(x) for x in (o, c, h, l, v))
        }
    except (ValueError, TypeError, KeyError, IndexError, OSError, OverflowError):
        raise HTTPException(502, "历史行情源暂不可用，原有数据已保留") from None
    if not new:
        raise HTTPException(422, "数据源没有返回更早的有效记录")
    uid = f"chart-{source}-{code}"
    with store() as db:
        row = db.execute("SELECT body FROM records WHERE kind='chart' AND id=?", (uid,)).fetchone()
        if row:
            new.update({x["date"]: x for x in json.loads(row[0])["bars"]})
        put(db, "chart", dict(id=uid, bars=[new[k] for k in sorted(new)]))
    return stock(source, code, req.day)


class Action(Strict):
    id: str
    rev: int
    action: Literal["approve", "reject", "step", "pause", "resume", "stop", "order", "mark", "cancel"]
    codes: list[str] = Field(default_factory=list, max_length=50)
    side: Literal["buy", "sell"] = "buy"
    shares: int = Field(default=100, ge=1, le=10000000)
    kind: Literal["market", "limit", "stop"] = "market"
    price_limit: float | None = Field(default=None, gt=0, le=10000000, allow_inf_nan=False)


def mutate(d, r, m, p, s):
    action = r.action
    if d["state"] == "stopped":
        raise ValueError("账户已终止")
    if action in ("pause", "stop"):
        d["state"] = "paused" if action == "pause" else "stopped"
        d["events"].extend([{**o, "date": d["date"], "status": "撤销", "filled": 0} for o in d["pending"]])
        d["pending"] = []
        if d.get("shadow"):
            d["shadow"]["pending"] = []
        return
    if action == "resume" and d["state"] == "paused":
        if d.get("audit_error"):
            raise ValueError("账目未核平，请先核对成交明细并修复账本")
        if m.source != "demo" and not d.get("standalone"):
            if not in_window(m.at(latest(m))):
                raise ValueError("请在最新行情收盘后恢复")
            d["date"] = m.at(latest(m))
        if mirror := d.get("shadow"):
            mirror["date"] = d["date"]
            if mirror["state"] == "active":
                t = m.point(d["date"])
                book = Ledger(mirror)
                book.propose(m, t, book.targets(m, t, s, p, True), p, "auto")
        d["state"] = "active"
        d["last_signal"] = d["date"]
        if d["mode"] != "manual":
            book = Ledger(d)
            t = m.point(d["date"])
            book.propose(m, t, book.targets(m, t, s, p), p, d["mode"])
        return
    if d["state"] == "paused" and action == "mark" and not d.get("audit_error"):
        t = m.point(d["date"]) + 1
        if t >= len(m.dates) or (
            m.source != "demo" and m.at(t) > datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        ):
            raise ValueError("等待下一交易日")
        for account in (d, d.get("shadow")):
            if account and account["date"] == m.at(t - 1):
                account["date"] = m.at(t)
                value = Ledger(account).value(m, t)
                account["curve"].append([m.at(t), round(value, 2)])
                account["peak"] = max(account["peak"], value)
                account["drawdown"] = min(account["drawdown"], value / account["peak"] - 1)
        return
    if d["state"] != "active":
        raise ValueError("请先恢复账户")
    t = m.point(d["date"])
    if action == "step":
        if m.source != "demo" and t + 1 < len(m.dates):
            now = datetime.now(ZoneInfo("Asia/Shanghai"))
            if m.at(t + 1) > now.date().isoformat() or (m.at(t + 1) == now.date().isoformat() and now.hour < 15):
                raise ValueError("等待交易日收盘")
        if t + 1 >= len(m.dates):
            raise ValueError("等待下一个完整交易日行情")
        if m.source == "hs300" and m.info and m.info["latest"] < 300:
            raise ValueError("成分股日线不完整，暂停模拟撮合")
        mirror = d.get("shadow")
        if not reconcile(d, p.cash) or (mirror and not reconcile(mirror, p.cash)):
            d.update(state="paused", audit_error=True)
            return
        step(d, m, t + 1, s, p, d["mode"])
        if mirror and mirror["state"] == "active":
            step(mirror, m, t + 1, s, p, "auto", True)
        if d.get("daily"):
            d["watch"] = Ledger(d).targets(m, t + 1, s, p)
        if not reconcile(d, p.cash) or (mirror and not reconcile(mirror, p.cash)):
            d.update(state="paused", audit_error=True)
        return
    if not d.get("standalone") and m.source != "demo" and (latest(m) != t or not in_window(d["date"])):
        raise ValueError("该批次已过审批时间，请先同步交易日")
    if action == "cancel":
        revoked = [o for o in d["pending"] if o["code"] in r.codes]
        if not revoked:
            raise ValueError("找不到待撤委托")
        d["events"].extend(dict(o, date=d["date"], status="已撤单", filled=0) for o in revoked)
        d["pending"] = [o for o in d["pending"] if o not in revoked]
    elif action in ("approve", "reject") and d["mode"] != "manual":
        for order in d["pending"]:
            if order["code"] in r.codes:
                order["status"] = "pending" if action == "approve" else "rejected"
    elif action == "order" and d["mode"] == "manual":
        if len(r.codes) != 1 or r.codes[0] not in m.index:
            raise ValueError("请选择一只有效股票")
        d["pending"].append(manual_order(d, m, p, r, r.codes[0]))
    else:
        raise ValueError("无效操作")


@router.post("/account")
def act(r: Action):
    with store() as db:
        d = one(db, "account", r.id)
        if d["rev"] != r.rev:
            raise HTTPException(409, "账户已变化，请刷新")
        v = account_config(db, d)
        try:
            m = panel(d["source"]) if r.action not in ("pause", "stop") else None
            plan = TradePlan.model_validate(v["plan"])
            new = None
            if (
                d.get("next_version")
                and r.action == "step"
                and d["state"] == "active"
                and m.point(d["date"]) + 1 - m.point(d["last_signal"]) >= plan.interval
            ):
                new = one(db, "version", d["next_version"])
            for o in d["pending"]:
                o.setdefault("version", d["version"])
            mutate(d, r, m, plan, bind_model(db, Strategy.model_validate((new or v)["strategy"])))
            if d["state"] != "active":
                d.pop("next_version", None)
            if new and d["last_signal"] == d["date"] and d["state"] == "active":
                d.setdefault("switches", []).append(
                    dict(day=d["date"], before=d["version"], after=new["id"], nav=d["curve"][-1][1])
                )
                d["version"] = d.pop("next_version")
                d["name"] = new["name"]
            for o in d["pending"]:
                o.setdefault("version", d["version"])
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
        if d["source"] == "demo" or d["state"] != "active" or d["mode"] != "auto":
            continue
        try:
            m = panel(d["source"])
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


@router.get("/candles")
def candles(source: Source, code: str, day: str):
    m = panel(source)
    if code not in m.index or day not in m.dates[: latest(m) + 1]:
        raise HTTPException(422, "请核对股票代码和交易日")
    end = m.point(day)
    i = m.index[code]
    if end < 22 or not m.valid[end - 22 : end + 1, i].all():
        raise HTTPException(422, "该窗口没有连续 23 日有效数据")
    return [
        dict(date=m.at(t), **{k: float(m.data[k][t, i]) for k in ("open", "high", "low", "close", "volume")})
        for t in range(end - 20, end + 1)
    ]


class Switch(Version):
    id: str
    rev: int
    confirmed: bool = False
    snapshot: str = ""


@router.post("/switch")
def switch(req: Switch):
    """Schedule the new version for the next batch. The current orders keep their original version."""
    with store() as db:
        d = one(db, "account", req.id)
        old = one(db, "version", d["version"])
        new = one(db, "version", req.version)
        if d["state"] != "active" or d["rev"] != req.rev or d["mode"] == "manual" or d.get("next_version"):
            raise HTTPException(409, "当前账户不可切换或已发生变化，请刷新")
        if old["source"] != new["source"] or old["plan"] != new["plan"] or old["id"] == req.version:
            raise HTTPException(422, "请选择同一行情、相同交易计划的其他版本")
        m = panel(d["source"])
        try:
            t = m.point(d["date"])
            if new["asof"] > d["date"] or (d["source"] != "demo" and t != latest(m)):
                raise ValueError("请同步到策略观察日之后再切换")
            plan = TradePlan.model_validate(new["plan"])
            targets = Ledger(d).targets(m, t, bind_model(db, Strategy.model_validate(new["strategy"])), plan)
            left = plan.interval - (t - m.point(d["last_signal"]))
        except (KeyError, ValueError) as e:
            raise HTTPException(422, str(e)) from e
        if req.confirmed:
            if req.snapshot != m.sid:
                raise HTTPException(409, "行情已变更，请重新预览")
            d["next_version"] = req.version
            d["rev"] += 1
            put(db, "account", d)
        return dict(
            snapshot=m.sid,
            remaining=left,
            added=sorted(set(targets) - set(d["positions"])),
            removed=sorted(set(d["positions"]) - set(targets)),
            account=d,
        )


@router.post("/forward")
def forward(req: Version):
    """Only evaluate dates after a version's observation date. Never reveal unreleased demo sessions."""
    job = job_for(req.version)
    m, t = checked(job)
    end = latest(m)
    if end - t <= job.plan.interval:
        raise HTTPException(422, "请先把观察日选在更早的交易日，至少留出一个完整持有期和一个开盘日")
    try:
        result = compare(m, end, job.strategy, job.plan, end - t)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    with store() as db:
        prior = db.execute("SELECT body FROM records WHERE id=?", ("forward-" + req.version,)).fetchone()
        if prior:
            return json.loads(prior[0])["report"]
        put(db, "forward", dict(id="forward-" + req.version, report=result))
    return result


_feed_lock = threading.Lock()
_feed_job = {"state": "idle", "message": "", "pool": ""}


class SyncRequest(Strict):
    confirmed: Literal[True]
    pool: Literal["cn", "hk", "hs300", "ashare", "tushare"]


def _run_feed(pool):
    state = "error"
    message = "同步失败，旧快照未更改"
    try:
        with subprocess.Popen(
            [sys.executable, "-m", "src.lens.feed_sync", "--pool", pool],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ) as child:
            for line in child.stdout:
                if line.startswith("PROGRESS "):
                    with _feed_lock:
                        _feed_job["message"] = line[9:].strip()
                elif line.startswith("ERROR "):
                    message = line[6:].strip()
            if child.wait() == 0:
                state = "done"
                message = "已更新 " + LABELS[pool] + "，可载入新行情"
    finally:
        with _feed_lock:
            _feed_job.update(state=state, message=message)


@router.get("/feeds")
def feeds():
    with _feed_lock:
        return dict(**_feed_job, feeds=feed_list(), directory=str(folder()))


@router.post("/feeds")
def refresh(req: SyncRequest):
    with _feed_lock:
        if _feed_job["state"] == "busy":
            raise HTTPException(409, "已有行情任务在运行")
        _feed_job.update(state="busy", pool=req.pool, message="正在连接数据源")
        threading.Thread(target=_run_feed, args=(req.pool,), daemon=True).start()
        return dict(**_feed_job, feeds=feed_list(), directory=str(folder()))
