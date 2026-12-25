"""End-to-end tests of the AlphaLens contract, without keys or live prices."""

from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient

from lens.engine import feature, scan, select
from lens.import_quotes import save
from lens.ledger import compare
from lens.market import Market, market, sample
from lens.rules import Case, Intent, Rule, Strategy, TradePlan, conflicts, interpret
from src.web.api import app
from src.web.routers import lens


@pytest.fixture(scope="module")
def panel():
    return Market(sample(), "demo")


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("ALPHALENS_STATE", str(tmp_path / "state.db"))
    monkeypatch.delenv("DEMO_READONLY", raising=False)
    return TestClient(app, headers={"X-Lens": "1"}, client=("127.0.0.1", 43000))


def strategy():
    r = interpret(Intent(text="横盘很久、最近放量、还没大涨的股票，不要已经突破的", current=Strategy()))
    assert not r.unresolved
    return Strategy(rules=r.rules)


def job(panel):
    return dict(
        asof=panel.at(430),
        source="demo",
        name="测试",
        snapshot=panel.sid,
        strategy=strategy().model_dump(mode="json"),
        plan=TradePlan().model_dump(),
    )


def test_intent():
    s = strategy()
    assert [r.op for r in s.rules] == ["<=", ">=", "<", "<="]
    for text in ["希望找到主力吸筹", "低估值或高增长", "明天一定涨", "温和放量", "只改为90日"]:
        assert interpret(Intent(text=text, current=s)).unresolved
    edited = interpret(Intent(text="只把横盘窗口改为90个交易日", current=s))
    assert edited.rules[0].days == 90 and edited.rules[1:] == s.rules[1:]
    r = interpret(Intent(text="市值大于100亿且市值低于50亿", current=Strategy()))
    assert conflicts(Strategy(rules=r.rules))
    r = interpret(Intent(text="市盈率低于20，ROE大于15%", current=Strategy()))
    assert [(v.metric, v.value) for v in r.rules] == [("pe", 20), ("roe", 15)]


def test_model_schema(client, monkeypatch):
    from agent import llm

    args = {"current": {}, "text": "量价", "use_model": True}
    monkeypatch.setattr(llm, "chat_json", lambda _: dict(rules=[], notes=[], unresolved=[], code="invalid"))
    assert client.post("/api/lens/interpret", json=args).status_code == 422
    monkeypatch.setattr(
        llm,
        "chat_json",
        lambda _: dict(rules=[{"metric": "volume", "op": ">=", "value": 1.5}], notes=["量比"], unresolved=[]),
    )
    assert client.post("/api/lens/interpret", json=args).json()["rules"][0]["value"] == 1.5


def test_boundary_and_windows(panel):
    t = 430
    v = panel.data["volume"]
    assert np.allclose(feature(panel, t, "volume"), v[t - 2 : t + 1].mean(0) / v[t - 22 : t - 2].mean(0))
    assert np.allclose(feature(panel, t, "high"), panel.prices[t] / panel.data["high"][t - 20 : t].max(0))
    val = round(float(feature(panel, t, "return", 10)[0]), 9)
    s = Strategy(rules=[Rule(metric="return", days=10, op="<", value=val)])
    assert "D001" not in [r["code"] for r in scan(panel, t, s, TradePlan())["matches"]]
    s.rules[0].op = "<="
    assert "D001" in [r["code"] for r in scan(panel, t, s, TradePlan())["matches"]]


@pytest.mark.parametrize("variant", ["model", "cases", "base"])
def test_temporal_isolation_and_export(panel, variant):
    frame = sample()
    s = strategy()
    if variant == "cases":
        s.cases = [Case(code="D001", day=panel.at(120), like=True), Case(code="D003", day=panel.at(150), like=False)]
    if variant == "model":
        s.rank = "model"
    ref = scan(panel, 430, s, TradePlan())
    assert ref["matches"]
    if variant == "model":
        assert ref["trained"] >= 30
    if variant == "cases":
        assert len(ref["pair"]) == 2
    frame.loc[frame.date > panel.at(430), "volume"] *= 100
    assert ref["matches"] == scan(Market(frame, "demo"), 430, s, TradePlan())["matches"]
    assert (
        ref["matches"]
        == select(frame[frame.date <= panel.at(430)], s.model_dump(), TradePlan().model_dump())["matches"]
    )
    report = compare(panel, 430, s, TradePlan(), 230)
    assert report["pairs"] > 0
    assert all(o["signal"] < o["date"] for o in report["b"]["events"])
    assert report["b"]["curve"][-1][0] == panel.at(430)


def test_future_case(panel):
    s = strategy()
    s.cases = [Case(code="D001", day=panel.at(431), like=True)]
    with pytest.raises(ValueError, match="之后"):
        scan(panel, 430, s, TradePlan())


def test_import_snapshot(tmp_path):
    f = tmp_path / "prices.db"
    frame = sample()
    save(frame, f)
    m = market("local", f)
    assert m.codes[0] == "D001"
    frame["volume"] *= 2
    save(frame, f)
    assert market("local", f).sid != m.sid
    with pytest.raises(ValueError):
        save(frame.drop(columns=["date"]), f)


def test_access(panel, client):
    assert TestClient(app).get("/api/lens/library").status_code == 403
    assert client.post("/api/lens/screen", json={**job(panel), "snapshot": "old"}).status_code == 409
    assert client.post("/api/lens/screen", json=job(panel), headers={"sec-fetch-site": "cross-site"}).status_code == 403


def opened(client, panel, mode):
    r = client.post("/api/lens/screen", json=job(panel))
    assert r.status_code == 200, r.text
    version = r.json()["version"]["id"]
    body = {"version": version, "mode": mode, "nonce": str(uuid4()), "confirmed": True}
    account = client.post("/api/lens/start", json=body).json()
    assert client.post("/api/lens/start", json=body).json() == account
    return account


def push(client, a, action, **kwargs):
    return client.post("/api/lens/account", json=dict(action=action, id=a["id"], rev=a["rev"], **kwargs))


def test_review(client, panel):
    a = opened(client, panel, "review")
    code = a["pending"][0]["code"]
    b = push(client, a, "approve", codes=[code]).json()
    assert not b["positions"] and push(client, a, "step").status_code == 409
    c = push(client, b, "step").json()
    assert list(c["positions"]) == [code] and c["cash"] >= 0
    assert all(o["status"] == "未批准" for o in c["events"] if o["code"] != code)
    paused = push(client, c, "pause").json()
    assert push(client, paused, "step").status_code == 422
    stopped = push(client, paused, "stop").json()
    assert push(client, stopped, "resume").status_code == 422


def test_manual(client, panel):
    a = opened(client, panel, "manual")
    assert not a["pending"]
    assert push(client, a, "order", side="sell", codes=["D001"]).status_code == 422
    b = push(client, a, "order", codes=["D001"], shares=100000).json()
    c = push(client, b, "step").json()
    assert c["events"][0]["status"] == "部分成交" and c["cash"] >= 0


def test_auto_parity(client, panel):
    a = opened(client, panel, "auto")
    b = push(client, a, "step").json()
    assert b["date"] == panel.at(431)
    report = compare(panel, 460, strategy(), TradePlan(), 30)
    assert b["curve"][1] == report["b"]["curve"][1]
    assert client.post("/api/lens/backtest", json=dict(version=a["version"])).status_code == 200
    assert client.get("/api/lens/run/" + a["version"]).json()["report"]["b"]["picked"] > 0


def test_blocked_fill(client, panel, monkeypatch):
    m = Market(sample(), "demo")
    monkeypatch.setattr(lens, "panel", lambda _: m)
    a = opened(client, panel, "auto")
    i = m.index[a["pending"][0]["code"]]
    m.valid[431, i] = False
    b = push(client, a, "step").json()
    assert b["events"][0]["filled"] == 0
    assert m.codes[i] not in b["positions"]


def test_model_review_redaction(client, panel, monkeypatch):
    import json

    from agent import llm

    a = opened(client, panel, "review")
    obj = {"version": a["version"]}
    assert client.post("/api/lens/backtest", json=obj).status_code == 200

    def answer(messages):
        data = json.loads(messages[-1]["content"])
        assert len(data["simulation"]) == 1
        assert "cash" not in data["simulation"][0]
        assert a["id"] not in messages[-1]["content"]
        return dict(findings=["观察样本有限"], hypothesis="降低换手", change="量比改为1.6倍")

    monkeypatch.setattr(llm, "chat_json", answer)
    assert client.post("/api/lens/diagnosis", json=obj).json()["findings"] == ["观察样本有限"]
    assert client.get("/api/lens/library").json()["accounts"][0] == a


def test_sync_only_authorized_accounts(panel, client, monkeypatch):
    m = Market(sample().query("date <= @panel.dates[430]"), "local")
    monkeypatch.setattr(lens, "panel", lambda _: m)
    monkeypatch.setattr(lens, "in_window", lambda _: True)
    req = {**job(panel), "source": "local", "snapshot": m.sid}
    version = client.post("/api/lens/screen", json=req).json()["version"]["id"]
    for mode in ["review", "auto"]:
        r = client.post("/api/lens/start", json=dict(version=version, mode=mode, confirmed=True, nonce=str(uuid4())))
        assert r.status_code == 200
    m = Market(sample().query("date <= @panel.dates[431]"), "local")
    lens.sync_paper()
    lens.sync_paper()
    for a in client.get("/api/lens/library").json()["accounts"]:
        assert a["rev"] == int(a["mode"] == "auto")


def test_self_exclusion(panel):
    s = strategy()
    target = scan(panel, 430, s, TradePlan())["matches"][0]["code"]
    s.cases = [Case(code=target, day=panel.at(430), like=True)]
    result = scan(panel, 430, s, TradePlan())
    assert target not in [q["code"] for q in result["matches"]]
    assert len(result["pair"]) == 2


def test_clarify_chinese():
    ask = interpret(Intent(text="想找横盘很久、快启动、还没大涨的。别选已经冲出去的。", current=Strategy()))
    assert len(ask.rules) == 4 and ask.rules[-1].op == "<=" and "启动" in ask.unresolved[0]
    edit = interpret(Intent(text="温和放量。盘中冲过没关系，收盘没过就行。", current=Strategy(rules=ask.rules)))
    assert len(edit.unresolved) == 1 and "上限" in edit.unresolved[0]
    assert edit.rules == ask.rules
    assert conflicts(Strategy(rules=interpret(Intent(text="市值超100亿且低于50亿", current=Strategy())).rules))
    for text, op, value in [("量比大于1.2", ">", 1.2), ("量比不低于1.5", ">=", 1.5), ("量比不超过2倍", "<=", 2)]:
        r = interpret(Intent(text=text, current=Strategy())).rules[0]
        assert r.op == op and r.value == value


def test_preview_and_chart(panel, client):
    obj = job(panel)
    codes = client.post("/api/lens/preview", json=obj).json()["codes"]
    assert len(codes) == 16
    assert not client.get("/api/lens/library").json()["versions"]
    candle = client.get("/api/lens/candles", params={"source": "demo", "day": obj["asof"], "code": "D001"}).json()
    assert len(candle) == 21 and candle[-1]["date"] == obj["asof"]
    assert (
        client.get("/api/lens/candles", params={"source": "demo", "day": panel.at(431), "code": "D001"}).status_code
        == 422
    )
    obj["strategy"]["rules"].append({"metric": "close", "op": ">", "value": 100000})
    result = client.post("/api/lens/screen", json=obj).json()["result"]
    assert not result["matches"] and result["relax"][0] == dict(index=4, count=16)
    assert len(result["excluded"]) == 96


def test_case_contributions_and_model(panel):
    s = strategy()
    s.cases = [Case(code="D003", day=panel.at(110), like=True), Case(code="D002", day=panel.at(120), like=False)]
    row = scan(panel, 430, s, TradePlan())["matches"][0]
    assert row["case"]["counter"].startswith("D002")
    assert row["score"] == pytest.approx(row["case"]["positive"] - row["case"]["penalty"], abs=2e-6)
    s.cases = []
    s.rank = "model"
    s.factors = True
    s.objective = "positive"
    stats = scan(panel, 430, s, TradePlan())["model"]
    assert len(stats["weights"]) == 9
    assert max(stats["dates"]) <= panel.at(409)


def test_signal_denominators(monkeypatch, panel):
    from lens import ledger

    # One mature cohort with ten picks and eight available round trips.
    pnl = np.array([0.09, 0.04, 0.02, 0.01, 0.03, 0.0, -0.02, -0.01, np.nan, np.nan])
    monkeypatch.setattr(ledger, "rank", lambda *_: (np.arange(10),))
    monkeypatch.setattr(ledger, "outcome", lambda *_: (pnl, 0.0))
    monkeypatch.setattr(ledger, "tradable", lambda *_: np.isfinite(pnl))
    stats = ledger.research(panel, 430, strategy(), TradePlan(), 21)
    assert (stats["hit"], stats["coverage"], stats["realized"]) == (0.625, 0.8, 0.5)
    assert stats["blocked"] == 2 and stats["immature"] == 10


def test_research_separation(panel, client):
    v = client.post("/api/lens/screen", json={**job(panel), "asof": panel.at(310)}).json()["version"]["id"]

    def post(name):
        resp = client.post("/api/lens/" + name, json=dict(version=v))
        assert resp.status_code == 200, resp.text
        return resp.json()

    exploration = post("backtest")
    signals = post("signals")
    assert exploration["b"]["hit"] == signals["hit"]
    assert signals["evaluated"] + signals["blocked"] + signals["unpriced"] == signals["picked"]
    future = post("forward")
    assert future["b"]["curve"][0][0] == panel.at(310)
    assert future["b"]["curve"][-1][0] == panel.at(430)
    assert post("stress")["b"]["costs"] > exploration["b"]["costs"]
    assert client.get("/api/lens/run/" + v).json()["report"] == exploration
    assert not client.get("/api/lens/library").json()["accounts"]


def test_shadow_switch_and_audit(panel, client):
    obj = job(panel)
    obj["plan"]["interval"] = 2
    v = client.post("/api/lens/screen", json=obj).json()["version"]["id"]
    obj["strategy"]["rank"] = "vol"
    v2 = client.post("/api/lens/screen", json=obj).json()["version"]["id"]
    a = client.post(
        "/api/lens/start",
        json=dict(version=v, mode="review", nonce=str(uuid4()), confirmed=True, shadow=True, daily=True),
    ).json()
    proposal = dict(id=a["id"], rev=a["rev"], version=v2)
    r = client.post("/api/lens/switch", json=proposal).json()
    assert "next_version" not in r["account"]
    assert client.post("/api/lens/switch", json={**proposal, "confirmed": True}).status_code == 409
    a = client.post("/api/lens/switch", json={**proposal, "confirmed": True, "snapshot": r["snapshot"]}).json()[
        "account"
    ]
    b = push(client, a, "step").json()
    assert b["version"] == v and b["watch"] and not b["positions"] and b["shadow"]["positions"]
    c = push(client, b, "step").json()
    assert c["version"] == v2 and c["switches"][0]["day"] == panel.at(432)
    assert all(e["version"] == v for e in c["events"])
    with lens.store() as db:
        c["cash"] += 10
        lens.put(db, "account", c)
    frozen = push(client, c, "step").json()
    assert frozen["state"] == "paused" and frozen["audit_error"]
    assert push(client, frozen, "resume").status_code == 422


def practice_account(client, panel):
    req = dict(
        source="demo",
        snapshot=panel.sid,
        asof=panel.at(430),
        nonce=str(uuid4()),
        confirmed=True,
        name="独立练习",
        plan=TradePlan().model_dump(),
    )
    path = "/api/lens/practice"
    assert client.post(path, json=dict(req, confirmed=False)).status_code == 422
    assert client.post(path, json=dict(req, asof=panel.at(431))).status_code == 422
    result = client.post(path, json=req).json()
    assert result["id"] == client.post(path, json=req).json()["id"]
    assert not client.get("/api/lens/library").json()["versions"]
    return result


def test_practice_order_and_cash(client, panel):
    a = practice_account(client, panel)
    codes = ["D064"]

    def book():
        return client.get("/api/lens/practice/" + a["id"], params={"code": codes[0]}).json()

    assert push(client, a, "order", codes=codes, shares=10).status_code == 422
    assert push(client, a, "order", codes=codes, shares=10000000).status_code == 422
    assert push(client, a, "order", codes=codes, kind="limit").status_code == 422
    b = push(client, a, "order", codes=codes, shares=100).json()
    assert book()["ticket"]["available"] < a["cash"] and not b["positions"]
    assert push(client, b, "order", codes=codes).status_code == 422
    c = push(client, b, "cancel", codes=codes).json()
    assert book()["ticket"]["available"] == a["cash"] and not c["pending"]
    assert push(client, b, "cancel", codes=codes).status_code == 409
    d = push(client, c, "order", codes=codes, kind="limit", price_limit=60).json()
    e = push(client, d, "step").json()
    assert e["events"][-1]["price"] == panel.data["open"][431, panel.index[codes[0]]]
    position = book()["positions"][0]
    assert position["shares"] == 100 and position["pnl"] == pytest.approx(e["curve"][-1][1] - 100000, abs=0.02)
    assert push(client, e, "order", codes=codes, side="sell", shares=200).status_code == 422
    f = push(client, e, "order", codes=codes, side="sell", kind="stop", price_limit=100).json()
    g = push(client, f, "step").json()
    assert not g["positions"] and g["closed"][0]["profit"] == pytest.approx(g["cash"] - 100000, abs=0.02)
    assert g["state"] == "active" and not g["pending"]


@pytest.mark.parametrize(("kind", "price"), [("limit", 1), ("stop", 100)])
def test_unmatched_order_expires(client, panel, kind, price):
    d = practice_account(client, panel)
    ordered = push(client, d, "order", codes=["D064"], kind=kind, price_limit=price).json()
    next_day = push(client, ordered, "step").json()
    assert not next_day["pending"] and not next_day["positions"]
    assert "失效" in next_day["events"][-1]["status"] and next_day["cash"] == d["cash"]


def test_stock_chart_boundaries_and_preview(client, panel):
    base = "/api/lens/"
    path = base + "stock?source=demo&code=D001"
    assert len(client.get(path).json()["bars"]) == 431
    assert client.get(path + "&day=" + panel.at(431)).status_code == 422
    d = push(client, practice_account(client, panel), "step").json()
    assert client.get(path + "&account=" + d["id"]).json()["bars"][-1]["date"] == panel.at(431)
    result = client.post(base + "preview", json=job(panel)).json()
    saved = client.post(base + "screen", json=job(panel)).json()["result"]
    for item, full in zip(result["top"], saved["matches"][:8], strict=True):
        assert item["code"] == full["code"]
        assert item["score"] == pytest.approx(full["score"], abs=1e-6)
        assert item["values"] == pytest.approx(full["values"], abs=1e-6)


def test_earlier_history_is_opt_in_and_chart_only(client, monkeypatch):
    df = sample()
    m = Market(df[df.code == "D001"].assign(code="600001"), "cn")
    monkeypatch.setattr(lens, "panel", lambda _: m)
    calls = []

    def fetch(symbol, day, count):
        calls.append((symbol, day, count))
        return [["2023-12-29", 7, 8, 9, 5, 100], [m.at(5), 7, 8, 9, 5, 100], ["2023-12-28", 7, 8, 5, 9, 100]], {}

    monkeypatch.setattr(lens, "request_days", fetch)
    base = "/api/lens/stock"
    args = dict(source="cn", code="600001", day=m.at(50))
    assert len(client.get(base, params=args).json()["bars"]) == 51
    assert client.post(base + "/earlier", json=args).status_code == 422
    assert not calls
    result = client.post(base + "/earlier", json=dict(args, confirmed=True)).json()
    assert calls == [("sh600001", m.at(0), 500)]
    assert len(result["bars"]) == 52 and result["bars"][0]["date"] == "2023-12-29"
    assert client.get(base, params=args).json() == result
    assert m.at(0) != "2023-12-29" and result["snapshot"] == m.sid


def test_manual_review_reconcile_partial_sale(client, panel):
    a = practice_account(client, panel)
    path = "/api/lens/attribution/" + a["id"]
    assert not client.get(path).json()["rows"]
    buy = push(client, a, "order", codes=["D064"], shares=200).json()
    opened = push(client, buy, "step").json()
    sell = push(client, opened, "order", codes=["D064"], side="sell", shares=100).json()
    current = push(client, sell, "step").json()
    info = client.get(path).json()
    row = info["rows"][0]
    assert info["fills"] == 2 and row["floating"] and row["realized"]
    assert row["net"] == pytest.approx(current["curve"][-1][1] - a["cash"], abs=0.01)
    with lens.store() as db:
        current["cash"] += 500
        lens.put(db, "account", current)
    assert client.get(path).status_code == 422
