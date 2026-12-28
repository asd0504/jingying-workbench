"""在线 API 接入配置：OpenAI 兼容端点、Keyring 保存密钥、连通性测试。

用途：
1) 「API 与 MCP」页面里填写 Base URL / 模型 / API Key，一键测试连接；
2) CLI 的 `api test` / `api chat` 复用同一套配置；
3) 后续在线 AI 功能（在线换装、在线图片编辑等）可直接调用 chat_completion / 相关客户端。

密钥优先存 Windows 凭据管理器（keyring），也支持环境变量 JINGYING_API_KEY 临时覆盖；
配置文件只保存 Base URL 与模型名，不保存明文 Key。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import httpx

SERVICE_NAME = "JingYingWorkbench"
ENV_API_KEY = "JINGYING_API_KEY"

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"

PROVIDER_PRESETS: list[tuple[str, str, str]] = [
    ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
    ("火山方舟（豆包）", "https://ark.cn-beijing.volces.com/api/v3", "doubao-seed-1-6-250615"),
    ("阿里云百炼（通义）", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    ("DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat"),
    ("Ollama 本地", "http://127.0.0.1:11434/v1", "qwen2.5:7b"),
]


def config_path() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home())
    d = Path(base) / "JingYing"
    d.mkdir(parents=True, exist_ok=True)
    return d / "api_config.json"


def load_api_config(path: str | os.PathLike[str] | None = None) -> dict:
    p = Path(path) if path else config_path()
    cfg = {"base_url": DEFAULT_BASE_URL, "model": DEFAULT_MODEL}
    try:
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if data.get("base_url"):
                    cfg["base_url"] = str(data["base_url"]).strip()
                if data.get("model"):
                    cfg["model"] = str(data["model"]).strip()
    except Exception:
        pass
    return cfg


def save_api_config(cfg: dict, path: str | os.PathLike[str] | None = None) -> Path:
    p = Path(path) if path else config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = {
        "base_url": str(cfg.get("base_url") or DEFAULT_BASE_URL).strip(),
        "model": str(cfg.get("model") or DEFAULT_MODEL).strip(),
    }
    p.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def get_api_key(service: str = SERVICE_NAME) -> str:
    env_key = os.environ.get(ENV_API_KEY, "").strip()
    if env_key:
        return env_key
    try:
        import keyring

        return (keyring.get_password(service, "api_key") or "").strip()
    except Exception:
        return ""


def save_api_key(key: str, service: str = SERVICE_NAME) -> bool:
    try:
        import keyring

        key = (key or "").strip()
        if not key:
            return False
        keyring.set_password(service, "api_key", key)
        return True
    except Exception:
        return False


def clear_api_key(service: str = SERVICE_NAME) -> bool:
    try:
        import keyring

        if keyring.get_password(service, "api_key") is not None:
            keyring.delete_password(service, "api_key")
        return True
    except Exception:
        return False


def mask_api_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        return "（未设置）"
    if len(key) <= 8:
        return key[0] + "****" + key[-1]
    return key[:3] + "****" + key[-4:]


def normalize_base_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    for tail in ("/chat/completions", "/models"):
        if url.endswith(tail):
            url = url[: -len(tail)]
    return url or DEFAULT_BASE_URL


def _chat_url(base_url: str) -> str:
    base = normalize_base_url(base_url)
    if base.endswith("/v1") or base.rstrip("/").endswith("/v1") or "/api/v3" in base or "/compatible-mode/v1" in base:
        return base + "/chat/completions"
    # 兼容只填了域名或 /v1 以外的版本路径
    return base + "/chat/completions"


def chat_completion(
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    *,
    system: str | None = None,
    timeout: float = 45.0,
    temperature: float = 0.3,
    max_tokens: int | None = 256,
) -> str:
    """调用 OpenAI 兼容的 /chat/completions，返回助手回复文本。"""
    if not (api_key or "").strip():
        raise ValueError("尚未设置 API Key，请先在「API 与 MCP」页面填写并保存。")
    if not (model or "").strip():
        raise ValueError("尚未填写模型名称。")
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    payload: dict = {
        "model": model.strip(),
        "messages": messages,
        "temperature": temperature,
    }
    if max_tokens:
        payload["max_tokens"] = int(max_tokens)
    url = _chat_url(base_url)
    headers = {"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"}
    try:
        resp = httpx.post(url, headers=headers, json=payload, timeout=timeout)
    except httpx.TimeoutException as exc:
        raise ValueError(f"请求超时（>{timeout:.0f}s）：{url}") from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"网络错误：{exc}") from exc
    if resp.status_code >= 400:
        detail = resp.text[:300].replace("\n", " ")
        raise ValueError(f"HTTP {resp.status_code}：{detail}")
    try:
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
    except Exception as exc:
        raise ValueError(f"响应格式不是 OpenAI 兼容格式：{resp.text[:200]}") from exc
    if isinstance(content, list):
        content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "").strip()


def test_connection(base_url: str, api_key: str, model: str, timeout: float = 30.0) -> dict:
    """发送最小对话请求验证配置，返回 {ok, reply, latency_ms}。"""
    start = time.perf_counter()
    reply = chat_completion(
        base_url,
        api_key,
        model,
        "请回复两个字母：OK",
        system="你是一个连通性测试助手，只回复 OK。",
        timeout=timeout,
        temperature=0.0,
        max_tokens=16,
    )
    return {"ok": True, "reply": reply, "latency_ms": int((time.perf_counter() - start) * 1000)}


def mcp_server_config(project_dir: str | os.PathLike[str] | None = None, python_exe: str | None = None) -> dict:
    """生成给 Claude Desktop / Cursor / Cherry Studio 等客户端使用的 MCP 配置片段。"""
    import sys

    proj = Path(project_dir) if project_dir else Path(__file__).resolve().parents[2]
    py = python_exe or sys.executable
    return {
        "mcpServers": {
            "jingying-studio": {
                "command": py,
                "args": ["-m", "app.mcp_server"],
                "cwd": str(proj),
                "env": {"PYTHONIOENCODING": "utf-8"},
            }
        }
    }