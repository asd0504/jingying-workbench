"""CUDA / CPU 设备探测（延迟导入 torch；界面摘要优先走 nvidia-smi，避免启动加载 torch）。"""

from __future__ import annotations

import os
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


def device_summary() -> str:
    """给界面/日志用的一段设备说明（不导入 torch，启动更快）。"""
    candidates = [
        Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe",
        Path(r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"),
        Path("nvidia-smi"),
    ]
    for smi in candidates:
        if smi.name == "nvidia-smi" and smi.parent != Path("."):
            continue
        if smi.name != "nvidia-smi" and not smi.exists():
            continue
        try:
            proc = subprocess.run(
                [str(smi), "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0 and proc.stdout.strip():
                first = proc.stdout.strip().splitlines()[0]
                parts = [p.strip() for p in first.split(",")]
                if len(parts) >= 2:
                    gib = float(parts[1]) / 1024.0
                    return f"CUDA 可用 · {parts[0]} · {gib:.1f} GB"
        except Exception:  # noqa: BLE001
            continue
    try:
        torch = _torch()
        if torch.cuda.is_available():
            name = torch.cuda.get_device_name(0)
            total = torch.cuda.get_device_properties(0).total_memory / 1024**3
            return f"CUDA 可用 · {name} · {total:.1f} GB"
    except Exception:  # noqa: BLE001
        pass
    return "CUDA 不可用 · 使用 CPU（较慢）"