"""Offline coverage for user-initiated broad-market downloads, units and paper lots."""

from datetime import datetime
from io import BytesIO

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from lens import broad, feed_sync
from lens.engine import scan, tradable
from lens.ledger import Ledger, compare, fresh
from lens.market import market
from lens.providers import FeedError, standardize
from lens.rules import Rule, Strategy, TradePlan
from src.web.api import app
from src.web.routers import lens

DATES = pd.bdate_range(end="2026-01-12", periods=90).strftime("%Y-%m-%d").tolist()


def test_only_confirmed_downloads(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHALENS_FEED_DIR", str(tmp_path))
    monkeypatch.delenv("DEMO_READONLY", raising=False)
    calls = []
    monkeypatch.setattr(lens, "_feed_job", dict(state="idle", message="", pool=""))
    monkeypatch.setattr(lens, "_run_feed", calls.append)
    client = TestClient(app, headers={"X-Lens": "1"}, client=("127.0.0.1", 42100))
    assert client.get("/api/lens/feeds").json()["feeds"] == {}
    for pool in ["cn", "hk"]:
        assert client.get("/api/lens/data", params={"source": pool}).status_code == 422
        for arg in [{}, {"confirmed": False}]:
            assert client.post("/api/lens/feeds", json=dict(pool=pool, **arg)).status_code == 422
    assert not calls and not list(tmp_path.iterdir())
    assert client.post("/api/lens/feeds", json=dict(pool="hk", confirmed=True)).json()["state"] == "busy"
    assert client.post("/api/lens/feeds", json=dict(pool="cn", confirmed=True)).status_code == 409


def test_hkex_filter():
    f = BytesIO()
    df = pd.DataFrame(
        {
            "Category": ["Equity", "Derivative Warrants", "Equity", "Equity"],
            "Stock Code": ["1", "25100", "80700", "00700"],
            "Name of Securities": list("ABCD"),
            "Trading Currency": ["HKD", "HKD", "RMB", "HKD"],
            "Board Lot": ["1,000", "100", "100", "50"],
        }
    )
    df.to_excel(f, startrow=2, index=False)
    assert broad.hk_equities(f.getvalue()).values.tolist() == [["hk00001", "A", 1000], ["hk00700", "D", 50]]


def test_hk_calendar_cutoff(monkeypatch):
    def get(symbol, end, count):
        assert symbol == "hkHSI" and end == "2026-01-11"
        return [[d] for d in pd.bdate_range(end="2026-01-12", periods=500).strftime("%Y-%m-%d")], {}

    monkeypatch.setattr(broad, "request_days", get)
    assert broad.hk_schedule(datetime(2026, 1, 12, 16), {})[-1] == "2026-01-09"


def test_snapshot_and_rate_limit(monkeypatch):
    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            q = [""] * 46
            q[1:4] = ["样本", "00001", "20"]
            q[30] = "2026/01/12 16:08:00"
            q[39], q[45] = "9", "123"
            return {"data": {"hk00001": {"day": [], "qt": {"hk00001": q}}}}

    monkeypatch.setattr(broad.requests, "get", lambda *a, **kw: Response())
    assert not broad.request_days("hk00001", DATES[-2], 90)[1]
    assert broad.request_days("hk00001", DATES[-1], 90)[1]["pe"] == "9"
    Response.status_code = 429
    with pytest.raises(FeedError, match="限制"):
        broad.request_days("hk00001", DATES[-1], 90)


@pytest.mark.parametrize(
    "pool,code,lot,volume", [("cn", "bj920002", 100, 30000), ("cn", "sh688001", 100, 300), ("hk", "hk00001", 500, 300)]
)
def test_download_reuse_and_simulation(tmp_path, monkeypatch, pool, code, lot, volume):
    monkeypatch.setenv("ALPHALENS_FEED_DIR", str(tmp_path))
    monkeypatch.setattr(broad.time, "sleep", lambda _: None)
    monkeypatch.setattr(broad, "universe", lambda *_: pd.DataFrame([dict(code=code, name="样本", lot=lot)]))
    monkeypatch.setattr(feed_sync, "schedule", lambda *_: DATES)
    monkeypatch.setattr(broad, "hk_schedule", lambda *_: DATES)
    calls = []

    def get(symbol, end, count):
        calls.append(count)
        return [[d, "10", "10", "11", "9", "300", {}, "1.35"] for d in DATES[-count:]], dict(
            close="10", pe="13", cap="200"
        )

    monkeypatch.setattr(broad, "request_days", get)
    for _ in range(2):
        info = feed_sync.sync(pool, 90)
        assert info["universe"] == info["latest"] == 1
    assert calls == [90]
    m = market(pool, None)
    assert m.codes == [code[2:]] and m.lots.tolist() == [lot]
    assert m.data["turnover_rate"][-1, 0] == 1.35
    assert m.data["volume"][-1, 0] == volume
    assert m.data["pe"][-1, 0] == 13 and np.isnan(m.data["pe"][-2, 0])
    s = Strategy(rules=[Rule(metric="close", op=">", value=0)])
    p = TradePlan(cash=87500)
    assert scan(m, 89, s, p)["matches"][0]["code"] == code[2:]
    assert compare(m, 89, s, p, 60)["b"]["evaluated"] > 0
    data = fresh(m, 87, p)
    book = Ledger(data)
    book.propose(m, 87, m.codes, p, "auto")
    assert data["pending"][0]["shares"] == (875 // lot) * lot
    book.fill(m, 88, p)
    assert data["events"][0]["filled"] == (875 // lot) * lot
    m.data["open"][89, 0] = 13
    assert bool(tradable(m, 89, True)[0]) == (pool == "hk")
    m.data["open"][89, 0] = 12.5
    assert bool(tradable(m, 89, True)[0]) == (pool == "hk" or code.startswith("bj"))
    monkeypatch.setattr(lens, "in_window", lambda _: True)
    manual = fresh(m, 89, p)
    manual.update(mode="manual")
    action = lens.Action(id="sim", rev=0, action="order", codes=m.codes, shares=lot - 1)
    with pytest.raises(ValueError, match="每手"):
        lens.mutate(manual, action, m, p, s)
    action.shares = lot
    lens.mutate(manual, action, m, p, s)
    assert manual["pending"][0]["shares"] == lot


def test_broad_validation_and_gaps():
    bad = {
        "bars": [[DATES[-1], 10, 10, 11, 9, 0, "1.35"], [DATES[-2], 10, 10, 11, 9, 500, "2"]],
        "snapshots": {DATES[-2]: dict(close="11", pe=15, cap=10)},
    }
    rows = broad.bar_frame("hk00001", bad, set(DATES))
    assert len(rows) == 1 and rows[0][-2:] == (None, None)
    df = pd.DataFrame([dict(code="00001", date=DATES[-1], open=10, close=10, low=9, high=11, volume=100)])
    with pytest.raises(FeedError):
        standardize(df, "cn")
    with pytest.raises(FeedError):
        feed_sync.publish("hk", df, {}, {"warnings": []})


def test_sparse_rows_and_lot_change(monkeypatch, tmp_path):
    monkeypatch.setenv("ALPHALENS_FEED_DIR", str(tmp_path))
    df = pd.DataFrame(
        dict(date=day, code=code, open=price, close=price, high=price, low=price, volume=1000)
        for day in DATES[-3:]
        for code, price in [("00700", 310), ("00001", 50)]
        if not (day == DATES[-2] and code == "00001")
    )
    names = {"00700": "样本一", "00001": "样本二"}
    lots = {"00700": 100, "00001": 500}
    feed_sync.publish("hk", df, names, {"warnings": []}, lots)
    m = market("hk", None)
    assert m.codes == ["00001", "00700"]
    assert m.valid.tolist() == [[True, True], [False, True], [True, True]]
    assert np.isnan(m.prices[1, 0]) and m.marks[1, 0] == 50 and m.prices[1, 1] == 310
    lots["00001"] = 1000
    feed_sync.publish("hk", df, names, {"warnings": []}, lots)
    assert market("hk", None).sid != m.sid


def test_incremental_data_joins_on_date(tmp_path, monkeypatch):
    sizes = []

    def get(symbol, end, count):
        sizes.append(count)
        days = DATES[: DATES.index(end) + 1]
        return [[d, 10, 10, 10, 10, 100, {}, 2.4] for d in days[-count:]], dict(close=10, pe=3)

    monkeypatch.setattr(broad, "request_days", get)
    monkeypatch.setattr(broad.time, "sleep", lambda _: None)
    path = tmp_path / "hk00001.gz"
    broad.cached(path, "hk00001", DATES[:-1])
    data = broad.cached(path, "hk00001", DATES[1:])
    assert [r[0] for r in data["bars"]] == DATES[1:]
    assert sorted(data["snapshots"]) == DATES[-2:]
    assert sizes[0] == len(DATES) - 1 and sizes[1] < sizes[0]
