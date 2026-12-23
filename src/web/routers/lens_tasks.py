"""Local session journal, capability checks and cooperative research workers."""

import hashlib
import json
import re
import threading
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder

from agent import llm
from lens import assistant, team
from lens.rules import Strategy, Strict

from .lens import guard, key, store
from .lens_research import Consult, memories, prepare

router = APIRouter(prefix="/api/lens/sessions", dependencies=[Depends(guard)])
_gate = threading.RLock()
_workers = {}
BUSY = {"running", "pausing", "cancelling"}
MAX_CALLS = 6


class Task(Consult):
    mode: Literal["ask", "assist", "research"] = "assist"
    profile: str = ""
    carry: bool = True
    transfer: bool = False
    draft_only: Literal[False] = False


class Control(Strict):
    profile: str = ""
    transfer: bool = False


def _setup(db):
    db.execute("CREATE TABLE IF NOT EXISTS agent_runs (id TEXT PRIMARY KEY, sid TEXT, body TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS runs_by_session ON agent_runs(sid)")


def _rows(db, sid):
    if not re.fullmatch("[a-f0-9]{32}", sid):
        raise HTTPException(422, "无效会话")
    _setup(db)
    rows = [json.loads(x[0]) for x in db.execute("SELECT body FROM agent_runs WHERE sid=? ORDER BY rowid", (sid,))]
    for row in rows:
        if row["status"] in BUSY and row["id"] not in _workers:
            if row["status"] == "cancelling":
                row.update(status="cancelled", message="已取消")
            else:
                row.update(status="paused", message="服务重启，可从已保存步骤继续")
            _write(db, row)
    return rows


def _write(db, row):
    db.execute(
        "INSERT INTO agent_runs VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body",
        (row["id"], row["sid"], json.dumps(row, ensure_ascii=False, allow_nan=False)),
    )


def _view(row):
    state = row["checkpoint"]
    data = {
        k: row[k]
        for k in (
            "id",
            "created",
            "status",
            "message",
            "model",
            "profile",
            "calls",
            "tokens",
            "result",
            "turns",
            "mode",
            "elapsed",
        )
    }
    job = row["request"]["job"]
    return dict(
        **data,
        text=row["request"]["text"],
        source=job["source"],
        asof=job["asof"],
        snapshot=job["snapshot"],
        strategy=job["strategy"],
        scope=row["request"]["context"],
        plan=job["plan"],
        version=row["request"]["version"],
        steps=[state.get("titles", {}).get(k) or assistant.LABELS.get(k, k) for k in state.get("steps", [])],
        trace=state.get("trace", []),
        reason=state.get("reason"),
        providers=list(dict.fromkeys(row.get("providers", []))),
    )


def _authorized(req):
    try:
        selected = [] if req.context.scope == "independent" else assistant.select_memory(req.context, memories())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    # A changed/deleted preference invalidates derived context, even with the same ID.
    material = [req.context.model_dump(), selected, req.job.source, req.job.asof, req.job.snapshot]
    stamp = hashlib.sha256(json.dumps(material, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return selected, stamp


def _connection(remote, expected):
    if not remote:
        return dict(profile="local", model="本机规则")
    cfg = llm.get_llm_config()
    if not cfg["api_key"] or expected != cfg["profile"]:
        raise HTTPException(409, "当前配置已变化或缺少密钥，请重新打开助手")
    return cfg


def _history(rows, stamp, carry):
    keep = []
    if carry:
        for r in reversed(rows):
            if r["stamp"] != stamp:
                break
            if r["status"] == "done":
                keep.append(r)
            if not r["request"]["carry"] or len(keep) >= 4:
                break
    return keep[::-1]


def _summary(row):
    result = row["result"]
    p = result.get("proposal")
    study = result.get("study") or {}
    return dict(
        alternatives=[dict(id=x["id"], name=x["name"], issues=x["issues"][:2]) for x in study.get("paths", [])],
        question=row["request"]["text"][:350],
        rules=p["rules"] if p else None,
        unresolved=p["unresolved"][:3] if p else [],
        evidence=[x["result"][:180] for x in result["trace"][-3:]],
        response=(result.get("advice") or {}).get("observation", "")[:300],
    )


class StopError(Exception):
    pass


def _execute(row, req, selected, cfg, history, signal):
    import time

    start = time.monotonic()
    prior = row["elapsed"]

    def save():
        row["elapsed"] = round(prior + time.monotonic() - start, 2)
        with store() as db:
            _write(db, row)

    def check():
        if signal:
            raise StopError

    def checkpoint(message):
        with _gate:
            row["message"] = message
            check()
            save()

    def before_call():
        check()
        if _authorized(req)[1] != row["stamp"]:
            raise HTTPException(409, "记忆授权已变更，请重新发起任务")
        if row["calls"] >= MAX_CALLS:
            raise RuntimeError("budget")
        row.setdefault("providers", []).append(cfg["model"])
        row["calls"] += 1
        checkpoint(row["message"])

    def usage(data):
        row["tokens"] += int(data.get("total_tokens") or 0)

    try:
        context, tools = prepare(req)
        context.update(history=[_summary(r) for r in history], mode=req.mode)
        if req.training:
            context["training_draft"] = dict(
                interval=req.training.interval,
                algorithm=req.training.options.algorithm,
                split=req.training.options.split,
                count=req.training.count,
            )
        current = req.job.strategy
        if history and req.mode != "ask" and (choice := team.selection(req.text)):
            previous = next((r for r in reversed(history) if r["result"].get("study")), None)
            if previous:
                picked = next((x for x in previous["result"]["study"]["paths"] if x["id"] == choice[0]), None)
                if (
                    not picked
                    or picked["issues"]
                    or current.model_dump(mode="json") != previous["request"]["job"]["strategy"]
                    or req.job.plan.model_dump(mode="json") != previous["request"]["job"]["plan"]
                ):
                    raise HTTPException(422, "方案不可用或编辑器已改变，请从历史卡片核对后采用。")
                current = Strategy.model_validate({**current.model_dump(), "rules": picked["rules"], "join": "all"})
                current._artifact = req.job.strategy._artifact
                context["selected"] = picked["name"]
                context["edit"] = choice[1]
        if history and req.mode != "ask" and not context.get("selected"):
            for r in reversed(history):
                if current.model_dump(mode="json") != r["request"]["job"]["strategy"]:
                    break
                if r["result"].get("study"):
                    break
                proposal = r["result"].get("proposal")
                if proposal and proposal["rules"]:
                    current = Strategy.model_validate(
                        {**current.model_dump(), "rules": proposal["rules"], "join": proposal["join"]}
                    )
                    current._artifact = req.job.strategy._artifact
                    break
        context["available"] = [k for k in tools if k in assistant.Tool.__args__]
        with llm.pin(cfg, before_call, usage):
            answer = assistant.run(
                req.text,
                current,
                selected,
                req.use_model,
                False,
                context,
                tools,
                mode=req.mode,
                state=row["checkpoint"],
                tick=checkpoint,
            )
        row.update(result=jsonable_encoder(answer), status="done", message="已完成")
        if row["checkpoint"].get("incomplete"):
            row.update(status="failed", message="结果已保留，可续跑模型解读。")
    except StopError:
        pass
    except HTTPException as exc:
        row.update(status="failed", message=str(exc.detail))
    except Exception:
        row.update(status="failed", message="任务中断，已保留完成的步骤。请检查模型连接或输入。")
    finally:
        with _gate:
            if signal.get("action") == "cancel":
                row.update(status="cancelled", message="已取消", result=None)
            elif signal.get("action") == "pause" and row["status"] != "done":
                row.update(status="paused", message="已暂停，可从当前步骤继续")
            try:
                save()
            finally:
                _workers.pop(row["id"], None)


def _start(db, row, req, cfg, selected, history):
    if len(_workers) >= 3:
        raise HTTPException(409, "已有三个运行中的任务，请等待或暂停其中一个")
    row.update(status="running", model=cfg["model"], profile=cfg["profile"], message="准备研究")
    _write(db, row)
    db.commit()
    signal = {}
    _workers[row["id"]] = signal
    worker = threading.Thread(target=_execute, args=(row, req, selected, cfg, history, signal), daemon=True)
    worker.start()
    return dict(id=row["id"])


@router.get("/{sid}")
def session(sid: str):
    with _gate, store() as db:
        return [_view(row) for row in _rows(db, sid)]


@router.post("/{sid}/tasks")
def launch(sid: str, req: Task):
    cfg = _connection(req.use_model, req.profile)
    selected, stamp = _authorized(req)
    req.job.request = ""
    with _gate, store() as db:
        rows = _rows(db, sid)
        if any(x["status"] in BUSY | {"paused"} for x in rows):
            raise HTTPException(409, "请先完成或取消上一个任务")
        history = _history(rows, stamp, req.carry)
        if req.use_model and not req.transfer and any(x["profile"] != cfg["profile"] for x in history):
            raise HTTPException(409, "切换模型前请确认是否传递本会话摘要，或关闭上下文衔接")
        row = dict(
            id=key(),
            sid=sid,
            created=datetime.now().isoformat(timespec="seconds"),
            request=req.model_dump(mode="json"),
            checkpoint={},
            calls=0,
            tokens=0,
            elapsed=0,
            mode=req.mode,
            stamp=stamp,
            result=None,
            turns=len(history),
            history=[x["id"] for x in history],
        )
        return _start(db, row, req, cfg, selected, history)


@router.post("/{sid}/tasks/{uid}/{action}")
def control(sid: str, uid: str, action: Literal["pause", "resume", "cancel"], body: Control):
    with _gate, store() as db:
        rows = _rows(db, sid)
        row = next((x for x in rows if x["id"] == uid), None)
        if row is None:
            raise HTTPException(404, "任务不存在")
        status = row["status"]
        if action == "resume" and status in ("paused", "failed"):
            if row is not rows[-1]:
                raise HTTPException(409, "只可续跑最近一个任务")
            req = Task.model_validate(row["request"])
            cfg = _connection(req.use_model, body.profile)
            if row["profile"] != cfg["profile"] and not body.transfer:
                raise HTTPException(409, "请先确认将问题、摘要与步骤结果传给新配置")
            if row["calls"] >= MAX_CALLS:
                raise HTTPException(409, "已达模型调用上限，请开启新任务")
            db.commit()
            selected, stamp = _authorized(req)
            if stamp != row["stamp"]:
                raise HTTPException(409, "偏好已修改，请取消任务并重新发起")
            return _start(db, row, req, cfg, selected, [x for x in rows if x["id"] in row["history"]])
        if action == "cancel" and status == "paused":
            row.update(status="cancelled", message="已取消")
        elif (action == "pause" and status == "running") or (action == "cancel" and status in ("running", "pausing")):
            _workers[uid]["action"] = action
            row.update(status="pausing" if action == "pause" else "cancelling", message="等待当前操作结束")
        else:
            raise HTTPException(409, "任务状态已变化")
        _write(db, row)
    return dict(id=uid)


@router.post("/{sid}/clear")
def clear(sid: str):
    with _gate, store() as db:
        if any(x["status"] in BUSY for x in _rows(db, sid)):
            raise HTTPException(409, "请先取消运行中的任务")
        db.execute("DELETE FROM agent_runs WHERE sid=?", (sid,))
    return dict(ok=True)


@router.get("")
def recent_sessions():
    with _gate, store() as db:
        _setup(db)
        ids = db.execute("SELECT sid FROM agent_runs GROUP BY sid ORDER BY max(rowid) DESC LIMIT 60").fetchall()
        status = {
            "running": "执行中",
            "pausing": "正在暂停",
            "cancelling": "正在取消",
            "done": "已完成",
            "failed": "中断",
            "paused": "已暂停",
            "cancelled": "已取消",
        }
        result = []
        for (sid,) in ids:
            rows = _rows(db, sid)
            result.append(
                dict(
                    sid=sid,
                    label=rows[0]["request"]["text"][:40],
                    created=rows[-1]["created"],
                    status=status[rows[-1]["status"]],
                )
            )
        return result
