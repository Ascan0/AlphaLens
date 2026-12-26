"""Local research workspace. Separate endpoints for explicit writes and read-only assistant calls."""

import json
import re
import threading
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from agent import llm, profiles
from lens import assistant, attribution, iteration, lab, quotes
from lens import experiments as experiments_engine
from lens.engine import rank, relaxations
from lens.knowledge import CARDS, retrieve
from lens.ledger import compare
from lens.retrieval import PASSAGES
from lens.revision import describe
from lens.rules import Strict
from lens.specialists import Desk

from .lens import Job, checked, guard, key, one, panel, put, store
from .lens_tracking import evidence

router = APIRouter(prefix="/api/lens", dependencies=[Depends(guard)])


@router.get("/knowledge")
def knowledge(q: str = Query("", max_length=150)):
    return dict(total=len(PASSAGES) + len(CARDS), items=retrieve(q.strip()) if q.strip() else [])


class Connection(Strict):
    base_url: str = Field(min_length=1, max_length=300)
    model: str = Field(min_length=1, max_length=100)
    api_key: str = Field(default="", max_length=1000)
    save: bool = False
    label: str = Field(default="", max_length=48)
    profile: str | None = None


@router.get("/connection")
def connection():
    cfg = llm.get_llm_config()
    return dict(
        base_url=cfg["base_url"],
        model=cfg["model"],
        configured=bool(cfg["api_key"]),
        active=cfg["profile"],
        profiles=profiles.public(llm._OVERRIDE_FILE),
        storage="macOS 钥匙串" if profiles.KEYCHAIN else "本机权限受限的明文文件",
    )


@router.post("/connection/{uid}/{action}")
def change_connection(uid: str, action: Literal["activate", "delete"]):
    try:
        profiles.choose(llm._OVERRIDE_FILE, uid, action == "delete")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return connection()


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
    if not req.api_key and req.profile and req.profile != cfg["profile"]:
        raise HTTPException(409, "当前配置已变更，请刷新后重试")
    secret = req.api_key or (cfg["api_key"] if url == cfg["base_url"] else "")
    if not secret:
        raise HTTPException(422, "首次连接或更换接口时请重新填写密钥")
    try:
        response = llm._post(
            url + "/chat/completions",
            llm.payload_for(
                dict(model=req.model, base_url=url), [dict(role="user", content='只输出 JSON 对象 {"ok": true}')]
            ),
            secret,
            timeout=20,
        )
        if json.loads(response["choices"][0]["message"]["content"]).get("ok") is not True:
            raise ValueError
    except Exception:
        raise HTTPException(422, "连接未通过，请检查模型名、地址、密钥和 JSON 回复能力。原设置未变。") from None
    if req.save:
        try:
            llm.save_override(dict(base_url=url, model=req.model, api_key=secret, label=req.label))
        except Exception:
            raise HTTPException(422, "已连接，但无法保存。请检查本机密钥存储权限。") from None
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


class Campaign(Experiment):
    project: str = ""
    research: experiments_engine.Research


def _campaign(item, m, t, req, cancel, cfg):
    import time

    last_save = 0.0

    def check():
        if cancel.is_set():
            raise InterruptedError

    def progress(message):
        nonlocal last_save
        check()
        item["message"] = message
        if time.monotonic() - last_save < 0.3:
            return
        with store() as db:
            put(db, "campaign", item)
        last_save = time.monotonic()

    def before():
        check()
        if item["calls"] >= 4 + 2 * req.research.iterations or llm.get_llm_config() != cfg:
            raise RuntimeError("模型已切换或达到调用上限")
        item["calls"] += 1

    def usage(data):
        item["tokens"] += int(data.get("total_tokens") or 0)

    children = []
    try:
        task = experiments_engine.Run(
            req.job, req.options, req.research, [key() for _ in range(3 + req.research.iterations)]
        )
        with llm.pin(cfg, before, usage):
            published = experiments_engine.run(m, t, task, item["report"], progress, assistant.ask if cfg else None)
        check()
        report = item["report"]
        for arm, uid in zip(report["arms"], task.ids[: len(report["arms"])], strict=True):
            if arm["code"] not in published:
                continue
            result = published[arm["code"]]
            signals = [f for f in report["decay"]["factors"] if f["name"] in arm["folds"][-1]["features"]]
            result["rolling"] = dict(
                campaign=item["id"],
                amendments=iteration.summarize(report),
                compared_from=report["compared_from"],
                code=arm["code"],
                folds=len(arm["folds"]),
                total=arm["total"],
                final=arm["final"],
                conclusion=report["conclusion"],
                factors=[dict(name=f["name"], status=f["status"]) for f in signals],
            )
            children.append(
                dict(
                    id=uid,
                    state="done",
                    message="滚动实验 · 末段固定模型",
                    created=item["created"],
                    job=dict(item["job"], name=item["job"]["name"][:41] + " · 滚动 " + arm["code"]),
                    options=arm["options"],
                    result=result,
                )
            )
        item.update(state="done", message=f"完成 {len(children)} / {len(report['arms'])} 组")
    except InterruptedError:
        cancel.set()
    except ValueError as exc:
        item.update(state="failed", message=str(exc)[:180])
    except Exception:
        item.update(state="failed", message="研究未完成，请检查输入或计算环境")
    finally:
        with _lock:
            try:
                if cancel.is_set():
                    item.update(state="cancelled", message="已停止，未保存固定模型")
                with store() as db:
                    if item["state"] == "done":
                        for child in children:
                            code = child["result"]["rolling"]["code"]
                            next(a for a in item["report"]["arms"] if a["code"] == code)["experiment"] = child["id"]
                            put(db, "experiment", child)
                    put(db, "campaign", item)
            finally:
                _running.pop(item["id"], None)


@router.post("/campaigns")
def auto_research(req: Campaign):
    job = req.job
    if job.strategy.cases or job.strategy.experiment:
        raise HTTPException(422, "请先切换为独立训练条件")
    m, t = checked(job)
    try:
        experiments_engine.windows(t, job.plan.interval, req.options.split, req.research)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    cfg = None
    if req.research.use_model:
        cfg = llm.get_llm_config()
        if not cfg["api_key"] or cfg["profile"] != req.research.profile:
            raise HTTPException(409, "模型已切换或缺少密钥，请重新选择模型")
    with _lock:
        if _running:
            raise HTTPException(409, "已有训练任务，请等待完成或先停止")
        uid = key()
        item = dict(
            id=uid,
            created=datetime.now().isoformat(timespec="seconds"),
            state="running",
            message="准备实验",
            job=job.model_dump(mode="json", exclude={"request"}),
            options=req.options.model_dump(),
            project=req.project,
            research=req.research.model_dump(),
            model=cfg["model"] if cfg else "本机规则",
            calls=0,
            tokens=0,
            report={},
        )
        with store() as db:
            if req.project:
                project = one(db, "project", req.project)
                if project["archived"]:
                    raise HTTPException(409, "请先恢复项目")
            put(db, "campaign", item)
        cancel = threading.Event()
        _running[uid] = cancel
        threading.Thread(target=_campaign, args=(item, m, t, req, cancel, cfg), daemon=True).start()
    return dict(id=uid)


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
        campaigns = records(db, "campaign")
        for item in campaigns:
            if item["state"] == "running" and item["id"] not in _running:
                item.update(state="failed", message="服务重启，研究中断，未发布模型")
                put(db, "campaign", item)
        for item in items:
            if item["state"] == "running" and item["id"] not in _running:
                item.update(state="failed", message="服务重启，训练中断。可载入配置重试。")
                put(db, "experiment", item)
    return dict(names=lab.NAMES, formulas=lab.FORMULAS, items=items, campaigns=campaigns)


@router.post("/experiments/{uid}/stop")
def stop(uid: str):
    with _lock:
        if uid not in _running:
            raise HTTPException(409, "该任务已结束")
        _running[uid].set()
    return dict(ok=True)


class LabHint(Strict):
    options: lab.Options
    interval: int = Field(ge=2, le=120)
    objective: Literal["positive", "median"]
    count: int = Field(ge=1, le=50)
    filtered: bool


class Consult(Strict):
    training: LabHint | None = None
    multi: bool = False
    job: Job
    text: str = Field(min_length=1, max_length=1500)
    context: assistant.Context = Field(default_factory=assistant.Context)
    use_model: bool = False
    draft_only: bool = False
    version: str | None = None
    account: str | None = None
    model_ref: str | None = None


@router.get("/attribution/{uid}")
def paper_review(uid: str):
    with store() as db:
        d = one(db, "account", uid)
    try:
        return attribution.review(d, panel(d["source"]))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def prepare(req: Consult):
    job = req.job
    m, t = checked(job)
    context = dict(
        multi=req.multi,
        market=job.source,
        date=job.asof,
        interval=job.plan.interval,
        cases=len(job.strategy.cases),
        experiment=bool(job.strategy.experiment),
    )

    def preview(strategy):
        ix, _, _, _, coverage, _ = rank(m, t, strategy, job.plan)
        return f"可计算字段覆盖 {coverage[0]} 只，入选 {len(ix)} 只，仅作预览", bool(len(ix))

    def diagnose(strategy):
        ix, score, vals, masks, funnel, _ = rank(m, t, strategy, job.plan)
        text = "按条件顺序累计通过数量 " + " → ".join(str(n) for n in funnel)
        if not funnel[0]:
            return text + "。必要字段无完整覆盖，请先检查数据。", False
        choices = relaxations(m, t, strategy, ix, score, vals, masks)
        if choices:
            effects = [
                f"去掉第 {x['index'] + 1} 条（{describe(strategy.rules[x['index']])}）可匹配 {x['count']} 只"
                for x in choices[:3]
                if x["count"]
            ]
            text += "。" + ("；".join(effects) if effects else "只移除一条条件仍没有匹配")
        return text + "。未自动更改阈值。"

    def trial(strategy, stress=False):
        p = job.plan
        if stress:
            p = p.model_copy(update={k: 2 * getattr(p, k) for k in ("fee", "floor", "slip", "tax")})
        r = compare(m, t, strategy, p, job.history)
        b = r["b"]
        return (
            f"共 {len(b['periods'])} 期，可评 {b['evaluated']} 笔，组合净收益 {b['net']:.2%}，"
            f"基线 {r['a']['net']:.2%}，最大回撤 {b['drawdown']:.2%}。" + r["summary"],
            bool(b["evaluated"]),
        )

    def lab_info(_):
        message = f"观察日及以前有 {t + 1} 个交易日，持有期 {job.plan.interval} 日。训练仅使用到期标签。"
        if req.training:
            info = req.training
            opt = info.options
            n = int((t + 1) * opt.split / 100)
            samples = max(0, (t + 1 - n - 2) // info.interval)
            algo = "逻辑回归" if opt.algorithm == "logistic" else "决策树"
            objective = "成本后正收益" if info.objective == "positive" else "跑赢同期中位数"
            names = "、".join(lab.NAMES[k] for k in opt.columns)
            scope = "按规则筛选" if info.filtered else "全市场"
            message = (
                f"当前训练草案为{algo}，{scope}，目标为{info.interval}日{objective}，每期取{info.count}只。"
                f"训练占比 {opt.split}%，预计最多 {samples} 个到期验证批次。候选因子为{names}。"
                + (
                    "仅在训练段挖掘新公式并按稳定性和相关性去重，最多选四项。"
                    if opt.mine
                    else "仅在训练段自动选至多四项。"
                    if opt.auto
                    else "使用所选因子。"
                )
                + "未启动训练。"
            )
            if samples < 2:
                return message + "验证期不足，请缩短周期或降低训练占比。", False
        elif req.model_ref or job.strategy.experiment:
            with store() as db:
                item = one(db, "experiment", req.model_ref or job.strategy.experiment)
            if item["job"]["source"] != job.source or item["job"]["asof"] > job.asof:
                raise ValueError("实验市场或截止日不匹配")
            if item["state"] == "done":
                result = item["result"]
                artifact = result["artifact"]
                if roll := result.get("rolling"):
                    if roll.get("amendments"):
                        message += f"迭代对照从 {roll['compared_from']} 开始，{roll['amendments']}。"
                    total = roll["total"]
                    symptoms = "、".join(x["name"] + " " + x["status"] for x in roll["factors"])
                    message += (
                        f"滚动研究 {roll['code']} 组，{roll['folds']} 段逐段重训。合计可评 {total['valid']}/{total['picked']}，"
                        f"每笔均值 {total['mean']:.2%}，对量比占优 {total['wins']}/{total['paired']} 批。"
                        f"{roll['conclusion']} 因子诊断为{symptoms}。以下固定模型仅对应末段。"
                    )

                if artifact.get("affordable"):
                    message += "按信号日收盘价、每手股数、费用和单股预算估算可买性，不保证次日成交。"
                factors = "、".join(lab.model_names(artifact))
                if mined := result.get("mining"):
                    base = mined["comparison"]
                    message += f"两组可评估样本分别为 {result['metrics']['valid']}/{result['metrics']['picked']} 和 {base['valid']}/{base['picked']}，实际持股和可评覆盖可能不同。"
                    message += f"仅用训练期试算 {mined['generated']} 个组合公式。验证期相对原因子对照的成本后平均收益差 {(result['metrics']['mean'] - base['mean']) * 100:+.2f} 个百分点，多重尝试可能过拟合。"
                message += f"实验采用 {artifact['interval']} 日周期，{artifact['samples']} 条样本，因子为{factors}。"
                if item["job"]["snapshot"] != job.snapshot:
                    message += "该实验使用不同的行情快照。"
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
            return "还没有回测报告，请先确认计划并回测", False
        r = json.loads(row[0])["report"]
        return (
            f"策略净收益 {r['b']['net']:.2%}，基线 {r['a']['net']:.2%}，最大回撤 {r['b']['drawdown']:.2%}。"
            + r["summary"]
        )

    def paper(_):
        with store() as db:
            a = one(db, "account", req.account)
        if not a.get("standalone") and (a["source"] != job.source or (req.version and a["version"] != req.version)):
            raise ValueError("模拟账户与当前策略或市场不符，请先打开对应版本")
        label = "独立日线练习，仅按账户日期解读" if a.get("standalone") else "策略模拟"
        return (
            f"{label} · {a['source']} · {a['date']} · {a['state']}，持仓 {len(a['positions'])} 只，待处理 {len(a['pending'])} 笔，"
            + attribution.brief(attribution.review(a, panel(a["source"])))
        )

    tools = dict(
        desk=Desk(m, t, job.plan, job.history),
        coverage=lambda _: (
            f"{job.source} · {job.asof} · 有效 {int(m.valid[t].sum())}/{len(m.codes)} 只，覆盖 {t + 1} 个交易日"
        ),
        preview=preview,
        diagnose=diagnose,
        trial=trial,
        stress=lambda s: trial(s, True),
        lab=lab_info,
        cases=lambda s: (
            f"正例 {sum(c.like for c in s.cases)} 个，反例 {sum(not c.like for c in s.cases)} 个。选取连续 23 日有效窗口，禁止未来案例。"
        ),
    )
    if re.search("跟踪变化|跟踪结果|跟踪名单", req.text) and job.parent:
        tools["tracking"] = lambda _: evidence(job)
    if req.text.strip() == "检查行情监控":

        def monitor(_):
            with store() as db:
                items = records(db, "watch")
            now = datetime.now(quotes.ZONE)
            rows = [quotes.view(x, now) for x in items if x["active"]]
            if not rows:
                return "当前没有启用的行情订阅", False
            counts = {label: sum(x["status"] == label for x in rows) for label in sorted({x["status"] for x in rows})}
            detail = "、".join(f"{label} {n} 条" for label, n in counts.items())
            alerts = sum(a["time"][:10] == now.date().isoformat() for x in rows for a in x["alerts"])
            return (
                f"北京时间 {now:%Y-%m-%d %H:%M:%S} · 腾讯行情 · 已启用 {len(rows)} 条，{detail}。"
                f"以上规则保留的今日提醒 {alerts} 次。仅统计本地订阅状态，与历史观察日无关，不用于回测或交易。"
            )

        tools["monitor"] = monitor
    if req.version:
        tools["report"] = report
    if req.account:
        tools["paper"] = paper
    return context, tools


@router.post("/assistant")
def consult(req: Consult):
    context, tools = prepare(req)
    job = req.job
    try:
        selected = []
        if req.context.scope != "independent":
            selected = assistant.select_memory(req.context, memories())
        with llm.pin(llm.get_llm_config() if req.use_model else {}):
            return assistant.run(req.text, job.strategy, selected, req.use_model, req.draft_only, context, tools)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "助手未能生成有效结果，请检查接口、条件与记忆范围。未修改策略。") from exc
