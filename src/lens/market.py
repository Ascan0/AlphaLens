"""One immutable daily panel per data revision. Rows are sessions, columns are securities."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

BASE = ["open", "high", "low", "close", "volume"]
OPTIONAL = ["pe", "cap", "roe", "turnover_rate", "rsi", "limit_up", "limit_down"]


def sample():
    rng = np.random.default_rng(512)
    dates = pd.bdate_range("2024-01-02", periods=560).strftime("%Y-%m-%d")
    n = 96
    size = (len(dates), n)
    r = rng.normal(0.00025, 0.013, size) + rng.normal(0, 0.004, (len(dates), 1))
    close = (np.exp(r.cumsum(0)) * rng.uniform(6, 65, n)).round(2)
    op = (close * np.exp(-0.7 * r + rng.normal(0, 0.003, size))).round(2)
    volume = rng.lognormal(14, 0.4, size)
    for i in range(0, len(dates), 4):
        volume[i : i + 4, rng.choice(n, 30, replace=False)] *= 2.5
    fields = dict(
        close=close,
        open=op,
        low=np.minimum(op, close) * 0.993,
        high=np.maximum(op, close) * 1.007,
        volume=volume,
        pe=close * 0.55,
        cap=close * 8,
        roe=rng.uniform(5, 24, size),
        turnover_rate=volume / 1e6,
        rsi=np.clip(50 + r * 500, 0, 100),
    )
    return pd.DataFrame(
        {
            "date": np.repeat(dates, n),
            "code": np.tile([f"D{i:03}" for i in range(1, n + 1)], len(dates)),
            **{k: v.flatten() for k, v in fields.items()},
        }
    )


def validate(df):
    if df.empty or not {"date", "code", *BASE}.issubset(df.columns):
        raise ValueError("行情需要 date,code,open,high,low,close,volume")
    df = df.copy()
    df["date"] = pd.to_datetime(df.date, format="%Y-%m-%d", errors="raise").dt.strftime("%Y-%m-%d")
    if (
        not df.code.astype("string").str.fullmatch(r"[A-Za-z0-9.]{1,16}").fillna(False).all()
        or df.date.isna().any()
        or df.duplicated(["date", "code"]).any()
    ):
        raise ValueError("行情代码或日期非法，或同日记录重复")
    df.code = df.code.astype(str)
    for c in BASE + OPTIONAL:
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce").replace([np.inf, -np.inf], np.nan)
    return df


class Market:
    def __init__(self, df, source):
        df = validate(df).set_index(["date", "code"]).sort_index()
        self.source = source
        self.names = {}
        self.info = None
        self.dates = sorted(df.index.unique(level="date"))
        self.codes = sorted(df.index.unique(level="code"))
        self.data = {k: df[k].unstack().to_numpy(dtype=float) for k in BASE + OPTIONAL if k in df}
        a = self.data
        self.valid = (
            (a["low"] > 0)
            & (a["high"] >= np.maximum(a["open"], a["close"]))
            & (a["low"] <= np.minimum(a["open"], a["close"]))
            & (a["volume"] > 0)
        )
        self.prices = np.where(self.valid, a["close"], np.nan)
        self.marks = pd.DataFrame(self.prices).ffill().to_numpy()
        self.index = {c: i for i, c in enumerate(self.codes)}
        self.sid = hashlib.sha256(pd.util.hash_pandas_object(df, index=True).values.tobytes()).hexdigest()[:16]
        if len(self.dates) < 2:
            raise ValueError("至少需要两个交易日")

    def point(self, date):
        if date not in self.dates:
            raise ValueError("行情中没有交易日 " + str(date))
        return self.dates.index(date)

    def at(self, t):
        if t < 0 or t >= len(self.dates):
            raise ValueError("观察日期超出已加载范围")
        return self.dates[t]

    def window(self, t, n):
        return self.prices[t + 1 - n : t + 1]


@lru_cache(maxsize=2)
def _read(path, version, source="local"):
    if not path:
        return Market(sample(), "demo")
    with closing(sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)) as db:
        cols = {r[1] for r in db.execute("pragma table_info(stock_analysis)")}
        if not {"date", "code", *BASE}.issubset(cols):
            raise ValueError("缺少日线表 stock_analysis 或必要字段")
        chosen = ",".join(k for k in ["date", "code", *BASE, *OPTIONAL] if k in cols)
        df = pd.read_sql(
            f"SELECT {chosen} FROM stock_analysis WHERE date IN (SELECT DISTINCT date FROM stock_analysis ORDER BY date DESC LIMIT 1500)",
            db,
        )
        result = Market(df, source)
        if source != "local":
            result.names = dict(db.execute("SELECT code,name FROM symbols"))
            result.info = json.loads(db.execute("SELECT body FROM feed_info").fetchone()[0])
        return result


def market(source, path):
    if source == "demo":
        return _read("", 0)
    if source != "local":
        from .feed_sync import database

        file = database(source)
    else:
        file = Path(os.getenv("ALPHALENS_DB") or path).resolve()
    if not file.is_file():
        raise ValueError("未找到本地行情，请先导入或选择合成演示")
    wal = Path(str(file) + "-wal")
    return _read(str(file), (file.stat().st_mtime_ns, wal.stat().st_mtime_ns if wal.exists() else 0), source)
