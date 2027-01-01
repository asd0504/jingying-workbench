"""分离音视频引擎：优先 FFmpeg 流复制无损提取，必要时回退重编码。"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from app.engines.common import (
    CancelledError,
    ProgressFn,
    atomic_output,
    probe_av,
    run_ffmpeg,
    unique_path,
)
from app.runtime.ffmpeg import FFmpegError


def _audio_extension_for_codec(codec: str) -> str:
    c = codec.lower()
    if c in ("aac", "alac"):
        return ".m4a"
    if c == "mp3":
        return ".mp3"
    if c == "opus":
        return ".opus"
    if c == "vorbis":
        return ".ogg"
    if c == "flac":
        return ".flac"
    if c.startswith("pcm_"):
        return ".wav"
    return ".m4a"


def _audio_encode_args(fmt: str) -> list[str]:
    if fmt == "mp3":
        return ["-c:a", "libmp3lame", "-b:a", "192k"]
    if fmt == "m4a":
        return ["-c:a", "aac", "-b:a", "192k"]
    if fmt == "wav":
        return ["-c:a", "pcm_s16le"]
    if fmt == "flac":
        return ["-c:a", "flac"]
    if fmt == "opus":
        return ["-c:a", "libopus", "-b:a", "128k"]
    if fmt == "ogg":
        return ["-c:a", "libvorbis", "-q:a", "6"]
    raise ValueError(f"不支持的音频格式：{fmt}")


def split_av(
    input_path: str | os.PathLike[str],
    *,
    export_video: bool = True,
    export_audio: bool = True,
    audio_format: str = "copy",
    audio_track: int = 0,
    output_dir: str | os.PathLike[str] | None = None,
    progress_cb: ProgressFn | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, str]:
    """从视频中分离无声视频与音频。

    audio_format: "copy"（保持原音频）或 mp3/m4a/wav/flac/opus/ogg。
    返回 {"video": 路径, "audio": 路径}（按开关可能缺少某一项）。
    """
    src = Path(input_path)
    if not src.exists() or not src.is_file():
        raise ValueError(f"文件不存在：{src}")
    dst_dir = Path(output_dir) if output_dir else src.parent
    dst_dir.mkdir(parents=True, exist_ok=True)
    info = probe_av(src)
    if not info["has_video"]:
        raise ValueError("源文件没有视频流，无法分离。")
    if not export_video and not export_audio:
        raise ValueError("请至少选择导出无声视频或导出音频。")
    if export_audio and not info["has_audio"]:
        raise ValueError("源文件没有音频流，无法导出音频。")
    if export_audio and (audio_track < 0 or audio_track >= len(info["audio_streams"])):
        raise ValueError(f"音轨序号无效（共 {len(info['audio_streams'])} 条音轨）")

    results: dict[str, str] = {}
    duration = float(info["duration"] or 0.0)
    base = src.stem

    if export_video:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")
        out_video = unique_path(dst_dir / f"{base}_无声.mp4")

        def write_video(target: Path, copy_mode: bool) -> None:
            args = ["-i", str(src), "-map", "0:v:0", "-an"]
            if copy_mode:
                args += ["-c:v", "copy"]
            else:
                args += ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"]
            args += ["-movflags", "+faststart", str(target)]
            run_ffmpeg(args, duration=duration, progress_cb=progress_cb, cancel_event=cancel_event)

        try:
            if progress_cb:
                progress_cb(0, "正在无损提取无声视频…")
            atomic_output(out_video, lambda tmp: write_video(tmp, True))
        except FFmpegError:
            if cancel_event is not None and cancel_event.is_set():
                raise
            if progress_cb:
                progress_cb(0, "源视频编码不适合 MP4 直拷贝，自动改为重编码…")
            atomic_output(out_video, lambda tmp: write_video(tmp, False))
        results["video"] = str(out_video)

    if export_audio:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")
        if audio_format == "copy":
            ext = _audio_extension_for_codec(info["audio_codec"])
            out_audio = unique_path(dst_dir / f"{base}_音频{ext}")
            copy_mode = True
        else:
            ext = "." + audio_format
            out_audio = unique_path(dst_dir / f"{base}_音频{ext}")
            copy_mode = False

        def write_audio(target: Path, use_copy: bool) -> None:
            args = ["-i", str(src), "-map", f"0:a:{int(audio_track)}", "-vn"]
            if use_copy:
                args += ["-c:a", "copy"]
                if target.suffix.lower() == ".m4a":
                    args += ["-movflags", "+faststart"]
            else:
                args += _audio_encode_args(audio_format)
                if ext == ".m4a":
                    args += ["-movflags", "+faststart"]
            args += [str(target)]
            run_ffmpeg(args, duration=duration, progress_cb=progress_cb, cancel_event=cancel_event)

        try:
            if progress_cb:
                progress_cb(0, "正在无损提取音频…" if copy_mode else f"正在导出 {audio_format.upper()} 音频…")
            atomic_output(out_audio, lambda tmp: write_audio(tmp, copy_mode))
        except FFmpegError:
            if not copy_mode or (cancel_event is not None and cancel_event.is_set()):
                raise
            if progress_cb:
                progress_cb(0, "原音频编码不适合直拷贝，自动改为转 AAC…")
            # 回退为 m4a/aac
            out_audio = unique_path(dst_dir / f"{base}_音频.m4a")
            audio_format_fallback = "m4a"

            def write_fallback(target: Path) -> None:
                args = ["-i", str(src), "-map", f"0:a:{int(audio_track)}", "-vn"]
                args += _audio_encode_args(audio_format_fallback)
                args += ["-movflags", "+faststart", str(target)]
                run_ffmpeg(args, duration=duration, progress_cb=progress_cb, cancel_event=cancel_event)

            atomic_output(out_audio, write_fallback)
        results["audio"] = str(out_audio)

    if progress_cb:
        progress_cb(100, "分离完成")
    return results