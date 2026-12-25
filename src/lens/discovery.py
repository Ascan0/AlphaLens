"""Bounded historical case mining. All outcome labels mature before the research freeze."""

import numpy as np

from .engine import features, outcome, rank
from .specialists import candidate, gap, good


def discover(desk, current, paths, start, *, shape=False):
    m, end, p = desk.market, desk.end, desk.plan
    h = p.interval
    # Every sampled signal has an observable next-open entry and exit by end.
    days = list(range(end - h - 1, start - 1, -max(h + 1, 23)))[:12]
    if len(days) < 2:
        return gap("探索期没有两个已到期的独立观察窗口。")
    excluded = {(c.code, c.day.isoformat()) for c in current.cases}
    examples = []
    for t in days:
        y, median = outcome(m, t, h, p)
        if not np.isfinite(median):
            continue
        x = features(m, t)
        seen = set()
        for path in paths:
            try:
                ix = rank(m, t, candidate(current, path), p)[0]
            except (KeyError, ValueError):
                continue
            for i in ix[: current.count]:
                if i in seen or not np.isfinite(y[i]) or not np.isfinite(x[i]).all():
                    continue
                if (m.codes[i], m.at(t)) in excluded or not m.valid[t - 22 : t + 1, i].all():
                    continue
                seen.add(i)
                curve = np.diff(np.log(m.window(t, 21)[:, i]))
                curve /= max(np.linalg.norm(curve), 1e-8)
                z = x[i] / np.array([1, 2, 0.1, 10, 10, 20])
                examples.append(
                    (
                        dict(
                            code=m.codes[i],
                            name=m.names.get(m.codes[i]),
                            day=m.at(t),
                            known_on=m.at(end),
                            path=path["id"],
                            exit=m.at(t + h + 1),
                            net=float(y[i]),
                            median=float(median),
                            like=bool(y[i] > median),
                        ),
                        z,
                        curve,
                    )
                )
    # Pick a typical positive signal, not the largest realized winner. Find a similar losing counterpart.
    pos = [x for x in examples if x[0]["like"]]
    neg = [x for x in examples if not x[0]["like"]]
    if not pos or not neg:
        return gap(f"{len(examples)} 个可评信号无法同时提供正反例。", sampled=len(examples))
    center = np.median([x[1] for x in pos], axis=0)
    for a in sorted(pos, key=lambda v: np.abs(v[1] - center).mean()):
        peers = [b for b in neg if b[0]["code"] != a[0]["code"] and b[0]["day"] != a[0]["day"]]
        if not peers:
            continue
        weight = 0.8 if shape else 0.55

        def similarity(b, a=a, weight=weight):
            return weight * 0.5 * (1 + float(a[2] @ b[2])) + (1 - weight) * np.exp(-np.abs(a[1] - b[1]).mean())

        b = max(peers, key=similarity)
        sim = float(similarity(b))
        return good(
            f"从 {len(examples)} 个到期信号找到跨日期正反例，相似度 {sim:.1%}。仅供对照。",
            examples=[a[0], b[0]],
            sampled=len(examples),
            similarity=sim,
            weight=weight,
            windows=len(days),
            frozen=m.at(end),
        )
    return gap("正反例缺少不同证券和不同观察日，未采用重复样本。", sampled=len(examples))
