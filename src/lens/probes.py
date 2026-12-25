"""Read-only tools for the eight specialist work queues. All receive a development-only Desk."""

import numpy as np

from . import specialists as roles
from .engine import cut, feature, outcome, rank, relaxations
from .lab import matrix
from .rules import Strategy, conflicts
from .specialists import candidate, gap, good


def coverage(desk, start, paths, fields=False):
    m = desk.market
    if fields:
        rates = []
        for path in paths:
            s = Strategy.model_validate(dict(rules=path["rules"]))
            rates.append(cut(m, desk.end, s)[3][0] / len(m.codes))
        pct = min(rates)
        return (good if pct >= 0.9 else gap)(f"各方案期末必要字段最低覆盖 {pct:.1%}。", minimum=pct)
    daily = m.valid[start : desk.end + 1].mean(1)
    i = int(np.argmin(daily))
    return (good if daily[i] >= 0.9 else gap)(
        f"最低覆盖 {daily[i]:.1%}，出现在 {m.at(start + i)}。", minimum=float(daily[i])
    )


def regime(desk, start, key):
    m, t = desk.market, desk.end
    if key == "breadth":
        a = [feature(m, i, "return", 20) for i in range(start, t + 1, desk.plan.interval)]
        rates = [float(np.mean(x[np.isfinite(x)] > 0)) for x in a if np.isfinite(x).any()]
        if not rates:
            return gap("缺少完整截面。")
        return good(f"上涨占比在 {min(rates):.1%} 至 {max(rates):.1%} 之间。", spread=max(rates) - min(rates))
    x = feature(m, t, "vol")
    if not np.isfinite(x).any():
        return gap("近期波动率不可用。")
    return good(f"探索期末个股日波动率中位数 {np.nanmedian(x):.2f}%。", median=float(np.nanmedian(x)))


def fidelity(paths, locked):
    missing = [
        p["id"] for p in paths if any(x not in p["rules"] for x in locked) or conflicts(Strategy(rules=p["rules"]))
    ]
    if missing:
        return gap("存在遗漏或冲突，阻止继续。", missing=missing)
    return good(f"{len(paths)} 组规则完整保留 {len(locked)} 条固定条件。")


def consistency(desk, current, paths, start):
    m = desk.market
    hits = []
    for day in (start, (start + desk.end) // 2, desk.end):
        hits.append(sum(int(cut(m, day, candidate(current, path))[0].sum()) for path in paths))
    return (good if min(hits) > 0 else gap)(
        "探索期初、中、末各方案匹配数之和（可重复）为 " + " / ".join(map(str, hits)) + "。", counts=hits
    )


def losses(desk, current, paths):
    rows = []
    for path in paths:
        s = candidate(current, path)
        ix, scores, values, masks, _, _ = rank(desk.market, desk.end, s, desk.plan)
        trials = relaxations(desk.market, desk.end, s, ix, scores, values, masks)
        if trials:
            rows.append(f"{path['id']} 单独移除一项最多恢复 {trials[0]['count']} 只")
    return good("；".join(rows) if rows else "未发现可做单项移除试算的空名单。没有删除规则。")


def feature_health(desk, cols, correlation=False):
    if not cols:
        return gap("缺少映射到训练工作台的特征。")
    x = matrix(desk.market, desk.end)[:, cols]
    ok = np.isfinite(x).all(1)
    if correlation:
        if len(cols) < 2 or ok.sum() < 10 or (np.ptp(x[ok], axis=0) == 0).any():
            return gap("不足两列有效且有变化的因子，无法核对冗余。")
        coeff = float(np.max(np.abs(np.corrcoef(x[ok].T) - np.eye(len(cols)))))
        return (gap if coeff > 0.9 else good)(f"期末因子两两相关绝对值最高 {coeff:.2f}，仅检查线性冗余。", corr=coeff)
    return (good if ok.mean() >= 0.9 else gap)(
        f"探索期末训练特征完整 {int(ok.sum())}/{len(x)} 只。", complete=int(ok.sum())
    )


def labels(desk, start, current):
    m, p = desk.market, desk.plan
    times = list(range(desk.end - p.interval - 1, start - 1, -max(p.interval, 5)))[:16]
    if not times:
        return gap("没有已到期标签。")
    counts = []
    for t in times:
        y, med = outcome(m, t, p.interval, p)
        ok = np.isfinite(y) & cut(m, t, current)[0]
        counts.append((int(ok.sum()), int((y[ok] > (med if current.objective == "median" else 0)).sum())))
    n, pos = map(sum, zip(*counts, strict=True))
    return (good if 0 < pos < n and n >= 40 else gap)(
        f"按固定条件有 {n} 个到期样本，正标签 {pos} 个，最晚退出 {m.at(times[0] + p.interval + 1)}。没有启动训练。",
        samples=n,
        positive=pos,
    )


def sample_check(metrics, worst=False):
    ready = [(uid, m) for uid, m in metrics.items() if m.get("evaluated")]
    if not ready:
        return gap("没有可评记录。")
    if worst:
        return roles.BacktestAgent().contrast([dict(id=uid, metrics=m) for uid, m in ready])
    return good("；".join(f"{uid} 可评 {m['evaluated']}/{m['picked']} 笔" for uid, m in ready) + "。")


def downside(metrics, stress=False):
    rows = [(uid, m) for uid, m in metrics.items() if m.get("evaluated")]
    if not rows:
        return gap("没有可比较的成本或风险数据。")
    if stress:
        return good("；".join(f"{uid} 双倍成本后净收益 {m['net']:.2%}" for uid, m in rows) + "。")
    return good(
        "；".join(f"{uid} 最大回撤 {m['drawdown']:.2%}" + ("（触发暂停）" if m["stopped"] else "") for uid, m in rows)
        + "。"
    )
