"""Offline fixtures for provider units, as-of filtering, snapshots and failure handling."""

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from lens import feed_sync, providers
from lens.engine import scan
from lens.ledger import compare
from lens.market import market
from lens.providers import FeedError
from lens.rules import Rule, Strategy, TradePlan

DAY = "2026-01-12"


def prices(code="000001"):
    return pd.DataFrame([dict(code=code, date=DAY, open=10.0, high=11.0, low=9.0, close=10.0, volume=1200)])


def test_sources_and_units():
    raw = prices().assign(turnover=0.0125)
    a = providers.from_tx(raw, "000001")
    assert a.iloc[0].turnover_rate == pytest.approx(1.25)
    b = providers.from_bao(prices("sz.000001").assign(adjustflag="3", tradestatus="1", turn="1.25", peTTM="20"), DAY)
    c = providers.from_tushare(prices().assign(ts_code="000001.SZ", trade_date="20260112", vol=12), DAY)
    for df in (a, b, c):
        assert df.iloc[0].volume == 1200
        assert df.iloc[0].code == "000001"
    assert b.iloc[0].pe == 20
    assert b.iloc[0].turnover_rate == a.iloc[0].turnover_rate
    assert providers.from_tx(raw, "302132").iloc[0].code == "302132"


def test_bad_data_is_not_published():
    with pytest.raises(FeedError):
        providers.standardize(prices().assign(high=7))
    with pytest.raises(FeedError):
        providers.from_bao(prices("sz.000001").assign(adjustflag="2"), DAY)
    with pytest.raises(FeedError):
        providers.from_tushare(prices().assign(ts_code="000001.SZ", trade_date="20260113"), DAY)
    with pytest.raises(ValueError):
        providers.standardize(pd.concat([prices(), prices()]))


def test_tushare_permissions_do_not_leak(monkeypatch):
    class Rejected:
        status_code = 200

        def json(self):
            return {"code": 40203, "msg": "provider returned test-secret"}

    def reject(url, **kwargs):
        assert url == "https://api.tushare.pro"
        assert not kwargs["allow_redirects"]
        assert kwargs["json"]["api_name"] == "daily"
        return Rejected()

    monkeypatch.setattr(providers.requests, "post", reject)
    with pytest.raises(FeedError, match="40203") as err:
        providers.ts_request("test-secret", DAY)
    assert "test-secret" not in str(err.value)


def test_supplement_is_point_in_time():
    rows = pd.concat([prices(), prices().assign(date="2026-01-09"), prices("600000")], ignore_index=True)
    source = pd.DataFrame(
        [dict(code="sz000001", close=10, pe=8, cap=15), dict(code="sh600000", close=20, pe=9, cap=18)]
    )
    assert feed_sync.supplement(rows, source, DAY) == 1
    assert rows.iloc[0].pe == 8 and rows.iloc[0].cap == 15
    assert rows.iloc[1:].pe.isna().all()
    assert rows.iloc[1:].cap.isna().all()
    feed_sync.supplement(rows, source.assign(pe=None), DAY)
    assert rows.iloc[0].pe == 8


def test_calendar_cutoff(monkeypatch, tmp_path):
    def calendar(cache, start, end):
        dates = pd.date_range(start, end)
        return pd.DataFrame(
            dict(calendar_date=dates.strftime("%Y-%m-%d"), is_trading_day=(dates.weekday < 5).astype(int))
        )

    monkeypatch.setattr(feed_sync, "bao", calendar)
    assert feed_sync.schedule(tmp_path, datetime(2026, 1, 12, 16), {})[-1] == "2026-01-09"
    assert feed_sync.schedule(tmp_path, datetime(2026, 1, 12, 17), {})[-1] == DAY


def test_real_panel_guard_and_atomicity(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHALENS_FEED_DIR", str(tmp_path))
    days = pd.bdate_range(end=DAY, periods=100).strftime("%Y-%m-%d")
    frame = prices().loc[[0] * 100].reset_index(drop=True).assign(date=days, pe=np.nan)
    frame.loc[99, "pe"] = 12
    feed_sync.publish("hs300", frame, {"000001": "样本"}, {})
    m = market("hs300", None)
    assert m.source == "hs300" and m.names["000001"] == "样本"
    assert m.info["coverage"] == {"pe": 1}
    s = Strategy(rules=[Rule(metric="pe", op=">", value=0)])
    assert scan(m, 99, s, TradePlan())["matches"][0]["name"] == "样本"
    with pytest.raises(ValueError, match="历史数据"):
        compare(m, 99, s, TradePlan(), 60)
    with pytest.raises(FeedError):
        feed_sync.publish("hs300", frame.iloc[:-1], {}, {})
    assert feed_sync.summary("hs300")["end"] == DAY


def test_partial_market_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(
        feed_sync, "bao", lambda *_: prices("sh.600000").assign(adjustflag="3", tradestatus="1", turn="1", peTTM="9")
    )
    with pytest.raises(FeedError, match="截面"):
        feed_sync.whole_market(tmp_path, [DAY], "ashare", lambda *_: None, {})
