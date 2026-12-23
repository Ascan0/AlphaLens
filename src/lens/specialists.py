"""Isolated research roles. Market tools are read only and all handoffs are JSON."""

from dataclasses import dataclass
from typing import Literal

import numpy as np

from . import lab
from .engine import cut, feature, match, outcome, rank
from .ledger import first_signal, replay
from .rules import Rule, Strict
from .semantics import translate, variants


@dataclass(frozen=True)
class Desk:
    market: object
    end: int
    plan: object
    history: int


class Finding(Strict):
    status: Literal["ok", "check"]
    summary: str
    data: dict


def good(summary, **data):
    return Finding(status="ok", summary=summary, data=data)


def gap(summary, **data):
    return Finding(status="check", summary=summary, data=data)


def candidate(current, path):
    rules = [Rule.model_validate(r) for r in path["rules"]]
    return current.model_copy(update=dict(rules=rules, join="all"))


class DataAgent:
    title = "数据"
    goal = "确认样本与截止日"

    def inspect(self, desk):
        m, t = desk.market, desk.end
        n = int(m.valid[t].sum())
        valid = n / max(len(m.codes), 1)
        note = f"{m.at(t)} 有效 {n}/{len(m.codes)} 只，历史 {t + 1} 日。"
        if m.source == "demo":
            note += "合成演示，不能推断真实表现。"
        if m.source in ("hs300", "hk", "cn"):
            note += "名单回看有幸存者偏差，未复权跳变可能影响结果。"
        return (good if valid >= 0.9 else gap)(note, coverage=valid, days=t + 1, market=m.source, asof=m.at(t))


class MarketAgent:
    title = "市场研究"
    goal = "检查同期市场环境"

    def inspect(self, desk, data):
        m, t = desk.market, desk.end
        if data["days"] < 23:
            return gap("历史不足 23 日，不能描述近期环境。")
        x = feature(m, t, "return", 20)
        x = x[m.valid[t] & np.isfinite(x)]
        if not len(x):
            return gap("缺少有效的市场收益样本。")
        med = float(np.median(x))
        breadth = float(np.mean(x > 0))
        return good(
            f"近 20 日涨幅中位数 {med:.2f}%，上涨占比 {breadth:.1%}。只描述当前股票池，不推断消息或行业原因。",
            median=med,
            breadth=breadth,
        )


class StrategyAgent:
    title = "策略"
    goal = "分离明确要求与可选解释"

    def design(self, text, current, infer):
        spec = translate(text, current, infer)
        paths = variants(spec, current)
        note = f"{len(spec['locked'])} 条固定条件，{len(paths)} 套可选解释。"
        return (gap if spec["issues"] else good)(note, spec=spec, paths=paths)


class CaseAgent:
    title = "历史案例"
    goal = "核对正反例与自匹配"

    def inspect(self, desk, current):
        if not current.cases:
            return good("未附案例，沿用当前排序。", count=0)
        signals = {}
        scores = match(desk.market, desk.end, current, evidence=signals)
        n = sum(x.like for x in current.cases)
        excluded = int((~np.isfinite(scores)).sum())
        affected = int(np.sum((signals["penalty"] > 0) & np.isfinite(scores)))
        return good(
            f"{n} 个正例、{len(current.cases) - n} 个反例，{affected} 只受反例扣分，排除 {excluded} 只不可评分样本。",
            count=len(current.cases),
            penalized=affected,
        )


class FactorAgent:
    title = "因子"
    goal = "检查字段可用性与筛选损耗"

    def audit(self, desk, current, columns, split):
        if not columns:
            return gap("方案没有对应的基础因子。")
        m = desk.market
        h = desk.plan.interval
        end = int((desk.end + 1) * split / 100) - 1
        if current.experiment:
            end = min(end, lab.first_valid(m, current) - 1)
        scores = []
        for t in list(range(end - h - 1, 21, -h))[:12]:
            x = lab.matrix(m, t)[:, columns]
            y = outcome(m, t, h, desk.plan)[0]
            ok = m.valid[t] & np.isfinite(y) & np.isfinite(x).all(1)
            if ok.sum() >= 10 and np.ptp(y[ok]) > 0:
                scores.append(lab.ic(x[ok], y[ok]))
        if len(scores) < 3:
            return gap("可评历史截面少于三期，不展示因子相关性。")
        factors = [
            dict(name=lab.NAMES[j], ic=float(v), column=j)
            for j, v in zip(columns, np.mean(scores, axis=0), strict=True)
        ]
        return good(
            f"仅取截至 {m.at(end)} 的 {len(scores)} 个已到期截面。未据此修改选股规则。",
            factors=factors,
            end=m.at(end),
            periods=len(scores),
        )

    def overlap(self, desk, current, paths):
        groups = {}
        for path in paths:
            try:
                ix = rank(desk.market, desk.end, candidate(current, path), desk.plan)[0]
            except (ValueError, KeyError):
                continue
            groups[path["id"]] = set(map(int, ix[: current.count]))
        counts = [
            f"{a} 与 {b} 重合 {len(x & y)}/{len(x | y)}"
            for a, x in groups.items()
            for b, y in groups.items()
            if a < b and (x | y)
        ]
        return (
            good("当日组合按交集与并集比较。" + "，".join(counts)) if counts else gap("没有足够的非空候选组合可对照。")
        )

    def inspect(self, desk, current, paths):
        m, t = desk.market, desk.end
        rows = {}
        for path in paths:
            if path["issues"]:
                continue
            s = candidate(current, path)
            try:
                mask, _, _, funnel = cut(m, t, s)
                if not funnel[0]:
                    raise ValueError("字段或历史窗口不完整。")
                ix = rank(m, t, s, desk.plan)[0]
                drops = np.array(funnel[:-1]) - np.array(funnel[1:])
                rows[path["id"]] = dict(
                    count=len(ix),
                    coverage=funnel[0],
                    funnel=funnel,
                    bottleneck=int(np.argmax(drops)) if len(drops) and drops.max() > 0 else None,
                    removed_by_rank=int(mask.sum()) - len(ix),
                )
            except (KeyError, ValueError) as exc:
                rows[path["id"]] = dict(error=str(exc))
        seen = [k + " " + str(v["count"]) + " 只" for k, v in rows.items() if "count" in v]
        return (good if len(seen) == len(paths) else gap)(
            "当日命中 " + "、".join(seen) if seen else "无可预览方案，请检查条件。", rows=rows
        )


class LearningAgent:
    title = "机器学习"
    goal = "核对训练边界与候选特征"

    def inspect(self, desk, current, paths, lab_tool):
        message = lab_tool(current)
        ok = True
        if isinstance(message, tuple):
            message, ok = message
        if current.experiment:
            if not current._artifact or lab.first_valid(desk.market, current) > desk.end:
                raise ValueError("模型验证起点晚于当前观察日。")
            message += "只使用固定模型的验证期及以后数据。"
        elif current.rank == "model":
            message += "滚动排序会在各历史信号日使用已到期标签。"
        ids = {"volume": 0, "vol": 1, "high": 2, "strength": 3, "return": 4, "range": 5}
        by_path = {p["id"]: sorted({ids[r["metric"]] for r in p["rules"] if r["metric"] in ids}) for p in paths}
        cols = sorted({k for values in by_path.values() for k in values})
        if cols:
            message += "可对照训练的相关特征为" + "、".join(lab.NAMES[k] for k in cols) + "。"
        return (good if ok else gap)(message, columns=cols, by_path=by_path)


def evaluate(desk, s, days, stress=False):
    plan = desk.plan
    if stress:
        plan = plan.model_copy(update={k: 2 * getattr(plan, k) for k in ("fee", "floor", "slip", "tax")})
    out = replay(desk.market, desk.end, s, plan, days)
    rows = out["periods"]
    valid = [x for x in rows if x["evaluated"]]
    return dict(
        start=out["curve"][0][0],
        end=out["curve"][-1][0],
        periods=len(rows),
        observed=len(valid),
        picked=out["picked"],
        evaluated=out["evaluated"],
        hit=out["hit"],
        net=out["net"],
        drawdown=out["drawdown"],
        stopped=out["stopped"],
        hits=sum(x["hits"] for x in valid),
        worst=min((x["hits"] / x["evaluated"] for x in valid), default=None),
        worst_day=min(valid, key=lambda x: x["hits"] / x["evaluated"])["day"] if valid else None,
    )


class BacktestAgent:
    title = "回测"
    goal = "对齐信号日期与持有期"

    def align(self, desk, current, paths, factors):
        starts = []
        bad = {}
        for path in paths:
            uid = path["id"]
            if path["issues"] or "count" not in factors.get(uid, {}):
                continue
            try:
                s = candidate(current, path)
                starts.append(first_signal(desk.market, desk.end, s, desk.plan, desk.history))
            except (ValueError, KeyError) as exc:
                bad[uid] = str(exc)
        if not starts:
            return gap("没有可在同一历史区间验证的方案。", bad=bad)
        start = max(starts)
        days = desk.end - start
        if days <= desk.plan.interval:
            return gap("历史长度不足一轮完整调仓。", bad=bad)
        return (gap if bad else good)(
            f"统一从 {desk.market.at(start)} 开始，每 {desk.plan.interval} 个交易日调仓，最多选 {desk.plan.slots} 只。",
            days=days,
            bad=bad,
            start=desk.market.at(start),
        )

    def contrast(self, rows):
        values = [
            f"{x['id']} 在 {x['metrics']['worst_day']} 为 {x['metrics']['worst']:.1%}"
            for x in rows
            if x.get("metrics", {}).get("worst") is not None
        ]
        return good("各方案最低单期命中率（按信号日）：" + "，".join(values)) if values else gap("没有可评批次。")

    def run(self, desk, s, days):
        metrics = evaluate(desk, s, days)
        n = metrics["evaluated"]
        return (good if n else gap)(f"{metrics['observed']} 期有可评样本，合计 {n} 笔。", metrics=metrics)


class RiskAgent:
    title = "风控与模拟盘"
    goal = "检查成本敏感性和模拟运行"

    def stress(self, desk, s, days, metrics):
        result = evaluate(desk, s, days, True)
        delta = result["net"] - metrics["net"]
        note = f"费用加倍后净收益 {result['net']:.2%}，变化 {delta * 100:+.2f} 个百分点。"
        ok = bool(result["evaluated"]) and not result["stopped"]
        if metrics["net"] > 0 and result["net"] <= 0:
            note += "成本上升后由盈转平或亏损。"
            ok = False
        return (good if ok else gap)(note, metrics=result)

    def contrast(self, rows):
        stats = [
            f"{x['id']} {(x['stress']['net'] - x['metrics']['net']) * 100:+.2f}"
            for x in rows
            if x.get("stress", {}).get("evaluated")
        ]
        return (
            good("成本加倍前后净收益变化（百分点） " + "，".join(stats)) if stats else gap("没有共同的压力测试样本。")
        )

    def account(self, current, tools):
        messages = []
        ok = True
        for k in ("report", "paper"):
            if k in tools:
                record = tools[k](current)
                if isinstance(record, tuple):
                    record, valid = record
                    ok = ok and valid
                messages.append(record)
        return (good if ok else gap)(
            "原版本记录，不混入假设结果。" + " ".join(messages) if messages else "未关联正式报告或账户，只做临时研究。"
        )
