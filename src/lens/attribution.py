"""Read-only attribution, anchored to the last recorded NAV, never a live quote."""

from collections import Counter
from math import isfinite

from .ledger import reconcile


def review(d, market):
    initial = d["curve"][0][1]
    if d.get("audit_error") or not reconcile(d, initial):
        raise ValueError("流水与账户余额或持仓不一致，暂停归因")
    date, nav = d["curve"][-1][:2]
    t = market.point(date)
    rows, rejected = {}, Counter()
    fills = partial = legacy = 0
    for event in d["events"]:
        if not event.get("filled"):
            rejected[event["status"]] += 1
            continue
        fills += 1
        partial += event["status"] == "部分成交"
        legacy += "flow" not in event
        code = event["code"]
        row = rows.setdefault(code, dict(code=code, net=0.0, fees=0.0, slip=0.0))
        row["net"] += event.get("flow", event["cash_delta"])
        if "costs" not in event or "slippage" not in event:
            raise ValueError("历史成交缺失费用记录，无法拆分执行成本")
        row["fees"] += event["costs"]
        row["slip"] += event["slippage"]
    for code, row in rows.items():
        p = d["positions"].get(code)
        floating = 0.0
        if p:
            if code not in market.index:
                raise ValueError("账户持仓已不在行情库内")
            mark = float(market.marks[t, market.index[code]])
            if not isfinite(mark):
                raise ValueError("缺少结算日估值")
            row["net"] += mark * p["shares"]
            floating = (mark - p["buy_price"]) * p["shares"] - p["buy_cost"]
        row.update(floating=floating, realized=row["net"] - floating, gross=row["net"] + row["fees"] + row["slip"])
    totals = {k: sum(r[k] for r in rows.values()) for k in ("gross", "fees", "slip", "realized", "floating", "net")}
    diff = nav - initial - totals["net"]
    if abs(diff) > 0.011 + 0.005 * legacy:
        raise ValueError("当前行情估值与历史净值不符，请核对行情版本")
    peak_day, peak = d["curve"][0][:2]
    worst = dict(start=peak_day, end=peak_day, loss=0.0, rate=0.0)
    for day, val, *_ in d["curve"]:
        if val > peak:
            peak_day, peak = day, val
        if 1 - val / peak > worst["rate"]:
            worst = dict(start=peak_day, end=day, loss=peak - val, rate=1 - val / peak)
    # Compare only identical horizons. A stopped shadow can end before the main account.
    contrast = None
    if (mirror := d.get("shadow")) and mirror["curve"][0] == d["curve"][0] and mirror["curve"][-1][0] == date:
        other = review(dict(mirror, source=d["source"]), market)["totals"]
        contrast = {k: totals[k] - other[k] for k in ("net", "gross", "fees", "slip")}
    return dict(
        contrast=contrast,
        date=date,
        source=d["source"],
        totals=totals,
        rounding=diff,
        drawdown=worst,
        rows=sorted(rows.values(), key=lambda r: r["net"], reverse=True),
        fills=fills,
        partial=partial,
        unfilled=dict(rejected),
        pending=len(d["pending"]),
    )


def brief(r):
    t = r["totals"]
    w = r["drawdown"]
    c = r["contrast"]
    delta = (
        f"相对同期影子账户净损益差 {c['net']:+.2f}，毛损益差 {c['gross']:+.2f}，执行成本差 {c['fees'] + c['slip']:+.2f}。"
        if c
        else ""
    )
    positive = sum(x["net"] > 0 for x in r["rows"])
    negative = sum(x["net"] < 0 for x in r["rows"])
    return (
        f"按账户结算日 {r['date']} 归因，成交 {r['fills']} 笔，含部分成交 {r['partial']} 笔，未成或撤销 {sum(r['unfilled'].values())} 笔。"
        f"净损益 {t['net']:.2f}，其中已实现 {t['realized']:.2f}、浮动 {t['floating']:.2f}。"
        f"正贡献 {positive} 只，负贡献 {negative} 只。"
        f"已含税费 {t['fees']:.2f} 和滑点 {t['slip']:.2f}，勿重复扣减。最大回撤 {w['rate']:.2%}（{w['start']} 至 {w['end']}）。"
        + delta
    )
