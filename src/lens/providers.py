"""Read-only A-share clients. Unadjusted OHLC, volume in shares and turnover in percentage points."""

import getpass
import os
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd
import requests

from .market import BASE, validate


class FeedError(ValueError):
    """Only controlled messages are suitable for the browser."""


def standardize(df, pool=None):
    df = validate(df)
    pattern = r"(?:60[0135]|68[89]|00[0123]|30[0-9])\d{3}"
    if pool == "cn":
        pattern += r"|92\d{4}"
    elif pool == "hk":
        pattern = r"\d{5}"
    if not df.code.str.fullmatch(pattern).all():
        raise FeedError("存在不属于当前市场的代码")
    ok = (
        (df.low > 0)
        & (df.high >= df[["open", "close"]].max(axis=1))
        & (df.low <= df[["open", "close"]].min(axis=1))
        & (df.volume > 0)
    )
    if not ok.all() or df[BASE].isna().any().any():
        raise FeedError("日线中存在不完整价格、成交量或无效高低价")
    return df.sort_values(["date", "code"]).reset_index(drop=True)


def members():
    import akshare as ak

    raw = ak.index_stock_cons_csindex(symbol="000300")
    names = raw.rename(columns={"成分券代码": "code", "成分券名称": "name"})[["code", "name"]].copy()
    names["code"] = names.code.astype(str).str.zfill(6)
    if names.code.nunique() != 300 or len(names) != 300 or not names.code.str.fullmatch(r"[036]\d{5}").all():
        raise FeedError("沪深 300 成分名单不完整")
    return names, str(raw.iloc[0]["日期"])[:10]


def tx_history(code, start, end):
    import akshare as ak

    if not re.fullmatch(r"[036]\d{5}", code):
        raise FeedError("无效代码")
    symbol = ("sh" if code.startswith("6") else "sz") + code
    return ak.stock_zh_a_hist_tx(
        symbol=symbol, start_date=start.replace("-", ""), end_date=end.replace("-", ""), adjust=""
    )


def from_tx(raw, code):
    df = raw.copy()
    df["code"] = code
    df["turnover_rate"] = pd.to_numeric(df.turnover, errors="coerce") * 100
    return standardize(df[["date", "code", *BASE, "turnover_rate"]])


def from_bao(raw, day):
    if raw.empty or not raw.date.eq(day).all() or not raw.adjustflag.astype(str).eq("3").all():
        raise FeedError("BaoStock 日期或复权口径不符")
    valid = raw.code.str.fullmatch(r"(sh\.(60[0135]|68[89])|sz\.(00[0123]|30[0-9]))\d{3}")
    df = raw[valid & raw.tradestatus.astype(str).eq("1")].copy()
    df["code"] = df.code.str[-6:]
    df = df.rename(columns={"turn": "turnover_rate", "peTTM": "pe"})
    return standardize(df[["date", "code", *BASE, "turnover_rate", "pe"]])


def bao_download(destination, start, end):
    """Isolate the vendor's global socket. A process deadline covers partial socket reads."""
    import socket

    import baostock as bs

    socket.setdefaulttimeout(22)
    if bs.login().error_code != "0":
        raise FeedError("BaoStock 登录失败")
    try:
        if start == end:
            result = bs.query_daily_history_k_AStock(end)
        else:
            result = bs.query_trade_dates(start_date=start, end_date=end)
        if result.error_code != "0":
            raise FeedError("BaoStock 暂不可用")
        df = result.get_data()
        if df.empty:
            raise FeedError("BaoStock 还未发布该日数据")
        df.to_csv(destination, index=False)
    finally:
        bs.logout()


def bao(cache, start, end):
    name = "bao-" + end if start == end else "calendar-" + start + "-" + end
    path = cache / (name + ".csv")
    if not path.is_file():
        tmp = path.with_suffix(".partial")
        tmp.unlink(missing_ok=True)
        try:
            result = subprocess.run(
                [sys.executable, "-m", "src.lens.providers", str(tmp), start, end],
                cwd=Path(__file__).resolve().parents[2],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=95,
                env={
                    k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "TMPDIR", "DYLD_LIBRARY_PATH")
                },
            )
        except subprocess.TimeoutExpired as exc:
            raise FeedError("BaoStock 请求超时") from exc
        if result.returncode or not tmp.exists():
            raise FeedError("BaoStock 暂无数据，请稍后重试")
        tmp.replace(path)
    return pd.read_csv(path, dtype=str)


SERVICE = "AlphaLens.Tushare"


def keychain():
    if sys.platform != "darwin":
        return ""
    result = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", SERVICE, "-a", getpass.getuser(), "-w"],
        capture_output=True,
        timeout=30,
    )
    return result.stdout.decode().strip() if result.returncode == 0 else ""


def token():
    key = os.environ.get("TUSHARE_TOKEN", "").strip() or keychain()
    if not key:
        raise FeedError("未配置 Tushare，请先运行项目中的 setup-tushare.command")
    return key


def ts_request(key, day):
    params = {
        "api_name": "daily",
        "token": key,
        "params": {"trade_date": day.replace("-", "")},
        "fields": "ts_code,trade_date,open,high,low,close,vol",
    }
    try:
        response = requests.post("https://api.tushare.pro", json=params, allow_redirects=False, timeout=(6, 25))
        if response.status_code != 200:
            raise FeedError("Tushare HTTP 请求失败")
        obj = response.json()
    except (requests.RequestException, ValueError):
        raise FeedError("Tushare 连接失败，请稍后重试") from None
    if obj.get("code") == 40203:
        raise FeedError("Tushare 日线权限不足（40203），请核对账户积分和接口权限")
    if obj.get("code") != 0:
        raise FeedError("Tushare 拒绝请求，请检查凭据、权限和请求频次")
    data = obj.get("data") or {}
    if not data.get("items") or len(data["items"]) >= 6000:
        raise FeedError("Tushare 数据为空或达到单次条数上限，未更新")
    return from_tushare(pd.DataFrame(data["items"], columns=data["fields"]), day)


def from_tushare(raw, day):
    valid = raw.ts_code.str.fullmatch(r"(?:(?:60[0135]|68[89])\d{3}\.SH|(?:00[0123]|30[0-9])\d{3}\.SZ)")
    df = raw[valid].copy()
    if not df.trade_date.eq(day.replace("-", "")).all():
        raise FeedError("Tushare 日期不匹配")
    df["date"] = day
    df["code"] = df.ts_code.str[:6]
    df["volume"] = pd.to_numeric(df.vol, errors="coerce") * 100
    return standardize(df[["date", "code", *BASE]])


def configure():
    if sys.platform != "darwin":
        raise FeedError("非 macOS 系统请在进程环境中配置 TUSHARE_TOKEN")
    key = getpass.getpass("输入新 Tushare Token（不回显）并回车：").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{32,128}", key) or not re.fullmatch(r"[\w.-]+", getpass.getuser()):
        raise FeedError("输入格式异常，未写入钥匙串")
    frame = ts_request(key, "2025-09-18")
    if len(frame) < 3000:
        raise FeedError("日线不完整，未写入")
    # 'security -i' reads its command from a private pipe, never from the process argument list.
    command = f"add-generic-password -U -a {getpass.getuser()} -s {SERVICE} -w {key}\n"
    subprocess.run(["/usr/bin/security", "-i"], input=command.encode(), capture_output=True, timeout=60)
    if keychain() != key:
        raise FeedError("钥匙串保存失败")
    print("Tushare 日线接口验证成功，已保存在 macOS 钥匙串。")


if __name__ == "__main__":
    if sys.argv[1:] == ["setup"]:
        try:
            configure()
        except FeedError as exc:
            raise SystemExit(str(exc)) from None
    else:
        bao_download(*sys.argv[1:])
