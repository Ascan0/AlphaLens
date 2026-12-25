"""Same T+1 execution path for historical replay and paper accounts."""

import numpy as np

from web.paper_trading import PaperPortfolio

from .engine import outcome, rank, tradable
from .execution import cross_order


class Ledger(PaperPortfolio):
    """Run upstream cash/commission accounting in memory; storage is transactional."""

    def __init__(self, data):
        self.persist = False
        self.data = data

    def _name(self, code):
        return code

    def value(self, m, t):
        if any(c not in m.index or not np.isfinite(m.marks[t, m.index[c]]) for c in self.data["positions"]):
            raise ValueError("最新行情缺少持仓估值，无法推进模拟账户")
        return float(
            self.get_cash() + sum(p["shares"] * m.marks[t, m.index[k]] for k, p in self.data["positions"].items())
        )

    def targets(self, m, t, s, p, base=False):
        ix, *_ = rank(m, t, s, p, base)
        return [m.codes[i] for i in ix[: s.count]]

    def propose(self, m, t, targets, p, mode):
        positions = self.data["positions"]
        budget = self.value(m, t) / p.slots
        orders = []
        for code in sorted(set(positions) | set(targets)):
            current = int(positions.get(code, {}).get("shares", 0))
            price = float(m.marks[t, m.index[code]])
            lot = int(m.lots[m.index[code]])
            desired = int(budget / price / lot) * lot if code in targets else 0
            diff = desired - current
            if not diff:
                continue
            orders.append(
                dict(
                    code=code,
                    side="buy" if diff > 0 else "sell",
                    shares=abs(diff),
                    signal=m.at(t),
                    status="pending" if mode == "auto" else "review",
                )
            )
        self.data["pending"] = sorted(orders, key=lambda x: x["side"] == "buy")
        self.data["last_signal"] = m.at(t)

    def fill(self, m, t, p):
        checks = {True: tradable(m, t, True), False: tradable(m, t, False)}
        pos = self.data["positions"]
        for o in self.data["pending"]:
            if o["signal"] >= m.at(t):
                raise ValueError("禁止同日成交")
            code = o["code"]
            if code not in m.index:
                raise ValueError("当前行情缺少委托标的，请复核账户")
            idx = m.index[code]
            buy = o["side"] == "buy"
            result = dict(o, date=m.at(t), filled=0)
            self.data["events"].append(result)
            if o["status"] != "pending":
                result["status"] = "未批准"
                continue
            if not checks[buy][idx]:
                result["status"] = "停牌、无报价或触及限价"
                continue
            price = cross_order(o, float(m.data["open"][t, idx]), p.slip)
            if price is None:
                result["status"] = "开盘未达限价，已失效" if o["kind"] == "limit" else "开盘未触发，已失效"
                continue
            size = o["shares"]
            lot = int(m.lots[idx])
            if size % lot:
                result["status"] = "每手股数变化，请重新核对委托"
                continue
            before = self.get_cash()
            if buy:
                if code not in pos and len(pos) >= p.slots:
                    result["status"] = "持仓已满"
                    continue
                affordable = min(before - p.floor, before / (1 + p.fee / 10000))
                size = min(size, int(affordable / price / lot) * lot)
                if size <= 0:
                    result["status"] = "现金不足"
                    continue
                old = pos.pop(code, None)
                r = self.add_position(
                    code,
                    price,
                    size,
                    buy_date=m.at(t),
                    commission_rate=p.fee / 10000,
                    min_commission=p.floor,
                    deduct_cash=True,
                )
                if old:
                    if not r["success"]:
                        pos[code] = old
                    else:
                        cur = pos[code]
                        cur["shares"] += old["shares"]
                        cur["buy_price"] = (old["shares"] * old["buy_price"] + size * price) / cur["shares"]
                        cur["buy_cost"] += old["buy_cost"]
            else:
                old = pos[code].copy()
                r = self.close_position(
                    code,
                    price,
                    sell_date=m.at(t),
                    shares=size,
                    commission_rate=p.fee / 10000,
                    stamp_tax_rate=p.tax / 10000,
                    min_commission=p.floor,
                )
                if code in pos and r["success"]:
                    pos[code]["buy_cost"] = old["buy_cost"] * pos[code]["shares"] / old["shares"]
            if not r["success"]:
                result["status"] = r["message"]
                continue
            result.update(
                price=round(price, 4),
                filled=size,
                status="成交" if size == o["shares"] else "部分成交",
                cash_delta=round(self.get_cash() - before, 2),
                flow=self.get_cash() - before,
                costs=abs(abs(self.get_cash() - before) - size * price),
                slippage=abs(price - float(m.data["open"][t, idx])) * size,
            )
        self.data["pending"] = []


def fresh(m, t, p):
    return dict(
        cash=p.cash,
        positions={},
        pending=[],
        closed=[],
        events=[],
        date=m.at(t),
        last_signal=None,
        curve=[[m.at(t), p.cash]],
        state="active",
        peak=p.cash,
        drawdown=0.0,
    )


def step(data, m, t, s, p, mode, base=False):
    if data["state"] != "active" or m.at(t - 1) != data["date"]:
        raise ValueError("账户已暂停或行情不连续")
    book = Ledger(data)
    book.fill(m, t, p)
    val = book.value(m, t)
    data["date"] = m.at(t)
    data["curve"].append([m.at(t), round(val, 2)])
    data["peak"] = max(val, data["peak"])
    data["drawdown"] = min(data["drawdown"], val / data["peak"] - 1)
    if p.stop and 100 * (1 - val / data["peak"]) >= p.stop:
        data["state"] = "paused"
    elif mode != "manual" and t - m.point(data["last_signal"]) >= p.interval:
        targets = book.targets(m, t, s, p, base)
        book.propose(m, t, targets, p, mode)
        return targets
    return None


def first_signal(m, end, s, p, days):
    start = max(22, end - days, max((m.point((c.known_on or c.day).isoformat()) + 1 for c in s.cases), default=0))
    start = max(start, max((r.days for r in s.rules if r.metric in ("return", "ma", "range", "draw")), default=0))
    if s.experiment:
        from .lab import first_valid

        start = max(start, first_valid(m, s))
    elif s.rank == "model":
        start = max(start, 120, 25 + 5 * p.interval)
    for key in {rule.metric for rule in s.rules} & {"pe", "cap", "roe", "turnover_rate", "rsi"}:
        if key not in m.data or not np.all(np.isfinite(m.data[key][start : end + 1 : p.interval]).any(axis=1)):
            raise ValueError(f"所选区间缺少 {key} 的历史数据，不能用最新数值回填。请更换数据源或移除此条件。")
    return start


def replay(m, end, s, p, days, base=False):
    start = first_signal(m, end, s, p, days)
    if end - start <= p.interval:
        raise ValueError("案例或交易历史太短，请使用更早案例或增加历史")
    data = fresh(m, start, p)
    book = Ledger(data)
    targets = book.targets(m, start, s, p, base)
    book.propose(m, start, targets, p, "auto")
    periods = []
    for t in range(start, end + 1):
        if t != start:
            targets = step(data, m, t, s, p, "auto", base)
        if targets is not None and t + p.interval + 1 <= end:
            net, benchmark = outcome(m, t, p.interval, p)
            sample = net[[m.index[c] for c in targets]]
            good = sample[np.isfinite(sample)]
            periods.append(
                {
                    "day": m.at(t),
                    "picked": len(sample),
                    "evaluated": len(good),
                    "hits": int((good > benchmark).sum()),
                    "codes": targets,
                }
            )
        if data["state"] != "active":
            break
    n = sum(k["picked"] for k in periods)
    done = sum(k["evaluated"] for k in periods)
    rates = [k["hits"] / k["evaluated"] for k in periods if k["evaluated"]]
    return dict(
        costs=sum(o.get("costs", 0) for o in data["events"]),
        slippage=sum(o.get("slippage", 0) for o in data["events"]),
        exposure=1 - data["cash"] / data["curve"][-1][1],
        periods=periods,
        curve=data["curve"],
        events=data["events"],
        drawdown=data["drawdown"],
        net=data["curve"][-1][1] / p.cash - 1,
        hit=float(np.mean(rates)) if rates else None,
        picked=n,
        evaluated=done,
        realized=sum(k["hits"] for k in periods) / n if n else None,
        stopped=data["state"] == "paused",
    )


def compare(m, end, s, p, days):
    a = replay(m, end, s, p, days, True)
    b = replay(m, end, s, p, days) if s.rank == "model" or s.cases else a
    diffs = []
    for x, y in zip(a["periods"], b["periods"], strict=False):
        if x["day"] == y["day"] and x["evaluated"] and y["evaluated"]:
            diffs.append(y["hits"] / y["evaluated"] - x["hits"] / x["evaluated"])
    summary = "规则基线。添加历史案例或选择模型排序即可对照。"
    if b is not a:
        summary = "可配对批次不足，暂无稳定改善证据。"
        if all(set(x["codes"]) == set(y["codes"]) for x, y in zip(a["periods"], b["periods"], strict=False)):
            summary = "两组到期批次的入选集合相同，无法检验重排价值。"
        elif b["net"] < a["net"]:
            summary = "增强组净收益更低，保留原策略并检查亏损幅度及交易成本。"
        elif b["drawdown"] < a["drawdown"]:
            summary = "增强组回撤更大，请核对风险约束。"
        elif len(diffs) >= 10:
            summary = "仅为历史探索，需锁定参数并做前瞻模拟。"
    interval = None
    if len(diffs) >= 10 and a is not b:
        # Paired circular moving-block bootstrap of successive rebalance periods.
        n = len(diffs)
        block = max(2, round(n ** (1 / 3)))
        rng = np.random.default_rng(721)
        begins = rng.integers(0, n, (1000, (n + block - 1) // block))
        indices = ((begins[:, :, None] + np.arange(block)) % n).reshape(1000, -1)[:, :n]
        interval = np.quantile(np.asarray(diffs)[indices].mean(1), [0.025, 0.975]).tolist()
    return dict(
        interval=interval, a=a, b=b, delta=float(np.mean(diffs)) if diffs else None, pairs=len(diffs), summary=summary
    )


def research(m, end, s, p, days):
    """Study fixed-horizon signals without constructing a portfolio or filling orders."""
    start = first_signal(m, end, s, p, days)
    periods = []
    seen = set()
    repeat = immature = blocked = unpriced = 0
    returns = []
    for t in range(start, end + 1, p.interval):
        ix = rank(m, t, s, p)[0][: s.count]
        codes = [m.codes[i] for i in ix]
        repeat += len(seen.intersection(codes))
        seen.update(codes)
        batch = dict(day=m.at(t), codes=codes, picked=len(codes), hits=0, evaluated=0, returns=[], maturity=None)
        periods.append(batch)
        if t + 1 + p.interval > end:
            immature += len(codes)
            continue
        net, base = outcome(m, t, p.interval, p)
        sample = net[ix]
        eligible = sample[np.isfinite(sample)]
        buyable = tradable(m, t + 1, True)[ix]
        blocked += int((~buyable).sum())
        unpriced += int((buyable & ~np.isfinite(sample)).sum())
        returns.extend(eligible.tolist())
        batch.update(
            maturity=m.at(t + 1 + p.interval),
            evaluated=len(eligible),
            hits=int((eligible > base).sum()),
            returns=[float(v) if np.isfinite(v) else None for v in sample],
        )
    mature = [r for r in periods if r["maturity"]]
    n = sum(r["picked"] for r in mature)
    hits = sum(r["hits"] for r in mature)
    rates = [r["hits"] / r["evaluated"] for r in mature if r["evaluated"]]
    return dict(
        periods=periods,
        picked=n,
        evaluated=len(returns),
        hits=hits,
        repeat=repeat,
        immature=immature,
        blocked=blocked,
        unpriced=unpriced,
        hit=float(np.mean(rates)) if rates else None,
        coverage=len(returns) / n if n else None,
        realized=hits / n if n else None,
        profitable=sum(v > 0 for v in returns) / len(returns) if returns else None,
        mean=float(np.mean(returns)) if returns else None,
    )


def reconcile(d, initial):
    balance = initial
    shares = {}
    for event in d["events"]:
        size = event.get("filled", 0)
        if not size:
            continue
        code = event["code"]
        balance += event.get("flow", event["cash_delta"])
        shares[code] = shares.get(code, 0) + (size if event["side"] == "buy" else -size)
    tolerance = 0.01 + 0.005 * sum(1 for e in d["events"] if e.get("filled") and "flow" not in e)
    live = {k: p["shares"] for k, p in d["positions"].items()}
    return abs(d["cash"] - balance) <= tolerance and d["cash"] >= 0 and live == {k: v for k, v in shares.items() if v}
