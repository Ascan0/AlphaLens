"""Daily OHLC for mainland and Hong Kong equities. Cache one compressed history per ticker."""

import gzip
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO
from threading import Event

import pandas as pd
import requests

from .providers import FeedError

QUOTES = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
HKEX = "https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx"


def request_days(symbol, end, count):
    response = requests.get(QUOTES, params={"param": f"{symbol},day,,{end},{count},"}, timeout=15)
    if response.status_code in (403, 429):
        raise FeedError("行情源限制访问，已暂停同步。稍后重试可复用已下载的日线")
    response.raise_for_status()
    data = response.json()["data"][symbol]
    bars = data["day"]
    if not isinstance(bars, list) or any(len(row) < 6 for row in bars):
        raise ValueError("日线字段有误")
    quote = data.get("qt", {}).get(symbol, [])
    snap = {}
    if len(quote) > 45 and quote[2] == symbol[2:]:
        day = str(quote[30]).replace("/", "")[:8]
        if day == end.replace("-", ""):
            snap = dict(date=end, name=quote[1], close=quote[3], pe=quote[39], cap=quote[45])
    return bars, snap


def cached(path, symbol, dates):
    end = dates[-1]
    saved = {}
    if path.is_file():
        try:
            saved = json.loads(gzip.decompress(path.read_bytes()))
        except (OSError, EOFError, ValueError):
            saved = {}
    covered = saved.get("start", "9999") <= dates[0]
    if covered and saved["end"] == end and saved["bars"] and saved["bars"][-1][0] == end:
        return saved
    count = len(dates)
    if covered and saved["end"] in dates:
        count = min(count, len(dates) - dates.index(saved["end"]) + 5)
    time.sleep(0.32)
    bars, snap = request_days(symbol, end, count)
    bars = [r for r in bars if dates[0] <= r[0] <= end]
    if not bars:
        raise ValueError("没有对应日期的行情")
    old = saved.get("bars", [])
    if old and bars[-1][0] < old[-1][0]:
        raise ValueError("行情落后于缓存")
    rows = {r[0]: r for r in old if dates[0] <= r[0] <= end}
    rows.update({r[0]: [*r[:6], r[7] if len(r) > 7 else None] for r in bars})
    values = saved.get("snapshots", {})
    if snap:
        values[end] = snap
    result = dict(
        start=dates[0],
        end=end,
        bars=[rows[d] for d in sorted(rows)[-500:]],
        snapshots={d: v for d, v in values.items() if d >= dates[0]},
    )
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(result, ensure_ascii=False).encode(), compresslevel=3))
    tmp.replace(path)
    return result


def hk_equities(raw):
    records = pd.read_excel(BytesIO(raw), header=2, dtype=str)
    df = records.loc[records.Category.eq("Equity") & records["Trading Currency"].eq("HKD")].copy()
    df["code"] = "hk" + df["Stock Code"].str.zfill(5)
    df["lot"] = df["Board Lot"].str.replace(",", "", regex=False).astype(int)
    if not df.code.str.fullmatch(r"hk\d{5}").all() or df.lot.min() < 1:
        raise FeedError("港股代码或每手股数无效")
    return df.rename(columns={"Name of Securities": "name"})[["code", "name", "lot"]]


def universe(cache, pool, end):
    if pool == "cn":
        path = cache / f"spot-{end}.csv"
        if path.exists():
            df = pd.read_csv(path, dtype=str)
        else:
            import akshare as ak

            df = ak.stock_zh_a_spot_tx()
        df = df[df.code.str.fullmatch(r"(?:sh(?:60|68)|sz(?:00|30)|bj92)\d{4}")].copy()
        if len(df) < 5000 or not {"sh", "sz", "bj"}.issubset(set(df.code.str[:2])):
            raise FeedError("腾讯沪深京股票名单不完整")
        df["lot"] = 100
    else:
        response = requests.get(HKEX, timeout=30)
        response.raise_for_status()
        df = hk_equities(response.content)
        if len(df) < 2400:
            raise FeedError("港交所证券名单不完整")
    if df.code.duplicated().any():
        raise FeedError("股票名单存在重复代码")
    return df[["code", "name", "lot"]]


def hk_schedule(now, notes):
    cutoff = (now.date() - timedelta(days=int(now.hour < 17))).isoformat()
    bars, _ = request_days("hkHSI", cutoff, 500)
    dates = [r[0] for r in bars if r[0] <= cutoff]
    if len(dates) < 480 or dates != sorted(set(dates)):
        raise FeedError("港股交易日期不完整")
    notes["calendar"] = "腾讯 · 恒生指数交易日"
    return dates[-480:]


def collect(cache, symbols, dates, progress):
    root = cache / "wide"
    root.mkdir(exist_ok=True)

    limited = Event()

    def fetch(symbol):
        if limited.is_set():
            return False
        try:
            cached(root / (symbol + ".gz"), symbol, dates)
            return True
        except FeedError:
            limited.set()
            raise
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError):
            return False

    errors = 0
    with ThreadPoolExecutor(5) as workers:
        for i in range(0, len(symbols), 50):
            batch = symbols[i : i + 50]
            errors += list(workers.map(fetch, batch)).count(False)
            progress(f"已检查 {i + len(batch)} / {len(symbols)} 只 · 请求失败 {errors} 只")
            if errors > max(25, (i + len(batch)) * 0.08):
                raise FeedError("行情接口异常，保留已缓存数据，请稍后重试")
    return errors


def bar_frame(symbol, record, sessions):
    # Tencent returns lots for most mainland boards but shares for STAR and HK.
    multiplier = 1 if symbol.startswith(("sh688", "sh689", "hk")) else 100
    rows = []
    for day, op, close, hi, lo, vol, turn in record["bars"]:
        if day not in sessions:
            continue
        try:
            op, close, hi, lo, vol = map(float, (op, close, hi, lo, vol))
        except (ValueError, TypeError):
            continue
        if not (0 < lo <= op <= hi and lo <= close <= hi and vol > 0):
            continue
        snap = record["snapshots"].get(day)
        try:
            if not snap or abs(float(snap["close"]) - close) > 0.0001:
                snap = {}
        except (ValueError, TypeError, KeyError):
            snap = {}
        rows.append((day, symbol[2:], op, close, hi, lo, vol * multiplier, turn, snap.get("pe"), snap.get("cap")))
    return rows


def build(cache, pool, dates, progress, notes):
    progress("读取港交所港元股票名单和每手股数" if pool == "hk" else "读取沪深京 A 股名单")
    df = universe(cache, pool, dates[-1])
    symbols = df.code.tolist()
    errors = collect(cache, symbols, dates, progress)
    sessions = set(dates)
    progress("校验成交、日期和估值")
    names = {}
    lots = {}
    pieces = []
    rows = []
    for symbol, name, lot in df.itertuples(index=False, name=None):
        path = cache / "wide" / (symbol + ".gz")
        if not path.exists():
            continue
        try:
            record = json.loads(gzip.decompress(path.read_bytes()))
        except (OSError, EOFError, ValueError):
            continue
        code = symbol[2:]
        prices = bar_frame(symbol, record, sessions)
        if not prices:
            continue
        names[code] = record["snapshots"].get(dates[-1], {}).get("name") or name
        lots[code] = int(lot)
        rows.extend(prices)
        if len(rows) > 40000:
            pieces.append(pd.DataFrame.from_records(rows))
            rows = []
    if rows:
        pieces.append(pd.DataFrame.from_records(rows))
    if not pieces:
        raise FeedError("未取得有效日线")
    frame = pd.concat(pieces, ignore_index=True)
    frame.columns = ["date", "code", "open", "close", "high", "low", "volume", "turnover_rate", "pe", "cap"]
    daily = frame.groupby("date").size().reindex(dates, fill_value=0)
    if daily.iloc[-1] < len(symbols) * (0.6 if pool == "hk" else 0.9) or daily.min() < daily.median() * 0.55:
        raise FeedError("行情覆盖过低，请稍后重试，原库未更改")
    notes.update(
        universe=len(symbols),
        prices="腾讯",
        currency="HKD" if pool == "hk" else "CNY",
        listing="港交所" if pool == "hk" else "AKShare · 腾讯",
        failed=errors,
    )
    missing = len(symbols) - int(daily.iloc[-1])
    if missing:
        notes["warnings"].append(f"名单中 {missing} 只没有最新有效成交，已排除。可能停牌、尚未上市、无成交或行情缺失。")
    if errors:
        notes["warnings"].append(f"{errors} 只请求失败，可稍后重试。")
    return frame, names, lots
