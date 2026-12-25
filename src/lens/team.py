"""Dependency-driven research with resumable, read-only specialist handoffs."""

import re
from typing import Literal

import numpy as np
from fastapi import HTTPException
from pydantic import Field

from . import specialists as roles
from .autonomy import explore
from .knowledge import retrieve
from .rules import Strict
from .semantics import distinct


class Challenge(Strict):
    observation: str = Field(min_length=1, max_length=500)
    uncertainty: str = Field(min_length=1, max_length=350)
    challenge: Literal["data", "case", "cost", "sample", "meaning", "none"]
    next_question: str = Field(min_length=1, max_length=180)


def selection(text):
    match = re.match(
        r"^(?:我|请)?(?:选用|选择|采用|沿用|选|用|基于|按|看|继续)?(?:方案|假设|第)?\s*([ABCDE一二三123])(?:种|套|个|方案)?(?:[，,。\s]|$)",
        text.strip(),
        re.I,
    )
    if match:
        k = match[1].upper()
        return (k if k in "ABCDE" else "ABC"["一二三123".index(k) % 3]), text[match.end() :].strip()
    return None


def inspect_rows(paths, records, locked, window, full):
    """Independent gate. Tool failures and weak evidence stay visible."""
    rows = []
    flags = []
    if records["data"]["status"] != "ok":
        flags.append("当日有效覆盖不足 90%。")
    if records["data"]["data"].get("market") == "demo":
        flags.append("当前为合成演示，无法据此判断实盘效果。")
    if full:
        flags.append("同一历史区间内尝试多个解释，结果仅用于探索，需另留未参与选择的数据验证。")
    for path in paths:
        uid = path["id"]
        row = dict(path)
        row["columns"] = records.get("lab", {}).get("data", {}).get("by_path", {}).get(uid, [])
        issues = list(row["issues"])
        warnings = []
        if not all(x in path["rules"] for x in locked):
            issues.append("固定条件遗漏，拒绝采用。")
        f = records["factor"]["data"].get("rows", {}).get(uid, {})
        if "count" in f:
            row.update(f)
            if f["count"] == 0:
                warnings.append("当前无命中，保留历史试算。")
        else:
            if not issues:
                issues.append(f.get("error", "缺少可核对的预览。"))
        if records["case"]["status"] != "ok":
            issues.append(records["case"]["summary"])
        if full and not issues:
            result = records.get("replay" + uid, {})
            stress = records.get("cost" + uid, {})
            metrics = result.get("data", {}).get("metrics")
            costs = stress.get("data", {}).get("metrics")
            if not metrics:
                warnings.append(window.get("bad", {}).get(uid) or result.get("summary", "历史区间不足，未完成回测。"))
            elif metrics["start"] != window["start"]:
                issues.append("回测起点不一致，拒绝比较。")
            else:
                row["metrics"] = metrics
                if metrics["observed"] < 5 or metrics["evaluated"] < 20:
                    warnings.append("样本偏少，少于 5 个可评批次或 20 笔记录。")
                if metrics["evaluated"] < metrics["picked"]:
                    warnings.append("部分信号不可评估，命中率只统计有效样本。")
                if metrics["stopped"]:
                    warnings.append("触发回撤暂停，实际参与区间缩短。")
                if costs and costs["start"] == metrics["start"]:
                    row["stress"] = costs
                    if stress["status"] != "ok":
                        warnings.append(stress["summary"])
                else:
                    warnings.append("无可比较的成本复核。")
        row.update(issues=distinct(issues), warnings=warnings)
        rows.append(row)
    return rows, flags


class Coordinator:
    def __init__(self, state, tick):
        self.state = state
        self.tick = tick
        self.records = state.setdefault("records", {})
        state.setdefault("trace", [])
        state.setdefault("steps", [])

    def step(self, key, agent, parents, execute, suffix=""):
        if key not in self.records:
            if any(k not in self.records for k in parents):
                raise ValueError("前置证据未完成")
            label = agent.title + " · " + agent.goal + suffix
            if key not in self.state["steps"]:
                self.state["steps"].append(key)
            self.state.setdefault("titles", {})[key] = label
            self.tick(label)
            try:
                finding = execute()
            except (ValueError, KeyError, HTTPException) as exc:
                if key == "strategy" or (isinstance(exc, HTTPException) and exc.status_code == 409):
                    raise
                note = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
                finding = roles.gap(note[:180] or "没有可用证据")
            self.records[key] = finding.model_dump(mode="json")
            self.state["trace"].append(
                dict(
                    tool=key,
                    title=label,
                    result=finding.summary,
                    ok=finding.status == "ok",
                    parents=parents,
                    agent=agent.title,
                )
            )
        return self.records[key]["data"]


def run(text, current, memories, use_model, context, tools, mode, state, tick, ask):
    full = mode == "research"
    desk = tools["desk"]
    stage = Coordinator(state, tick)
    step = stage.step
    data, market, strategy, case, factor, learn, back, risk = (
        roles.DataAgent(),
        roles.MarketAgent(),
        roles.StrategyAgent(),
        roles.CaseAgent(),
        roles.FactorAgent(),
        roles.LearningAgent(),
        roles.BacktestAgent(),
        roles.RiskAgent(),
    )
    coverage = step("data", data, [], lambda: data.inspect(desk))
    if full:
        step("market", market, ["data"], lambda: market.inspect(desk, coverage))

    def interpret(instruction, payload, schema):
        return ask(
            instruction,
            dict(payload, references=context.get("references", []), preferences=[m["text"] for m in memories]),
            schema,
        )

    inputs = step(
        "strategy", strategy, ["data"], lambda: strategy.design(text, current, interpret if use_model else None)
    )
    paths = [dict(path) for path in inputs["paths"]]
    spec = inputs["spec"]
    step("case", case, ["data", "strategy"], lambda: case.inspect(desk, current))
    if stage.records["case"]["status"] != "ok":
        for p in paths:
            p["issues"] = distinct([*p["issues"], "请修改案例后重试。"])
    deep = None
    parents = ["strategy", "case"]
    if full and context.get("deep"):
        deep = explore(stage, desk, current, paths, spec, text, ask if use_model else None)
        paths.extend(deep.pop("extra"))
        if deep.get("validation"):
            parents += [k for k in stage.records if k.startswith(("dev_", "probe_", "judge_"))]
            step(
                "freeze",
                strategy,
                parents,
                lambda: roles.good(f"探索截至 {deep['end']}，已冻结 {len(paths)} 组方案。后段结果不参与本次迭代。"),
                " · 冻结方案",
            )
            parents = ["freeze"]
    factors = step("factor", factor, parents, lambda: factor.inspect(desk, current, paths)).get("rows", {})
    window = {}
    if full:
        training = step("lab", learn, ["factor"], lambda: learn.inspect(desk, current, paths, tools["lab"]))
        if training.get("columns") and any("count" in f for f in factors.values()):
            split = context.get("training_draft", {}).get("split", 70)
            if deep and deep.get("validation"):
                split = min(split, 100 * (desk.end - deep["days"]) / (desk.end + 1))
            step(
                "correlations",
                factor,
                ["lab"],
                lambda: factor.audit(desk, current, training["columns"], split),
                " · 截面秩相关",
            )
        evaluation_desk = (
            roles.Desk(desk.market, desk.end, desk.plan, deep["days"]) if deep and deep.get("validation") else desk
        )
        window = step("align", back, ["factor", "lab"], lambda: back.align(evaluation_desk, current, paths, factors))
        if "days" in window:
            for path in paths:
                uid = path["id"]
                if uid in window["bad"] or "count" not in factors.get(uid, {}):
                    continue
                s = roles.candidate(current, path)
                result = step(
                    "replay" + uid, back, ["align"], lambda s=s: back.run(desk, s, window["days"]), " · " + uid
                )
                if result.get("metrics", {}).get("evaluated"):
                    step(
                        "cost" + uid,
                        risk,
                        ["replay" + uid],
                        lambda s=s, result=result: risk.stress(desk, s, window["days"], result["metrics"]),
                        " · " + uid,
                    )
        step("paper", risk, ["data"], lambda: risk.account(current, tools))
    if "review" in state["steps"]:
        state["steps"].remove("review")
        state["trace"] = [x for x in state["trace"] if x["tool"] != "review"]
    tick("独立复核 · 条件、样本与验证区间")
    rows, flags = inspect_rows(paths, stage.records, spec["locked"], window, full)
    if deep and deep.get("validation"):
        flags = [x for x in flags if not x.startswith("同一历史区间")]
        flags.append("仅展示冻结后的验证区间。重复查看同一验证期再调参会造成选择偏差。")
        by_id = {x["id"]: x for x in rows}
        for trial in deep["rounds"]:
            a, b = by_id[trial["parent"]], by_id[trial["id"]]
            pair = [x.get("stress") for x in (a, b)]
            valid = all(x and x["evaluated"] and not x["stopped"] for x in pair)
            trial["validation_delta"] = pair[1]["net"] - pair[0]["net"] if valid else None
            if not valid or trial["validation_delta"] <= 0:
                b["warnings"].append("验证期成本加倍后没有可确认的收益改善。")
    extra = [*spec["themes"]]
    if current.cases:
        extra.append("case")
    if full:
        extra.extend(["factor", "cost", "bias"])
    if current.experiment or context.get("training_draft"):
        extra.extend(["ml", "record"])
    if coverage["market"] == "hk":
        extra.append("hk")
    docs = retrieve(text, extra)
    if deep:
        docs = list({d["key"]: d for d in [*docs, *deep.pop("knowledge")]}.values())
    lessons = tools.get("lessons", [])
    for lesson in lessons:
        flags.append(
            f"仅复核引用 · {lesson['asof']} · {lesson['interval']} 日调仓 · {lesson['summary']}。历史区间可能重叠，不能作为独立验证。"
        )
    review = None
    if full and use_model and not spec["issues"] and any(x.get("metrics") for x in rows):
        tick("独立复核 · 搜索反证和遗漏")
        evidence = [
            dict(
                id=x["id"],
                name=x["name"],
                rules=x["rules"],
                count=x.get("count"),
                metrics=x.get("metrics"),
                stress=x.get("stress"),
                issues=x["issues"],
                warnings=x["warnings"],
            )
            for x in rows
        ]
        state.pop("incomplete", None)
        try:
            if "challenge" not in state:
                state["challenge"] = ask(
                    "你是独立研究审核员。检查代理假设是否契合原意，寻找样本、成本和市场反证。"
                    "只依据给定数据，用中文描述，严禁推断主力意图、交易建议、保证收益或自动选出最优。"
                    "不要重述数字，定量结果由程序直接展示。提出一个能区分假设的问题。偏好不是证据。lessons 是用户选定的历史对照，只用于提出反证，禁止混算或据此推荐。",
                    dict(
                        question=text,
                        alternatives=evidence,
                        training=stage.records.get("lab", {}).get("summary") if current.experiment else None,
                        lessons=lessons,
                        warnings=flags,
                        audit=stage.records.get("correlations", {}).get("data", {}),
                        market=stage.records["market"]["summary"],
                        preferences=[m["text"] for m in memories],
                        knowledge=docs,
                        references=context.get("references", []),
                    ),
                    Challenge,
                ).model_dump()
            review = state["challenge"]
        except (ValueError, RuntimeError, OSError):
            state["incomplete"] = True
            flags.append("外部复核未完成，已保留本地证据。")
    if full and not state.get("incomplete") and any(x.get("metrics") for x in rows):
        # A reviewer can request one additional deterministic cross-check, never a write.
        target = (review or {}).get("challenge", "sample")
        basis = [k for k in stage.records if k.startswith("replay")]
        if target == "cost":
            step(
                "recheck",
                risk,
                [k for k in stage.records if k.startswith("cost")],
                lambda: risk.contrast(rows),
                " · 成本差",
            )
        elif target in ("meaning", "case"):
            step(
                "recheck",
                factor,
                ["factor", *basis],
                lambda: factor.overlap(desk, current, [x for x in rows if not x["issues"]]),
                " · 组合重合度",
            )
        elif target == "data":

            def history_quality():
                daily = desk.market.valid[desk.end - window["days"] : desk.end + 1].sum(axis=1)
                worst = int(np.argmin(daily))
                return roles.good(
                    f"历史区间内有效数量最低日为 {desk.market.at(desk.end - window['days'] + worst)}，共 {int(daily[worst])} 只。"
                )

            step("recheck", data, ["align"], history_quality, " · 最低覆盖日")
        else:
            step("recheck", back, basis, lambda: back.contrast(rows), " · 不利样本")
        flags.append(stage.records["recheck"]["summary"])
    usable = sum(not x["issues"] for x in rows)
    state.setdefault("titles", {})["review"] = "独立复核 · 固定条件与可比性"
    if "review" not in state["steps"]:
        state["steps"].append("review")
    trace = [x for x in state["trace"] if x["tool"] != "review"]
    trace.append(
        dict(
            tool="review",
            title=state["titles"]["review"],
            agent="独立复核",
            parents=list(stage.records),
            result=f"{usable}/{len(rows)} 套方案可转入编辑器。未自动采用。",
            ok=usable == len(rows) and not state.get("incomplete"),
        )
    )
    state["trace"] = trace
    return dict(
        proposal=None,
        trace=trace,
        advice=None,
        used=[x["id"] for x in memories],
        mode="model" if use_model else "local",
        study=dict(
            autonomy=deep,
            experiences=[x["id"] for x in lessons],
            spec=spec,
            paths=rows,
            flags=flags,
            knowledge=docs,
            review=review,
            full=full,
            start=window.get("start"),
            end=coverage["asof"],
            interval=desk.plan.interval,
            columns=stage.records.get("lab", {}).get("data", {}).get("columns", []),
            audit=stage.records.get("correlations", {}).get("data", {}),
        ),
    )
