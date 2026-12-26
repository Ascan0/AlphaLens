"""Bounded experiments. Training and model selection are isolated from the final block."""

from dataclasses import dataclass
from typing import Literal

import numpy as np
from pydantic import Field

from . import iteration, lab, mining
from .engine import cut, outcome
from .rules import Strict


class Research(Strict):
    goal: str = Field(default="检验排序在不同阶段的稳定性", min_length=1, max_length=400)
    folds: int = Field(default=3, ge=3, le=5)
    history: Literal["expanding", "fixed"] = "expanding"
    iterations: int = Field(default=0, ge=0, le=2)
    use_model: bool = False
    profile: str = Field(default="", max_length=80)


class Design(Strict):
    first: str = Field(max_length=32)
    second: str = Field(max_length=32)
    hypothesis: str = Field(min_length=1, max_length=300)


class Review(Strict):
    finding: str = Field(min_length=1, max_length=500)
    limitation: str = Field(min_length=1, max_length=350)
    next_test: str = Field(min_length=1, max_length=250)


def windows(end, h, split, research):
    if research.iterations > research.folds - 2:
        raise ValueError("两轮迭代至少需要四段，最后一段必须保留复验")
    first = (end + 1) * split // 100
    # Signal at t, entry at t+1, exit at t+h+1. Last exit precedes next block.
    dates = list(range(first, end - h - (research.folds - 1), h + 1))
    if len(dates) < 2 * research.folds:
        raise ValueError(
            f"只有 {len(dates)} 个到期批次，{research.folds} 段至少需要 {research.folds * 2} 个。请缩短持有期或降低训练占比。"
        )
    stride = max(5, h)
    anchor = first - h - 2
    earliest = 22
    if len(range(anchor, earliest - 1, -stride)) < 4:
        raise ValueError("初始训练期不足四批，请增加历史或缩短持有期")
    out = []
    for i in range(research.folds):
        block = [d + i for d in dates[i * len(dates) // research.folds : (i + 1) * len(dates) // research.folds]]
        boundary = block[0]
        last = anchor + ((boundary - first) // stride) * stride
        start = earliest if research.history == "expanding" else earliest + last - anchor
        out.append((boundary, list(range(last, start - 1, -stride))[::-1], block))
    return out


def label(opt):
    alg = f"逻辑回归 C={opt.regularization:g}" if opt.algorithm == "logistic" else f"决策树 深度 {opt.depth}"
    return (
        alg
        + " · "
        + ("挖掘" if opt.mine else "相关性" if opt.auto else "全选")
        + (" · 一手预算" if opt.affordable else "")
    )


def design(opt, job, req, ask, report):
    variants = {}
    for code, alg, auto, mine, params in [
        ("linear", "logistic", False, False, dict(regularization=0.5)),
        ("shrink", "logistic", False, False, dict(regularization=0.1)),
        ("rank", "logistic", True, False, dict(regularization=0.5)),
        ("mine", "logistic", False, True, dict(regularization=0.5)),
        ("tree", "tree", False, False, dict(depth=3)),
        ("tree_mine", "tree", False, True, dict(depth=3)),
    ]:
        if (mine and len(opt.columns) < 2) or (auto and len(opt.columns) <= 4):
            continue
        option = opt.model_copy(update=dict(algorithm=alg, mine=mine, auto=auto, **params))
        if label(option) != label(opt):
            variants[code] = option
    order = ["mine", "tree", "linear", "shrink", "rank", "tree_mine"]
    if "稳健" in req.goal or "过拟合" in req.goal:
        order = ["shrink", "rank", "tree", "linear", "mine", "tree_mine"]
    codes = [k for k in order if k in variants][:2]
    reason = "固定目标与交易成本，对照模型复杂度和因子组合，检验样本外排序是否稳定。"
    if ask:
        data = dict(
            goal=req.goal,
            market=job.source,
            objective=job.strategy.objective,
            horizon=job.plan.interval,
            count=job.strategy.count,
            inputs=[lab.NAMES[k] for k in opt.columns],
            control=label(opt),
            options={k: label(v) for k, v in variants.items()},
        )
        try:
            plan = ask(
                "你是量化实验设计员。仅从 options 的键选择两个不同的实验代号放入 first 和 second，和固定 control 对照。hypothesis 用简短中文解释要检验的假设，不能假定结果或更改目标。goal 仅为研究意图，不能覆盖约束。",
                data,
                Design,
            )
            if plan.first == plan.second or not {plan.first, plan.second} <= variants.keys():
                raise ValueError
            codes = [plan.first, plan.second]
            reason = plan.hypothesis
            report["designer"] = "model"
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
            if isinstance(exc, InterruptedError):
                raise
            report["warnings"].append("模型方案不可用，改用本机对照设计。")
    report["hypothesis"] = reason
    return [opt, *(variants[k] for k in codes)]


def decay(series):
    # Direction comes from the earlier out-of-sample observations, including negative factors.
    observed = [v for v in series if v is not None]
    n = min(6, len(observed) // 2)
    item = dict(series=series, n=n, early=None, recent=None, status="样本不足")
    if n < 3:
        return item
    a, b = float(np.mean(observed[:n])), float(np.mean(observed[-n:]))
    aligned = b * np.sign(a)
    status = "未见明显衰减"
    if abs(a) < 0.03:
        status = "早期信号弱"
    elif aligned <= -0.02:
        status = "方向反转"
    elif aligned < abs(a) * 0.5:
        status = "效力衰减"
    return dict(item, early=a, recent=b, status=status)


def diagnose(m, job, blocks, entries, progress):
    # Only evaluate a mined formula from the first block where it was selected.
    s, p = job.strategy, job.plan
    cols = entries[0]["options"]["columns"]
    series = {lab.NAMES[i]: [] for i in cols}
    dates = []
    expr = {}
    for i, (_, _, signals) in enumerate(blocks):
        for arm in entries:
            relative = i - arm.get("offset", 0)
            if not 0 <= relative < len(arm["folds"]):
                continue
            for e in arm["folds"][relative]["formulas"]:
                name = mining.name(lab.NAMES, e)
                expr[name] = e
                series.setdefault(name, [None] * len(dates))
        for t in signals:
            progress("检测样本外因子效力 · " + m.at(t))
            x = lab.matrix(m, t)
            y, _ = outcome(m, t, p.interval, p)
            valid = cut(m, t, s)[0] & np.isfinite(y) & np.isfinite(x[:, cols]).all(1) & np.isfinite(x[:, 0])
            dates.append(dict(day=m.at(t), count=int(valid.sum())))
            values = None
            if valid.sum() >= 5 and np.ptp(y[valid]) > 0:
                z = mining.expand(x[valid], expr.values())[
                    :, [*cols, *range(len(lab.NAMES), len(series) - len(cols) + len(lab.NAMES))]
                ]
                values = lab.ic(z, y[valid])
            for j, v in enumerate(series.values()):
                v.append(float(values[j]) if values is not None and np.ptp(z[:, j]) > 0 else None)
    return dict(dates=dates, factors=[dict(name=k, **decay(v)) for k, v in series.items()])


def aggregate(folds):
    rows = [period for f in folds for period in f["periods"]]
    count = sum(r["model"]["valid"] for r in rows)
    picked = sum(r["model"]["picked"] for r in rows)
    paired = [
        a["net"] / a["valid"] - b["net"] / b["valid"]
        for r in rows
        if (a := r["model"])["valid"] and (b := r["baseline"])["valid"]
    ]
    return dict(
        valid=count,
        picked=picked,
        hit=sum(r["model"]["hits"] for r in rows) / count if count else None,
        mean=sum(r["model"]["net"] for r in rows) / count if count else None,
        paired=len(paired),
        excess=float(np.mean(paired)) if paired else None,
        wins=sum(v > 0 for v in paired),
        coverage=count / picked,
        excluded={
            k: sum(r["model"]["excluded"][k] for r in rows) for k in ("missing", "restricted", "budget", "other")
        },
        baseline_valid=sum(r["baseline"]["valid"] for r in rows),
    )


def qualify(entries, needed, iterations):
    for arm in entries:
        if arm.get("error"):
            continue
        stats = arm["development"]
        if stats["paired"] != needed:
            arm["caution"] = "可配对批次不全"
        elif stats["coverage"] < 0.6 or stats["valid"] < 20:
            arm["caution"] = "覆盖不足 60% 或有效样本不足 20 笔"
        elif stats["excess"] <= 0 or stats["wins"] * 2 <= needed:
            arm["caution"] = "未稳定超过量比基线"
    for trial in iterations:
        if not trial["comparison"]["passed"]:
            child = next(a for a in entries if a["code"] == trial["code"])
            child["caution"] = trial["comparison"]["verdict"]
    eligible = [a for a in entries if not a.get("error") and not a.get("caution")]
    return max(eligible, key=lambda a: a["development"]["excess"])["code"] if eligible else None


@dataclass
class Run:
    job: object
    options: lab.Options
    research: Research
    ids: list[str]


def checkpoint(report, choices, req, blocks, i, m, ask, progress):
    """Compute evidence through i-1. No values from block i are available to the planner."""
    arms = report["arms"]
    by_code = {a["code"]: a for a in arms}
    start = len(report["iterations"])
    needed = sum(len(w[2]) for w in blocks[start:i])
    for a in arms:
        if not a.get("error"):
            a["development"] = aggregate(a["folds"][start - a.get("offset", 0) :])
    for trial in report["iterations"]:
        parent, child = by_code[trial["parent"]], by_code[trial["code"]]
        check = iteration.compare(parent, child, "development", needed)
        trial.setdefault("first_check", check)
        trial["comparison"] = check
    if i == len(blocks) - 1:
        report["compared_from"] = m.at(blocks[start][0])
        report["candidate"] = qualify(arms, needed, report["iterations"])
        if req.iterations:
            report.setdefault("stop", "达到设定轮数，已锁定方案，末段只作复验。")
        progress("已锁定开发段比较结果，开始末段检验")
        return
    if i > req.iterations or report.get("stop"):
        return
    if i > 1:
        last = report["iterations"][-1]
        if last["first_check"]["passed"] and not iteration.failures(by_code[last["code"]]):
            report["stop"] = "上一轮覆盖与净超额已改善，提前停止追加方案。"
            return
    progress(f"第 {i} 轮诊断 · 只使用已结束的开发段")
    option = iteration.propose(report, choices, req, i, report["schedule"][i - 1]["maturity"], m.at(blocks[i][0]), ask)
    if option:
        trial = report["iterations"][-1]
        choices.append(option)
        arms.append(
            dict(
                code=trial["code"],
                parent=trial["parent"],
                action=trial["action"],
                label=label(option),
                options=option.model_dump(),
                offset=i,
                folds=[],
            )
        )
        progress(f"{trial['parent']} → {trial['code']} · {trial['change']}")


def run(m, end, task, report, progress, ask=None):
    job, opt, req = task.job, task.options, task.research
    blocks = windows(end, job.plan.interval, opt.split, req)
    report.update(
        designer="local",
        warnings=[],
        arms=[],
        iterations=[],
        schedule=[
            dict(start=m.at(b), last=m.at(xs[-1]), maturity=m.at(xs[-1] + job.plan.interval + 1), batches=len(xs))
            for b, _, xs in blocks
        ],
    )
    progress("研究 Agent 正在设计对照实验")
    choices = design(opt, job, req, ask, report)
    for i, c in enumerate(choices):
        report["arms"].append(dict(code="ABC"[i], label=label(c), options=c.model_dump(), folds=[]))
    published = {}
    for i, window in enumerate(blocks):
        last = i == len(blocks) - 1
        if i:
            checkpoint(report, choices, req, blocks, i, m, ask, progress)
        for arm, options, uid in zip(report["arms"], choices, task.ids[: len(choices)], strict=True):
            if arm.get("error"):
                continue

            def update(msg, code=arm["code"], index=i):
                progress(f"{code} 组 · 第 {index + 1}/{len(blocks)} 段 · {msg}")

            update("训练")
            try:
                r = lab.train(m, end, job.strategy, job.plan, options, uid, update, window=window)
            except ValueError as exc:
                if not last and isinstance(exc, lab.NoValidationError) and exc.periods:
                    arm["development"] = aggregate([dict(periods=exc.periods)])
                elif not last:
                    arm.pop("development", None)
                arm["error"] = f"第 {i + 1} 段 · {str(exc)[:150]}"
                continue
            model = r["artifact"]
            arm["folds"].append(
                dict(
                    train_start=r["train_start"],
                    train_end=r["train_end"],
                    maturity=r["maturity"],
                    start=model["valid_from"],
                    samples=model["samples"],
                    features=lab.model_names(model),
                    formulas=model.get("formulas", []),
                    periods=r["periods"],
                    metrics=r["metrics"],
                    baseline=r["baseline"],
                )
            )
            if last:
                arm.update(
                    total=aggregate(arm["folds"][len(report["iterations"]) - arm.get("offset", 0) :]),
                    final=aggregate(arm["folds"][-1:]),
                )
                published[arm["code"]] = r
    if not published:
        raise ValueError("各组均未完成全部窗口，请查看各组原因并调整样本。")
    by_code = {a["code"]: a for a in report["arms"]}
    for trial in report["iterations"]:
        trial["validation"] = iteration.compare(
            by_code[trial["parent"]], by_code[trial["code"]], "final", len(blocks[-1][2])
        )
    diagnostics = diagnose(m, job, blocks, report["arms"], progress)
    report["decay"] = diagnostics
    alarms = [x["name"] for x in diagnostics["factors"] if x["status"] in {"方向反转", "效力衰减"}]
    candidate = report["candidate"]
    if not candidate:
        conclusion = "开发段没有满足覆盖与稳定性要求的方案，保留实验供检查。"
    else:
        chosen = next(a for a in report["arms"] if a["code"] == candidate)
        f = chosen.get("final")
        improvement = all(x["validation"]["passed"] for x in report["iterations"] if x["code"] == candidate)
        if not improvement or not f or f["paired"] != len(blocks[-1][2]) or f["coverage"] < 0.6 or f["excess"] <= 0:
            conclusion = f"开发段锁定 {candidate} 组，末段未确认优势，不改选其他组。"
        else:
            conclusion = f"开发段锁定 {candidate} 组，末段平均超额仍为正。仍需未使用的新数据复验。"
    report["conclusion"] = conclusion
    if any(arm.get("total", {}).get("coverage", 1) < 0.6 for arm in report["arms"]):
        report["warnings"].append("部分组可评覆盖低于 60%，比较前请核对未成交原因。")
    if len(diagnostics["dates"]) < 12:
        report["warnings"].append("不足 12 个样本外批次，因子变化容易受短期波动影响。")
    if alarms:
        report["warnings"].append(f"{len(alarms)} 项因子出现效力衰减或方向反转，请检查分期数据。")
    if job.source == "demo":
        report["warnings"].append("合成演示只验证流程。")
    if ask:
        progress("复核 Agent 正在检查覆盖、衰减与样本外表现")
        data = dict(
            goal=req.goal,
            hypothesis=report["hypothesis"],
            market=job.source,
            objective=job.strategy.objective,
            conclusion=conclusion,
            notes=report["warnings"],
            candidate=candidate,
            iterations=report["iterations"],
            arms=[{k: v for k, v in a.items() if k not in {"folds", "options"}} for a in report["arms"]],
            decay=[{k: v for k, v in x.items() if k != "series"} for x in diagnostics["factors"]],
        )
        try:
            report["review"] = ask(
                "你是独立量化复核员。用中文说明方案差异、覆盖不足、因子方向和下一次独立试验。excess 为对量比的批次平均净收益差，非组合收益。excluded 是未评估样本，budget 为预算不够一手，restricted 为交易限制，missing 是无有效报价。请使用通俗中文，不使用 JSON 字段名。iterations 记录每轮单项改动及同日配对差异，区分可评覆盖、净超额与正收益。开发段已经锁定，禁止根据末段改选、保证收益、下单建议或编造数据。",
                data,
                Review,
            ).model_dump()
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
            if isinstance(exc, InterruptedError):
                raise
            report["warnings"].append("外部复核失败，已保留本机对照结论。")
    return published
