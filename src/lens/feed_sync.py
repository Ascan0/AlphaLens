"""Daily data maintenance in a separate process. Stored prices are unadjusted."""

import argparse
import json
import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import broad
from .providers import FeedError, bao, from_bao, from_tx, members, standardize, token, ts_request, tx_history

ROOT = Path(__file__).resolve().parents[2]
LABELS = {
    "cn": "全部 A 股 · 沪深京",
    "hk": "港股 · 港元",
    "hs300": "沪深 300",
    "ashare": "沪深 A 股",
    "tushare": "Tushare 沪深 A 股",
}


def folder():
    return Path(os.environ.get("ALPHALENS_FEED_DIR") or ROOT / "data" / "alphalens-cache").resolve()


def database(pool):
    if pool not in LABELS:
        raise FeedError("未知股票池")
    return folder() / (pool + ".db")


def summary(pool):
    path = database(pool)
    if not path.is_file():
        return None
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            return json.loads(db.execute("select body from feed_info").fetchone()[0])
    except (sqlite3.Error, TypeError, ValueError):
        return None


def csv(frame, path):
    tmp = path.with_suffix(".new")
    frame.to_csv(tmp, index=False)
    tmp.replace(path)


def schedule(cache, now, notes):
    # Use closed sessions only. Never infer a holiday from an empty market response.
    end = now.date() - timedelta(days=int(now.hour < 17))
    first = f"{(end - timedelta(days=700)).year}-01-01"
    try:
        calendar = bao(cache, first, end.isoformat())
        if calendar.empty or calendar.calendar_date.max() < end.isoformat():
            raise FeedError("交易日历尚未覆盖截止日期")
        days = calendar.loc[calendar.is_trading_day.astype(str) == "1", "calendar_date"].tolist()
        notes["calendar"] = "BaoStock"
    except (FeedError, KeyError, ValueError):
        import akshare as ak

        other = ak.calendar_trade_date_hist_sina().trade_date.astype(str)
        if other.max() < end.isoformat():
            raise FeedError("交易日历暂未更新，保留上次数据") from None
        days = other[other.between(first, end.isoformat())].tolist()
        notes["calendar"] = "AKShare · 新浪"
        notes["warnings"].append("BaoStock 日历不可用，已改用新浪交易日历")
    if len(days) < 300 or days != sorted(set(days)):
        raise FeedError("交易日历不完整")
    return days[-480:]


def history(cache, code, start, end):
    path = cache / (code + ".csv")
    prev = pd.read_csv(path) if path.exists() else pd.DataFrame()
    if not prev.empty and prev.date.max() >= end:
        return from_tx(prev[prev.date.between(start, end)], code)
    since = start if prev.empty else max(start, str(prev.date.max()))
    for attempt in range(2):
        try:
            time.sleep(0.35 + attempt)
            add = tx_history(code, since, end)
            if add.empty:
                raise FeedError("无行情")
            add["date"] = add.date.astype(str)
            raw = pd.concat([prev, add], ignore_index=True).drop_duplicates("date", keep="last").sort_values("date")
            frame = from_tx(raw[raw.date.between(start, end)], code)
            csv(raw, path)
            return frame
        except Exception:
            if attempt:
                if not prev.empty:
                    return from_tx(prev[prev.date.between(start, end)], code)
                raise FeedError("个股日线获取失败 " + code) from None


def supplement(frame, daily, day):
    # Point-in-time join, never carry a current valuation back to earlier bars.
    daily = daily.copy()
    daily["code"] = daily.code.str[-6:]
    if daily.code.duplicated().any():
        raise FeedError("补充数据有重复标的")
    daily = daily.set_index("code")
    where = frame.date.eq(day)
    rows = frame.loc[where]
    close = pd.to_numeric(rows.code.map(daily.close), errors="coerce")
    valid = np.isclose(close, rows.close, rtol=0, atol=0.0001)
    idx = rows.index[valid]
    for col in ["pe", "cap"]:
        if col in daily:
            values = pd.to_numeric(frame.loc[idx, "code"].map(daily[col]), errors="coerce").dropna()
            if not values.empty:
                frame.loc[values.index, col] = values
    return int(valid.sum())


def constituents(cache, dates, now, progress, notes):
    end = dates[-1]
    path = cache / "hs300.csv"
    stamp = cache / "hs300.day"
    if not (path.is_file() and stamp.is_file() and stamp.read_text().strip() == end):
        names, asof = members()
        if asof > end:
            raise FeedError("名单晚于已收盘行情，请在北京时间 17 点后再试")
        csv(names, path)
        stamp.write_text(asof)
    names = pd.read_csv(path, dtype=str)
    if len(names) != 300 or not names.code.str.fullmatch(r"[036]\d{5}").all() or names.code.nunique() != 300:
        raise FeedError("成分股名单校验失败")
    pieces = []
    with ThreadPoolExecutor(2) as pool:
        for i, v in enumerate(pool.map(lambda c: history(cache, c, dates[0], end), names.code), 1):
            pieces.append(v)
            if i % 10 == 0:
                progress(f"已检查 {i} / 300 只股票")
    frame = pd.concat(pieces, ignore_index=True)
    frame = frame[frame.date.isin(dates)].copy()
    if frame[frame.date == end].code.nunique() < 285:
        raise FeedError("最新交易日行情覆盖不足 95%，保留旧库")
    if frame[frame.date == end].code.nunique() < 300:
        notes["warnings"].append("部分成分股无当日日线，可能停牌或数据延迟，不参与当日筛选")
    notes["constituents"] = stamp.read_text().strip()
    notes["prices"] = "AKShare · 腾讯"
    spot = cache / ("spot-" + end + ".csv")
    if end == now.date().isoformat() and not spot.exists():
        try:
            import akshare as ak

            raw = ak.stock_zh_a_spot_tx()
            if len(raw) >= 3000 and {"code", "zxj", "pe_ttm", "zsz"}.issubset(raw):
                csv(raw, spot)
        except Exception:
            notes["warnings"].append("腾讯估值暂不可用")
    for path in sorted(cache.glob("spot-????-??-??.csv")):
        d = path.stem[5:]
        if d not in dates:
            continue
        df = pd.read_csv(path, dtype=str).rename(columns={"zxj": "close", "pe_ttm": "pe", "zsz": "cap"})
        count = supplement(frame, df, d)
        if d == end:
            notes["spot_matches"] = count
    progress("交叉核对 BaoStock 收盘价")
    for old in sorted(cache.glob("bao-????-??-??.csv")):
        day = old.stem[4:]
        if day in dates and day != end:
            supplement(frame, from_bao(pd.read_csv(old, dtype=str), day), day)
    try:
        raw = bao(cache, end, end)
        extra = from_bao(raw, end)
        notes["bao_matches"] = supplement(frame, extra, end)
        if notes["bao_matches"] < len(frame[frame.date == end]):
            notes["warnings"].append("部分代码或收盘价无法对齐，已跳过对应补充数据")
    except (FeedError, ValueError, KeyError):
        notes["warnings"].append("BaoStock 当日日线暂不可用，保留腾讯日线与已核对的估值")
    return frame, dict(zip(names.code, names.name, strict=True))


def whole_market(cache, dates, pool, progress, notes):
    # Download a date at a time so newly listed and delisted tickers remain in the frame.
    frames = []
    key = token() if pool == "tushare" else None
    notes["prices"] = "Tushare" if key else "BaoStock"
    for i, d in enumerate(reversed(dates), 1):
        progress(f"第 {i} / {len(dates)} 个交易日 · {d}")
        if key:
            dest = cache / ("tushare-" + d + ".csv")
            if dest.is_file():
                df = pd.read_csv(dest, dtype={"code": str})
            else:
                time.sleep(1.3)
                df = ts_request(key, d)
                csv(df, dest)
        else:
            df = from_bao(bao(cache, d, d), d)
        if len(df) < 3500 or not df.date.eq(d).all():
            raise FeedError("市场截面数据不足，请稍后重试")
        frames.append(df)
    return pd.concat(frames, ignore_index=True), {}


def publish(pool, frame, names, notes, lots=None):
    frame = standardize(frame, pool)
    if pool == "hk" and (not lots or any(lots.get(c, 0) <= 0 for c in frame.code.unique())):
        raise FeedError("缺少港股每手股数，保留旧库")
    path = database(pool)
    old = summary(pool)
    if path.exists() and not old:
        raise FeedError("同名文件不属于行情工具")
    end = frame.date.max()
    if old and old["end"] == end and old["latest"] > int((frame.date == end).sum()):
        raise FeedError("最新交易日覆盖率下降，保留上次数据")
    if old and old["end"] > end:
        raise FeedError("新行情早于现有行情")
    recent = frame[frame.date == end]
    coverage = {k: int(recent[k].notna().sum()) for k in ["pe", "turnover_rate", "cap"] if k in frame}
    notes.update(
        start=frame.date.min(),
        end=end,
        pool=pool,
        rows=len(frame),
        days=frame.date.nunique(),
        latest=len(recent),
        codes=frame.code.nunique(),
        coverage=coverage,
        updated=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
    )
    with TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp) / "feed.db"
        with closing(sqlite3.connect(stage)) as db, db:
            frame.to_sql("stock_analysis", db, index=False, chunksize=10000)
            db.execute("CREATE UNIQUE INDEX quote_day ON stock_analysis(date,code)")
            db.execute("CREATE TABLE feed_info(body text)")
            db.execute("INSERT INTO feed_info VALUES(?)", (json.dumps(notes, ensure_ascii=False),))
            db.execute("CREATE TABLE symbols(code text primary key,name text)")
            db.executemany("INSERT INTO symbols VALUES(?,?)", names.items())
            if lots is not None:
                db.execute("CREATE TABLE board_lots(code text primary key, lot integer not null check(lot>0))")
                db.executemany("INSERT INTO board_lots VALUES(?,?)", lots.items())
        stage.replace(path)
    return notes


def sync(pool, days, progress=print):
    cache = folder()
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    notes = {"warnings": []}
    progress("读取交易日历")

    lots = None
    dates = broad.hk_schedule(now, notes) if pool == "hk" else schedule(cache, now, notes)
    if pool in ("cn", "hk"):
        frame, names, lots = broad.build(cache, pool, dates[-days:], progress, notes)
    elif pool == "hs300":
        frame, names = constituents(cache, dates, now, progress, notes)
    else:
        frame, names = whole_market(cache, dates[-days:], pool, progress, notes)
    if frame.date.nunique() < (len(dates) if pool == "hs300" else min(len(dates), days)):
        raise FeedError("交易日期不连续，保留旧版快照")
    progress("校验数据并写入本地")
    return publish(pool, frame, names, notes, lots)


def main():
    import fcntl

    parser = argparse.ArgumentParser(description="AlphaLens 日线同步")
    parser.add_argument("--pool", choices=LABELS, default="hs300")
    parser.add_argument("--days", type=int, choices=range(60, 481), metavar="60-480", default=320)
    args = parser.parse_args()
    cache = folder()
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (cache / "sync.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("已有任务正在同步") from None
        try:
            result = sync(args.pool, args.days, lambda msg: print("PROGRESS " + msg, flush=True))
            print("SUCCESS " + json.dumps(result, ensure_ascii=False))
        except FeedError as exc:
            raise SystemExit("ERROR " + str(exc)) from None
        except Exception as exc:
            raise SystemExit("ERROR 同步失败，保留原行情。请检查网络或接口格式。" + type(exc).__name__) from None


if __name__ == "__main__":
    main()
