"""CUDA / CPU 设备探测。"""

from __future__ import annotations

import torch

_PREFERRED_DEVICE: torch.device | None = None


def pick_device(prefer_cuda: bool = True) -> torch.device:
    """返回推理设备；显存不可用时自动回退到 CPU。"""
    if prefer_cuda and torch.cuda.is_available():
        return torch.device("cuda:0")
    return torch.device("cpu")


def device_summary() -> str:
    """给界面/日志用的一段设备说明。"""
    if torch.cuda.is_available():
        name = torch.cuda.get_device_name(0)
        total = torch.cuda.get_device_properties(0).total_memory / 1024**3
        return f"CUDA 可用 · {name} · {total:.1f} GB"
    return "CUDA 不可用 · 使用 CPU（较慢）"