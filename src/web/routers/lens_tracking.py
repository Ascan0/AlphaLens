"""Opt-in, version-bound daily research. No downloads, account actions or LLM calls."""

import json
import threading
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException

from lens import tracking
from lens.rules import Strict

from .. import api
from .lens import checked, guard, job_for, key, latest, one, panel, put, store

router = APIRouter(prefix="/api/lens/tracking", dependencies=[Depends(guard)])
_KIND = "tracker"
_MAX_ACTIVE = 12
_scan_lock = threading.Lock()


class Action(Strict):
    action: Literal["start", "pause", "resume", "check", "delete"]
    confirmed: Literal[True]
    revision: str = ""


def _list(db):
    return [json.loads(x[0]) for x in db.execute("SELECT body FROM records WHERE kind=?", (_KIND,))]


def _view(item):
    return {k: v for k, v in item.items() if k != "id"}


@router.get("")
def trackers():
    with store() as db:
        return [_view(x) for x in _list(db)]


def _scan(item, manual=False):
    # Do the potentially slow ranking outside the SQLite write transaction.
    old = item["result"]
    try:
        job = job_for(item["version"])
        m = panel(job.source)
        day = m.at(latest(m))
        if (day, m.sid) == (old["day"], old["snapshot"]):
            if not manual and not item["error"]:
                return
        else:
            job.asof, job.snapshot = day, m.sid
            m, end = checked(job)
            result = tracking.evaluate(m, end, job, old)
            item["result"] = result
            item["summary"] = tracking.summary(result, job.strategy.count)
            item["history"] = [item["summary"], *item["history"]][:12]
        item["error"] = ""
    except (ValueError, HTTPException) as exc:
        item["error"] = str(exc.detail if isinstance(exc, HTTPException) else exc)[:200]
    except Exception:
        api.logger.exception("跟踪计算失败 %s", item["version"])
        item["error"] = "本次核对未完成，已保留上次名单。请检查行情和策略。"
    with store() as db:
        found = db.execute("SELECT body FROM records WHERE id=? AND kind=?", (item["id"], _KIND)).fetchone()
        if not found or json.loads(found[0])["revision"] != item["revision"]:
            return  # Pausing, deleting or restarting invalidates in-flight results.
        item.update(checked=datetime.now().isoformat(timespec="seconds"), revision=key())
        put(db, _KIND, item)


def sync_tracking():
    if api._demo_mode() or not _scan_lock.acquire(blocking=False):
        return
    try:
        with store() as db:
            items = _list(db)
        for item in sorted(items, key=lambda x: x["source"]):
            if item["enabled"] and item["source"] != "demo":
                _scan(item)
    finally:
        _scan_lock.release()


@router.post("/{version}")
def change(version: str, req: Action):
    uid = "track-" + version
    with store() as db:
        if req.action == "start":
            v = one(db, "version", version)
            if db.execute("SELECT 1 FROM records WHERE id=?", (uid,)).fetchone():
                raise HTTPException(409, "此版本已开启过跟踪，请刷新。")
            base = tracking.baseline(one(db, "run", "screen-" + version)["result"], v["strategy"]["count"])
            item = dict(
                id=uid,
                version=version,
                source=v["source"],
                result=base,
                summary=tracking.summary(base, v["strategy"]["count"]),
                error="",
                history=[],
            )
        else:
            item = one(db, _KIND, uid)
            if item["revision"] != req.revision:
                raise HTTPException(409, "跟踪记录已更新，请核对后重试。")
            if req.action == "delete":
                db.execute("DELETE FROM records WHERE id=? AND kind=?", (uid, _KIND))
                return {"deleted": True}
            if (req.action == "resume") == item["enabled"]:
                raise HTTPException(409, "请检查跟踪是否已暂停。")
        if req.action in ("start", "resume") and sum(x["enabled"] for x in _list(db)) >= _MAX_ACTIVE:
            raise HTTPException(409, "最多同时跟踪 12 个版本，请先暂停一项。")
        item.update(enabled=req.action != "pause", revision=key())
        put(db, _KIND, item)
    if item["enabled"]:
        with _scan_lock:
            _scan(item, manual=True)
    return _view(item)


def evidence(job):
    """Explicitly requested aggregate from a matching parent. Never expose another date's evidence."""
    if not job.parent:
        return "请从已跟踪的选股结果进入复核。", False
    try:
        with store() as db:
            v = one(db, "version", job.parent)
            item = one(db, _KIND, "track-" + job.parent)
    except HTTPException:
        return "没有对应的跟踪记录，请先在选股结果中开启跟踪。", False
    r = item["result"]
    if (
        v["source"] != job.source
        or v["strategy"] != job.strategy.model_dump(mode="json")
        or v["plan"] != job.plan.model_dump(mode="json")
        or (r["day"], r["snapshot"]) != (job.asof, job.snapshot)
    ):
        return "跟踪日期、快照或策略不匹配，请从跟踪卡重新进入。", False
    if item["error"]:
        return item["error"], False
    reasons = [x["reason"] for x in r.get("exits", [])]
    details = " 退出原因举例：" + "；".join(reasons[:3]) if reasons else ""
    return item["summary"] + details, True
