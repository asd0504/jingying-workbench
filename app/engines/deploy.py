"""外部后端检测与模型部署辅助（不随安装包分发运行时，不自动下载模型/二进制）。

支持：
- Ollama：本地对话后端，OpenAI 兼容接口；通过 HTTP /api/tags 检测运行状态与已拉取模型。
- stable-diffusion.cpp：低显存 / GGUF / CPU / Vulkan 后端，检测可执行文件路径。
- ComfyUI：可选高级工作流后端，检测 /system_stats。
所有路径均可由用户在「模型部署」页配置，保存在 QSettings；也可用环境变量覆盖。
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import httpx

from app.engines import model_catalog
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

BACKENDS: list[dict] = [
    {
        "id": "ollama",
        "name": "Ollama（本地对话）",
        "desc": "管理本地对话模型，提供 OpenAI 兼容接口；适用于 4GB–24GB 全部档位的本地 LLM。",
        "download_url": "https://ollama.com/download/windows",
        "hint": "安装后保持后台运行，应用会通过 http://127.0.0.1:11434 检测；也可下方选择 ollama.exe 路径。",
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
    if running:
        detail = f"运行中 · {len(models)} 个本地模型"
    elif exe:
        detail = "已找到程序但服务未启动（运行 ollama serve 或打开 Ollama 应用）"
    else:
        detail = "未检测到 Ollama"
    return {
        "id": "ollama", "name": "Ollama", "installed": ok, "running": running,
        "path": exe, "url": ollama_url(), "models": models, "detail": detail,
        "error": "" if running else err,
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


__all__ = [
    "BACKENDS",
    "DEFAULT_OLLAMA_URL",
    "backend_status_all",
    "comfyui_url",
    "deployment_plan",
    "detect_comfyui",
    "detect_ollama",
    "detect_sd_cpp",
    "ollama_url",
    "saved_backend_path",
    "set_backend_path",
]