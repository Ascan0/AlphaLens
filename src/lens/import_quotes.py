"""Import an independent local price snapshot without modifying upstream databases."""

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from .market import BASE, OPTIONAL, validate


def save(df, path):
    df = validate(df)
    if len(df.date.unique()) < 2:
        raise ValueError("至少需要两个交易日")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with closing(sqlite3.connect(path)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='lens_import'").fetchone():
                raise ValueError("禁止覆盖非本工具生成的数据库")
    with TemporaryDirectory(dir=path.parent) as d:
        tmp = Path(d) / "new.db"
        with closing(sqlite3.connect(tmp)) as db:
            df[["code", "date", *BASE, *[k for k in OPTIONAL if k in df]]].to_sql("stock_analysis", db, index=False)
            db.executescript(
                "CREATE UNIQUE INDEX quote_day ON stock_analysis(date,code); CREATE TABLE lens_import(version integer);"
            )
        tmp.replace(path)


def main():
    parser = argparse.ArgumentParser(description="导入完整日线快照。无 CSV 时从 ALPHALENS_URL 获取 JSON。")
    parser.add_argument("csv", nargs="?")
    args = parser.parse_args()
    if args.csv:
        df = pd.read_csv(args.csv, dtype={"code": str})
    else:
        import requests

        url = os.environ["ALPHALENS_URL"]
        if not url.startswith(("https://", "http://127.0.0.1:")):
            parser.error("请使用 HTTPS 或本机 API")
        token = os.getenv("ALPHALENS_TOKEN")
        r = requests.get(
            url, timeout=60, headers={"Authorization": "Bearer " + token} if token else {}, allow_redirects=False
        )
        r.raise_for_status()
        payload = r.json()
        df = pd.DataFrame(payload["data"] if isinstance(payload, dict) else payload)
    save(df, Path(os.environ["ALPHALENS_DB"]))
    print(f"已导入 {len(df)} 行，覆盖 {df.code.nunique()} 只股票")


if __name__ == "__main__":
    main()
