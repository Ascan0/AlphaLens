"""Equity adaptation of PaperEngine.cross_order / calculate_pnl.

Upstream https://github.com/Ascan0/vnpy_paperaccount at 1167dec502331c3f4385972631de2e89dac80f71
Copyright (c) 2015-present, Xiaoyou Chen. MIT, see third_party/vnpy_paperaccount/LICENSE.
Use the next open as both sides of the book. No intraday path is inferred.
"""

import math


def cross_order(order, opening, slip):
    buy = order["side"] == "buy"
    price = order.get("price_limit")
    kind = order.get("kind", "market")
    if kind == "limit":
        if (buy and price >= opening) or (not buy and price <= opening):
            return opening
        return None
    if kind == "stop" and ((buy and opening < price) or (not buy and opening > price)):
        return None
    return opening * (1 + (slip if buy else -slip) / 10000)


def calculate_pnl(position, last_price):
    return round((last_price - position["buy_price"]) * position["shares"] - position.get("buy_cost", 0), 2)


def reserve(price, shares, p):
    amount = price * shares
    return amount + max(p.floor, amount * p.fee / 10000)


def quote_ticket(d, m, p, code):
    t = m.point(d["date"])
    if code not in m.index:
        raise ValueError("未找到股票代码")
    idx = m.index[code]
    mark = float(m.marks[t, idx])
    if not math.isfinite(mark) or mark <= 0:
        raise ValueError("账户日期前无有效报价")
    lot = int(m.lots[idx])
    reserved = sum(o.get("reserve", 0) for o in d["pending"] if o["status"] == "pending")
    available = max(0, d["cash"] - reserved)
    position = d["positions"].get(code, {})
    return dict(
        code=code,
        name=m.names.get(code),
        price=mark,
        lot=lot,
        available=round(available, 2),
        shares=position.get("shares", 0),
        quoted=bool(m.valid[t, idx]),
        reserved=round(reserved, 2),
    )


def manual_order(d, m, p, req, code):
    ticket = quote_ticket(d, m, p, code)
    if req.shares % ticket["lot"]:
        raise ValueError(f"请按每手 {ticket['lot']} 股的整数倍下单")
    if any(o["code"] == code for o in d["pending"]):
        raise ValueError("该标的已有委托，请先撤单")
    if req.side == "sell" and ticket["shares"] < req.shares:
        raise ValueError("可卖持仓不足")
    if req.kind != "market" and not req.price_limit:
        raise ValueError("限价和触发委托需填写价格")
    if req.kind == "market" and req.price_limit is not None:
        raise ValueError("市价单不设置价格")
    reserved = 0
    if req.side == "buy":
        if not ticket["quoted"]:
            raise ValueError("当日无有效报价")
        if not ticket["shares"] and len(d["positions"]) >= p.slots:
            raise ValueError("持仓已满")
        reference = (
            req.price_limit if req.kind == "limit" else (req.price_limit or ticket["price"]) * (1 + p.slip / 10000)
        )
        reserved = round(reserve(reference, req.shares, p), 2)
        if reserved > ticket["available"] and (d.get("standalone") or req.kind != "market"):
            raise ValueError("可用现金不足，请减少数量或撤销其他买单")
        reserved = min(reserved, ticket["available"])
    return dict(
        side=req.side,
        code=code,
        shares=req.shares,
        signal=d["date"],
        status="pending",
        kind=req.kind,
        price_limit=req.price_limit,
        reserve=reserved,
    )
