"""Compare saved, ranked shortlists using only the last published local session."""

import numpy as np

from .engine import rank
from .revision import describe


def baseline(run, count):
    return dict(
        day=run["asof"],
        snapshot=run["snapshot"],
        matches=len(run["matches"]),
        top=[dict(code=row["code"], name=row.get("name"), score=row["score"]) for row in run["matches"][:count]],
    )


def evaluate(m, t, job, previous):
    strategy = job.strategy
    if m.at(t) < previous["day"]:
        raise ValueError("本地行情早于上次记录，已保留原名单。")
    order, scores, values, masks, funnel, _ = rank(m, t, strategy, job.plan)
    if not funnel[0]:
        raise ValueError("必要字段缺失，无法比较，已保留原名单。")
    count = strategy.count
    top = [dict(code=m.codes[i], name=m.names.get(m.codes[i]), score=round(float(scores[i]), 6)) for i in order[:count]]
    # Missing quotes are not negative signals. Remember them until they can be reassessed.
    old = {x["code"]: x for x in [*previous["top"], *previous.get("pending", [])]}
    current = {x["code"] for x in top}
    incoming = [x for x in top if x["code"] not in old]
    exits, pending = [], []
    for code, row in old.items():
        if code in current:
            continue
        i = m.index.get(code)
        if i is None or not m.valid[t, i] or any(not np.isfinite(v[i]) for v in values):
            reason = "已不在股票池" if i is None else "行情或指标缺失"
            pending.append({**row, "reason": reason})
            continue
        passed = [bool(mask[i]) for mask in masks]
        if passed and not (all(passed) if strategy.join == "all" else any(passed)):
            reason = (
                "未满足 "
                + "、".join(
                    f"{describe(rule)}（当前 {values[j][i]:.4g}）"
                    for j, rule in enumerate(strategy.rules)
                    if not passed[j]
                )[:240]
            )
        elif not np.isfinite(scores[i]):
            pending.append({**row, "reason": "排序数据缺失"})
            continue
        else:
            reason = f"仍匹配，排在前 {count} 名之外"
        exits.append({**row, "reason": reason})
    if len(pending) > 100:
        raise ValueError("待核对股票过多，请检查股票池是否变化，已保留上次名单。")
    warning = ""
    if funnel[0] < len(m.codes) * 0.9:
        warning = "可计算覆盖不足 90%，排名可能受缺失数据影响。"
    return dict(
        day=m.at(t),
        snapshot=m.sid,
        prior=previous["day"],
        before=previous["matches"],
        revised=previous["day"] == m.at(t),
        coverage=funnel[0],
        total=len(m.codes),
        top=top,
        matches=len(order),
        incoming=incoming,
        exits=exits,
        pending=pending,
        warning=warning,
    )


def summary(result, count):
    if "prior" not in result:
        return f"{result['day']} 已记录基准名单，等待本地日线更新。"
    cause = "同日快照修订" if result["revised"] else "两次检查对比"
    return (
        f"{result['prior']} 至 {result['day']}，{cause}。匹配 {result['before']} → {result['matches']} 只，"
        f"前 {count} 名新增 {len(result['incoming'])} 只，退出 {len(result['exits'])} 只，"
        f"待核对 {len(result['pending'])} 只。{result['warning']}"
    )
