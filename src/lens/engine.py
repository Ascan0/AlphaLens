"""Deterministic signal compilation, case retrieval and walk-forward ranking."""

import operator
import warnings

import numpy as np

from web.paper_auto_trader import _limit_pct

from .rules import FIELDS, Strategy, conflicts

OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "=": operator.eq}


def change(m, t, n):
    return 100 * (m.prices[t] / m.prices[t - n] - 1) if t >= n else np.full(len(m.codes), np.nan)


def feature(m, t, key, n=20):
    c = m.prices[t]
    if key in ["range", "draw", "ma", "return"] and t + 1 < n:
        return np.full_like(c, np.nan)
    if key == "range":
        w = slice(t + 1 - n, t + 1)
        return np.where(m.valid[w].all(0), 100 * (m.data["high"][w].max(0) / m.data["low"][w].min(0) - 1), np.nan)
    if key == "ma":
        return c / m.window(t, n).mean(0)
    if key == "draw":
        return 100 * (c / m.window(t, n).max(0) - 1)
    if key == "return":
        return change(m, t, n)
    if key == "close":
        return c
    if key in m.data and key not in ("high", "volume"):
        return m.data[key][t]
    if key in ("pe", "cap", "roe", "rsi", "turnover_rate"):
        raise ValueError("当前数据源没有 " + FIELDS[key] + "，不能忽略此条件")
    if t < 22:
        return np.full_like(c, np.nan)
    if key == "strength":
        diff = change(m, t, 20)
        return diff - np.nanmedian(diff)
    if key == "vol":
        return np.std(np.diff(np.log(m.window(t, 21)), axis=0), axis=0) * 100
    if key == "high":
        return np.where(m.valid[t - 20 : t].all(0), c / m.data["high"][t - 20 : t].max(0), np.nan)
    if key == "volume":
        v = m.data["volume"][t - 22 : t + 1]
        return np.where(m.valid[t - 22 : t + 1].all(0), v[-3:].mean(0) / v[:-3].mean(0), np.nan)
    raise ValueError("未知指标")


def tradable(m, t, buy):
    if m.source == "hk":
        return m.valid[t].copy()
    p = m.data["open"][t]
    name = "limit_up" if buy else "limit_down"
    if name in m.data:
        limit = m.data[name][t]
    else:
        rates = np.array(
            [
                0.3
                if m.source == "cn" and c.startswith("92")
                else 0.2
                if c.startswith(("30", "689"))
                else _limit_pct(c)
                for c in m.codes
            ]
        )
        limit = np.round(m.marks[t - 1] * (1 + rates if buy else 1 - rates), 2)
    return m.valid[t] & ((p < limit) if buy else (p > limit))


FACTORS = ["量比", "波动率", "收盘位置", "相对强度", "涨幅", "振幅"]
EXTRA = ["量比 × 相对强度", "涨幅 / (1 + 波动率)", "5 日涨幅 − 20 日涨幅 / 4"]


def features(m, t, expand=False):
    x = np.column_stack([feature(m, t, k) for k in ("volume", "vol", "high", "strength", "return", "range")])
    if expand:
        volume, vol, _, strength, momentum, _ = x.T
        return np.column_stack([x, volume * strength, momentum / (1 + vol), change(m, t, 5) - momentum / 4])
    return x


def match(m, t, s, weight=None, evidence=None):
    weight = s.shape_weight if weight is None else weight

    def signature(day):
        price = m.window(day, 21)
        curve = np.diff(np.log(price), axis=0).T
        curve = curve / np.maximum(np.linalg.norm(curve, axis=1, keepdims=True), 1e-8)
        return curve, features(m, day) / np.array([1, 2, 0.1, 10, 10, 20])

    ref, feat = signature(t)
    positive = []
    negative = []
    for case in s.cases:
        day = m.point(case.day.isoformat())
        if case.known_on and m.at(t) <= case.known_on.isoformat():
            raise ValueError("自动发现的案例须在探索期结束后才能使用")
        if day > t:
            raise ValueError("不能引用观察日之后的案例")
        if day < 22 or case.code not in m.index:
            raise ValueError("案例需要有效代码和至少 23 日历史")
        i = m.index[case.code]
        a, b = signature(day)
        if not np.isfinite(b[i]).all():
            raise ValueError("案例窗口数据不完整")
        sim = 0.5 * (1 + (ref @ a[i])) * weight + (1 - weight) * np.exp(-np.abs(feat - b[i]).mean(1))
        (positive if case.like else negative).append(sim)
    if not positive:
        raise ValueError("至少需要一个正例才能使用案例排序")
    scores = np.mean(positive, axis=0) if s.match == "mean" else np.max(positive, axis=0)
    if evidence is not None:
        evidence["positive"] = scores.copy()
        evidence["penalty"] = s.penalty * np.max(negative, axis=0) if negative else np.zeros_like(scores)
        evidence["closest"] = np.argmax(positive, axis=0)
        if negative:
            evidence["counter"] = np.argmax(negative, axis=0)
    if negative:
        scores -= s.penalty * np.max(negative, axis=0)
    # A labeled chart must not retrieve itself.
    for c in s.cases:
        if c.day.isoformat() == m.at(t):
            scores[m.index[c.code]] = np.nan
    return scores


def outcome(m, start, h, plan, *, exclusions=None):
    # Equal-notional round trip. Benchmark is the median of all eligible tickers.
    a = start + 1
    b = a + h
    if b >= len(m.dates):
        raise ValueError("尚未到达观察终点")
    amount = plan.cash / plan.slots
    op = m.data["open"]
    buy = op[a] * (1 + plan.slip / 10000)
    sell = op[b] * (1 - plan.slip / 10000)
    lots = np.floor(np.minimum((amount - plan.floor) / buy, amount / (buy * (1 + plan.fee / 10000))) / m.lots) * m.lots
    executable = tradable(m, a, True) & tradable(m, b, False)
    good = executable & (lots > 0)
    paid = buy * lots + np.maximum(plan.floor, buy * lots * plan.fee / 10000)
    got = sell * lots * (1 - plan.tax / 10000) - np.maximum(plan.floor, sell * lots * plan.fee / 10000)
    net = np.where(good, got / paid - 1, np.nan)
    if exclusions is not None:
        observed = m.valid[a] & m.valid[b]
        excluded = ~np.isfinite(net)
        exclusions.update(
            missing=excluded & ~observed,
            restricted=excluded & observed & ~executable,
            budget=excluded & executable & ~(lots > 0),
            other=excluded & good,
        )
    return net, np.nanmedian(net) if np.any(good) else np.nan


def cut(m, t, s):
    vals = []
    masks = []
    ok = m.valid[t].copy()
    for rule in s.rules:
        a = feature(m, t, rule.metric, rule.days).round(9)
        vals.append(a)
        ok &= np.isfinite(a)
        masks.append(OPS[rule.op](a, rule.value))
    passed = ok.copy()
    funnel = [int(passed.sum())]
    if masks and s.join == "any":
        passed &= np.logical_or.reduce(masks)
        funnel.append(int(passed.sum()))
    else:
        for mask in masks:
            passed &= mask
            funnel.append(int(passed.sum()))
    return passed, vals, masks, funnel


def predict(m, t, s, plan, evidence=None):
    try:
        from sklearn.linear_model import LogisticRegression
    except ImportError as exc:
        raise ValueError("请安装 ml 扩展以运行模型") from exc
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    xx = []
    yy = []
    weights = []
    h = plan.interval
    dates = []
    for i in range(t - 1 - h, max(21, t - 501), -max(h, 5)):
        eligible = cut(m, i, s)[0]
        if not eligible.any():
            continue
        ret, base = outcome(m, i, h, plan)
        x = features(m, i, s.factors)
        ok = eligible & np.isfinite(ret) & np.isfinite(x).all(1)
        if not ok.any():
            continue
        dates.append(m.at(i))
        xx.extend(x[ok])
        yy.extend((ret[ok] > (0 if s.objective == "positive" else base)).astype(int))
        weights.extend([1 / ok.sum()] * int(ok.sum()))
    if len(yy) < 30 or len(set(yy)) < 2 or sum(weights) < 4:
        raise ValueError("已到期的训练样本不足，请增加历史或改用规则排序")
    model = make_pipeline(StandardScaler(), LogisticRegression(C=0.5))
    model.fit(np.asarray(xx), yy, logisticregression__sample_weight=np.asarray(weights))
    if evidence is not None:
        scale, clf = model.steps[0][1], model.steps[1][1]
        evidence["model"] = dict(
            names=FACTORS + (EXTRA if s.factors else []),
            dates=dates,
            mean=scale.mean_.tolist(),
            scale=scale.scale_.tolist(),
            weights=clf.coef_[0].tolist(),
            intercept=float(clf.intercept_[0]),
            objective=s.objective,
            horizon=h,
        )
    x = features(m, t, s.factors)
    ok = np.isfinite(x).all(1)
    score = np.full(len(m.codes), np.nan)
    if ok.any():
        score[ok] = model.decision_function(x[ok])
    return score, len(yy)


def rank(m, t, s, plan, baseline=False, evidence=None):
    if t < 22:
        raise ValueError("至少需要 23 个交易日")
    if errors := conflicts(s):
        raise ValueError("，".join(errors))
    if not s.rules and not s.cases and s.rank != "model":
        raise ValueError("请先添加筛选规则或案例")
    passed, vals, masks, funnel = cut(m, t, s)
    trained = 0
    if not baseline and s.cases:
        if s.rank == "model":
            raise ValueError("请分开比较案例排序和模型排序")
        score = match(m, t, s, evidence=evidence)
    elif not baseline and s.rank == "model":
        if s.experiment:
            from .lab import frozen

            score, trained = frozen(m, t, s, plan)
        else:
            score, trained = predict(m, t, s, plan, evidence)
    else:
        metric = "volume" if s.rank == "model" else s.rank
        score = feature(m, t, metric) * (-1 if metric == "vol" else 1)
    passed &= np.isfinite(score)
    ix = np.flatnonzero(passed)
    ordered = ix[np.argsort(-score[ix], kind="stable")]
    return ordered, score, vals, masks, funnel, trained


def relaxations(m, t, s, ix, score, vals, masks):
    """Count each single-rule removal without changing the ranking or re-fitting the model."""
    if s.join != "all" or len(masks) < 2 or len(ix):
        return []
    failures = np.array([~mask | ~np.isfinite(v) for mask, v in zip(masks, vals, strict=True)])
    eligible = m.valid[t] & np.isfinite(score) & (failures.sum(axis=0) == 1)
    counts = (failures & eligible).sum(axis=1)
    return sorted([dict(index=i, count=int(n)) for i, n in enumerate(counts)], key=lambda r: -r["count"])


def scan(m, t, s, plan):
    evidence = {}
    with np.errstate(divide="ignore", invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        ix, score, vals, masks, funnel, trained = rank(m, t, s, plan, evidence=evidence)
    if funnel[0] == 0:
        raise ValueError("没有具备完整必要字段的记录，请检查历史窗口和行情覆盖")

    def val(x):
        return round(float(x), 6) if np.isfinite(x) else None

    positives = [c.code + " · " + str(c.day) for c in s.cases if c.like]
    negatives = [c.code + " · " + str(c.day) for c in s.cases if not c.like]

    def row(i):
        case = None
        if positives and np.isfinite(score[i]):
            case = dict(
                closest=positives[evidence["closest"][i]],
                positive=val(evidence["positive"][i]),
                penalty=val(evidence["penalty"][i]),
                counter=negatives[evidence["counter"][i]] if negatives else "",
            )

        return dict(
            code=m.codes[i],
            name=m.names.get(m.codes[i]),
            case=case,
            price=val(m.prices[t, i]),
            score=val(score[i]),
            values=[val(v[i]) for v in vals],
            failed=[j for j, v in enumerate(masks) if not v[i]],
            curve=[val(q) for q in m.window(t, 21)[:, i]],
        )

    kept = set(ix)
    others = [i for i in range(len(m.codes)) if i not in kept]
    others.sort(key=lambda i: sum(not v[i] for v in masks))
    # Ask about two examples where path and numeric features disagree.
    pair = []
    if s.cases and len(ix) > 1:
        curve, stats = match(m, t, s, 1), match(m, t, s, 0)
        pool = ix[:30]
        diff = curve[pool] - stats[pool]
        if np.ptp(diff) > 0.01:
            pair = [row(pool[diff.argmax()]), row(pool[diff.argmin()])]
    return dict(
        relax=relaxations(m, t, s, ix, score, vals, masks),
        model=evidence.get("model"),
        pair=pair,
        asof=m.at(t),
        snapshot=m.sid,
        funnel=funnel,
        total=len(m.codes),
        trained=trained,
        matches=[row(i) for i in ix],
        excluded=[row(i) for i in others],
    )


def select(frame, strategy, plan, artifact=None):
    """Public entry point used by exported Python strategies."""
    from .market import Market
    from .rules import TradePlan

    market = Market(frame, artifact["source"] if artifact else "local")
    strategy = Strategy.model_validate(strategy)
    strategy._artifact = artifact
    return scan(market, len(market.dates) - 1, strategy, TradePlan.model_validate(plan))
