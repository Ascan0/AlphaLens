"""Single batch per poll. Never hold the SQLite writer lock during network I/O."""

import threading
from datetime import datetime
from typing import Literal

import requests
from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from lens import quotes
from lens.rules import Strict

from .lens import guard, key, one, put, store
from .lens_research import records

router = APIRouter(prefix="/api/lens/live", dependencies=[Depends(guard)])
_gate = threading.Lock()


class Watch(Strict):
    confirmed: Literal[True]
    symbol: str = Field(max_length=12)
    op: Literal["gte", "lte"]
    metric: Literal["price", "change"]
    threshold: float = Field(ge=-100, le=10000000, allow_inf_nan=False)


def poll(uid=None):
    with _gate:
        now = datetime.now(quotes.ZONE)
        with store() as db:
            targets = {
                r["id"]: r
                for r in records(db, "watch")
                if r["active"] and (r["id"] == uid if uid else quotes.session(r["symbol"], now))
            }
        if not targets:
            return
        try:
            data = quotes.fetch({x["symbol"] for x in targets.values()})
        except requests.RequestException:
            data = {}
        now = datetime.now(quotes.ZONE)
        with store() as db:
            for item in records(db, "watch"):
                original = targets.get(item["id"])
                if original and original["rev"] == item["rev"] and item["active"]:
                    quotes.update(item, data.get(item["symbol"]), now)
                    item["rev"] += 1
                    put(db, "watch", item)


@router.get("")
def current():
    with store() as db:
        now = datetime.now(quotes.ZONE)
        return [quotes.view(r, now) for r in sorted(records(db, "watch"), key=lambda r: r["created"], reverse=True)]


@router.post("")
def create(req: Watch):
    try:
        code = quotes.symbol(req.symbol)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if req.metric == "price" and req.threshold <= 0:
        raise HTTPException(422, "价格必须大于零")
    rule = dict(symbol=code, op=req.op, metric=req.metric, threshold=req.threshold)
    with store() as db:
        items = records(db, "watch")
        if len(items) >= 30 or any(all(r[k] == v for k, v in rule.items()) for r in items):
            raise HTTPException(409, "规则已存在或超过 30 条上限")
        uid = key()
        put(
            db,
            "watch",
            dict(rule, id=uid, rev=0, active=True, alerts=[], created=datetime.now(quotes.ZONE).isoformat()),
        )
    poll(uid)
    return current()


@router.post("/{uid}/{action}")
def change(uid: str, action: Literal["pause", "resume", "delete", "refresh"]):
    with store() as db:
        r = one(db, "watch", uid)
        if action == "delete":
            db.execute("DELETE FROM records WHERE kind='watch' AND id=?", (uid,))
        elif action != "refresh":
            r.update(active=action == "resume", rev=r["rev"] + 1)
            put(db, "watch", r)
    if action in ("refresh", "resume"):
        poll(uid)
    return current()
