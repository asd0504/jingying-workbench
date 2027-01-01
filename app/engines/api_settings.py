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

ARK_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"

# 视频生成 Provider（首版仅火山方舟已接通；其余为预留位，可在配置页选择并保存，但不会伪造调用）
VIDEO_PROVIDERS: list[dict] = [
    {
        "id": "volcengine_ark",
        "name": "火山方舟 Seedance（默认）",
        "base_url": ARK_BASE_URL,
        "models": ["doubao-seedance-1-0-pro-250528", "doubao-seedance-1-0-lite-t2v-250428"],
        "default_model": "doubao-seedance-1-0-pro-250528",
        "adapter": "ark_video",
        "reserved": False,
        "note": "官方文档默认推荐；模型 ID 可改成任意 Seedance 版本或推理接入点 ID（ep-…）。",
    },
    {
        "id": "kling",
        "name": "可灵 Kling（预留）",
        "base_url": "",
        "models": [],
        "default_model": "",
        "adapter": "kling_video",
        "reserved": True,
        "note": "预留适配位：首版尚未接通，配置可先保存，生成时会明确提示。",
    },
    {
        "id": "jimeng",
        "name": "即梦（预留）",
        "base_url": "",
        "models": [],
        "default_model": "",
        "adapter": "jimeng_video",
        "reserved": True,
        "note": "预留适配位：首版尚未接通，配置可先保存，生成时会明确提示。",
    },
    {
        "id": "custom_video",
        "name": "自定义（预留）",
        "base_url": "",
        "models": [],
        "default_model": "",
        "adapter": "custom_video",
        "reserved": True,
        "note": "预留适配位：用于后续接入第三方异步视频任务 API。",
    },
]

# 文生图 Provider（火山方舟 Seedream 默认；OpenAI 兼容接口可直接使用；其余预留）
IMAGE_PROVIDERS: list[dict] = [
    {
        "id": "volcengine_ark",
        "name": "火山方舟 Seedream（默认）",
        "base_url": ARK_BASE_URL,
        "models": ["doubao-seedream-4-0-250828", "doubao-seedream-3-0-t2i-250415"],
        "default_model": "doubao-seedream-4-0-250828",
        "adapter": "ark_image",
        "reserved": False,
        "note": "调用 /images/generations；模型 ID 可改成新版 Seedream 或推理接入点 ID。",
    },
    {
        "id": "openai",
        "name": "OpenAI / OpenAI 兼容图片接口",
        "base_url": "https://api.openai.com/v1",
        "models": ["gpt-image-1", "dall-e-3"],
        "default_model": "gpt-image-1",
        "adapter": "openai_image",
        "reserved": False,
        "note": "调用 OpenAI 兼容的 /images/generations，返回 b64_json 或 url 均可。",
    },
    {
        "id": "kling",
        "name": "可灵 Kling（预留）",
        "base_url": "",
        "models": [],
        "default_model": "",
        "adapter": "kling_image",
        "reserved": True,
        "note": "预留适配位：首版尚未接通，配置可先保存。",
    },
    {
        "id": "jimeng",
        "name": "即梦（预留）",
        "base_url": "",
        "models": [],
        "default_model": "",
        "adapter": "jimeng_image",
        "reserved": True,
        "note": "预留适配位：首版尚未接通，配置可先保存。",
    },
]

SERVICE_LABELS = {"video": "视频生成", "image": "文生图"}
_SERVICE_FIELDS = {
    "video": ("video_provider", "video_base_url", "video_model"),
    "image": ("image_provider", "image_base_url", "image_model"),
}
_SERVICE_KEY_ENV = {"video": "JINGYING_VIDEO_API_KEY", "image": "JINGYING_IMAGE_API_KEY"}
_SERVICE_KEY_USERNAME = {"video": "video_api_key", "image": "image_api_key"}


def provider_presets(kind: str) -> list[dict]:
    if kind == "video":
        return [dict(p) for p in VIDEO_PROVIDERS]
    if kind == "image":
        return [dict(p) for p in IMAGE_PROVIDERS]
    raise ValueError(f"未知服务类型：{kind}")


def get_provider(kind: str, provider_id: str) -> dict:
    for p in provider_presets(kind):
        if p["id"] == provider_id:
            return p
    return provider_presets(kind)[0]


def default_service_config(kind: str) -> dict:
    p = provider_presets(kind)[0]
    return {
        "provider": p["id"],
        "base_url": p["base_url"] or ARK_BASE_URL,
        "model": p["default_model"],
    }


def config_path() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home())
    d = Path(base) / "JingYing"
    d.mkdir(parents=True, exist_ok=True)
    return d / "api_config.json"


def _read_raw(p: Path) -> dict:
    try:
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:  # noqa: BLE001
        pass
    return {}


def _write_raw(p: Path, data: dict) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def load_api_config(path: str | os.PathLike[str] | None = None) -> dict:
    p = Path(path) if path else config_path()
    cfg = {"base_url": DEFAULT_BASE_URL, "model": DEFAULT_MODEL}
    data = _read_raw(p)
    if data.get("base_url"):
        cfg["base_url"] = str(data["base_url"]).strip()
    if data.get("model"):
        cfg["model"] = str(data["model"]).strip()
    return cfg


def save_api_config(cfg: dict, path: str | os.PathLike[str] | None = None) -> Path:
    """保存对话 API 配置，并保留同一文件中的视频/文生图服务配置。"""
    p = Path(path) if path else config_path()
    data = _read_raw(p)
    data["base_url"] = str(cfg.get("base_url") or DEFAULT_BASE_URL).strip()
    data["model"] = str(cfg.get("model") or DEFAULT_MODEL).strip()
    return _write_raw(p, data)


def load_service_config(kind: str, path: str | os.PathLike[str] | None = None) -> dict:
    """读取视频（kind='video'）或文生图（kind='image'）服务配置；缺省回落到默认项。"""
    if kind not in _SERVICE_FIELDS:
        raise ValueError(f"未知服务类型：{kind}")
    p = Path(path) if path else config_path()
    cfg = default_service_config(kind)
    data = _read_raw(p)
    f_provider, f_base, f_model = _SERVICE_FIELDS[kind]
    if data.get(f_provider):
        cfg["provider"] = str(data[f_provider]).strip()
    if f_base in data:
        cfg["base_url"] = str(data.get(f_base) or "").strip()
    if f_model in data:
        cfg["model"] = str(data.get(f_model) or "").strip()
    return cfg


def save_service_config(kind: str, cfg: dict, path: str | os.PathLike[str] | None = None) -> dict:
    if kind not in _SERVICE_FIELDS:
        raise ValueError(f"未知服务类型：{kind}")
    p = Path(path) if path else config_path()
    current = load_service_config(kind, p)
    provider = str(cfg.get("provider") or current["provider"]).strip()
    preset = get_provider(kind, provider)
    if preset.get("reserved"):
        base = str(cfg.get("base_url") or "").strip().rstrip("/")
        model = str(cfg.get("model") or "").strip()
    else:
        base = str(cfg.get("base_url") or preset["base_url"] or current["base_url"]).strip().rstrip("/")
        model = str(cfg.get("model") or preset["default_model"] or current["model"]).strip()
    if base and not base.lower().startswith("https://") and not base.startswith("http://127.0.0.1") and not base.startswith("http://localhost"):
        raise ValueError("Base URL 必须使用 https://（仅本机 localhost/127.0.0.1 允许 http）。")
    data = _read_raw(p)
    f_provider, f_base, f_model = _SERVICE_FIELDS[kind]
    data[f_provider] = provider
    data[f_base] = base
    data[f_model] = model
    _write_raw(p, data)
    return {"provider": provider, "base_url": base, "model": model}


def get_service_api_key(kind: str) -> str:
    """视频/文生图各自的 API Key：优先环境变量，其次 keyring 独立用户名。"""
    env_name = _SERVICE_KEY_ENV.get(kind, "")
    env_key = os.environ.get(env_name, "").strip() if env_name else ""
    if env_key:
        return env_key
    username = _SERVICE_KEY_USERNAME.get(kind, "")
    if not username:
        return ""
    try:
        import keyring

        return (keyring.get_password(SERVICE_NAME, username) or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def save_service_api_key(kind: str, key: str) -> bool:
    username = _SERVICE_KEY_USERNAME.get(kind)
    key = (key or "").strip()
    if not username or not key:
        return False
    try:
        import keyring

        keyring.set_password(SERVICE_NAME, username, key)
        return True
    except Exception:  # noqa: BLE001
        return False


def clear_service_api_key(kind: str) -> bool:
    username = _SERVICE_KEY_USERNAME.get(kind)
    if not username:
        return False
    try:
        import keyring

        if keyring.get_password(SERVICE_NAME, username) is not None:
            keyring.delete_password(SERVICE_NAME, username)
        return True
    except Exception:  # noqa: BLE001
        return False


def test_service_connection(kind: str, provider_id: str, base_url: str, api_key: str, model: str, timeout: float = 30.0) -> dict:
    """轻量连通性测试：校验必填项并请求 GET {base}/models。"""
    preset = get_provider(kind, provider_id)
    if preset.get("reserved"):
        raise ValueError(f"「{preset['name']}」是预留 Provider，当前版本仅保存配置，尚未接通生成接口。")
    if not (api_key or "").strip():
        raise ValueError("尚未设置 API Key，请先填写并保存。")
    if not (model or "").strip():
        raise ValueError("尚未填写模型 ID。")
    base = normalize_base_url(base_url or preset["base_url"] or "")
    if not base:
        raise ValueError("尚未填写 Base URL。")
    start = time.perf_counter()
    try:
        resp = httpx.get(
            base + "/models",
            headers={"Authorization": f"Bearer {api_key.strip()}"},
            timeout=timeout,
        )
    except httpx.TimeoutException as exc:
        raise ValueError(f"请求超时（>{timeout:.0f}s）：{base}/models") from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"网络错误：{exc}") from exc
    if resp.status_code in (401, 403):
        raise ValueError(f"鉴权失败（HTTP {resp.status_code}）：请检查 API Key 是否正确、是否已开通该模型。")
    if resp.status_code >= 400 and resp.status_code != 404:
        raise ValueError(f"HTTP {resp.status_code}：{resp.text[:200]}")
    note = "端点可达，Key 已通过鉴权。" if resp.status_code < 400 else "端点可达（该服务未提供 /models 列表），将在生成时验证模型。"
    return {"ok": True, "note": note, "latency_ms": int((time.perf_counter() - start) * 1000)}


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
    for tail in ("/chat/completions", "/images/generations", "/contents/generations/tasks", "/models"):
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