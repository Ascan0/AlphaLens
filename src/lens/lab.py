"""Chronological, fixed-model experiments. All fitted state is plain JSON."""

from __future__ import annotations

from bisect import bisect_left
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import Field, model_validator

from . import mining
from .engine import EXTRA, FACTORS, cut, features, outcome
from .rules import Strict, conflicts

NAMES = FACTORS + EXTRA + ["量比 / (1 + 波动率)", "相对强度 / (1 + 振幅)", "量比 × 收盘位置"]
FORMULAS = [
    "近 3 日均量 / 此前 20 日均量",
    "20 日对数收益标准差 × 100",
    "收盘 / 此前 20 日最高价",
    "20 日涨幅 − 市场中位数",
    "20 日涨幅 %",
    "20 日最高 / 最低 − 1，百分值",
    *NAMES[6:],
]


class Options(Strict):
    algorithm: Literal["logistic", "tree"] = "logistic"
    columns: list[int] = Field(default_factory=lambda: list(range(9)), min_length=1, max_length=len(NAMES))
    auto: bool = False
    mine: bool = False
    affordable: bool = False
    split: int = Field(default=70, ge=50, le=85)
    depth: int = Field(default=4, ge=2, le=7)
    regularization: float = Field(default=0.5, ge=0.01, le=10)

    @model_validator(mode="after")
    def valid(self):
        if self.mine and len(self.columns) < 2:
            raise ValueError("自动挖掘至少选择两个输入因子")
        if len(set(self.columns)) != len(self.columns) or not all(0 <= i < len(NAMES) for i in self.columns):
            raise ValueError("请检查因子编号")
        return self


def matrix(m, t):
    x = features(m, t, True)
    return np.column_stack([x, x[:, 0] / (1 + x[:, 1]), x[:, 3] / (1 + x[:, 5]), x[:, 0] * x[:, 2]])


def model_names(model):
    names = NAMES + [mining.name(NAMES, e) for e in model.get("formulas", [])]
    return [names[i] for i in model["columns"]]


def score(x, model):
    a = mining.expand(x, model.get("formulas", []))[:, model["columns"]]
    ok = np.isfinite(a).all(1)
    if required := model.get("required"):
        ok &= np.isfinite(x[:, required]).all(1)
    out = np.full(len(x), np.nan)
    a = a[ok]
    if model["algorithm"] == "logistic":
        out[ok] = ((a - model["mean"]) / model["scale"]) @ model["weights"] + model["bias"]
    else:
        nodes = model["nodes"]
        pos = np.zeros(len(a), dtype=int)
        for _ in range(model["depth"]):
            for i in np.unique(pos.copy()):
                f, v, left, right, _ = nodes[i]
                if left < 0:
                    continue
                here = pos == i
                pos[here] = np.where(a[here, f].astype(np.float32) <= v, left, right)
        out[ok] = np.array([n[4] for n in nodes])[pos]
    return out


def affordable(m, t, p):
    """An estimate at the signal close. Overnight gaps and cash constraints still apply."""
    cost = m.prices[t] * m.lots * (1 + p.slip / 10000)
    return m.valid[t] & (m.lots > 0) & (cost + np.maximum(p.floor, cost * p.fee / 10000) <= p.cash / p.slots)


def model_scores(m, t, p, x, model):
    values = score(x, model)
    if model.get("affordable"):
        values[~affordable(m, t, p)] = np.nan
    return values


class NoValidationError(ValueError):
    def __init__(self, periods):
        super().__init__("可评估的验证批次不足，请放宽条件或提高单股预算")
        self.periods = periods


def frozen(m, t, s, p):
    model = s._artifact
    if not model or model["id"] != s.experiment:
        raise ValueError("未载入实验版本")
    if model["source"] != m.source or model["interval"] != p.interval:
        raise ValueError("模型市场或预测周期不匹配，请切换行情或恢复调仓周期")
    if m.at(t) < model["valid_from"]:
        raise ValueError("观察日早于独立验证期，禁止用未来训练的模型回看")
    return model_scores(m, t, p, matrix(m, t), model), model["samples"]


def first_valid(m, s):
    if not s.experiment:
        return 0
    if not s._artifact:
        raise ValueError("缺少模型参数")
    return bisect_left(m.dates, s._artifact["valid_from"])


def ic(x, y):
    # Cross-sectional Spearman correlations. Constant factors receive no credit.
    ranks = pd.DataFrame(np.column_stack([x, y])).rank().to_numpy()
    ranks -= ranks.mean(0)
    ranks /= np.maximum(np.linalg.norm(ranks, axis=0), 1e-12)
    return ranks[:, :-1].T @ ranks[:, -1]


def estimate(x, y, weights, options, cols):
    from sklearn.linear_model import LogisticRegression
    from sklearn.tree import DecisionTreeClassifier

    x = x[:, cols]
    if options.algorithm == "logistic":
        mean = x.mean(0)
        scale = x.std(0)
        scale[scale < 1e-10] = 1
        fit = LogisticRegression(C=options.regularization, max_iter=500, random_state=42)
        fit.fit((x - mean) / scale, y, sample_weight=weights)
        return dict(
            weights=fit.coef_[0].tolist(), bias=float(fit.intercept_[0]), mean=mean.tolist(), scale=scale.tolist()
        )
    fit = DecisionTreeClassifier(max_depth=options.depth, min_samples_leaf=max(10, len(y) // 150), random_state=42)
    tree = fit.fit(x, y, sample_weight=weights).tree_
    nodes = []
    for i in range(tree.node_count):
        v = tree.value[i, 0]
        nodes.append(
            [
                int(tree.feature[i]),
                float(tree.threshold[i]),
                int(tree.children_left[i]),
                int(tree.children_right[i]),
                float(v[1] / v.sum()),
            ]
        )
    return dict(nodes=nodes, depth=options.depth, importance=fit.feature_importances_.tolist())


def train(m, end, s, p, opt, uid, progress, *, window=None):
    if s.cases or s.experiment:
        raise ValueError("请使用规则或全市场训练，案例和其他模型不能充当标签")
    if conflicts(s):
        raise ValueError("筛选规则互相冲突")
    h = p.interval
    split = int((end + 1) * opt.split / 100)
    # Require label maturity strictly before validation, even for overlapping training windows.
    train_dates = list(range(split - h - 2, 21, -max(5, h)))[::-1]
    test_dates = list(range(split, end - h, h))
    if window is not None:
        split, train_dates, test_dates = window
        if (
            not train_dates
            or not test_dates
            or max(train_dates) + h + 1 >= split
            or min(test_dates) < split
            or max(test_dates) + h + 1 > end
        ):
            raise ValueError("训练标签越过验证边界或验证尚未到期")
    if len(train_dates) < 4 or len(test_dates) < 2:
        raise ValueError("至少需要 4 个训练日和 2 个到期验证日。请缩短持有期或调整训练占比")
    progress("计算逐日因子和已到期标签")

    def batch(t, exclusions=None):
        eligible = cut(m, t, s)[0]
        x = matrix(m, t)
        ret, base = outcome(m, t, h, p, exclusions=exclusions)
        target = 0 if s.objective == "positive" else base
        return x, ret, target, eligible

    xx = []
    yy = []
    weights = []
    dates = []
    correlations = []
    returns = []
    for i, t in enumerate(train_dates):
        if i % 5 == 0:
            progress(f"训练样本 {i + 1}/{len(train_dates)}")
        x, r, target, ok = batch(t)
        if opt.affordable:
            ok &= affordable(m, t, p)
        ok &= np.isfinite(x[:, opt.columns]).all(1) & np.isfinite(r)
        if ok.sum() < 2:
            continue
        xx.append(x[ok])
        if opt.mine:
            returns.append(r[ok])
        yy.append(r[ok] > target)
        weights.extend([1 / ok.sum()] * int(ok.sum()))
        dates.append(t)
        correlations.append(ic(x[ok][:, opt.columns], r[ok]))
    if len(dates) < 4 or sum(map(len, xx)) < 40 or len(np.unique(np.concatenate(yy))) < 2:
        raise ValueError("训练样本不足或标签只有一类。请放宽筛选或切换到全市场")
    progress("仅在训练期内筛选因子并拟合模型")
    avg = np.mean(correlations, axis=0)
    cols = opt.columns
    if opt.auto and not opt.mine:
        cols = [cols[i] for i in np.argsort(-abs(avg), kind="stable")[:4]]
    y = np.concatenate(yy)
    original = np.concatenate(xx)
    w = np.asarray(weights)
    formulas = []
    report = None
    control = None
    if opt.mine:
        control_cols = [opt.columns[i] for i in np.argsort(-abs(avg), kind="stable")[:4]]
        control = dict(algorithm=opt.algorithm, columns=control_cols, **estimate(original, y, w, opt, control_cols))
        cols, formulas, report = mining.mine(xx, returns, opt.columns, NAMES, ic, progress)
    state = estimate(mining.expand(original, formulas), y, w, opt, cols)
    model = dict(
        id=uid,
        source=m.source,
        algorithm=opt.algorithm,
        columns=cols,
        samples=len(y),
        interval=h,
        valid_from=m.at(split),
        **state,
    )
    if opt.affordable:
        model["affordable"] = True
    if window is not None:
        model["required"] = sorted({0, *opt.columns})
    if opt.mine:
        model["formulas"] = [list(e) for e in formulas]
        report["selected"] = model_names(model)
        report["control"] = model_names(control)
    progress("固定模型参数，检验后续交易日")
    periods = []
    for t in test_dates:
        if window is not None:
            progress("核对样本外批次 " + m.at(t))
        exclusions = {} if window is not None else None
        x, r, target, eligible = batch(t, exclusions)
        if window is not None:
            # Compare the same observable universe before ranking. Never filter by future fills.
            eligible &= np.isfinite(x[:, opt.columns]).all(1)
        scores = model_scores(m, t, p, x, model)
        reference_pool = np.flatnonzero(eligible & np.isfinite(x[:, 0]))
        candidates = np.flatnonzero(eligible & np.isfinite(scores) & np.isfinite(x[:, 0]))
        if control:
            reference = score(x, control)
            candidates = candidates[np.isfinite(reference[candidates])]
        if not len(candidates):
            continue

        def top(values, candidates=candidates, r=r, target=target, excluded=exclusions):
            ids = candidates[np.argsort(-values[candidates], kind="stable")[: s.count]]
            good = r[ids][np.isfinite(r[ids])]
            result = dict(picked=len(ids), valid=len(good), hits=int((good > target).sum()), net=float(good.sum()))
            if excluded is not None:
                result["excluded"] = {why: int(mask[ids].sum()) for why, mask in excluded.items()}
            return result

        valid = candidates[np.isfinite(r[candidates])]
        corr = float(ic(scores[valid, None], r[valid])[0]) if len(valid) > 1 else None
        periods.append(
            dict(
                day=m.at(t),
                maturity=m.at(t + h + 1),
                rank_ic=corr,
                model=top(scores),
                baseline=top(x[:, 0], candidates=reference_pool if opt.affordable else candidates),
            )
        )

        if control:
            periods[-1]["control"] = top(reference)

    def summarize(name):
        totals = {k: sum(row[name][k] for row in periods) for k in ("valid", "picked", "hits", "net")}
        n = totals["valid"]
        if not n or sum(row[name]["valid"] > 0 for row in periods) < 2:
            raise NoValidationError(periods)
        return dict(hit=totals["hits"] / n, mean=totals["net"] / n, valid=n, picked=totals["picked"])

    if report:
        report["comparison"] = summarize("control")
    return dict(
        mining=report,
        artifact=model,
        train_start=m.at(dates[0]),
        train_end=m.at(dates[-1]),
        maturity=m.at(dates[-1] + h + 1),
        dates=[m.at(t) for t in dates],
        ic=avg.tolist(),
        periods=periods,
        metrics=summarize("model"),
        baseline=summarize("baseline"),
    )
