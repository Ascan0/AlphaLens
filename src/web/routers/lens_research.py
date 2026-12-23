"""Local research workspace. Separate endpoints for explicit writes and read-only assistant calls."""

import json
import threading
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from agent import llm
from lens import assistant, lab
from lens.engine import rank
from lens.rules import Strict

from .lens import Job, checked, guard, key, one, put, store

router = APIRouter(prefix="/api/lens", dependencies=[Depends(guard)])


class Connection(Strict):
    base_url: str = Field(min_length=1, max_length=300)
    model: str = Field(min_length=1, max_length=100)
    api_key: str = Field(default="", max_length=1000)
    save: bool = False


@router.get("/connection")
def connection():
    cfg = llm.get_llm_config()
    return dict(base_url=cfg["base_url"], model=cfg["model"], configured=bool(cfg["api_key"]))


@router.post("/connection")
def verify(req: Connection):
    url = req.base_url.rstrip("/")
    try:
        parts = urlsplit(url)
        valid = parts.scheme == "https" or (
            parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}
        )
        if not valid or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError
    except ValueError:
        raise HTTPException(422, "请选择 HTTPS 或本机 HTTP 接口，不要在地址中包含凭据或参数") from None
    cfg = llm.get_llm_config()
    secret = req.api_key or (cfg["api_key"] if url == cfg["base_url"] else "")
    if not secret:
        raise HTTPException(422, "首次连接或更换接口时请重新填写密钥")
    try:
        response = llm._post(
            url + "/chat/completions",
            dict(
                model=req.model, temperature=0.1, messages=[dict(role="user", content='只输出 JSON 对象 {"ok": true}')]
            ),
            secret,
            timeout=20,
        )
        if json.loads(response["choices"][0]["message"]["content"]).get("ok") is not True:
            raise ValueError
    except Exception:
        raise HTTPException(422, "连接未通过，请检查模型名、地址、密钥和 JSON 回复能力。原设置未变。") from None
    if req.save:
        llm.save_override(dict(base_url=url, model=req.model, api_key=secret))
    return dict(saved=req.save)


@router.post("/connection/reset")
def reset():
    llm.clear_override()
    return connection()


class Memory(Strict):
    id: str | None = Field(None, pattern=r"^[a-f0-9]{12}$")
    scope: Literal["project", "personal"]
    project: str = Field(default="", max_length=50)
    text: str = Field(min_length=1, max_length=300)
    ranking: Literal["", "volume", "strength", "return", "vol"] = ""
    enabled: bool = True


def records(db, kind):
    return [json.loads(v) for (v,) in db.execute("SELECT body FROM records WHERE kind=? ORDER BY rowid DESC", (kind,))]


@router.get("/memories")
def memories():
    with store() as db:
        return records(db, "memory")


@router.post("/memories")
def remember(req: Memory):
    if req.scope == "project" and not req.project:
        raise HTTPException(422, "请填写项目名称")
    if req.scope == "personal":
        req.project = ""
    with store() as db:
        if req.id:
            one(db, "memory", req.id)
        req.id = req.id or key()
        put(db, "memory", req.model_dump())
        return records(db, "memory")


@router.post("/memories/{uid}/delete")
def forget(uid: str):
    with store() as db:
        db.execute("DELETE FROM records WHERE id=? AND kind='memory'", (uid,))
        return records(db, "memory")


class Experiment(Strict):
    job: Job
    options: lab.Options
    confirmed: Literal[True]


_lock = threading.Lock()
_running = {}


def _train(item, m, t, req, cancel):
    def save():
        with store() as db:
            put(db, "experiment", item)

    def progress(message):
        if cancel.is_set():
            raise InterruptedError
        item.update(message=message)
        save()

    try:
        job = req.job
        result = lab.train(m, t, job.strategy, job.plan, req.options, item["id"], progress)
        if cancel.is_set():
            raise InterruptedError
        item.update(state="done", message="验证完成", result=result)
    except InterruptedError:
        item.update(state="cancelled", message="已停止，未发布模型")
    except ValueError as exc:
        item.update(state="failed", message=str(exc)[:180])
    except Exception:
        item.update(state="failed", message="训练中断，请检查计算环境和样本")
    finally:
        with _lock:
            try:
                if cancel.is_set():
                    item.pop("result", None)
                    item.update(state="cancelled", message="已停止，未发布模型")
                save()
            finally:
                _running.pop(item["id"], None)


@router.post("/experiments")
def launch(req: Experiment):
    job = req.job
    if job.strategy.experiment or job.strategy.cases:
        raise HTTPException(422, "请使用独立规则训练，模型和案例不作为训练条件")
    m, t = checked(job)
    with _lock:
        if _running:
            raise HTTPException(409, "已有训练任务，请等待完成或先停止")
        uid = key()
        item = dict(
            id=uid,
            created=datetime.now().isoformat(timespec="seconds"),
            state="running",
            message="准备训练",
            job=job.model_dump(mode="json", exclude={"request"}),
            options=req.options.model_dump(),
        )
        with store() as db:
            put(db, "experiment", item)
        cancel = threading.Event()
        _running[uid] = cancel
        threading.Thread(target=_train, args=(item, m, t, req, cancel), daemon=True).start()
        return dict(id=uid)


@router.get("/experiments")
def experiments():
    with _lock, store() as db:
        items = records(db, "experiment")
        for item in items:
            if item["state"] == "running" and item["id"] not in _running:
                item.update(state="failed", message="服务重启，训练中断。可载入配置重试。")
                put(db, "experiment", item)
    return dict(names=lab.NAMES, formulas=lab.FORMULAS, items=items)


@router.post("/experiments/{uid}/stop")
def stop(uid: str):
    with _lock:
        if uid not in _running:
            raise HTTPException(409, "该任务已结束")
        _running[uid].set()
    return dict(ok=True)


class Consult(Strict):
    job: Job
    text: str = Field(min_length=1, max_length=1500)
    context: assistant.Context = Field(default_factory=assistant.Context)
    use_model: bool = False
    draft_only: bool = False
    version: str | None = None
    account: str | None = None
    model_ref: str | None = None


@router.post("/assistant")
def consult(req: Consult):
    job = req.job
    m, t = checked(job)
    context = dict(
        market=job.source,
        date=job.asof,
        interval=job.plan.interval,
        cases=len(job.strategy.cases),
        experiment=bool(job.strategy.experiment),
    )

    def preview(strategy):
        ix, _, _, _, coverage, _ = rank(m, t, strategy, job.plan)
        return f"可计算字段覆盖 {coverage[0]} 只，入选 {len(ix)} 只，仅作预览"

    def lab_info(_):
        message = f"观察日及以前有 {t + 1} 个交易日，持有期 {job.plan.interval} 日。训练仅使用到期标签。"
        if req.model_ref:
            with store() as db:
                item = one(db, "experiment", req.model_ref)
            if item["job"]["source"] != job.source or item["job"]["asof"] > job.asof:
                raise ValueError("实验市场或截止日不匹配")
            if item["state"] == "done":
                result = item["result"]
                message += f"实验 {item['id']} 从 {result['artifact']['valid_from']} 开始验证，命中率 {result['metrics']['hit']:.1%}，量比对照 {result['baseline']['hit']:.1%}。"
            else:
                message += item["message"]
        return message

    def report(_):
        with store() as db:
            v = one(db, "version", req.version)
            if v["source"] != job.source or v["asof"] != job.asof or v["snapshot"] != job.snapshot:
                raise ValueError("所选版本与观察范围不匹配")
            row = db.execute(
                "select body from records where id=? and kind='report'", ("report-" + req.version,)
            ).fetchone()
        if not row:
            return "还没有回测报告，请先确认计划并回测"
        r = json.loads(row[0])["report"]
        return (
            f"策略净收益 {r['b']['net']:.2%}，基线 {r['a']['net']:.2%}，最大回撤 {r['b']['drawdown']:.2%}。"
            + r["summary"]
        )

    def paper(_):
        with store() as db:
            a = one(db, "account", req.account)
        return f"{a['source']} · {a['date']} · {a['state']}，持仓 {len(a['positions'])} 只，待处理 {len(a['pending'])} 笔，最大回撤 {a['drawdown']:.2%}"

    tools = dict(
        coverage=lambda _: (
            f"{job.source} · {job.asof} · 有效 {int(m.valid[t].sum())}/{len(m.codes)} 只，覆盖 {t + 1} 个交易日"
        ),
        preview=preview,
        lab=lab_info,
        cases=lambda s: (
            f"正例 {sum(c.like for c in s.cases)} 个，反例 {sum(not c.like for c in s.cases)} 个。选取连续 23 日有效窗口，禁止未来案例。"
        ),
    )
    if req.version:
        tools["report"] = report
    if req.account:
        tools["paper"] = paper
    try:
        selected = []
        if req.context.scope != "independent":
            selected = assistant.select_memory(req.context, memories())
        return assistant.run(req.text, job.strategy, selected, req.use_model, req.draft_only, context, tools)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "助手未能生成有效结果，请检查接口、条件与记忆范围。未修改策略。") from exc
