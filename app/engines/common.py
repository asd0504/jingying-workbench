"""新工作台模块共用的错误类型与 FFmpeg 进度执行器。"""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Callable

from app.runtime.ffmpeg import find_ffmpeg, find_ffprobe, FFmpegError

import json

ProgressFn = Callable[[int, str], None]


class CancelledError(RuntimeError):
    """用户取消任务。"""


def probe_av(path: str | os.PathLike[str]) -> dict:
    """用 ffprobe 读取媒体信息，返回含容器/时长/流信息的简化字典。"""
    p = str(path)
    cmd = [
        find_ffprobe(),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        p,
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    except subprocess.CalledProcessError as exc:
        raise FFmpegError(f"ffprobe 读取失败：{exc.stderr.strip()[:300]}") from exc
    data = json.loads(out.stdout or "{}")
    fmt = data.get("format", {}) or {}
    streams = data.get("streams", []) or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    audio = audio_streams[0] if audio_streams else None
    duration = 0.0
    for raw in (fmt.get("duration"), (video or {}).get("duration"), (audio or {}).get("duration")):
        try:
            if raw not in (None, "N/A"):
                duration = max(duration, float(raw))
        except (TypeError, ValueError):
            pass
    return {
        "path": p,
        "format": str(fmt.get("format_name", "")),
        "duration": duration,
        "size": int(fmt.get("size") or 0) if str(fmt.get("size", "")).isdigit() else Path(p).stat().st_size,
        "video": video,
        "audio": audio,
        "audio_streams": audio_streams,
        "has_video": video is not None,
        "has_audio": audio is not None,
        "video_codec": str((video or {}).get("codec_name", "")),
        "audio_codec": str((audio or {}).get("codec_name", "")),
        "width": int((video or {}).get("width", 0) or 0),
        "height": int((video or {}).get("height", 0) or 0),
    }


def _kill_process(proc: subprocess.Popen) -> None:
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
    except Exception:
        pass


def run_ffmpeg(
    args: list[str],
    *,
    duration: float = 0.0,
    progress_cb: ProgressFn | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    """执行 ffmpeg 命令并解析 -progress pipe:1，支持取消。

    args 为不含 ffmpeg 可执行文件本身的参数列表，输出路径放在最后。
    """
    cmd = [
        find_ffmpeg(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-progress",
        "pipe:1",
        "-nostats",
        *args,
    ]
    err_file = tempfile.TemporaryFile()
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=err_file,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    last_pct = -1
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                _kill_process(proc)
                raise CancelledError("已取消")
            line = line.strip()
            if line.startswith(("out_time_us=", "out_time_ms=")):
                raw = line.split("=", 1)[1].strip()
                if raw.isdigit():
                    done_sec = int(raw) / 1_000_000.0
                    if duration > 0:
                        pct = max(0, min(99, int(done_sec * 100 / duration)))
                        if pct != last_pct:
                            last_pct = pct
                            if progress_cb:
                                progress_cb(pct, "")
        rc = proc.wait()
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")
        if rc != 0:
            err_file.seek(0)
            err = err_file.read().decode("utf-8", errors="replace").strip()
            raise FFmpegError(f"FFmpeg 执行失败（{rc}）：{err[:500] or '未知错误'}")
        if progress_cb:
            progress_cb(100, "")
    except CancelledError:
        _kill_process(proc)
        raise
    finally:
        try:
            err_file.close()
        except Exception:
            pass


def ffmpeg_template(*args: str, output: str | os.PathLike[str]) -> list[str]:
    return [*args, str(output)]


def unique_path(path: str | os.PathLike[str]) -> Path:
    """目标文件已存在时追加 _1、_2……避免覆盖。"""
    p = Path(path)
    if not p.exists():
        return p
    for i in range(1, 10000):
        cand = p.with_name(f"{p.stem}_{i}{p.suffix}")
        if not cand.exists():
            return cand
    raise RuntimeError(f"无法生成不重复的文件名：{p}")


def atomic_output(path: Path, writer: Callable[[Path], None]) -> Path:
    """写入同目录临时文件，成功后原子替换；失败清理临时文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.stem}.part{path.suffix or '.tmp'}")
    if tmp.exists():
        try:
            tmp.unlink()
        except OSError:
            pass
    try:
        writer(tmp)
        if not tmp.exists() or tmp.stat().st_size == 0:
            raise RuntimeError("输出文件为空")
        os.replace(tmp, path)
        return path
    except BaseException:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise