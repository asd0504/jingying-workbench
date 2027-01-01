"""对话助手引擎：本地 Ollama 与在线 OpenAI 兼容 API 双模式。

- 本地模式：无需 API Key，默认请求 http://127.0.0.1:11434/v1/chat/completions；
  未启动 Ollama 时给出明确错误提示。
- 在线模式：复用 api_settings 中的 Base URL / 模型 / API Key（Windows 凭据管理器）。
- 支持完整消息历史、系统提示词与模型列表查询，不发送任何文件内容，除非用户主动输入。
"""

from __future__ import annotations

import os
from typing import Iterable

import httpx

from app.engines import api_settings, deploy

PROVIDERS: list[dict] = [
    {
        "id": "local",
        "name": "本地 Ollama（离线）",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen3:4b",
        "requires_key": False,
    },
    {
        "id": "online",
        "name": "在线 API（OpenAI 兼容）",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "requires_key": True,
    },
]

QUICK_PROMPTS: list[tuple[str, str]] = [
    ("推荐适合我的模型", "请根据我刚检测到的显卡和显存，推荐适合离线运行的模型与参数，并说明理由。"),
    ("解释当前功能", "请用简洁的中文说明净影工作台能做什么，以及去水印、快速高清、文生图、视频生成的区别。"),
    ("整理工作流", "请给我一个从素材导入到导出成品的通用工作流，分步骤列出。"),
    ("写一段提示词", "请帮我写一段适合文生图的中文提示词，主题是："),
]

SYSTEM_PROMPT = (
    "你是“净影工作台”的本地优先桌面助手。你熟悉图片/视频去水印、快速高清、格式转换、"
    "分离音视频、AI 换装、文稿净化、视频生成、文生图、模型部署与 GPU 显存档位。"
    "回答要直接、可执行，使用简体中文；不确定的事实要说明。"
)


def normalize_provider(provider: str) -> str:
    p = (provider or "local").strip().lower()
    if p in ("local", "ollama", "local_ollama"):
        return "local"
    if p in ("online", "api", "online_api"):
        return "online"
    raise ValueError(f"未知对话模式：{provider}")


def provider_info(provider: str) -> dict:
    pid = normalize_provider(provider)
    for p in PROVIDERS:
        if p["id"] == pid:
            return dict(p)
    return dict(PROVIDERS[0])


def _settings():
    try:
        from PySide6.QtCore import QSettings

        return QSettings("JingYing", "JingYingWorkbench")
    except Exception:  # noqa: BLE001
        return None


def load_chat_settings(provider: str = "local") -> dict:
    pid = normalize_provider(provider)
    info = provider_info(pid)
    base = info["base_url"]
    model = info["default_model"]
    s = _settings()
    if s is not None:
        base = str(s.value(f"chat/base/{pid}", base) or base).strip()
        model = str(s.value(f"chat/model/{pid}", model) or model).strip()
    if pid == "local":
        base = (os.environ.get("JINGYING_OLLAMA_URL") or deploy.ollama_url()).rstrip("/")
        if not base.endswith("/v1"):
            base += "/v1"
    else:
        cfg = api_settings.load_api_config()
        if not s or not s.value(f"chat/base/{pid}", ""):
            base = cfg.get("base_url") or base
        if not s or not s.value(f"chat/model/{pid}", ""):
            model = cfg.get("model") or model
    return {"provider": pid, "base_url": base.rstrip("/"), "model": model}


def save_chat_settings(provider: str, base_url: str, model: str) -> dict:
    pid = normalize_provider(provider)
    base = (base_url or "").strip().rstrip("/")
    model = (model or "").strip()
    if base and not base.lower().startswith("https://") and not base.startswith("http://127.0.0.1") and not base.startswith("http://localhost"):
        raise ValueError("Base URL 必须使用 https://（仅本机 localhost/127.0.0.1 允许 http）。")
    s = _settings()
    if s is not None:
        s.setValue(f"chat/base/{pid}", base)
        s.setValue(f"chat/model/{pid}", model)
        s.sync()
    return {"provider": pid, "base_url": base, "model": model}


def _post_chat(base_url: str, api_key: str, model: str, messages: list[dict], *, timeout: float, temperature: float, max_tokens: int):
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ValueError("尚未配置 Base URL。")
    url = base + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    payload = {
        "model": (model or "").strip(),
        "messages": messages,
        "temperature": float(temperature),
        "stream": False,
    }
    if max_tokens:
        payload["max_tokens"] = int(max_tokens)
    try:
        return httpx.post(url, headers=headers, json=payload, timeout=timeout)
    except httpx.TimeoutException as exc:
        raise ValueError(f"请求超时（>{timeout:.0f}s）：{url}") from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"无法连接模型服务：{exc}") from exc


def _extract_reply(resp) -> str:
    if resp.status_code >= 400:
        detail = str(getattr(resp, "text", "") or "")[:300].replace("\n", " ")
        raise ValueError(f"模型服务返回 HTTP {resp.status_code}：{detail}")
    try:
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"响应不是 OpenAI 兼容格式：{str(getattr(resp, 'text', ''))[:200]}") from exc
    if isinstance(content, list):
        content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "").strip()


def build_messages(
    history: Iterable[dict],
    user_text: str,
    *,
    system: str = SYSTEM_PROMPT,
    history_limit: int = 0,
) -> list[dict]:
    """拼装 OpenAI 兼容消息；history_limit>0 时只保留最近 N 条历史（用于长对话控上下文）。"""
    msgs: list[dict] = []
    if system:
        msgs.append({"role": "system", "content": system})
    items: list[dict] = []
    for item in history or []:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "user"))
        content = str(item.get("content", ""))
        if role in ("user", "assistant") and content:
            items.append({"role": role, "content": content})
    if history_limit and history_limit > 0:
        items = items[-int(history_limit):]
    msgs.extend(items)
    msgs.append({"role": "user", "content": str(user_text or "")})
    return msgs


def send_chat(
    provider: str,
    messages: list[dict],
    *,
    base_url: str = "",
    api_key: str = "",
    model: str = "",
    timeout: float = 120.0,
    temperature: float = 0.3,
    max_tokens: int = 1024,
) -> str:
    """发送完整消息列表并返回助手回复文本。"""
    pid = normalize_provider(provider)
    cfg = load_chat_settings(pid)
    base = (base_url or cfg["base_url"]).strip()
    mdl = (model or cfg["model"]).strip()
    key = (api_key or "").strip()
    if not mdl:
        raise ValueError("尚未填写模型名称。")
    if pid == "online":
        if not key:
            key = api_settings.get_api_key()
        if not key:
            raise ValueError("在线模式尚未设置 API Key，请先在「API 与 MCP」页填写并保存。")
    resp = _post_chat(base, key, mdl, messages, timeout=timeout, temperature=temperature, max_tokens=max_tokens)
    return _extract_reply(resp)


def list_models(provider: str, *, base_url: str = "", api_key: str = "", timeout: float = 8.0) -> list[str]:
    pid = normalize_provider(provider)
    cfg = load_chat_settings(pid)
    base = (base_url or cfg["base_url"]).strip().rstrip("/")
    key = (api_key or "").strip()
    if pid == "online" and not key:
        key = api_settings.get_api_key()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        resp = httpx.get(base + "/models", headers=headers, timeout=timeout)
        if resp.status_code < 400:
            data = resp.json()
            items = data.get("data") if isinstance(data, dict) else data
            names = []
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, dict):
                        name = it.get("id") or it.get("name") or it.get("model")
                        if name:
                            names.append(str(name))
            return names
    except Exception:
        pass
    if pid == "local":
        # Ollama 原生 /api/tags 兜底
        root = base[:-3] if base.endswith("/v1") else base
        try:
            resp = httpx.get(root.rstrip("/") + "/api/tags", timeout=timeout)
            if resp.status_code < 400:
                data = resp.json()
                return [str(m.get("name") or m.get("model") or "") for m in data.get("models", []) if isinstance(m, dict)] or []
        except Exception:
            pass
    return []


def ollama_status(timeout: float = 0.8) -> dict:
    return deploy.detect_ollama(timeout=timeout)


__all__ = [
    "PROVIDERS",
    "QUICK_PROMPTS",
    "SYSTEM_PROMPT",
    "build_messages",
    "list_models",
    "load_chat_settings",
    "normalize_provider",
    "ollama_status",
    "provider_info",
    "save_chat_settings",
    "send_chat",
]