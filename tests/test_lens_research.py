"""End-to-end local tests. No external credentials, providers or user state."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient

from agent import llm
from lens import lab
from lens.engine import select
from lens.market import Market, market, sample
from lens.rules import Strategy, TradePlan
from src.web.api import app
from src.web.routers import lens_research


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(llm.profiles, "KEYCHAIN", False)
    monkeypatch.setenv("ALPHALENS_STATE", str(tmp_path / "research.db"))
    monkeypatch.setattr(llm, "_OVERRIDE_FILE", tmp_path / "mock.json")
    monkeypatch.setattr(llm, "_SA_ROOT", tmp_path)
    for var in ["DEMO_READONLY", "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"]:
        monkeypatch.delenv(var, raising=False)
    return TestClient(app, headers={"X-Lens": "1"}, base_url="http://127.0.0.1/api/lens/", client=("127.0.0.1", 45231))


def job():
    m = market("demo", None)
    return dict(source="demo", name="测试", snapshot=m.sid, asof=m.at(430), plan=TradePlan().model_dump(), strategy={})


def test_real_http_contract_and_reset(client):
    calls = []

    class Stub(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(
                (
                    self.path,
                    self.headers["Authorization"],
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            answers = [{"ok": True}, {"tools": ["coverage"]}, {"observation": "只读检查", "uncertainty": "演示行情"}]
            self.send_response(200)
            self.end_headers()
            answer = answers[len(calls) - 1] if len(calls) <= 3 else {"ok": False}
            self.wfile.write(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(answer)))])).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        cfg = dict(
            base_url=f"http://127.0.0.1:{server.server_port}/v1", model="local", api_key="fixture-only", save=True
        )
        assert client.post("connection", json=cfg).json() == dict(saved=True)
        assert llm._OVERRIDE_FILE.stat().st_mode & 0o077 == 0
        assert "fixture-only" not in client.get("connection").text
        data = client.post("assistant", json=dict(job=job(), text="行情", use_model=True)).json()
        assert data["trace"][0]["tool"] == "coverage"
        assert "96/96" in calls[-1][2]["messages"][1]["content"]
        assert calls[0][:2] == ("/v1/chat/completions", "Bearer fixture-only")
        assert client.post("connection", json={**cfg, "model": "bad"}).status_code == 422
        assert client.get("connection").json()["model"] == "local"
        assert (
            client.post("connection", json={**cfg, "base_url": "https://example.invalid", "api_key": ""}).status_code
            == 422
        )
        assert not client.post("connection/reset", json={}).json()["configured"]
    finally:
        server.shutdown()
        server.server_close()


def test_agent_isolation(client, monkeypatch):
    def add(text, project, enabled=True):
        return client.post(
            "memories",
            json=dict(
                text=text, scope="project" if project else "personal", project=project, ranking="vol", enabled=enabled
            ),
        ).json()[0]

    a = add("a-note", "A")
    b = add("b-note", "B")
    c = add("secret-disabled", "A", False)
    d = add("private-note", "")
    ids = [x["id"] for x in [a, b, c, d]]
    sent = []

    def infer(messages):
        sent.append(messages[1]["content"])
        return dict(rules=[dict(metric="close", op=">", value=0)], notes=[], unresolved=[])

    monkeypatch.setattr(llm, "chat_json", infer)

    def run(scope, include):
        return client.post(
            "assistant",
            json=dict(
                job=job(),
                use_model=True,
                text="股价大于0",
                draft_only=True,
                context=dict(scope=scope, include=include, project="A"),
            ),
        ).json()

    assert run("project", ids)["used"] == [a["id"]]
    assert "a-note" in sent[-1] and all(i not in sent[-1] for i in ["b-note", "private-note", "secret-disabled"])
    assert run("personal", ids)["used"] == [d["id"]]
    assert run("personal", [])["used"] == []
    assert client.post("memories/" + a["id"] + "/delete").status_code == 200
    assert run("project", ids)["used"] == []
    monkeypatch.setattr(lens_research, "memories", lambda: pytest.fail("read memory in isolated mode"))
    assert run("independent", ids)["used"] == []
    assert "private-note" not in sent[-1]


def test_reject_writes_and_future_cases(client, monkeypatch):
    calls = []

    def hacked(msg):
        calls.append(True)
        return dict(tools=["start", "save", "train"])

    monkeypatch.setattr(llm, "chat_json", hacked)
    assert client.post("assistant", json=dict(job=job(), text="开始模拟", use_model=True)).status_code == 422
    assert len(calls) == 2
    assert not client.get("library").json()["accounts"]
    assert not client.get("experiments").json()["items"]
    d = client.post("assistant", json=dict(job=job(), text="市值超100亿且低于50亿")).json()
    assert d["proposal"]["unresolved"] and "待澄清" in d["trace"][-1]["result"]


def wait_result(client):
    for _ in range(250):
        item = client.get("experiments").json()["items"][0]
        if item["state"] != "running":
            return item
        time.sleep(0.04)
    pytest.fail("timeout")


@pytest.mark.parametrize("algo", ["logistic", "tree"])
def test_experiment_to_account(client, algo):
    payload = dict(job=job(), options=dict(algorithm=algo, auto=True))
    assert client.post("experiments", json=payload).status_code == 422
    uid = client.post("experiments", json=dict(**payload, confirmed=True)).json()["id"]
    item = wait_result(client)
    assert item["state"] == "done", item["message"]
    result = item["result"]
    model = result["artifact"]
    assert result["maturity"] < model["valid_from"] and len(model["columns"]) == 4
    assert len(result["periods"]) >= 2
    args = job()
    args["strategy"] = dict(rank="model", experiment=uid)
    assert client.post("screen", json={**args, "asof": result["train_end"]}).status_code == 422
    assert client.post("screen", json={**args, "plan": dict(interval=10)}).status_code == 422
    preview = client.post("assistant", json=dict(job=args, text="股价大于0")).json()
    assert "入选" in preview["trace"][-1]["result"]
    reply = client.post("screen", json=args).json()
    version = reply["version"]["id"]
    frame = sample()
    exported = select(frame[frame.date <= args["asof"]], args["strategy"], args["plan"], model)
    assert exported["matches"] == reply["result"]["matches"]
    report = client.post("backtest", json=dict(version=version)).json()
    assert report["b"]["curve"][0][0] >= model["valid_from"]
    assert client.post("signals", json=dict(version=version)).status_code == 200
    acct = client.post("start", json=dict(version=version, nonce=str(uuid4()), confirmed=True, mode="auto")).json()
    for _ in range(20):
        acct = client.post("account", json=dict(action="step", id=acct["id"], rev=acct["rev"])).json()
    assert acct["events"] and acct["pending"]
    assert (
        client.post(
            "assistant", json=dict(job=args, text="分析回测和模拟盘", version=version, account=acct["id"])
        ).status_code
        == 200
    )


def test_validation_accepts_exit_on_observation_day():
    m = market("demo", None)
    result = lab.train(m, 339, Strategy(), TradePlan(interval=20), lab.Options(split=70), "a" * 12, lambda _: None)
    assert len(result["periods"]) == 5
    assert result["periods"][-1]["maturity"] == m.at(339)


@pytest.mark.parametrize("mine", [False, True])
def test_future_returns_do_not_change_training(mine):
    data = sample()

    def train():
        return lab.train(
            Market(data, "demo"),
            430,
            Strategy(),
            TradePlan(),
            lab.Options(auto=not mine, mine=mine),
            "a" * 12,
            lambda _: None,
        )

    first = train()
    future = data.date >= first["artifact"]["valid_from"]
    data.loc[future, "volume"] *= np.arange(future.sum()) + 2
    second = train()
    assert first["artifact"] == second["artifact"] and first["ic"] == second["ic"]


def test_stop_without_artifact(client, monkeypatch):
    release = threading.Event()

    def fake(*args):
        release.wait(4)
        args[-1]("已退出")

    monkeypatch.setattr(lab, "train", fake)
    uid = client.post("experiments", json=dict(job=job(), options={}, confirmed=True)).json()["id"]
    try:
        assert client.post("experiments/" + uid + "/stop").status_code == 200
    finally:
        release.set()
    item = wait_result(client)
    assert "result" not in item and item["state"] == "cancelled"


def wait_task(c, sid):
    for _ in range(250):
        row = c.get(sid).json()[-1]
        if row["status"] not in ("running", "pausing", "cancelling"):
            return row
        time.sleep(0.02)
    pytest.fail("task timed out")


def test_session_boundaries_and_trials(client):
    sid = "sessions/" + uuid4().hex

    def run(text, **kw):
        assert client.post(sid + "/tasks", json=dict(job=job(), text=text, **kw)).status_code == 200
        row = wait_task(client, sid)
        assert row["status"] == "done", row
        return row

    a = run("股价大于12，20日涨幅低于15%", mode="research")
    assert [x["tool"] for x in a["trace"]] == ["coverage", "draft", "preview", "trial", "stress", "verify"]
    assert not client.get("library").json()["versions"]
    b = run("股价改为大于18")
    assert b["turns"] == 1
    assert {x["value"] for x in b["result"]["proposal"]["rules"]} == {18, 15}
    assert not run("看行情覆盖", context=dict(scope="personal"))["turns"]
    assert not run("股价大于1000000", mode="research", carry=False)["turns"]
    assert [x["tool"] for x in client.get(sid).json()[-1]["trace"]][-2:] == ["diagnose", "verify"]
    assert run("检查行情覆盖", mode="ask")["turns"] == 1
    assert not client.get("sessions/" + uuid4().hex).json()
    assert client.get("sessions").json()[0]["sid"] == sid.split("/")[1]
    assert client.post(sid + "/clear", json={}).is_success
    assert not client.get(sid).json()


def test_profile_handoff_is_pinned_and_consent_based(client, monkeypatch):
    calls = []
    entered = threading.Event()
    release = threading.Event()

    def stub(url, payload, api_key, timeout=90):
        msgs = payload["messages"]
        if len(msgs) == 1:
            answer = dict(ok=True)
        else:
            calls.append((url, api_key, msgs[1]["content"]))
            if len(calls) == 1:
                entered.set()
                release.wait(4)
            if "observation" in msgs[0]["content"]:
                answer = dict(observation="查询完成", uncertainty="演示数据")
            else:
                answer = dict(tools=["coverage"])
        return dict(choices=[dict(message=dict(content=json.dumps(answer)))], usage=dict(total_tokens=10))

    monkeypatch.setattr(llm, "_post", stub)

    def save(label):
        cfg = dict(
            base_url="https://example.invalid/v1", model="sample", api_key=label + "-fixture", label=label, save=True
        )
        assert client.post("connection", json=cfg).is_success
        r = client.get("connection")
        assert "fixture" not in r.text
        return r.json()["active"]

    one = save("first")
    sid = "sessions/" + uuid4().hex
    payload = dict(job=job(), text="检查行情覆盖", profile=one, use_model=True)
    try:
        assert client.post(sid + "/tasks", json=payload).is_success
        assert entered.wait(2)
        two = save("second")
    finally:
        release.set()
    r = wait_task(client, sid)
    assert r["calls"] == 2 and r["tokens"] == 20 and r["profile"] == one
    assert [x[1] for x in calls] == ["first-fixture"] * 2
    assert client.post(sid + "/tasks", json=payload).status_code == 409
    payload.update(profile=two, text="接着分析")
    assert client.post(sid + "/tasks", json=payload).status_code == 409
    assert client.post(sid + "/tasks", json=dict(**payload, transfer=True)).is_success
    assert (
        wait_task(client, sid)["turns"] == 1
        and json.loads(calls[2][2])["context"]["history"][0]["question"] == "检查行情覆盖"
    )
    assert calls[2][1] == "second-fixture"
    assert client.post(sid + "/tasks", json=dict(**payload, carry=False)).is_success
    assert wait_task(client, sid)["turns"] == 0 and not json.loads(calls[-1][2])["context"]["history"]
    assert "fixture" not in client.get(sid).text
    assert client.post("connection/" + one + "/activate", json={}).json()["active"] == one
    assert client.post("connection/" + two + "/delete", json={}).json()["active"] == one
    assert "second-fixture" not in llm._OVERRIDE_FILE.read_text()


@pytest.mark.parametrize("cancel", [False, True])
def test_pause_does_not_repeat_finished_work(client, monkeypatch, cancel):
    entered = threading.Event()
    release = threading.Event()
    sid = "sessions/" + uuid4().hex
    seen = []

    def trial(m, t, s, p, history):
        seen.append(p.fee)
        entered.set()
        release.wait(5)
        return dict(b=dict(periods=[1], evaluated=1, net=0.01, drawdown=-0.01), a=dict(net=0), summary="测试")

    monkeypatch.setattr(lens_research, "compare", trial)
    post = dict(job=job(), text="股价大于1", mode="research")
    uid = client.post(sid + "/tasks", json=post).json()["id"]
    path = sid + "/tasks/" + uid + "/"
    try:
        assert entered.wait(2)
        assert client.post(path + ("cancel" if cancel else "pause"), json={}).is_success
        assert client.post(sid + "/tasks", json=post).status_code == 409
    finally:
        release.set()
    row = wait_task(client, sid)
    if cancel:
        assert row["status"] == "cancelled" and not row["result"]
        assert client.post(path + "resume", json={}).status_code == 409
        return
    assert row["status"] == "paused"
    assert client.post(path + "resume", json={}).is_success
    assert wait_task(client, sid)["status"] == "done"
    assert seen == [3, 6]


def test_no_transfer_of_revoked_memory(client, monkeypatch):
    sid = "sessions/" + uuid4().hex
    item = client.post("memories", json=dict(text="偏好", scope="personal")).json()[0]
    args = dict(job=job(), text="检查行情", context=dict(scope="personal", include=[item["id"]]))
    client.post(sid + "/tasks", json=args)
    assert wait_task(client, sid)["result"]["used"] == [item["id"]]
    client.post("memories/" + item["id"] + "/delete", json={})
    client.post(sid + "/tasks", json=args)
    row = wait_task(client, sid)
    assert row["turns"] == 0 and row["result"]["used"] == []


def test_linked_training_plan_and_combined_local_question(client):
    sid = "sessions/" + uuid4().hex
    cfg = dict(options=dict(algorithm="tree", split=80), interval=60, count=7, filtered=True, objective="positive")
    assert client.post(sid + "/tasks", json=dict(job=job(), text="训练条件", training=cfg)).is_success
    item = wait_task(client, sid)
    evidence = item["trace"][0]
    assert not evidence["ok"] and all(k in evidence["result"] for k in ["决策树", "60日", "7只", "验证期不足"])
    assert not client.get("experiments").json()["items"]
    assert client.post(sid + "/tasks", json=dict(job=job(), text="股价大于12，回测", mode="research")).is_success
    assert "trial" in [x["tool"] for x in wait_task(client, sid)["trace"]]
    assert (
        client.post(sid + "/tasks", json=dict(job=job(), text="行情", context=dict(scope="project"))).status_code == 422
    )


def test_cross_model_resume_and_recovery(client, monkeypatch):
    sid = "sessions/" + uuid4().hex
    calls = []

    def stub(url, payload, api_key, timeout=90):
        calls.append(api_key)
        if len(calls) == 1:
            raise RuntimeError("temporary failure")
        answer = dict(tools=["coverage"]) if len(calls) == 2 else dict(observation="覆盖", uncertainty="演示")
        return dict(choices=[dict(message=dict(content=json.dumps(answer)))])

    monkeypatch.setattr(llm, "_post", stub)
    llm.save_override(dict(base_url="https://example.invalid", api_key="key-A", model="A"))
    one = client.get("connection").json()["active"]
    r = client.post(sid + "/tasks", json=dict(job=job(), text="行情覆盖", use_model=True, profile=one))
    path = sid + "/tasks/" + r.json()["id"] + "/resume"
    assert wait_task(client, sid)["status"] == "failed"
    llm.save_override(dict(base_url="https://example.invalid", api_key="key-B", model="B"))
    two = client.get("connection").json()["active"]
    assert client.post(path, json=dict(profile=two)).status_code == 409
    assert client.post(path, json=dict(profile=two, transfer=True)).is_success
    result = wait_task(client, sid)
    assert result["status"] == "done" and result["model"] == "B"
    assert calls == ["key-A", "key-B", "key-B"]


def test_advice_resume_preserves_evidence(client, monkeypatch):
    sid = "sessions/" + uuid4().hex
    calls = []

    def stub(url, payload, api_key, timeout=90):
        question = json.loads(payload["messages"][1]["content"])
        calls.append(question)
        if len(calls) == 2:
            raise RuntimeError("offline")
        answer = dict(tools=["coverage"]) if len(calls) == 1 else dict(observation="演示数据", uncertainty="无真实行情")
        return dict(choices=[dict(message=dict(content=json.dumps(answer)))])

    monkeypatch.setattr(llm, "_post", stub)
    llm.save_override(dict(base_url="https://example.invalid", api_key="fixture", model="demo-A"))
    profile = client.get("connection").json()["active"]
    client.post(sid + "/tasks", json=dict(job=job(), text="检查行情", use_model=True, profile=profile))
    row = wait_task(client, sid)
    assert row["status"] == "failed" and row["trace"][0]["tool"] == "coverage"
    llm.save_override(dict(base_url="https://example.invalid", api_key="fixture2", model="demo-B"))
    profile = client.get("connection").json()["active"]
    assert client.post(sid + "/tasks/" + row["id"] + "/resume", json=dict(profile=profile, transfer=True)).is_success
    resumed = wait_task(client, sid)
    assert resumed["status"] == "done" and resumed["providers"] == ["demo-A", "demo-B"]
    assert len(calls) == 3 and calls[-1]["evidence"] == row["trace"]


FUZZY = "找横盘三个月、像是吸筹结束，刚有启动迹象的股票，不要已经突破，近10日涨幅不超过8%，比较三种方案"


def team_task(client, text=FUZZY, sid=None, **options):
    sid = sid or "sessions/" + uuid4().hex
    req = dict(job=job(), text=text, mode="research", multi=True)
    req.update(options)
    assert client.post(sid + "/tasks", json=req).is_success
    row = wait_task(client, sid)
    assert row["status"] == "done", row["message"]
    return row["result"]


def test_roles_evidence_and_adoption(client):
    sid = "sessions/" + uuid4().hex
    result = team_task(client, sid=sid)
    study = result["study"]
    assert len(study["paths"]) == 3
    assert study["spec"]["window"] == 60
    assert {x["agent"] for x in result["trace"]} == {
        "策略",
        "市场研究",
        "数据",
        "历史案例",
        "因子",
        "回测",
        "机器学习",
        "风控与模拟盘",
        "独立复核",
    }
    seen = set()
    for x in result["trace"]:
        assert set(x["parents"]) <= seen
        assert x["tool"] not in seen
        seen.add(x["tool"])
    for option in study["paths"]:
        assert not option["issues"]
        assert all(x in option["rules"] for x in study["spec"]["locked"])
        assert not any(r["metric"] == "high" and r["op"] == ">" for r in option["rules"])
        assert option["metrics"]["start"] == option["stress"]["start"] == study["start"]
        assert option["metrics"]["end"] == study["end"]
        assert option["metrics"]["evaluated"] > 0 and option["columns"]
        payload = job()
        payload["strategy"] = dict(rules=option["rules"])
        assert len(client.post("preview", json=payload).json()["codes"]) == option["count"]
    assert not client.get("library").json()["versions"]
    assert not client.get("experiments").json()["items"]
    b = team_task(client, "选 B", sid, mode="assist")
    assert b["proposal"]["rules"] == study["paths"][1]["rules"]
    assert not team_task(client, "选B", sid, mode="assist", carry=False).get("proposal", {}).get("rules")


@pytest.mark.parametrize(
    "text",
    [
        "找刚启动的行业龙头",
        "温和放量，市值大于500亿且市值低于30亿",
        "低波动，股价大于50亿",
        "刚启动，突破后回踩",
        "近999天横盘，抗跌",
        "刚启动，要求突破，不要突破",
        "刚启动，股价大于20或市值低于50亿",
    ],
)
def test_block_unverifiable_conditions(client, text):
    result = team_task(client, text)
    assert all(p["issues"] and "metrics" not in p for p in result["study"]["paths"])
    assert not any(x["tool"].startswith("replay") for x in result["trace"])


def test_fixed_model_and_paper_are_read_only(client):
    data = job()
    uid = client.post("experiments", json=dict(job=data, options=dict(auto=True), confirmed=True)).json()["id"]
    result = wait_result(client)["result"]
    data["strategy"] = dict(rank="model", experiment=uid)
    v = client.post("screen", json=data).json()["version"]["id"]
    assert client.post("backtest", json=dict(version=v)).is_success
    acct = client.post("start", json=dict(version=v, nonce=str(uuid4()), confirmed=True, mode="auto")).json()
    before = client.get("library").json()
    out = team_task(client, job=data, model_ref=uid, version=v, account=acct["id"])
    assert out["study"]["start"] >= result["artifact"]["valid_from"]
    assert out["study"]["audit"]["end"] < result["artifact"]["valid_from"]
    assert all(-1 <= f["ic"] <= 1 for f in out["study"]["audit"]["factors"])
    trace = {x["tool"]: x["result"] for x in out["trace"]}
    assert "命中率" in trace["lab"] and "持仓" in trace["paper"] and "策略净收益" in trace["paper"]
    assert client.get("library").json() == before


def test_local_knowledge_and_numeric_units(client):
    info = team_task(client, "训练因子如何避免泄漏", mode="ask")
    assert any("scikit-learn.org" in x["source"] for x in info["knowledge"])
    res = team_task(client, "稳健，市值在100到300亿，10日涨幅8%以内，不要放量", mode="assist")
    spec = res["study"]["spec"]
    assert not spec["issues"]
    assert {(x["metric"], x["op"], x["value"]) for x in spec["locked"]} == {
        ("cap", ">=", 100),
        ("cap", "<=", 300),
        ("return", "<=", 8),
        ("volume", "<=", 1),
    }
    assert all("metrics" not in p for p in res["study"]["paths"])


def test_bad_case_and_no_hit_are_distinct(client):
    panel = market("demo", None)
    data = job()
    data["strategy"] = dict(cases=[dict(code=panel.codes[0], day=panel.at(431), like=True)])
    res = team_task(client, job=data)
    assert all(p["issues"] for p in res["study"]["paths"])
    no_hits = team_task(client, "刚启动，股价大于1000000")
    assert all(p["count"] == 0 and not p["metrics"]["evaluated"] for p in no_hits["study"]["paths"])


@pytest.mark.parametrize(
    ("challenge", "agent"), [("cost", "风控与模拟盘"), ("case", "因子"), ("sample", "回测"), ("data", "数据")]
)
def test_independent_recheck_and_role_privacy(client, monkeypatch, challenge, agent):
    prompts = []

    def infer(messages):
        payload = json.loads(messages[1]["content"])
        prompts.append(payload)
        if "locked" in payload:
            return dict(
                phrases=[dict(theme="value", quote="原文不存在")], questions=["是指相对转强吗？"], objective="比较"
            )
        return dict(observation="观察", uncertainty="待查", challenge=challenge, next_question="继续吗？")

    monkeypatch.setattr(llm, "chat_json", infer)
    llm.save_override(dict(model="offline", api_key="fixture-only", base_url="https://example.invalid"))
    out = team_task(client, profile=client.get("connection").json()["active"], use_model=True)
    assert len(prompts) == 2 and "alternatives" in prompts[1]
    assert not any(x in json.dumps(prompts) for x in ["fixture-only", "positions", "cash", "D001"])
    assert out["study"]["spec"]["themes"] == ["base", "start"]
    assert next(x["agent"] for x in out["trace"] if x["tool"] == "recheck") == agent


def test_research_resume_does_not_repeat_trials(client, monkeypatch):
    from lens import specialists

    gate = threading.Event()
    done = threading.Event()
    calls = []
    original = specialists.evaluate

    def evaluate(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            gate.set()
            done.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(specialists, "evaluate", evaluate)
    sid = "sessions/" + uuid4().hex
    uid = client.post(sid + "/tasks", json=dict(job=job(), text=FUZZY, mode="research")).json()["id"]
    path = sid + "/tasks/" + uid + "/"
    try:
        assert gate.wait(3)
        assert client.post(path + "pause", json={}).is_success
    finally:
        done.set()
    assert wait_task(client, sid)["status"] == "paused"
    assert client.post(path + "resume", json={}).is_success
    assert wait_task(client, sid)["status"] == "done"
    assert len(calls) == 6


def test_project_lifecycle_and_thread_search(client):
    legacy = client.post("memories", json=dict(scope="project", project="旧研究", text="避开高波动")).json()[0]
    p = client.get("projects").json()[0]
    assert p["name"] == "旧研究"
    assert client.post("projects", json={"name": "旧研究"}).status_code == 422
    pid = p["id"]
    assert client.post("projects", json=dict(id=pid, name="新研究")).is_success
    assert client.get("memories").json()[0] == dict(legacy, project="新研究")
    path = "sessions/" + uuid4().hex
    payload = dict(job=job(), text="行情", project_id=pid)
    for text in ("行情", "检查行情覆盖"):
        assert client.post(path + "/tasks", json=dict(payload, text=text)).is_success
        assert wait_task(client, path)["status"] == "done"
    assert client.post(path + "/organize", json=dict(title="复盘", pinned=True, project=pid)).is_success
    found = client.get("sessions", params={"q": "覆盖"}).json()[0]
    assert found["pinned"] and found["label"] == "复盘" and found["count"] == 2
    assert not client.get("sessions", params={"q": "不存在"}).json()
    assert client.post(path + "/organize", json=dict(project=pid, archived=True)).is_success
    assert client.post(path + "/tasks", json=payload).status_code == 409
    assert client.post("projects/" + pid + "/delete", json={}).status_code == 409
    assert client.post(path + "/organize", json=dict(project="")).is_success
    assert client.post(path + "/tasks", json=payload).status_code == 409
    assert client.post(path + "/tasks", json=dict(payload, project_id="")).is_success
    assert not wait_task(client, path)["turns"]
    assert client.post("memories/" + legacy["id"] + "/delete", json={}).is_success
    assert client.post("projects/" + pid + "/delete", json={}).is_success
    assert client.post(path + "/clear", json={}).is_success
    assert not client.get("sessions").json()


def test_attachment_consent_and_versioning(client, monkeypatch):
    calls = []

    def stub(url, payload, api_key, timeout=90):
        msgs = payload["messages"]
        answer = dict(ok=True)
        if len(msgs) > 1:
            calls.append(json.loads(msgs[1]["content"]))
            answer = (
                dict(observation="完成", uncertainty="仅测试")
                if "observation" in msgs[0]["content"]
                else dict(tools=["coverage"])
            )
        return dict(choices=[dict(message=dict(content=json.dumps(answer)))])

    monkeypatch.setattr(llm, "_post", stub)
    cfg = dict(
        base_url="https://example.invalid/v1", model="fixture", api_key="local-test-key", label="测试", save=True
    )
    assert client.post("connection", json=cfg).is_success
    profile = client.get("connection").json()["active"]
    a, b = [client.post("projects", json={"name": n}).json()["id"] for n in ("A", "B")]
    base = "projects/" + a + "/files"
    assert client.post(base, json=dict(name="../a.md", text="no")).status_code == 422
    data = dict(name="想法.md", text="一份只对本次授权的笔记")
    f = client.post(base, json=data).json()
    assert client.post(base, json=data).status_code == 409
    token = f["id"] + ":" + f["revision"]
    path = "sessions/" + uuid4().hex
    payload = dict(job=job(), text="检查行情覆盖", project_id=a, profile=profile, use_model=True)

    def post(**kw):
        return client.post(path + "/tasks", json=dict(payload, **kw))

    assert post(files=[token], project_id=b).status_code == 409
    assert post(files=[token], use_model=False).status_code == 422
    assert post(context=dict(scope="project", project="B")).status_code == 409
    assert post(project_id="", context=dict(scope="project", project="A")).status_code == 422
    assert not calls
    assert post(files=[token]).is_success
    row = wait_task(client, path)
    assert row["files"] == [data["name"]] and row["status"] == "done"
    assert calls[0]["context"]["references"][0]["text"] == data["text"]
    assert data["text"] not in client.get(path).text
    assert post().is_success
    assert wait_task(client, path)["turns"] == 0
    assert "references" not in calls[-1]["context"]
    revised = client.post(base, json=dict(data, id=f["id"], revision=f["revision"], text="已更新")).json()
    assert post(files=[token]).status_code == 409
    assert client.post(base + "/" + f["id"] + "/" + revised["revision"] + "/delete", json={}).is_success
    assert not client.get(base).json()
    assert client.post("projects", json=dict(id=a, name="A", archived=True)).is_success
    assert post().status_code == 409


def test_edit_ambiguity_and_window_safety(client):
    sid = "sessions/" + uuid4().hex
    data = job()
    data["strategy"] = dict(
        rules=[
            dict(metric="return", days=10, op="<=", value=8),
            dict(metric="return", days=20, op="<=", value=15),
            dict(metric="close", op=">", value=5),
        ]
    )
    original = Strategy.model_validate(data["strategy"]).model_dump()["rules"]
    result = team_task(client, "涨幅上限改为6%", sid, job=data)
    assert result["proposal"]["rules"] == original and result["proposal"]["unresolved"]
    assert [x["text"] for x in result["choices"]] == ["第1条改为6%", "第2条改为6%"]
    assert "trial" not in [x["tool"] for x in result["trace"]]
    edit = team_task(client, result["choices"][0]["text"], sid, job=data)
    assert edit["proposal"]["rules"] == [dict(original[0], value=6), *original[1:]]
    assert any(x["tool"] == "trial" for x in edit["trace"])
    bad = team_task(client, "近10日涨幅上限改为8元", sid, job=data)
    assert bad["proposal"]["unresolved"] and bad["proposal"]["rules"] == edit["proposal"]["rules"]
    removed = team_task(client, "去掉20日涨幅上限", sid, job=data)
    assert removed["proposal"]["rules"] == [dict(original[0], value=6), original[2]]
    reset = team_task(client, "把股价下限改为10元", sid, job=data, carry=False)
    assert reset["proposal"]["rules"] == [*original[:2], dict(original[2], value=10)]
    assert not client.get("library").json()["versions"]


def test_selected_study_edit_is_deterministic(client, monkeypatch):
    sid = "sessions/" + uuid4().hex
    selected = team_task(client, sid=sid)["study"]["paths"][1]
    updated = team_task(client, "选B，把近10日涨幅上限改为6%", sid)
    assert updated["proposal"]["rules"] == [
        dict(r, value=6) if r["metric"] == "return" and r["days"] == 10 else r for r in selected["rules"]
    ]
    monkeypatch.setattr(llm, "chat_json", lambda _: pytest.fail("explicit edit must not be rewritten"))
    data = job()
    data["strategy"] = dict(rules=selected["rules"])
    answer = client.post("assistant", json=dict(job=data, text="把横盘周期改为40日", draft_only=True, use_model=True))
    assert answer.is_success
    assert all(x["days"] == 40 for x in answer.json()["proposal"]["rules"] if x["metric"] == "range")


def test_diagnosis_matches_actual_preview(client):
    data = job()
    data["strategy"] = dict(rules=[dict(metric="close", op=">", value=100000), dict(metric="volume", op=">", value=1)])
    empty = client.post("preview", json=data).json()
    assert not empty["codes"] and empty["relax"][0]["index"] == 0
    answer = team_task(client, "预览候选数量", job=data)
    note = next(t["result"] for t in answer["trace"] if t["tool"] == "diagnose")
    data["strategy"]["rules"].pop(0)
    expected = len(client.post("preview", json=data).json()["codes"])
    assert expected == empty["relax"][0]["count"] > 0
    assert f"可匹配 {expected} 只" in note


def test_daily_tracker_fixed_model_scope_and_readonly(client):
    data = job()
    uid = client.post("experiments", json=dict(job=data, options=dict(auto=True), confirmed=True)).json()["id"]
    assert wait_result(client)["state"] == "done"
    data["strategy"] = dict(rank="model", experiment=uid)
    previous = dict(data, asof=market("demo", None).at(400))
    version = client.post("screen", json=previous).json()["version"]["id"]
    assert client.post("backtest", json=dict(version=version)).is_success
    current = client.post("screen", json=data).json()["version"]["id"]
    assert client.post("start", json=dict(version=current, nonce=str(uuid4()), confirmed=True, mode="auto")).is_success
    before = client.get("library").json()
    run = client.get("run/" + version).json()
    url = "tracking/" + version
    assert client.post(url, json=dict(action="start")).status_code == 422
    assert not client.get("tracking").json()
    start = dict(action="start", confirmed=True)
    tracker = client.post(url, json=start).json()
    assert tracker["result"]["day"] == data["asof"] and tracker["result"]["prior"] == previous["asof"]
    assert client.post(url, json=start).status_code == 409
    expected = client.post("preview", json=data).json()["codes"][:10]
    assert [x["code"] for x in tracker["result"]["top"]] == expected
    data["parent"] = version
    summary = team_task(client, "解读跟踪变化", job=data, mode="ask")
    assert summary["trace"][0]["ok"] and tracker["summary"] in summary["trace"][0]["result"]
    for stale in [dict(previous, parent=version), dict(data, strategy={}), dict(data, parent=None)]:
        assert not team_task(client, "解读跟踪变化", job=stale, mode="ask")["trace"][0]["ok"]
    assert client.get("library").json() == before and client.get("run/" + version).json() == run
    assert len(client.get("experiments").json()["items"]) == 1


def test_tracker_lifecycle_and_snapshot_changes(client, tmp_path, monkeypatch):
    import sqlite3

    from src.web.routers import lens_tracking

    path = tmp_path / "local.db"
    monkeypatch.setenv("ALPHALENS_DB", str(path))
    frame = sample()
    days = sorted(frame.date.unique())

    def write(n, missing=""):
        rows = frame[frame.date <= days[n]].copy()
        if missing:
            rows.loc[(rows.code == missing) & (rows.date == days[n]), "volume"] = 0
        with sqlite3.connect(path) as db:
            rows.to_sql("stock_analysis", db, if_exists="replace", index=False)

    write(90)
    ds = client.get("data?source=local").json()
    data = dict(
        job(),
        source="local",
        asof=days[90],
        snapshot=ds["snapshot"],
        strategy=dict(rules=[dict(metric="close", op=">", value=0)]),
    )
    saved = client.post("screen", json=data).json()
    code = saved["result"]["matches"][0]["code"]
    url = "tracking/" + saved["version"]["id"]

    def current():
        return client.get("tracking").json()[0]

    def action(name, rev=""):
        return client.post(url, json=dict(confirmed=True, action=name, revision=rev))

    tracker = action("start").json()
    assert not tracker["history"]
    lens_tracking.sync_tracking()
    assert current() == tracker
    write(91, code)
    lens_tracking.sync_tracking()
    first = current()
    assert [x["code"] for x in first["result"]["pending"]] == [code]
    assert code not in [x["code"] for x in first["result"]["exits"]]
    assert action("pause", tracker["revision"]).status_code == 409
    assert action("pause", first["revision"]).is_success
    paused = current()
    assert not paused["enabled"] and action("check", paused["revision"]).status_code == 409
    write(91)
    lens_tracking.sync_tracking()
    assert current() == paused
    resumed = action("resume", paused["revision"]).json()
    assert resumed["result"]["revised"] and not resumed["result"]["pending"]
    assert len(resumed["history"]) == 2
    write(88)
    lens_tracking.sync_tracking()
    assert current()["error"] and current()["result"] == resumed["result"]
    assert action("delete", current()["revision"]).is_success
    assert not client.get("tracking").json()
    assert client.get("run/" + saved["version"]["id"]).json()["result"] == saved["result"]


def test_deep_roles_freeze_and_reuse(client):
    sid = "sessions/" + uuid4().hex
    out = team_task(client, sid=sid, deep=True)
    study = out["study"]
    log = study["autonomy"]
    assert len(log["roles"]) == 8 and len(log["rounds"]) == 2
    assert log["end"] < study["start"] == log["validation"]
    assert all(len(r["checks"]) <= 3 and r["refs"] for r in log["roles"])
    assert log["roles"][-1]["parents"] == ["回测", "市场研究"]
    assert all(r["mode"] == "local" for r in log["roles"])
    seen = set()
    for t in out["trace"]:
        assert set(t["parents"]) <= seen and t["tool"] not in seen
        if t["tool"].startswith("replay"):
            assert "freeze" in seen
        seen.add(t["tool"])
    paths = {p["id"]: p for p in study["paths"]}
    for r in log["rounds"]:
        child, parent = paths[r["id"]], paths[r["parent"]]
        assert all(x in child["rules"] for x in study["spec"]["locked"])
        assert sum(a != b for a, b in zip(child["rules"], parent["rules"], strict=True)) == 1
        assert child["metrics"]["start"] == log["validation"] == child["stress"]["start"]
        a, b = log["metrics"][child["id"]], log["metrics"][parent["id"]]
        if r["improved"]:
            assert a["drawdown"] >= b["drawdown"] and r["delta"] > 0
        assert r["validation_delta"] == pytest.approx(child["stress"]["net"] - parent["stress"]["net"])
    adopted = team_task(client, "选D", sid, mode="assist")
    assert adopted["proposal"]["rules"] == paths["D"]["rules"]
    assert not client.get("library").json()["versions"]
    assert not client.get("experiments").json()["items"] and not client.get("tracking").json()


def test_case_mining_maturity_and_replay(client):
    log = team_task(client, deep=True)["study"]["autonomy"]
    examples = log["cases"]["examples"]
    assert len(examples) == 2 and {x["like"] for x in examples} == {True, False}
    assert len({x["code"] for x in examples}) == 2 and len({x["day"] for x in examples}) == 2
    m = market("demo", None)
    for x in examples:
        assert x["day"] < x["exit"] <= x["known_on"] == log["end"]
        assert m.point(x["exit"]) - m.point(x["day"]) == 21
        assert x["like"] == (x["net"] > x["median"])
    data = job()
    data["strategy"] = dict(cases=[{k: x[k] for k in ("day", "code", "like", "known_on")} for x in examples])
    assert client.post("preview", json=dict(data, asof=log["end"])).status_code == 422
    v = client.post("screen", json=data).json()["version"]
    report = client.post("backtest", json=dict(version=v["id"])).json()
    assert report["b"]["curve"][0][0] == log["validation"]
    assert client.post(
        "start", json=dict(version=v["id"], nonce=str(uuid4()), confirmed=True, mode="review")
    ).is_success


def test_development_does_not_see_later_changes(client, monkeypatch):
    from src.web.routers import lens

    initial = team_task(client, deep=True)["study"]
    log = initial["autonomy"]
    frame = sample()
    frame.loc[frame.date >= log["validation"], "volume"] *= np.random.default_rng(87).uniform(
        0.1, 9, (frame.date >= log["validation"]).sum()
    )
    changed = Market(frame, "demo")
    monkeypatch.setattr(lens, "panel", lambda _: changed)
    later = team_task(client, deep=True, job=dict(job(), snapshot=changed.sid))["study"]
    for key in ["cases", "roles", "metrics", "costs", "start", "end", "validation"]:
        assert later["autonomy"][key] == log[key]
    assert [p["rules"] for p in initial["paths"]] == [p["rules"] for p in later["paths"]]
    assert [p["metrics"] for p in initial["paths"]] != [p["metrics"] for p in later["paths"]]


def test_role_boundaries_and_feedback(client, monkeypatch):
    calls = []

    def infer(messages):
        q = json.loads(messages[1]["content"])
        calls.append(q)
        if "locked" in q:
            return dict(phrases=[], questions=[], objective="比较三种方案")
        if "alternatives" in q:
            return dict(observation="探索", uncertainty="市场变化", challenge="sample", next_question="稳定吗")
        if "criterion" in q:
            return dict(action="test", choice=next(iter(q["options"])), hypothesis="单项验证")
        if q["role"] == "历史案例":
            return dict(action="trade", question="下单", caution="越权")
        return dict(action=next(iter(q["options"])), question="核对", caution="样本有限", verify=True)

    monkeypatch.setattr(llm, "chat_json", infer)
    llm.save_override(dict(model="offline", api_key="fixture-only", base_url="https://example.invalid"))
    out = team_task(client, deep=True, profile=client.get("connection").json()["active"], use_model=True)
    log = out["study"]["autonomy"]
    assert next(r for r in log["roles"] if r["agent"] == "历史案例")["mode"] == "fallback"
    feedback = [q for q in calls if "previous" in q]
    assert len(feedback) == 2 and all(not set(q["previous"]).intersection(q["options"]) for q in feedback)
    assert any(q.get("handoffs", {}).get("back") for q in calls)
    assert all("validation_delta" not in json.dumps(q) for q in calls if "criterion" in q)
    assert not any(k in json.dumps(calls) for k in ["D001", "cash", "positions", "fixture-only", "known_on"])
    assert not client.get("library").json()["accounts"]
    assert all(x["tool"] != "trade" for x in out["trace"])


def test_deep_stop_and_retrieval(client):
    sid = "sessions/" + uuid4().hex
    assert client.post(sid + "/tasks", json=dict(job=job(), deep=True, text="研究")).status_code == 422
    short = team_task(client, deep=True, job=dict(job(), history=45))["study"]["autonomy"]
    assert not short["rounds"] and "历史不足" in short["stop"]
    blocked = team_task(client, "刚启动，股价大于50亿", deep=True)["study"]["autonomy"]
    assert not blocked["roles"] and not blocked["rounds"]
    bad = team_task(client, "刚启动，股价大于1000000", deep=True)["study"]["autonomy"]
    assert not bad["rounds"] and not bad["cases"].get("examples")
    kb = client.get("knowledge", params={"q": "训练标签什么时候成熟"}).json()
    assert kb["total"] >= 40 and kb["items"][0]["key"] == "labels"
    assert "case_score" in [v["key"] for v in team_task(client, "如何理解案例相似度", mode="ask")["knowledge"]]
    assert not client.get("knowledge", params={"q": "zx999"}).json()["items"]


def test_deep_pause_keeps_probes_and_decisions(client, monkeypatch):
    from lens import autonomy

    gate, done = threading.Event(), threading.Event()
    seen = []
    original = autonomy.discover

    def pause(*args, **kwargs):
        seen.append(True)
        gate.set()
        done.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(autonomy, "discover", pause)
    sid = "sessions/" + uuid4().hex
    req = dict(job=job(), text=FUZZY, mode="research", multi=True, deep=True)
    uid = client.post(sid + "/tasks", json=req).json()["id"]
    path = sid + "/tasks/" + uid + "/"
    try:
        assert gate.wait(3)
        assert client.post(path + "pause", json={}).is_success
    finally:
        done.set()
    assert wait_task(client, sid)["status"] == "paused"
    assert client.post(path + "resume", json={}).is_success
    result = wait_task(client, sid)
    assert result["status"] == "done" and result["limit"] == 18
    assert len(seen) == 1 and len(result["result"]["study"]["autonomy"]["roles"]) == 8


@pytest.mark.parametrize("algo", ["logistic", "tree"])
def test_mined_artifact_round_trip(client, algo):
    data = job()
    req = dict(job=data, options=dict(mine=True, algorithm=algo), confirmed=True)
    assert client.post("experiments", json=dict(req, options=dict(mine=True, columns=[1]))).status_code == 422
    uid = client.post("experiments", json=req).json()["id"]
    r = wait_result(client)["result"]
    a = r["artifact"]
    assert a["formulas"] and len(a["columns"]) <= 4
    report = r["mining"]
    assert report["generated"] == 96
    assert report["comparison"]["picked"] == r["metrics"]["picked"]
    assert lab.model_names(a) == report["selected"]
    assert all(t["reason"] or (t["stability"] >= 0.6 and t["redundancy"] < 0.9) for t in report["trials"])
    data["strategy"] = dict(rank="model", experiment=uid)
    v = client.post("screen", json=data).json()["version"]["id"]
    assert client.post("backtest", json=dict(version=v)).is_success
    a = client.post("start", json=dict(version=v, nonce=str(uuid4()), confirmed=True, mode="auto", shadow=True)).json()
    for _ in range(3):
        a = client.post("account", json=dict(id=a["id"], rev=a["rev"], action="step")).json()
    result = client.get("attribution/" + a["id"]).json()
    totals = result["totals"]
    c = result["contrast"]
    assert c["net"] == pytest.approx(c["gross"] - c["fees"] - c["slip"])
    assert c["net"] == pytest.approx(a["curve"][-1][1] - a["shadow"]["curve"][-1][1], abs=0.011)
    assert result["fills"] > 0 and abs(result["rounding"]) < 0.01
    assert totals["net"] == pytest.approx(totals["realized"] + totals["floating"])
    assert totals["gross"] == pytest.approx(totals["net"] + totals["fees"] + totals["slip"])
    out = team_task(client, "模拟盘复盘归因", account=a["id"], version=v, job=data)
    assert "净损益" in out["trace"][0]["result"] and not out.get("study")


def test_lessons_explicit_scope_and_no_lookahead(client):
    pid = client.post("projects", json=dict(name="研究组")).json()["id"]
    sid = "sessions/" + uuid4().hex
    original = team_task(client, sid=sid, project_id=pid, deep=True)
    uid = client.get(sid).json()[0]["id"]
    assert client.post(sid + "/experience", json=dict(run=uid)).status_code == 422
    body = dict(run=uid, confirmed=True)
    item = client.post(sid + "/experience", json=body).json()
    assert "双倍成本" in item["summary"] and FUZZY not in str(item)
    assert client.post(sid + "/experience", json=body).json() == item
    assert client.get("sessions/experiences/list?source=demo").json() == []
    assert client.get("sessions/experiences/list?source=demo&project=" + pid).json() == [item]
    opt = dict(experiences=[item["id"]])
    req = dict(job=job(), text=FUZZY, mode="research", multi=True, **opt)
    path = "sessions/" + uuid4().hex + "/tasks"
    assert client.post(path, json=req).status_code == 422
    assert client.post(path, json=dict(req, project_id=pid, job=dict(job(), source="hk"))).status_code == 422
    past = dict(job(), asof=market("demo", None).at(429))
    assert client.post(path, json=dict(req, project_id=pid, job=past)).status_code == 422
    assert team_task(client, project_id=pid)["study"]["experiences"] == []
    again = team_task(client, project_id=pid, deep=True, **opt)["study"]
    assert again["experiences"] == opt["experiences"] and again["paths"] == original["study"]["paths"]
    delete = "sessions/experiences/" + item["id"] + "/delete"
    assert client.post(delete, json={}).status_code == 409
    assert client.post(delete, json=dict(project=pid)).is_success
    assert client.post(path, json=dict(req, project_id=pid)).status_code == 404


def test_intraday_crossing_freshness_and_recovery():
    from datetime import datetime, timedelta

    from lens import quotes

    now = datetime(2026, 12, 21, 10, 0, tzinfo=quotes.ZONE)
    x = dict(symbol="sh600000", metric="price", threshold=12, op="gte", active=True, alerts=[])

    def tick(price, offset, lag=0):
        dt = now + timedelta(seconds=offset)
        quotes.update(x, dict(price=price, time=(dt - timedelta(seconds=lag)).isoformat()), dt)
        return quotes.view(x, dt)["status"]

    assert "延迟" in tick(13, 0, 91) and not x["alerts"]
    assert tick(12, 1) == "监控中"
    tick(13, 2)
    assert "时间倒退" in tick(9, 3, 2)
    assert x["quote"]["price"] == 13
    quotes.update(x, None, now + timedelta(seconds=3))
    assert quotes.view(x, now)["status"] == "取价失败" and len(x["alerts"]) == 1
    tick(13, 4)
    tick(11, 5)
    tick(12, 6)
    assert len(x["alerts"]) == 2
    tick(12, 86400)
    assert len(x["alerts"]) == 3
    assert "非连续" in tick(13, 86400 + 5400)
    assert quotes.session("hk00700", now.replace(hour=11, minute=45))
    assert not quotes.session("sh600000", now.replace(hour=11, minute=45))
    assert not quotes.session("hk00700", now.replace(day=26))
    assert not quotes.session("sz000001", now.replace(hour=12))


def test_subscriptions_consent_and_pause_in_flight(client, monkeypatch):
    from lens import quotes
    from src.web.routers import lens_live

    calls = []

    def fetch(codes):
        calls.append(codes)
        return {}

    monkeypatch.setattr(quotes, "fetch", fetch)
    body = dict(symbol="00700", metric="change", op="lte", threshold=-2)
    assert client.post("live", json=body).status_code == 422 and not calls
    body.update(confirmed=True)
    assert client.post("live", json=dict(body, symbol="600000,123")).status_code == 422
    rule = client.post("live", json=body).json()[0]
    assert calls == [{"hk00700"}] and rule["status"] == "取价失败"
    assert client.post("live", json=body).status_code == 409
    path = "live/" + rule["id"]
    trace = team_task(client, "检查行情监控")["trace"]
    assert trace[0]["tool"] == "monitor" and "00700" not in str(trace) and len(calls) == 1

    def concurrent(_):
        client.post(path + "/pause", json={})
        return {"hk00700": dict(time="2026-12-21T10:00:00+08:00", price=200, change=-3)}

    monkeypatch.setattr(quotes, "fetch", concurrent)
    lens_live.poll(rule["id"])
    after = client.get("live").json()[0]
    assert not after["active"] and "quote" not in after and not after["alerts"]
    assert client.post(path + "/delete", json={}).json() == []


def wait_campaign(client, uid):
    for _ in range(300):
        data = client.get("experiments").json()
        batch = next(x for x in data["campaigns"] if x["id"] == uid)
        if batch["state"] != "running":
            return batch, data["items"]
        time.sleep(0.04)
    pytest.fail("campaign timeout")


@pytest.mark.parametrize("history", ["fixed", "expanding"])
def test_walk_forward_separation(history):
    from lens.experiments import Research, windows

    for h in (2, 5, 10, 20, 60):
        blocks = windows(1499, h, 55, Research(history=history, folds=5))
        previous = []
        for b, train, test in blocks:
            assert max(train) + h + 1 < b == min(test)
            assert max(test) + h + 1 <= 1499
            if previous:
                assert previous[2][-1] + h + 1 < b
                if history == "fixed":
                    assert len(previous[1]) == len(train) and train[0] > previous[1][0]
                else:
                    assert train[: len(previous[1])] == previous[1]
            previous = (b, train, test)


def test_decay_negative_direction_missing_and_reversal():
    from lens.experiments import decay

    assert decay([0.1] * 5 + [None])["status"] == "样本不足"
    assert decay([0.001] * 3 + [0.4] * 3)["status"] == "早期信号弱"
    assert decay([-0.2] * 3 + [-0.19] * 3)["status"] == "未见明显衰减"
    assert decay([-0.2] * 3 + [-0.03] * 3)["status"] == "效力衰减"
    assert decay([None] * 4 + [-0.12] * 3 + [0.08] * 3)["status"] == "方向反转"
    assert decay([0.12] * 3 + [-0.08] * 3)["status"] == "方向反转"


def test_final_block_cannot_change_design_or_training():
    from lens import experiments as ex
    from src.web.routers.lens import Job

    data = sample()
    task = ex.Run(Job.model_validate(job()), lab.Options(), ex.Research(), ["a" * 12, "b" * 12, "c" * 12])

    def evaluate():
        report = {}
        output = ex.run(Market(data, "demo"), 430, task, report, lambda _: None)
        return report, output

    first, original = evaluate()
    mask = data.date >= first["schedule"][-1]["start"]
    data.loc[mask, "volume"] *= np.arange(mask.sum()) + 2
    data.loc[mask, "open"] *= 1.002
    changed, new = evaluate()
    assert changed["candidate"] == first["candidate"]
    for a, b in zip(first["arms"], changed["arms"], strict=True):
        assert a["development"] == b["development"]
        assert a["folds"][:-1] == b["folds"][:-1]
        assert original[a["code"]]["artifact"] == new[b["code"]]["artifact"]
    assert any(new[code]["periods"] != original[code]["periods"] for code in new)
    for x in first["decay"]["factors"]:
        if x["name"] in lab.NAMES:
            continue
        earliest = min(i for a in first["arms"] for i, f in enumerate(a["folds"]) if x["name"] in f["features"])
        assert all(v is None for v in x["series"][: 2 * earliest])


def test_campaign_integrations_and_explicit_lesson(client):
    pid = client.post("projects", json=dict(name="滚动对照")).json()["id"]
    req = dict(job=job(), options={}, research=dict(history="fixed"), project=pid)
    assert client.post("campaigns", json=req).status_code == 422
    req["confirmed"] = True
    assert client.post("campaigns", json=dict(req, research=dict(folds=5))).status_code == 422
    assert client.post("campaigns", json=dict(req, research=dict(use_model=True))).status_code == 409
    uid = client.post("campaigns", json=req).json()["id"]
    batch, items = wait_campaign(client, uid)
    assert batch["state"] == "done" and not batch["calls"] and len(items) == 3
    report = batch["report"]
    assert len({a["label"] for a in report["arms"]}) == 3
    assert not client.get("library").json()["versions"]
    endpoint = "sessions/experiences/campaign/" + uid
    assert client.post(endpoint, json=dict(confirmed=True)).status_code == 409
    lesson = client.post(endpoint, json=dict(project=pid, confirmed=True)).json()
    assert "滚动研究" in lesson["summary"] and "goal" not in lesson
    assert not client.get("sessions/experiences/list?source=demo").json()
    assert team_task(client, project_id=pid, experiences=[lesson["id"]])["study"]["experiences"] == [lesson["id"]]
    for a in report["arms"]:
        result = next(i for i in items if i["id"] == a["experiment"])["result"]
        assert result["artifact"]["valid_from"] == report["schedule"][-1]["start"]
        assert result["rolling"]["total"] == a["total"]
        assert a["total"]["picked"] == 60 and a["final"]["picked"] == 20
        assert sum(a["total"]["excluded"].values()) + a["total"]["valid"] == 60
        assert all(f["maturity"] < f["start"] for f in a["folds"])
        s = dict(rank="model", experiment=a["experiment"])
        j = dict(job(), strategy=s)
        assert client.post("screen", json=dict(j, asof=report["schedule"][0]["start"])).status_code == 422
        v = client.post("screen", json=j).json()["version"]["id"]
        assert client.post("backtest", json=dict(version=v)).is_success
        account = client.post("start", json=dict(version=v, nonce=str(uuid4()), confirmed=True, mode="auto")).json()
        assert client.post("account", json=dict(id=account["id"], rev=0, action="step")).is_success
        trace = team_task(client, "查看训练条件", mode="ask", job=j)["trace"]
        assert "滚动研究" in trace[0]["result"]


def test_campaign_cancellation_is_atomic(client, monkeypatch):
    release = threading.Event()
    started = threading.Event()
    original = lab.train

    def block(*args, **kwargs):
        started.set()
        release.wait(4)
        return original(*args, **kwargs)

    monkeypatch.setattr(lab, "train", block)
    req = dict(job=job(), options={}, confirmed=True, research={})
    uid = client.post("campaigns", json=req).json()["id"]
    try:
        assert started.wait(3)
        assert client.post("campaigns", json=req).status_code == 409
        assert client.post("experiments", json=dict(job=job(), options={}, confirmed=True)).status_code == 409
        assert client.post("experiments/" + uid + "/stop", json={}).is_success
    finally:
        release.set()
    batch, items = wait_campaign(client, uid)
    assert batch["state"] == "cancelled" and not items


@pytest.mark.parametrize("invalid", [True, False])
def test_campaign_model_bounds_and_failure_fallback(client, monkeypatch, invalid):
    calls = []
    monkeypatch.setenv("LLM_API_KEY", "fake-secret-for-test")

    def stub(url, payload, api_key, timeout=90):
        data = json.loads(payload["messages"][1]["content"])
        assert "snapshot" not in data and "request" not in data and "strategy" not in data
        calls.append(data)
        if "options" in data:
            assert "arms" not in data and "decay" not in data
            answer = dict(first="execute" if invalid else "rank", second="tree", hypothesis="比较复杂度")
        else:
            answer = (
                dict(invalid=True) if invalid else dict(finding="待验证", limitation="批次少", next_test="延长历史")
            )
        return dict(choices=[dict(message=dict(content=json.dumps(answer)))], usage=dict(total_tokens=12))

    monkeypatch.setattr(llm, "_post", stub)
    req = dict(job=job(), options={}, research=dict(use_model=True, profile="environment"), confirmed=True)
    uid = client.post("campaigns", json=req).json()["id"]
    b, items = wait_campaign(client, uid)
    assert len(items) == 3 and b["calls"] == len(calls) <= 4 and b["tokens"] == len(calls) * 12
    assert "fake-secret" not in str(b)
    r = b["report"]
    assert r["designer"] == ("local" if invalid else "model")
    assert ("review" not in r) == invalid
    assert all(a["options"]["algorithm"] in {"logistic", "tree"} for a in r["arms"])


def test_campaign_coverage_exclusions_are_disjoint():
    from lens.engine import outcome

    m = Market(sample(), "demo")
    m.valid[101, 0] = False
    m.data["open"][101, 1] = m.marks[100, 1] * 2
    reasons = {}
    ret, _ = outcome(m, 100, 20, TradePlan(cash=1000), exclusions=reasons)
    assert reasons["missing"][0] and reasons["restricted"][1] and reasons["budget"].any()
    assert np.array_equal(np.sum(list(reasons.values()), axis=0), ~np.isfinite(ret))


def adaptive_request():
    data = job()
    data["plan"].update(cash=30000, interval=10)
    return dict(job=data, options={}, research=dict(folds=5, iterations=2), confirmed=True)


def test_adaptive_model_promotion_and_ledger(client):
    req = adaptive_request()
    for opt in [dict(folds=3, iterations=2), dict(iterations=3), dict(iterations=-1)]:
        assert client.post("campaigns", json=dict(req, research=opt)).status_code == 422
    uid = client.post("campaigns", json=req).json()["id"]
    c, items = wait_campaign(client, uid)
    r = c["report"]
    assert c["state"] == "done", c["message"]
    assert not client.get("library").json()["accounts"]
    assert len(r["iterations"]) in (1, 2) and r["stop"]
    for i, trial in enumerate(r["iterations"]):
        assert trial["cutoff"] < trial["start"] == r["schedule"][i + 1]["start"]
        assert "validation" in trial and "first_check" in trial and "comparison" in trial
        a = r["arms"][3 + i]
        assert a["folds"][0]["start"] == trial["start"] and len(a["folds"]) == 4 - i
        parent = next(x for x in r["arms"] if x["code"] == trial["parent"])
        assert [x["start"] for x in parent["folds"][-len(a["folds"]) :]] == [x["start"] for x in a["folds"]]
    assert r["compared_from"] == r["iterations"][-1]["start"]
    assert len({a["total"]["picked"] for a in r["arms"] if a.get("total")}) == 1
    assert r["iterations"][0]["action"] == "budget"
    ref = r["arms"][3]["experiment"]
    child = next(i for i in items if i["id"] == ref)
    assert child["result"]["artifact"]["affordable"]
    data = dict(req["job"], strategy=dict(rank="model", experiment=ref))
    m = market("demo", None)
    allowed = lab.affordable(m, 430, TradePlan.model_validate(data["plan"]))
    assert allowed.any() and not allowed.all()
    tickers = client.post("preview", json=data).json()["codes"]
    assert tickers and all(allowed[m.index[x]] for x in tickers)
    v = client.post("screen", json=data).json()["version"]["id"]
    assert client.post("backtest", json=dict(version=v)).is_success
    a = client.post("start", json=dict(version=v, nonce=str(uuid4()), confirmed=True, mode="auto")).json()
    assert [e["code"] for e in a["pending"]] == sorted(tickers[:10])
    assert client.post("account", json=dict(id=a["id"], rev=0, action="step")).is_success
    assert "迭代对照" in team_task(client, "查看训练条件", mode="ask", job=data)["trace"][0]["result"]
    lesson = client.post("sessions/experiences/campaign/" + uid, json={"confirmed": True}).json()
    assert "一手预算" in lesson["summary"] and lesson["start"] == r["compared_from"]


def test_adaptive_holdout_is_never_given_to_planner():
    from lens import experiments as ex
    from src.web.routers.lens import Job

    req = adaptive_request()
    task = ex.Run(Job.model_validate(req["job"]), lab.Options(), ex.Research(**req["research"]), list("abcde"))
    frame = sample()

    def run():
        payloads = []

        def ask(prompt, data, schema):
            if schema == ex.Design:
                return schema(first="tree", second="rank", hypothesis="比较")
            if schema == ex.Review:
                return schema(finding="证据", limitation="限制", next_test="检验")
            payloads.append(json.loads(json.dumps(data)))
            return schema(choice=next(iter(data["menu"])), hypothesis="单项试验", risk="估算偏差")

        report = {}
        ex.run(Market(frame, "demo"), 430, task, report, lambda _: None, ask)
        return report, payloads

    r, payloads = run()
    assert payloads and all("final" not in str(x) and "validation" not in str(x) for x in payloads)
    if len(payloads) > 1:
        assert payloads[1]["previous"][0]["first_check"] == r["iterations"][0]["first_check"]
    future = frame.date >= r["schedule"][-1]["start"]
    frame.loc[future, "volume"] *= np.arange(future.sum()) + 1
    frame.loc[future, "open"] *= 1.005
    other, seen = run()
    assert payloads == seen and other["candidate"] == r["candidate"]
    assert any(a.get("final") != b.get("final") for a, b in zip(r["arms"], other["arms"], strict=True))


def test_affordability_uses_signal_close_and_board_lots():
    m = Market(sample(), "demo")
    t = 180
    p = TradePlan(cash=10000, slots=10, fee=3, floor=5, slip=5)
    m.prices[t, :3] = [9.94, 9.95, 9.94]
    m.lots[:3] = [100, 100, 200]
    before = lab.affordable(m, t, p)
    assert before[:3].tolist() == [True, False, False]
    m.data["open"][t + 1] *= 5
    assert np.array_equal(before, lab.affordable(m, t, p))


def test_adaptive_rejects_unapproved_action_and_budget_only_win(client, monkeypatch):
    from lens import iteration

    monkeypatch.setenv("LLM_API_KEY", "dummy-test")
    calls = []

    def stub(url, payload, api_key, timeout=90):
        data = json.loads(payload["messages"][1]["content"])
        calls.append(data)
        if "options" in data:
            answer = dict(first="tree", second="rank", hypothesis="对照")
        elif "menu" in data:
            answer = dict(choice="change_cash", hypothesis="未授权", risk="改变本金")
        else:
            answer = dict(finding="检查", limitation="样本", next_test="验证")
        return dict(choices=[dict(message=dict(content=json.dumps(answer)))], usage=dict(total_tokens=8))

    monkeypatch.setattr(llm, "_post", stub)
    req = adaptive_request()
    req["research"].update(use_model=True, profile="environment")
    uid = client.post("campaigns", json=req).json()["id"]
    c, items = wait_campaign(client, uid)
    assert 3 <= len(calls) == c["calls"] <= 8
    assert c["report"]["iterations"] and all(t["source"] == "local" for t in c["report"]["iterations"])
    assert all(x["job"]["plan"] == req["job"]["plan"] for x in items)
    original = dict(paired=3, valid=9, coverage=0.3, hit=0.4, excess=0.02)
    variant = dict(original, valid=30, coverage=1.0, excess=0.01)
    result = iteration.compare(dict(final=original), dict(action="budget", final=variant), "final", 3)
    assert not result["passed"] and result["valid_delta"] > 0 and result["excess_delta"] < 0


def test_stop_during_feedback_does_not_publish_partial_children(client, monkeypatch):
    from lens import iteration

    started = threading.Event()
    release = threading.Event()
    original = iteration.propose

    def paused(*args):
        started.set()
        release.wait(5)
        return original(*args)

    monkeypatch.setattr(iteration, "propose", paused)
    uid = client.post("campaigns", json=adaptive_request()).json()["id"]
    try:
        assert started.wait(4)
        assert client.post("experiments/" + uid + "/stop", json={}).is_success
    finally:
        release.set()
    c, items = wait_campaign(client, uid)
    assert c["state"] == "cancelled" and not items
