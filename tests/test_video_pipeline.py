from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest

from app.engines import model_manager
from app.engines.lama import LamaEngine
from app.engines.video_pipeline import (
    CancelledError,
    VideoOptions,
    inpaint_video_frame,
    process_video,
)
from app.runtime.ffmpeg import extract_frame, probe_video

pytestmark = pytest.mark.skipif(
    not model_manager.is_ready("lama"),
    reason="LaMa 去水印模型尚未按需下载（约 197 MB）",
)


def test_inpaint_single_video_frame_changes_region(sample_video: tuple[Path, tuple[int, int, int, int]]) -> None:
    video, (rx, ry, rw, rh) = sample_video
    info = probe_video(video)
    frame = extract_frame(video, 0.0, info.width, info.height)
    engine = LamaEngine(max_side=512)
    out = inpaint_video_frame(frame, [(rx, ry, rw, rh)], engine, VideoOptions(context=48, feather=2, dilate=2))
    assert out.shape == frame.shape
    inside = (slice(ry + 4, ry + rh - 4), slice(rx + 4, rx + rw - 4))
    diff = np.abs(out[inside].astype(np.float32) - frame[inside].astype(np.float32)).mean()
    assert diff > 5.0
    # 远离选区的区域保持（同一帧内未经过编码）
    far = (slice(0, 40), slice(0, 60))
    assert np.array_equal(out[far], frame[far])


def test_process_video_keeps_audio_and_cleans_temp(sample_video: tuple[Path, tuple[int, int, int, int]], tmp_path: Path) -> None:
    video, (rx, ry, rw, rh) = sample_video
    out = tmp_path / "clean.mp4"
    engine = LamaEngine(max_side=512)
    progress_calls: list[tuple[int, int]] = []
    saved = process_video(
        video,
        out,
        [(rx, ry, rw, rh)],
        engine=engine,
        options=VideoOptions(context=48, feather=2, dilate=2, crf=20, preset="fast"),
        progress_cb=lambda d, t: progress_calls.append((d, t)),
    )
    assert saved == out and out.exists() and out.stat().st_size > 1000
    assert not (tmp_path / "clean.rendering.mp4").exists()

    info_in = probe_video(video)
    info_out = probe_video(out)
    assert (info_out.width, info_out.height) == (info_in.width, info_in.height)
    assert info_out.has_audio and info_out.audio_codec == "aac"
    assert abs(info_out.nb_frames - info_in.nb_frames) <= 1
    assert progress_calls and progress_calls[-1][0] == info_in.nb_frames

    before = extract_frame(video, 0.5, info_in.width, info_in.height)
    after = extract_frame(out, 0.5, info_in.width, info_in.height)
    inside = (slice(ry + 4, ry + rh - 4), slice(rx + 4, rx + rw - 4))
    diff = np.abs(after[inside].astype(np.float32) - before[inside].astype(np.float32)).mean()
    assert diff > 5.0
    far = (slice(0, 40), slice(0, 60))
    far_diff = np.abs(after[far].astype(np.float32) - before[far].astype(np.float32)).mean()
    assert far_diff < 8.0


def test_cancel_video_removes_partial_output(sample_video: tuple[Path, tuple[int, int, int, int]], tmp_path: Path) -> None:
    video, (rx, ry, rw, rh) = sample_video
    out = tmp_path / "cancelled.mp4"
    cancel = threading.Event()
    cancel.set()
    engine = LamaEngine(max_side=512)
    with pytest.raises(CancelledError):
        process_video(video, out, [(rx, ry, rw, rh)], engine=engine, cancel_event=cancel)
    assert not out.exists()
    assert not (tmp_path / "cancelled.rendering.mp4").exists()