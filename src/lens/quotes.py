"""Explicitly subscribed quotes only. No backfill into the daily research panel."""

import re
from datetime import datetime
from math import isfinite
from zoneinfo import ZoneInfo

import requests

ZONE = ZoneInfo("Asia/Shanghai")


def symbol(code):
    code = code.lower().strip()
    for prefix, pattern in (
        ("sh", "6[0-9]{5}"),
        ("sz", "[03][0-9]{5}"),
        ("bj", "(?:[48][0-9]|92)[0-9]{4}"),
        ("hk", "[0-9]{5}"),
    ):
        if re.fullmatch(f"(?:{prefix})?{pattern}", code):
            return prefix + code.removeprefix(prefix)
    raise ValueError("请输入六位 A 股或五位港股代码")


def session(code, now):
    if now.weekday() >= 5:
        return 0
    hk = code.startswith("hk")
    m = now.hour * 60 + now.minute
    if 570 <= m < (720 if hk else 690):
        return 1
    if 780 <= m < (960 if hk else 900):
        return 2
    return 0


def fetch(codes):
    res = requests.get("https://qt.gtimg.cn/q=" + ",".join(sorted(codes)), timeout=(3, 5), allow_redirects=False)
    res.raise_for_status()
    out = {}
    for code, body in re.findall(r'v_([a-z]{2}[0-9]+)="([^"]+)"', res.content.decode("gb18030", "replace")):
        if code not in codes:
            continue
        fields = body.split("~")
        try:
            price, prior = map(float, fields[3:5])
            if fields[2] != code[2:] or not (0 < price < 1e9 and 0 < prior < 1e9):
                continue
            stamp = datetime.strptime(re.sub("[^0-9]", "", fields[30]), "%Y%m%d%H%M%S").replace(tzinfo=ZONE)
            change = 100 * (price / prior - 1)
            if isfinite(change):
                out[code] = dict(price=price, change=change, time=stamp.isoformat(), name=fields[1][:32])
        except (IndexError, ValueError):
            continue
    return out


def view(rule, now):
    q = rule.get("quote")
    code = rule["symbol"]
    at = datetime.fromisoformat(q["time"]) if q else None
    lag = int((now - at).total_seconds()) if at else None
    if not rule["active"]:
        status = "已暂停"
    elif rule.get("error"):
        status = "报价时间倒退，保留上次报价" if rule["error"] == "out_of_order" else "取价失败"
    elif not session(code, now):
        status = "非连续交易时段"
    elif not q:
        status = "等待报价"
    elif (
        at > now
        or (now - at).total_seconds() > 90
        or now.date() != at.date()
        or session(code, at) != session(code, now)
    ):
        status = "报价延迟或时间异常"
    else:
        status = "监控中"
    return dict(rule, status=status, lag=lag)


def update(rule, q, now):
    previous = rule.get("quote")
    if not q or (previous and previous["time"] > q["time"] and previous["time"] <= now.isoformat()):
        rule["error"] = "out_of_order" if q else "unavailable"
        return
    rule.update(quote=q, error=False)
    if view(rule, now)["status"] != "监控中":
        return
    value = round(q[rule["metric"]], 8)
    hit = value >= rule["threshold"] if rule["op"] == "gte" else value <= rule["threshold"]
    day = q["time"][:10]
    if hit and (not rule.get("hit") or day != rule.get("day")):
        rule["alerts"] = [dict(time=q["time"], value=value, price=q["price"]), *rule["alerts"]][:20]
    rule.update(hit=hit, day=day)
