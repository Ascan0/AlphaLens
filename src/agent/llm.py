"""LLM 客户端: 调用任意 OpenAI 兼容端点 (chat completions)。

不引入额外依赖(用标准库 urllib), 支持 DeepSeek / 火山引擎 / OpenAI 等任意
OpenAI 兼容端点。配置优先级为本机设置、进程环境变量、项目根 .env。
界面保存的配置位于本地 data 目录，不跨项目读取。
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from . import profiles

logger = logging.getLogger(__name__)

# stock-analyzer 根目录 (src/agent/llm.py -> src/agent -> src -> <root>)
_SA_ROOT = Path(__file__).resolve().parent.parent.parent

SYSTEM_PROMPT = (
    "你是一名严谨的 A股 量化数据分析师。你能读懂 SQLite 里的股票日频行情与技术指标表, "
    "用自然语言回答用户关于行情、指标、选股、持仓的问题。"
    "回答问题必须基于查询到的真实数据, 给出中文结论; 不确定时说明你的推断和局限。"
)


def _parse_env(path: Path) -> dict[str, str]:
    """极简 .env 解析 (KEY=VALUE, 忽略空行/注释/引号)。"""
    env: dict[str, str] = {}
    if not path.exists():
        return env
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip().strip('"').strip("'")
    except Exception as e:  # pragma: no cover
        logger.warning("读取 %s 失败: %s", path, e)
    return env


# 运行时覆盖配置(设置 Tab 写入), 优先于 .env
_OVERRIDE_FILE = Path(os.getenv("ALPHALENS_SETTINGS", _SA_ROOT / "data" / "llm_settings.json"))
_pinned = ContextVar("llm_connection", default=None)


@contextmanager
def pin(cfg, before=None, usage=None):
    token = _pinned.set((cfg, before, usage))
    try:
        yield
    finally:
        _pinned.reset(token)


def save_override(cfg):
    profiles.add(_OVERRIDE_FILE, {k: (v or "").strip() for k, v in cfg.items()})


def clear_override():
    profiles.choose(_OVERRIDE_FILE)


def get_llm_config() -> dict[str, str]:
    """LLM 配置 (运行时覆盖 > 环境变量 > 项目根 .env)。"""
    env = _parse_env(_SA_ROOT / ".env")
    cfg = {
        "base_url": env.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        "api_key": env.get("LLM_API_KEY", ""),
        "model": env.get("LLM_MODEL", "gpt-4o-mini"),
    }
    # 环境变量可覆盖
    if os_env := __import__("os").environ:
        cfg["base_url"] = (os_env.get("LLM_BASE_URL") or cfg["base_url"]).rstrip("/")
        cfg["api_key"] = os_env.get("LLM_API_KEY") or cfg["api_key"]
        cfg["model"] = os_env.get("LLM_MODEL") or cfg["model"]
    override = profiles.active(_OVERRIDE_FILE)
    cfg["profile"] = "environment"
    cfg.update(override)
    return cfg


def require_llm_config() -> dict[str, str]:
    cfg = _pinned.get()[0] if _pinned.get() else get_llm_config()
    if not cfg["api_key"]:
        raise RuntimeError(
            "未找到 LLM_API_KEY: 请在项目根 .env (参考 .env.example) 里配置 LLM 凭证, 或用环境变量 LLM_API_KEY"
        )
    return cfg


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _post(url: str, payload: dict, api_key: str, timeout: float = 90.0) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"LLM 服务返回错误 HTTP {e.code}") from e


def payload_for(cfg, messages, temperature=0.1):
    body = {"model": cfg["model"], "messages": messages}
    if cfg["base_url"] in ("https://api.deepseek.com", "https://api.deepseek.com/v1"):
        body.update(thinking={"type": "disabled"}, max_tokens=2048)
    if not cfg["model"].lower().startswith(("gpt-5", "gpt-6", "o1", "o3", "o4", "claude-")):
        body["temperature"] = temperature
    if cfg["model"].startswith("claude-"):
        body["max_tokens"] = 2048
    return body


def chat_raw(
    messages: list[dict],
    temperature: float = 0.2,
    max_tokens: int | None = None,
) -> str:
    """发送对话, 返回纯文本内容。"""
    cfg = require_llm_config()
    pinned = _pinned.get()
    if pinned and pinned[1]:
        pinned[1]()
    payload = payload_for(cfg, messages, temperature)
    if max_tokens:
        payload["max_tokens"] = max_tokens
    data = _post(f"{cfg['base_url']}/chat/completions", payload, cfg["api_key"])
    if pinned and pinned[2]:
        pinned[2](data.get("usage") or {})
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as e:  # pragma: no cover
        raise RuntimeError("LLM 响应格式错误") from e


_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def chat_json(messages: list[dict], temperature: float = 0.1) -> dict:
    """发送对话并解析模型返回的 JSON 对象 (容忍 ```json 代码块包裹)。"""
    text = chat_raw(messages, temperature=temperature)
    text = text.strip()
    m = _JSON_BLOCK_RE.search(text)
    if m:
        text = m.group(1).strip()
    if text.startswith("{"):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
    # 尝试从文本里提取首个 {..} 平衡块
    start, depth = -1, 0
    for i, ch in enumerate(text):
        if ch == "{":
            depth, start = depth + 1, i if start < 0 else start
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    return json.loads(text[start : i + 1])
                except json.JSONDecodeError:
                    start, depth = -1, 0
    raise ValueError(f"模型未返回有效 JSON: {text[:200]}")


def messages(system: str = SYSTEM_PROMPT) -> list[dict]:
    return [{"role": "system", "content": system}]
