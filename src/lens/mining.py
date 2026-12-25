"""Small expression grammar. Generate candidates from training columns only, never execute source text."""

from itertools import combinations

import numpy as np


def formulas(cols):
    # Interleave operations so that a bounded search does not favor the first pair.
    pairs = list(combinations(sorted(cols), 2))
    return [(op, a, b) for op in ("balance", "product", "ratio") for a, b in pairs][:96]


def apply(x, expr):
    op, a, b = expr
    if not (0 <= a < x.shape[1] and 0 <= b < x.shape[1]):
        raise ValueError("公式列号越界")
    u, v = x[:, a], x[:, b]
    if op == "balance":
        return (u - v) / (1 + np.abs(u) + np.abs(v))
    if op == "product":
        return u * v
    if op == "ratio":
        return u / (1 + np.abs(v))
    raise ValueError("不支持的因子算子")


def name(names, expr):
    op, a, b = expr
    u, v = names[a], names[b]
    return {
        "balance": f"(({u}) − ({v})) / (1 + |{u}| + |{v}|)",
        "product": f"({u}) × ({v})",
        "ratio": f"({u}) / (1 + |{v}|)",
    }[op]


def expand(x, expressions):
    return np.column_stack([x, *(apply(x, e) for e in expressions)]) if expressions else x


def mine(batches, returns, cols, names, ic, progress):
    expr = formulas(cols)
    stats = []
    snapshots = []
    for j, (x, y) in enumerate(zip(batches, returns, strict=True)):
        if j % 4 == 0:
            progress(f"训练期公式检验 {j + 1}/{len(batches)} · {len(expr)} 个新公式")
        z = expand(x, expr)[:, [*cols, *range(len(names), len(names) + len(expr))]]
        stats.append(ic(z, y))
        # Limit the redundancy check to 128 evenly spaced observations per date.
        snapshots.append(z[np.linspace(0, len(z) - 1, min(128, len(z)), dtype=int)])
    avg = np.mean(stats, axis=0)
    stable = np.mean(np.sign(stats) == np.sign(avg), axis=0)
    score = np.abs(avg) * stable
    z = np.vstack(snapshots)
    z -= z.mean(axis=0)
    z /= np.maximum(np.linalg.norm(z, axis=0), 1e-12)
    selected = []
    report = []
    for i in np.argsort(-score, kind="stable"):
        generated = bool(i >= len(cols))
        formula = expr[i - len(cols)] if generated else None
        label = name(names, formula) if generated else names[cols[i]]
        redundant = max((abs(float(z[:, i] @ z[:, k])) for k in selected), default=0.0)
        reason = ""
        if not np.isfinite(score[i]) or score[i] < 1e-8 or stable[i] < 0.6:
            reason = "方向不稳定或无区分度"
        elif redundant >= 0.9:
            reason = "与已选因子高度相关"
        elif len(selected) >= 4:
            reason = "超出前四名"
        else:
            selected.append(int(i))
        report.append(
            dict(
                name=label,
                generated=generated,
                ic=float(avg[i]),
                stability=float(stable[i]),
                redundancy=redundant,
                reason=reason,
            )
        )
    if not selected:
        raise ValueError("训练期没有方向稳定的因子，未发布模型。请增加样本或调整候选列。")
    chosen = []
    frozen = []
    for i in selected:
        if i < len(cols):
            chosen.append(cols[i])
        else:
            chosen.append(len(names) + len(frozen))
            frozen.append(expr[i - len(cols)])
    return chosen, frozen, dict(generated=len(expr), trials=report)
