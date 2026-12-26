"""Local session journal, capability checks and cooperative research workers."""

import hashlib
import json
import re
import threading
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import Field

from agent import llm
from lens import assistant, iteration, team
from lens.rules import Strategy, Strict

from .lens import guard, key, one, put, store
from .lens_projects import Thread, active, attachments
from .lens_research import Consult, prepare, records

router = APIRouter(prefix="/api/lens/sessions", dependencies=[Depends(guard)])
_gate = threading.RLock()
_workers = {}
BUSY = {"running", "pausing", "cancelling"}
MAX_CALLS = 6
DEEP_CALLS = 18


class Task(Consult):
    experiences: list[str] = Field(default_factory=list, max_length=3)
    deep: bool = False
    project_id: str = ""
    files: list[str] = Field(default_factory=list, max_length=3)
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
        limit=row.get("limit", MAX_CALLS),
        text=row["request"]["text"],
        files=row.get("files", []),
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


class SaveLesson(Strict):
    run: str
    confirmed: Literal[True]


class RemoveLesson(Strict):
    project: str = ""


@router.post("/{sid}/experience")
def save_lesson(sid: str, body: SaveLesson):
    with _gate, store() as db:
        row = next((r for r in _rows(db, sid) if r["id"] == body.run), None)
        meta = thread_info(db, sid)
        pid = meta["project"]
        if pid:
            active(db, pid)
        if not row or row["status"] != "done" or meta["archived"] or row["request"].get("project_id", "") != pid:
            raise HTTPException(409, "请在原项目中选择已完成的研究")
        study = row["result"].get("study") or {}
        if not study.get("full"):
            raise HTTPException(422, "请先完成多假设研究")
        for x in records(db, "experience"):
            if x["run"] == body.run:
                return x
        job = row["request"]["job"]
        lines = []
        for path in study["paths"]:
            stress = path.get("stress") or {}
            base = path.get("metrics") or {}
            if stress.get("evaluated") and base.get("evaluated") and not path["issues"]:
                note = f"净收益 {base['net']:.2%}，双倍成本 {stress['net']:.2%}"
                note += f"，可评 {base['evaluated']}/{base['picked']} 笔"
                if base["net"] > 0 >= stress["net"]:
                    note += "，加倍成本后不再盈利"
                if stress.get("stopped") or base.get("stopped"):
                    note += "，提前终止"
            else:
                note = "缺少可比样本或存在条件冲突"
            lines.append(f"{path['id']}（{path.get('count', 0)} 只）{note}")
        for trial in (study.get("autonomy") or {}).get("rounds", []):
            delta = trial.get("validation_delta")
            label = (
                "验证不足"
                if delta is None
                else f"验证期双倍成本净收益变化 {delta:+.2%}" + ("，未改善" if delta <= 0 else "，仍需独立复验")
            )
            lines.append(f"{trial['parent']} → {trial['id']} {label}")
        item = dict(
            id=key(),
            project=pid,
            sid=sid,
            run=body.run,
            source=job["source"],
            snapshot=job["snapshot"],
            start=study.get("start"),
            asof=job["asof"],
            interval=study["interval"],
            created=datetime.now().isoformat(timespec="seconds"),
            summary="；".join(lines),
            rules=[dict(id=p["id"], rules=p["rules"]) for p in study["paths"]],
        )
        put(db, "experience", item)
        return item


class CampaignLesson(Strict):
    confirmed: Literal[True]
    project: str = ""


@router.post("/experiences/campaign/{uid}")
def save_campaign_lesson(uid: str, body: CampaignLesson):
    """Use deterministic observations only, never copy prompts or a model's free text."""
    with store() as db:
        batch = one(db, "campaign", uid)
        if body.project:
            active(db, body.project)
        if batch["state"] != "done" or batch.get("project", "") != body.project:
            raise HTTPException(409, "请在原项目中选择已完成的研究")
        for x in records(db, "experience"):
            if x["run"] == uid:
                return x
        r = batch["report"]
        job = batch["job"]
        lines = [f"滚动研究 · {len(r['schedule'])} 段，" + r["conclusion"]]
        if r.get("iterations"):
            lines.append(iteration.summarize(r))
        for arm in r["arms"]:
            if metrics := arm.get("total"):
                lines.append(
                    f"{arm['code']} {arm['label']}，可评 {metrics['valid']}/{metrics['picked']}，每笔均值 {metrics['mean']:.2%}，胜过量比 {metrics['wins']}/{metrics['paired']} 批"
                )
        warnings = [
            x["name"] + " " + x["status"] for x in r["decay"]["factors"] if x["status"] in {"方向反转", "效力衰减"}
        ]
        if warnings:
            lines.append("因子风险示例 · " + "、".join(warnings[:3]))
        result = dict(
            id=key(),
            project=body.project,
            sid="",
            run=uid,
            source=job["source"],
            snapshot=job["snapshot"],
            start=r.get("compared_from", r["schedule"][0]["start"]),
            asof=job["asof"],
            interval=job["plan"]["interval"],
            created=datetime.now().isoformat(timespec="seconds"),
            summary="；".join(lines),
            rules=[dict(id="共同条件", rules=job["strategy"]["rules"])],
        )
        put(db, "experience", result)
        return result


@router.get("/experiences/list")
def list_lessons(source: str, project: str = ""):
    with store() as db:
        if project:
            active(db, project)
        return [x for x in records(db, "experience") if x["project"] == project and x["source"] == source]


@router.post("/experiences/{uid}/delete")
def delete_lesson(uid: str, body: RemoveLesson):
    with store() as db:
        if body.project:
            active(db, body.project)
        if one(db, "experience", uid)["project"] != body.project:
            raise HTTPException(409, "经验不在当前项目")
        db.execute("DELETE FROM records WHERE kind='experience' AND id=?", (uid,))
    return dict(ok=True)


def _lessons(db, req):
    if not req.experiences:
        return []
    if req.mode != "research" or not req.multi or len(set(req.experiences)) != len(req.experiences):
        raise HTTPException(422, "仅多假设研究可附加不重复的经验")
    if req.project_id:
        active(db, req.project_id)
    out = []
    for uid in req.experiences:
        x = one(db, "experience", uid)
        if x["project"] != req.project_id or x["source"] != req.job.source or x["asof"] > req.job.asof:
            raise HTTPException(422, "经验与项目、市场或观察日不符")
        out.append({k: x[k] for k in ("id", "asof", "start", "interval", "summary", "rules", "snapshot")})
    return out


def _authorized(req, db=None):
    try:
        if db is None:
            with store() as conn:
                return _authorized(req, conn)
        selected = (
            [] if req.context.scope == "independent" else assistant.select_memory(req.context, records(db, "memory"))
        )
        files = attachments(db, req)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    # A changed/deleted preference invalidates derived context, even with the same ID.
    material = [req.context.model_dump(), selected, req.job.source, req.job.asof, req.job.snapshot]
    if req.experiences:
        material.append(_lessons(db, req))
    if req.account:
        material.append(req.account)
    if req.version or req.model_ref or req.job.parent:
        material.extend([req.version, req.model_ref, req.job.parent])
    if req.project_id:
        material.extend([req.project_id, files])
    stamp = hashlib.sha256(json.dumps(material, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return selected, stamp, files


def _connection(remote, expected):
    if not remote:
        return dict(profile="local", model="本机规则")
    cfg = llm.get_llm_config()
    if not cfg["api_key"] or expected != cfg["profile"]:
        raise HTTPException(409, "当前配置已变化或缺少密钥，请重新打开对话")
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


def _execute(row, req, selected, cfg, history, signal, files):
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
        if row["calls"] >= row.get("limit", MAX_CALLS):
            raise RuntimeError("budget")
        row.setdefault("providers", []).append(cfg["model"])
        row["calls"] += 1
        checkpoint(row["message"])

    def usage(data):
        row["tokens"] += int(data.get("total_tokens") or 0)

    try:
        context, tools = prepare(req)
        if req.experiences:
            with store() as db:
                tools["lessons"] = _lessons(db, req)
        if files:
            context["references"] = files
        context.update(history=[_summary(r) for r in history], mode=req.mode, deep=req.deep)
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
                if (
                    current.model_dump(mode="json") != r["request"]["job"]["strategy"]
                    or req.job.plan.model_dump(mode="json") != r["request"]["job"]["plan"]
                ):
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


def _start(db, row, req, cfg, selected, history, files):
    if len(_workers) >= 3:
        raise HTTPException(409, "已有三个运行中的任务，请等待或暂停其中一个")
    row.update(status="running", model=cfg["model"], profile=cfg["profile"], message="准备研究")
    _write(db, row)
    db.commit()
    signal = {}
    _workers[row["id"]] = signal
    worker = threading.Thread(target=_execute, args=(row, req, selected, cfg, history, signal, files), daemon=True)
    worker.start()
    return dict(id=row["id"])


@router.get("/{sid}")
def session(sid: str):
    with _gate, store() as db:
        return [_view(row) for row in _rows(db, sid)]


@router.post("/{sid}/tasks")
def launch(sid: str, req: Task):
    if req.deep and (req.mode != "research" or not req.multi):
        raise HTTPException(422, "自主迭代需开启研究模式与多假设对照")
    cfg = _connection(req.use_model, req.profile)
    req.job.request = ""
    with _gate, store() as db:
        rows = _rows(db, sid)
        if any(x["status"] in BUSY | {"paused"} for x in rows):
            raise HTTPException(409, "请先完成或取消上一个任务")
        if req.context.scope == "project" and not req.project_id:
            raise HTTPException(422, "请在所属项目内使用项目记忆")
        selected, stamp, files = _authorized(req, db)
        meta = thread_info(db, sid)
        if meta["archived"] or (rows and req.project_id != meta["project"]):
            raise HTTPException(409, "对话已归档或所属项目已改变，请重新打开")
        if not rows:
            put(db, "thread", dict(meta, project=req.project_id))
        history = _history(rows, stamp, req.carry)
        if req.use_model and not req.transfer and any(x["profile"] != cfg["profile"] for x in history):
            raise HTTPException(409, "切换模型前请确认是否传递本会话摘要，或关闭上下文衔接")
        row = dict(
            id=key(),
            sid=sid,
            files=[x["name"] for x in files],
            created=datetime.now().isoformat(timespec="seconds"),
            request=req.model_dump(mode="json"),
            checkpoint={},
            limit=DEEP_CALLS if req.deep else MAX_CALLS,
            calls=0,
            tokens=0,
            elapsed=0,
            mode=req.mode,
            stamp=stamp,
            result=None,
            turns=len(history),
            history=[x["id"] for x in history],
        )
        return _start(db, row, req, cfg, selected, history, files)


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
            if row["calls"] >= row.get("limit", MAX_CALLS):
                raise HTTPException(409, "已达模型调用上限，请开启新任务")
            meta = thread_info(db, sid)
            if meta["archived"] or req.project_id != meta["project"]:
                raise HTTPException(409, "请恢复原项目与对话后继续")
            selected, stamp, files = _authorized(req, db)
            if stamp != row["stamp"]:
                raise HTTPException(409, "偏好已修改，请取消任务并重新发起")
            return _start(db, row, req, cfg, selected, [x for x in rows if x["id"] in row["history"]], files)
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
        db.execute("DELETE FROM records WHERE kind='thread' AND id=?", ("thread-" + sid,))
        db.execute("DELETE FROM agent_runs WHERE sid=?", (sid,))
    return dict(ok=True)


def thread_info(db, sid):
    item = db.execute("SELECT body FROM records WHERE kind='thread' AND id=?", ("thread-" + sid,)).fetchone()
    return json.loads(item[0]) if item else dict(id="thread-" + sid, **Thread().model_dump())


@router.post("/{sid}/organize")
def organize(sid: str, body: Thread):
    with _gate, store() as db:
        rows = _rows(db, sid)
        if not rows:
            raise HTTPException(404, "对话不存在")
        if body.project:
            active(db, body.project)
        previous = thread_info(db, sid)
        if rows[-1]["status"] in BUSY | {"paused"} and (body.archived or previous["project"] != body.project):
            raise HTTPException(409, "请先完成或取消当前任务")
        put(db, "thread", dict(body.model_dump(), id="thread-" + sid, title=body.title.strip()))
    return dict(ok=True)


@router.get("")
def recent_sessions(q: str = ""):
    with _gate, store() as db:
        _setup(db)
        ids = db.execute("""
            SELECT sid, min(rowid), max(rowid), count(*) FROM agent_runs
            GROUP BY sid ORDER BY max(rowid) DESC""").fetchall()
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
        for sid, first, last, count in ids:
            meta = thread_info(db, sid)
            rows = [
                json.loads(x[0])
                for x in db.execute("SELECT body FROM agent_runs WHERE rowid IN (?,?) ORDER BY rowid", (first, last))
            ]
            if rows[-1]["status"] in BUSY and rows[-1]["id"] not in _workers:
                rows = _rows(db, sid)
            label = meta["title"] or rows[0]["request"]["text"][:40]
            if (
                q
                and q.casefold() not in label.casefold()
                and not any(
                    q.casefold() in json.loads(r[0])["request"]["text"].casefold()
                    for r in db.execute("SELECT body FROM agent_runs WHERE sid=?", (sid,))
                )
            ):
                continue
            result.append(
                dict(
                    sid=sid,
                    label=label,
                    count=count,
                    **{k: v for k, v in meta.items() if k != "id"},
                    created=rows[-1]["created"],
                    status=status[rows[-1]["status"]],
                )
            )
        return result
