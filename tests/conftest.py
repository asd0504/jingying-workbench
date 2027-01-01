from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.runtime.ffmpeg import find_ffmpeg
from PySide6.QtCore import QSettings


@pytest.fixture(scope="session", autouse=True)
def _preserve_user_qsettings():
    """测试期间修改的主题/最近文件/临时目录设置，在会话结束后恢复。"""
    s = QSettings("JingYing", "JingYingWorkbench")
    saved = {
        k: s.value(k) for k in (
            "recentFiles", "tempDir", "sidebarCollapsed",
            "chat/temperature", "chat/max_tokens", "chat/system_prompt", "chat/review_enabled",
        )
    }
    try:
        yield
    finally:
        for key, val in saved.items():
            if val is None:
                s.remove(key)
            else:
                s.setValue(key, val)
        s.sync()


@pytest.fixture(autouse=True)
def _isolate_chat_data(monkeypatch, tmp_path):
    """对话记忆/会话数据隔离到临时目录，避免测试写入用户真实应用数据。"""
    monkeypatch.setenv("JINGYING_CHAT_DIR", str(tmp_path / "chat_data"))


@pytest.fixture(autouse=True)
def _isolate_shortcut_settings(monkeypatch, tmp_path):
    """快捷键配置隔离到临时 ini，避免测试改键/开关写入用户真实 QSettings。"""
    monkeypatch.setenv("JINGYING_SHORTCUT_SETTINGS", str(tmp_path / "shortcuts.ini"))


@pytest.fixture(autouse=True)
def _simulate_license_ack(monkeypatch):
    """历史下载用例默认已确认模型许可证；安全审查专项用例不受此 fixture 影响（只测纯函数/UI）。"""
    import app.engines.model_security as ms

    monkeypatch.setattr(ms, "license_acknowledged", lambda key: True)


@pytest.fixture(autouse=True)
def _simulate_ready_watermark_model(monkeypatch):
    """历史 GUI 用例默认去水印模型已就绪；测试里不弹出文件选择/下载对话框（不改变磁盘模型）。"""
    import app.ui.main_window as mw

    if hasattr(mw, "ensure_model_ready"):
        monkeypatch.setattr(mw, "ensure_model_ready", lambda parent, feature, keys=None, force_dialog=False: "lama")


def _gradient(w: int, h: int, phase: float = 0.0) -> np.ndarray:
    y, x = np.mgrid[0:h, 0:w]
    r = (50 + 0.45 * x + 35 * np.sin((x + phase) / 55.0)).clip(0, 255)
    g = (115 + 0.30 * y + 30 * np.cos((y + phase) / 45.0)).clip(0, 255)
    b = (195 - 0.18 * x + 25 * np.sin((x + y + phase) / 80.0)).clip(0, 255)
    return np.dstack([r, g, b]).astype(np.uint8)


@pytest.fixture(scope="session")
def sample_image(tmp_path_factory) -> tuple[Path, tuple[int, int, int, int]]:
    """合成一张带半透明水印块的测试图片，返回 (路径, 水印矩形)。"""
    d = tmp_path_factory.mktemp("image_sample")
    w, h = 480, 270
    arr = _gradient(w, h)
    im = Image.fromarray(arr, "RGB")
    draw = ImageDraw.Draw(im, "RGBA")
    draw.polygon([(0, 240), (120, 130), (250, 245), (360, 120), (480, 230), (480, 270), (0, 270)], fill=(28, 84, 86, 255))
    rect = (320, 188, 140, 58)
    x, y, rw, rh = rect
    draw.rounded_rectangle([x, y, x + rw, y + rh], radius=8, fill=(250, 250, 250, 200), outline=(40, 40, 40, 170), width=2)
    draw.text((x + 18, y + 22), "WATERMARK", fill=(25, 25, 25, 235))
    path = d / "sample.jpg"
    im.save(path, quality=95)
    return path, rect


@pytest.fixture(scope="session")
def sample_video(tmp_path_factory) -> tuple[Path, tuple[int, int, int, int]]:
    """合成 1.5 秒带音轨、带静态水印块的小视频，返回 (路径, 水印矩形)。"""
    root = tmp_path_factory.mktemp("video_sample")
    frames_dir = root / "frames"
    frames_dir.mkdir()
    w, h, fps, n = 256, 144, 12, 18
    rect = (170, 95, 74, 34)
    x, y, rw, rh = rect
    for i in range(n):
        arr = _gradient(w, h, phase=i * 6)
        im = Image.fromarray(arr, "RGB")
        draw = ImageDraw.Draw(im, "RGBA")
        cx = 20 + i * 5
        draw.ellipse([cx, 25, cx + 38, 63], fill=(250, 212, 120, 255))
        draw.polygon([(0, 130), (70, 70), (140, 132), (205, 78), (256, 126), (256, 144), (0, 144)], fill=(30, 86, 88, 255))
        draw.rounded_rectangle([x, y, x + rw, y + rh], radius=5, fill=(250, 250, 250, 205), outline=(40, 40, 40, 165), width=2)
        draw.text((x + 8, y + 10), "SAMPLE", fill=(20, 20, 20, 240))
        im.save(frames_dir / f"frame_{i:03d}.png")
    video = root / "sample.mp4"
    cmd = [
        find_ffmpeg(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-framerate",
        str(fps),
        "-i",
        str(frames_dir / "frame_%03d.png"),
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=1.5",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        "-c:a",
        "aac",
        "-shortest",
        str(video),
    ]
    subprocess.run(cmd, check=True)
    return video, rect