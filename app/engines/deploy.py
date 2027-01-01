"""外部后端检测与模型部署辅助（不随安装包分发运行时，不自动下载模型/二进制）。

支持：
- Ollama：本地对话后端，OpenAI 兼容接口；通过 HTTP /api/tags 检测运行状态与已拉取模型。
- stable-diffusion.cpp：低显存 / GGUF / CPU / Vulkan 后端，检测可执行文件路径。
- ComfyUI：可选高级工作流后端，检测 /system_stats。
所有路径均可由用户在「模型部署」页配置，保存在 QSettings；也可用环境变量覆盖。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx

from app.engines import model_catalog
from app.engines.common import CancelledError
from app.runtime.gpu_profile import active_profile

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_COMFY_URL = "http://127.0.0.1:8188"
SETTING_PATHS = {
    "ollama": "backends/ollamaPath",
    "sd_cpp": "backends/sdCppPath",
    "comfyui": "backends/comfyuiPath",
}
ENV_PATHS = {
    "ollama": "JINGYING_OLLAMA_EXE",
    "sd_cpp": "JINGYING_SD_CPP_EXE",
    "comfyui": "JINGYING_COMFYUI_DIR",
}

# Ollama 状态四分类：未安装 / 已安装未运行 / 运行中但无模型 / 就绪
OLLAMA_STATE_LABELS = {
    "not_installed": "未安装",
    "installed_not_running": "已安装未运行",
    "running_no_models": "运行中（暂无模型）",
    "ready": "就绪",
}

# 目录 chat 模型 id -> Ollama 拉取标签（目录条目可用 ollama_tag 覆盖）
OLLAMA_TAGS: dict[str, str] = {
    "qwen3-4b": "qwen3:4b",
    "qwen3.5-4b": "qwen3.5:4b",
    "qwen3.5-9b": "qwen3.5:9b",
    "gemma4-12b": "gemma4:12b",
    "gpt-oss-20b": "gpt-oss:20b",
    "qwen3.8-27b": "qwen3.8:27b",
}

BACKENDS: list[dict] = [
    {
        "id": "ollama",
        "name": "Ollama（本地对话）",
        "desc": "管理本地对话模型，提供 OpenAI 兼容接口；适用于 4GB–24GB 全部档位的本地 LLM。",
        "download_url": "https://ollama.com/download/windows",
        "hint": "安装后保持后台运行，应用会通过 http://127.0.0.1:11434 检测；也可下方选择 ollama.exe 路径。安装包不捆绑 Ollama，模型需由你在本页点击拉取。",
    },
    {
        "id": "sd_cpp",
        "name": "stable-diffusion.cpp（GGUF / 低显存）",
        "desc": "可选外部推理后端，用于 GGUF 量化模型、CPU 推理与 AMD/Intel Vulkan；覆盖 Z-Image、FLUX、Qwen-Image、Wan 等目录模型。",
        "download_url": "https://github.com/leejet/stable-diffusion.cpp/releases",
        "hint": "下载对应显卡/CPU 的发行包并解压，然后在此选择 sd.exe（或 stable-diffusion.exe）路径。",
    },
    {
        "id": "comfyui",
        "name": "ComfyUI（可选高级工作流）",
        "desc": "通过 /prompt、/history、/view 接入复杂图像/视频工作流；体积和部署复杂度较高，按需启用。",
        "download_url": "https://github.com/comfyanonymous/ComfyUI/releases",
        "hint": "启动 ComfyUI 后默认监听 http://127.0.0.1:8188；此处填写其安装目录或可执行文件路径。",
    },
]


def _qsettings():
    from PySide6.QtCore import QSettings

    return QSettings("JingYing", "JingYingWorkbench")


def ollama_url() -> str:
    return (os.environ.get("JINGYING_OLLAMA_URL") or DEFAULT_OLLAMA_URL).strip().rstrip("/")


def comfyui_url() -> str:
    return (os.environ.get("JINGYING_COMFYUI_URL") or DEFAULT_COMFY_URL).strip().rstrip("/")


def saved_backend_path(name: str) -> str:
    if name not in SETTING_PATHS:
        return ""
    env = os.environ.get(ENV_PATHS[name], "").strip()
    if env:
        return env
    try:
        return str(_qsettings().value(SETTING_PATHS[name], "") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def set_backend_path(name: str, path: str) -> str:
    if name not in SETTING_PATHS:
        raise ValueError(f"未知外部后端：{name}")
    val = (path or "").strip()
    try:
        s = _qsettings()
        if val:
            s.setValue(SETTING_PATHS[name], val)
        else:
            s.remove(SETTING_PATHS[name])
        s.sync()
    except Exception:  # noqa: BLE001
        pass
    return val


def _guess_executable(name: str) -> str:
    saved = saved_backend_path(name)
    if saved:
        p = Path(saved)
        if p.is_file():
            return str(p)
        if p.is_dir():
            candidates = {
                "ollama": ["ollama.exe", "ollama"],
                "sd_cpp": ["sd.exe", "stable-diffusion.exe", "sd-cli.exe", "sd"],
                "comfyui": ["python.exe", "main.py"],
            }.get(name, [])
            for c in candidates:
                q = p / c
                if q.exists():
                    return str(q)
    if name == "ollama":
        found = shutil.which("ollama")
        if found:
            return found
        for cand in (Path.home() / "AppData/Local/Programs/Ollama/ollama.exe", Path("C:/Program Files/Ollama/ollama.exe")):
            if cand.exists():
                return str(cand)
    elif name == "sd_cpp":
        found = shutil.which("sd") or shutil.which("sd.exe")
        if found:
            return found
    return ""


def _ollama_tags(timeout: float = 0.8) -> tuple[bool, list[str], str]:
    try:
        resp = httpx.get(ollama_url() + "/api/tags", timeout=timeout)
        if resp.status_code >= 400:
            return False, [], f"HTTP {resp.status_code}"
        data = resp.json()
        models = [str(m.get("name") or m.get("model") or "") for m in data.get("models", []) if isinstance(m, dict)]
        return True, [m for m in models if m], ""
    except Exception as exc:  # noqa: BLE001
        return False, [], str(exc)


def _comfy_stats(timeout: float = 0.8) -> tuple[bool, str]:
    try:
        resp = httpx.get(comfyui_url() + "/system_stats", timeout=timeout)
        if resp.status_code < 400:
            return True, "ComfyUI 服务已启动"
        return False, f"HTTP {resp.status_code}"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def detect_ollama(timeout: float = 0.8) -> dict:
    exe = _guess_executable("ollama")
    running, models, err = _ollama_tags(timeout)
    ok = bool(exe or running)
    if running and models:
        state = "ready"
        detail = f"运行中 · {len(models)} 个本地模型"
    elif running:
        state = "running_no_models"
        detail = "运行中 · 0 个本地模型（尚未拉取模型）"
    elif exe:
        state = "installed_not_running"
        detail = "已找到程序但服务未启动（运行 ollama serve 或打开 Ollama 应用）"
    else:
        state = "not_installed"
        detail = "未检测到 Ollama"
    return {
        "id": "ollama", "name": "Ollama", "installed": ok, "running": running,
        "path": exe, "url": ollama_url(), "models": models, "detail": detail,
        "error": "" if running else err,
        "state": state, "state_label": OLLAMA_STATE_LABELS[state],
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def detect_sd_cpp() -> dict:
    exe = _guess_executable("sd_cpp")
    return {
        "id": "sd_cpp", "name": "stable-diffusion.cpp", "installed": bool(exe),
        "path": exe, "detail": "已配置可执行文件" if exe else "未配置 stable-diffusion.cpp 路径",
    }


def detect_comfyui(timeout: float = 0.8) -> dict:
    path = saved_backend_path("comfyui")
    running, msg = _comfy_stats(timeout)
    exe = _guess_executable("comfyui")
    ok = bool(path or running or exe)
    return {
        "id": "comfyui", "name": "ComfyUI", "installed": ok, "running": running,
        "path": exe or path, "url": comfyui_url(),
        "detail": "运行中" if running else (msg if ok else "未配置 ComfyUI"),
    }


def backend_status_all(timeout: float = 0.8) -> list[dict]:
    return [detect_ollama(timeout), detect_sd_cpp(), detect_comfyui(timeout)]


def deployment_plan(profile: dict | None = None) -> dict:
    """根据当前显存档位生成部署建议（不执行任何下载）。"""
    prof = profile or active_profile()
    tier = prof.get("vram_tier", "v4")
    rec = model_catalog.recommendations(prof)
    return {
        "profile": {
            "name": prof.get("name", ""),
            "vram_gb": prof.get("vram_gb", 0.0),
            "vram_tier": tier,
            "vram_label": prof.get("vram_label", ""),
            "vram_range": prof.get("vram_range", ""),
            "cuda": bool(prof.get("cuda")),
        },
        "recommendations": rec,
        "backends": backend_status_all(),
        "steps": [
            "1. 先点击各功能页使用内置模型（LaMa / SD1.5 / Wan 2.1 等），按需下载，不会自动下载。",
            "2. 需要本地对话：安装并启动 Ollama，在「对话助手」切到本地模式即可。",
            "3. 需要 GGUF / 更低显存 / CPU 图像与视频模型：安装 stable-diffusion.cpp 并在本页配置路径。",
            "4. 需要复杂工作流：按需启用 ComfyUI，本页检测服务状态。",
        ],
        "note": "安装包只含应用本体；模型与外部运行时均不会自动下载，由用户主动安装和选择。",
    }

# ---------------- Ollama 模型管理与按需拉取 ----------------
def ollama_tag_for_model(m: dict) -> str:
    """目录 chat 模型对应的 Ollama 标签；未知模型返回空字符串。"""
    return str(m.get("ollama_tag") or OLLAMA_TAGS.get(str(m.get("id") or ""), "")).strip()


def normalize_ollama_tag(tag: str) -> str:
    t = (tag or "").strip().lower()
    if t and ":" not in t:
        t += ":latest"
    return t


def is_model_installed(tag: str, installed_models: list[str] | None) -> bool:
    want = normalize_ollama_tag(tag)
    if not want:
        return False
    return any(normalize_ollama_tag(x) == want for x in (installed_models or []))


def recommended_ollama_models(profile: dict | None = None, installed_models: list[str] | None = None) -> list[dict]:
    """当前显存档位可用的 Ollama 对话模型列表（来自目录 chat 分类，不触发下载）。"""
    prof = profile or active_profile()
    if installed_models is None:
        installed_models = detect_ollama(timeout=0.25).get("models", [])
    out: list[dict] = []
    for m in model_catalog.recommendations(prof).get("chat", []):
        if m.get("backend") != "ollama":
            continue
        tag = ollama_tag_for_model(m)
        if not tag:
            continue
        out.append({
            "id": m["id"], "name": m["name"], "tag": tag, "size": m.get("size", ""),
            "license": m.get("license", ""), "license_tier": m.get("license_tier", "unknown"),
            "installed": is_model_installed(tag, installed_models),
        })
    return out


def install_commands_text(tag: str = "qwen3:4b") -> str:
    t = (tag or "qwen3:4b").strip()
    return (
        "# 1) 安装 Ollama（官方下载页）：https://ollama.com/download/windows\n"
        "# 2) 启动服务（Windows 通常随 Ollama 应用自动启动）：ollama serve\n"
        f"# 3) 拉取模型（按需，模型由 Ollama 从其模型库下载）：ollama pull {t}\n"
        "# 4) 回到 净影工作台 → 模型部署 → 重新检测，随后到「对话助手」选择已安装模型。"
    )


def pull_command(tag: str) -> str:
    t = (tag or "").strip()
    if not t:
        raise ValueError("模型标签不能为空")
    return f"ollama pull {t}"


def start_ollama(timeout: float = 8.0) -> dict:
    """已安装但未运行时，尝试启动本机 `ollama serve`；不会安装或下载任何内容。"""
    st = detect_ollama(timeout=0.3)
    if st.get("running"):
        return {"ok": True, "message": "Ollama 服务已在运行。"}
    exe = str(st.get("path") or "")
    if not exe or not Path(exe).exists():
        return {"ok": False, "message": "未找到 Ollama 程序，请先安装 Ollama（应用不会自动安装）。"}
    try:
        kwargs: dict = {
            "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL,
        }
        if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        subprocess.Popen([exe, "serve"], **kwargs)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"启动 Ollama 服务失败：{exc}"}
    deadline = time.monotonic() + max(0.5, float(timeout))
    while time.monotonic() < deadline:
        time.sleep(0.4)
        if detect_ollama(timeout=0.3).get("running"):
            return {"ok": True, "message": "Ollama 服务已启动。"}
    return {"ok": False, "message": "已尝试启动 Ollama，但服务尚未就绪；请手动打开 Ollama 应用后点击「重新检测」。"}


def pull_model(tag: str, progress_cb=None, cancel_event: threading.Event | None = None, timeout: float = 1800.0) -> dict:
    """调用 Ollama 的 /api/pull 流式拉取模型。

    仅在用户于界面确认后调用；progress_cb(percent: int, status: str)；
    cancel_event 置位后抛出 CancelledError。返回 {"ok": True, "tag": tag, "status": ...}。
    """
    name = (tag or "").strip()
    if not name:
        raise ValueError("模型标签不能为空")
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")
    url = ollama_url() + "/api/pull"
    last_percent = 0
    last_status = ""
    try:
        with httpx.stream("POST", url, json={"name": name, "stream": True}, timeout=timeout) as resp:
            if resp.status_code >= 400:
                raise RuntimeError(f"Ollama 返回 HTTP {resp.status_code}")
            for line in resp.iter_lines():
                if cancel_event is not None and cancel_event.is_set():
                    raise CancelledError("已取消")
                raw = (line or "").strip()
                if not raw:
                    continue
                try:
                    data = json.loads(raw)
                except Exception:  # noqa: BLE001
                    continue
                if not isinstance(data, dict):
                    continue
                if data.get("error"):
                    raise RuntimeError(str(data["error"]))
                status = str(data.get("status") or "")
                if status:
                    last_status = status
                total = data.get("total") or 0
                completed = data.get("completed") or 0
                try:
                    total = int(total)
                    completed = int(completed)
                except Exception:  # noqa: BLE001
                    total, completed = 0, 0
                if total > 0:
                    last_percent = max(0, min(100, int(completed * 100 / total)))
                elif status.strip().lower() == "success":
                    last_percent = 100
                if callable(progress_cb):
                    try:
                        progress_cb(last_percent, status or "拉取中")
                    except Exception:  # noqa: BLE001
                        pass
                if status.strip().lower() == "success":
                    return {"ok": True, "tag": name, "status": status}
        return {"ok": True, "tag": name, "status": last_status or "完成"}
    except CancelledError:
        raise
    except RuntimeError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"无法连接 Ollama 服务：{exc}") from exc


def diagnostic_summary(profile: dict | None = None, statuses: list[dict] | None = None) -> str:
    """生成可复制的部署诊断摘要（不含 API Key 等敏感信息）。"""
    prof = profile or active_profile(refresh=True)
    sts = statuses if statuses is not None else backend_status_all(timeout=0.25)
    lines = [
        f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"显卡：{prof.get('detected') or prof.get('name', '未知')} · 显存 {prof.get('vram_gb', 0):.1f} GB · 档位 {prof.get('vram_tier', '?')}",
        f"CUDA：{'可用' if prof.get('cuda') else '不可用'}",
    ]
    for st in sts:
        extra = ""
        if st.get("id") == "ollama":
            extra = f" · 状态 {st.get('state_label', '')} · 模型 {len(st.get('models', []))} 个"
            if st.get("models"):
                extra += f"（{'、'.join(st['models'][:6])}）"
        lines.append(f"{st.get('name', st.get('id', ''))}：{'运行中' if st.get('running') else ('已配置' if st.get('installed') else '未配置')}{extra} · {st.get('detail', '')}")
    return "\n".join(lines)


__all__ = [
    "BACKENDS",
    "DEFAULT_OLLAMA_URL",
    "OLLAMA_STATE_LABELS",
    "OLLAMA_TAGS",
    "backend_status_all",
    "comfyui_url",
    "deployment_plan",
    "detect_comfyui",
    "detect_ollama",
    "detect_sd_cpp",
    "diagnostic_summary",
    "install_commands_text",
    "is_model_installed",
    "normalize_ollama_tag",
    "ollama_tag_for_model",
    "ollama_url",
    "pull_command",
    "pull_model",
    "recommended_ollama_models",
    "saved_backend_path",
    "set_backend_path",
    "start_ollama",
]
