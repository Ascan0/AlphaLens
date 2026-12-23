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


def test_future_returns_do_not_change_training():
    data = sample()

    def train():
        return lab.train(
            Market(data, "demo"), 430, Strategy(), TradePlan(), lab.Options(auto=True), "a" * 12, lambda _: None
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
