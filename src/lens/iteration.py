"""Forward-only research amendments. The planner sees finished development batches only."""

from typing import Literal

from pydantic import Field

from . import lab
from .rules import Strict


class Amendment(Strict):
    choice: str = Field(min_length=1, max_length=36)
    hypothesis: str = Field(min_length=1, max_length=240)
    risk: str = Field(min_length=1, max_length=180)


def fingerprint(opt):
    return (
        opt.algorithm,
        opt.regularization if opt.algorithm == "logistic" else opt.depth,
        "mine" if opt.mine else "auto" if opt.auto and len(opt.columns) > 4 else "all",
        opt.affordable,
        tuple(sorted(opt.columns)),
    )


def failures(arm):
    if arm.get("error"):
        return [arm["error"]]
    s = arm["development"]
    messages = []
    if s["excluded"]["budget"]:
        messages.append(f"预算不足一手 {s['excluded']['budget']}/{s['picked']} 笔")
    if s["coverage"] < 0.6:
        messages.append(f"可评覆盖仅 {s['coverage']:.1%}")
    if s["excluded"]["missing"] or s["excluded"]["restricted"]:
        messages.append(f"行情缺失 {s['excluded']['missing']} 笔，交易受限 {s['excluded']['restricted']} 笔")
    if not s["paired"] or s["excess"] is None:
        messages.append("缺少同日对照")
    elif s["excess"] <= 0 or 2 * s["wins"] <= s["paired"]:
        messages.append(f"平均超额 {s['excess']:+.2%}，仅 {s['wins']}/{s['paired']} 批胜过量比")
    return messages


def proposals(arms, choices):
    seen = {fingerprint(o) for o in choices}
    menu = {}
    options = {}
    evidence = []
    for arm, opt in zip(arms, choices, strict=True):
        code = arm["code"]
        stats = arm.get("development")
        issues = failures(arm)
        evidence.append(dict(code=code, model=arm["label"], issues=issues, results=stats))
        if not issues:
            continue

        def add(action, title, reason, risk, *, code=code, opt=opt, **fields):
            child = lab.Options.model_validate(dict(opt.model_dump(), **fields))
            if fingerprint(child) in seen:
                return
            seen.add(fingerprint(child))
            key = code + "_" + action
            menu[key] = dict(parent=code, action=action, change=title, hypothesis=reason, risk=risk)
            options[key] = child

        budget = stats and stats["excluded"]["budget"]
        if budget and not opt.affordable:
            add(
                "budget",
                "增加信号日一手预算筛选",
                "按当日收盘价估算一手成本，检查下一段可评笔数能否增加。",
                "跳空仍会导致未成交，且可能偏向低价股。",
                affordable=True,
            )
        if arm.get("error"):
            if opt.mine and "方向稳定" in arm["error"]:
                add(
                    "simple",
                    "取消公式挖掘，保留输入因子",
                    "训练段缺少稳定公式，检验基础因子能否完成训练。",
                    "可训练不等于有预测力。",
                    mine=False,
                    auto=False,
                )
            continue
        if stats["excess"] is None or (stats["excess"] > 0 and stats["wins"] * 2 > stats["paired"]):
            continue
        if opt.algorithm == "tree" and opt.depth > 2:
            add(
                "depth",
                "限制树深至 2 层",
                "减少训练分支，检验下一段的排序稳定性。",
                "可能遗漏真实的交互效应。",
                depth=2,
            )
        if opt.algorithm == "logistic" and opt.regularization > 0.02:
            c = round(max(0.01, opt.regularization / 4), 5)
            add(
                "shrink",
                f"加强正则化，C 调至 {c:g}",
                "降低系数对噪声的敏感性，检验净超额能否恢复。",
                "过度收缩会削弱有效信号。",
                regularization=c,
            )
        if opt.mine:
            add(
                "simple",
                "取消公式挖掘，保留输入因子",
                "检验组合公式的复杂度是否拖累样本外表现。",
                "基础输入可能存在共线性。",
                mine=False,
                auto=False,
            )
        elif not opt.auto and len(opt.columns) > 4:
            add(
                "rank",
                "仅按训练期相关性取前四项",
                "削减冗余输入，检验稳定性。",
                "单因子排序可能遗漏组合价值。",
                auto=True,
            )
        elif not opt.mine and len(opt.columns) >= 2:
            add(
                "mine",
                "改用训练期公式挖掘",
                "测试输入之间的交互能否改善排序。",
                "多次尝试可能过拟合。",
                mine=True,
                auto=False,
            )
    # When low coverage is mostly a lot-size problem, test feasibility before changing complexity.
    priority = [
        key
        for key, m in menu.items()
        if m["action"] == "budget"
        and any(e["code"] == m["parent"] and e["results"]["coverage"] < 0.6 for e in evidence)
    ]
    # Follow the last intervention when it fixed eligibility but not ranking.
    follow = [k for k, v in menu.items() if arms[-1].get("parent") and v["parent"] == arms[-1]["code"]]
    if follow or priority:
        menu = {k: menu[k] for k in (follow or priority)}
    return evidence, menu, options


def propose(report, choices, req, index, cutoff, start, ask):
    evidence, menu, options = proposals(report["arms"], choices)
    if not menu:
        report["stop"] = "目前没有可检验且未试过的改动。数据或交易限制不通过调整模型掩盖。"
        return None
    key = next(iter(menu))
    plan = menu[key]
    source = "local"
    if ask:
        try:
            answer = ask(
                "你是量化实验诊断员。只根据已到期开发数据及上一轮结果选择下一项试验。choice 必须为 menu 的一个完整键名。仅作一个改动。hypothesis 用简短中文说明哪项失败指标可能改善，risk 说明可能代价。不能假定结论，不发交易指令。budget 为预算不足一手次数，coverage 为可评比例，excess 为对量比的净收益差。",
                dict(goal=req.goal, cutoff=cutoff, evidence=evidence, menu=menu, previous=report["iterations"]),
                Amendment,
            )
            if answer.choice not in menu:
                raise ValueError
            key = answer.choice
            plan = dict(menu[key], hypothesis=answer.hypothesis, risk=answer.risk)
            source = "model"
        except InterruptedError:
            raise
        except (ValueError, RuntimeError, OSError, KeyError, TypeError):
            report["warnings"].append("迭代建议未通过核对，改用本机方案。")
    parent = next(e for e in evidence if e["code"] == plan["parent"])
    record = dict(
        **plan,
        code="DE"[index - 1],
        source=source,
        cutoff=cutoff,
        start=start,
        issues=parent["issues"],
        before=parent["results"],
        alternatives=list(menu),
    )
    report["iterations"].append(record)
    return options[key]


def compare(parent, child, section: Literal["development", "final"], needed):
    """Paired observations only. A higher fill rate alone cannot demonstrate better returns."""
    a, b = parent.get(section), child.get(section)
    if parent.get("error") or child.get("error") or not a or not b or any(x["paired"] != needed for x in [a, b]):
        return dict(verdict="配对样本不足", passed=False)
    change = b["excess"] - a["excess"]
    delta = b["valid"] - a["valid"]
    if delta < 0 or b["coverage"] < a["coverage"]:
        verdict = "可评覆盖或笔数下降"
    elif child["action"] == "budget" and delta <= 0:
        verdict = "可评笔数未增加"
    elif change <= 0:
        verdict = "可评笔数增加，超额未改善" if delta > 0 else "超额未改善"
    else:
        verdict = "较原组改善"
    return dict(
        verdict=verdict,
        passed=verdict == "较原组改善",
        valid_delta=delta,
        coverage_delta=b["coverage"] - a["coverage"],
        excess_delta=change,
        hit_delta=b["hit"] - a["hit"],
        parent_valid=a["valid"],
        child_valid=b["valid"],
    )


def summarize(report):
    return "；".join(
        f"{r['parent']} → {r['code']} {r['change']}，开发段{r.get('comparison', {}).get('verdict', '未完成')}，末段{r.get('validation', {}).get('verdict', '未完成')}"
        for r in report.get("iterations", [])
    )
