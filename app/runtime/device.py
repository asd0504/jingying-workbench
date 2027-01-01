"""CUDA / CPU 设备探测（延迟导入 torch；界面摘要优先走 nvidia-smi，避免启动加载 torch）。"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

_PREFERRED_DEVICE: Any = None


def _torch():
    import torch

    return torch


def pick_device(prefer_cuda: bool = True):
    """返回推理设备；显存不可用时自动回退到 CPU。"""
    torch = _torch()
    if prefer_cuda and torch.cuda.is_available():
        return torch.device("cuda:0")
    return torch.device("cpu")


def query_nvidia_smi(timeout: float = 2.0) -> dict[str, Any] | None:
    """通过 nvidia-smi 查询首张 NVIDIA 显卡；不导入 torch，适合 UI 线程调用。"""
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    candidates = [
        system_root / "System32" / "nvidia-smi.exe",
        Path(r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"),
    ]
    resolved = shutil.which("nvidia-smi")
    if resolved:
        candidates.append(Path(resolved))

    for smi in candidates:
        if not smi.exists():
            continue
        try:
            proc = subprocess.run(
                [str(smi), "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                continue
            first = proc.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first.split(",")]
            if len(parts) < 2 or not parts[0]:
                continue
            try:
                vram_gb = float(parts[1]) / 1024.0
            except (TypeError, ValueError):
                vram_gb = 0.0
            return {"name": parts[0], "vram_gb": vram_gb, "cuda": True, "source": "nvidia-smi"}
        except Exception:  # noqa: BLE001
            continue
    return None


def device_summary() -> str:
    """给界面/日志用的一段设备说明（优先 nvidia-smi，不导入 torch，启动更快）。"""
    info = query_nvidia_smi()
    if info is not None:
        return f"CUDA 可用 · {info['name']} · {info['vram_gb']:.1f} GB"
    try:
        torch = _torch()
        if torch.cuda.is_available():
            name = torch.cuda.get_device_name(0)
            total = torch.cuda.get_device_properties(0).total_memory / 1024**3
            return f"CUDA 可用 · {name} · {total:.1f} GB"
    except Exception:  # noqa: BLE001
        pass
    return "CUDA 不可用 · 使用 CPU（较慢）"
