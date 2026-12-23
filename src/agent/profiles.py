"""Local provider profiles. Only public metadata is exposed by the API."""

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import uuid

lock = threading.RLock()
KEYCHAIN = sys.platform == "darwin"
SERVICE = "AlphaLens.LLM"


def _lookup(uid, remove=False):
    if not KEYCHAIN or not re.fullmatch("[0-9a-f]{32}", uid):
        return ""
    op = "delete" if remove else "find"
    args = ["/usr/bin/security", op + "-generic-password", "-s", SERVICE, "-a", uid]
    if not remove:
        args.append("-w")
    proc = subprocess.run(args, capture_output=True, timeout=20)
    if remove and proc.returncode not in (0, 44):
        raise ValueError("钥匙串未允许删除，配置已保留")
    return proc.stdout.decode().strip() if not proc.returncode else ""


def _seal(uid, key):
    if not KEYCHAIN:
        return {"api_key": key}
    if not re.fullmatch(r"[A-Za-z0-9._~+/=:-]{1,1000}", key):
        raise ValueError("密钥包含不支持的字符")
    # Pass no secrets via argv, the terminal, or a shell.
    line = f"add-generic-password -a {uid} -s {SERVICE} -w {key}\n"
    subprocess.run(["/usr/bin/security", "-i"], input=line.encode(), capture_output=True, timeout=30)
    if _lookup(uid) != key:
        raise ValueError("无法保存到钥匙串，请检查系统授权")
    return {"keychain": True}


def read(path):
    if not path.exists():
        return {"active": "", "profiles": []}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if "profiles" in raw:
        return raw
    if raw.get("api_key"):
        return {"active": "legacy", "profiles": [dict(raw, id="legacy", label="原有配置")]}
    return {"active": "", "profiles": []}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8", prefix=".llm-") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(f.name, path)


def active(path):
    with lock:
        data = read(path)
        for row in data["profiles"]:
            if row["id"] == data["active"]:
                return dict(
                    base_url=row["base_url"],
                    model=row["model"],
                    profile=row["id"],
                    api_key=_lookup(row["id"]) if row.get("keychain") else row["api_key"],
                )
    return {}


def public(path):
    with lock:
        data = read(path)
        return [
            dict(
                id=row["id"],
                label=row["label"],
                model=row["model"],
                base_url=row["base_url"],
                storage="钥匙串" if row.get("keychain") else "本地文件",
            )
            for row in data["profiles"]
        ]


def add(path, cfg):
    with lock:
        data = read(path)
        uid = uuid.uuid4().hex
        entry = dict(
            id=uid, label=cfg.get("label") or cfg["model"], model=cfg["model"], base_url=cfg["base_url"].rstrip("/")
        )
        entry.update(_seal(uid, cfg["api_key"]))
        data["profiles"].append(entry)
        data["active"] = uid
        try:
            write(path, data)
        except Exception:
            if entry.get("keychain"):
                _lookup(uid, True)
            raise


def choose(path, uid="", remove=False):
    with lock:
        data = read(path)
        if uid:
            row = next((x for x in data["profiles"] if x["id"] == uid), None)
            if row is None:
                raise ValueError("未找到配置，请刷新")
            if remove:
                if row.get("keychain"):
                    _lookup(uid, True)
                data["profiles"].remove(row)
                uid = "" if uid == data["active"] else data["active"]
            elif row.get("keychain") and not _lookup(uid):
                raise ValueError("密钥不可用，请检查钥匙串")
        data["active"] = uid
        write(path, data)
