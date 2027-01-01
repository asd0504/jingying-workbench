"""FFmpeg / ffprobe 查找、视频探测与取帧。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np


class FFmpegError(RuntimeError):
    pass


def _candidates(name: str) -> list[Path]:
    exe = f"{name}.exe" if os.name == "nt" else name
    roots: list[Path] = []
    env = os.environ.get("JINGYING_FFMPEG_DIR")
    if env:
        roots.append(Path(env))
    roots.extend(
        [
            Path.home() / ".local" / "ffmpeg" / "bin",
            Path(__file__).resolve().parents[2] / "tools" / "ffmpeg" / "bin",
            Path("C:/ffmpeg/bin"),
        ]
    )
    return [r / exe for r in roots if r.exists()]


def find_ffmpeg() -> str:
    env = os.environ.get("JINGYING_FFMPEG")
    if env and Path(env).exists():
        return env
    found = shutil.which("ffmpeg")
    if found:
        return found
    for p in _candidates("ffmpeg"):
        if p.exists():
            return str(p)
    raise FFmpegError("未找到 ffmpeg.exe，请安装 FFmpeg 或设置 JINGYING_FFMPEG 环境变量")


def find_ffprobe() -> str:
    env = os.environ.get("JINGYING_FFPROBE")
    if env and Path(env).exists():
        return env
    found = shutil.which("ffprobe")
    if found:
        return found
    for p in _candidates("ffprobe"):
        if p.exists():
            return str(p)
    raise FFmpegError("未找到 ffprobe.exe，请安装 FFmpeg 或设置 JINGYING_FFMPEG_DIR 环境变量")


@dataclass
class VideoInfo:
    path: str
    width: int
    height: int
    rotation: int
    fps: float
    fps_str: str
    duration: float
    nb_frames: int
    has_audio: bool
    audio_codec: str
    video_codec: str
    pix_fmt: str
    container: str

    @property
    def resolution(self) -> str:
        return f"{self.width}×{self.height}"

    @property
    def size_mb(self) -> float:
        try:
            return Path(self.path).stat().st_size / 1024**2
        except OSError:
            return 0.0


def _parse_fps(value: str | None) -> tuple[float, str]:
    if not value or value == "0/0":
        return 30.0, "30"
    try:
        frac = Fraction(value)
        fps = float(frac) if frac else 30.0
    except (ValueError, ZeroDivisionError):
        return 30.0, "30"
    if fps <= 0 or fps > 240:
        return 30.0, "30"
    fps_str = value if "/" in value and len(value) < 24 else str(frac)
    return fps, fps_str


def probe_video(path: str | os.PathLike[str]) -> VideoInfo:
    """读取视频元数据；宽高已按旋转元数据处理为显示方向。"""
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
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if vstream is None:
        raise FFmpegError("文件中没有视频流")

    width = int(vstream.get("width", 0) or 0)
    height = int(vstream.get("height", 0) or 0)
    rotation = 0
    for sd in vstream.get("side_data_list", []) or []:
        if "rotation" in sd:
            try:
                rotation = int(round(float(sd["rotation"])))
            except (TypeError, ValueError):
                pass
    if rotation == 0:
        try:
            rotation = int(vstream.get("tags", {}).get("rotate", 0))
        except (TypeError, ValueError):
            rotation = 0
    rotation %= 360
    if abs(rotation) in (90, 270):
        width, height = height, width

    fps, fps_str = _parse_fps(vstream.get("avg_frame_rate") or vstream.get("r_frame_rate"))
    duration = 0.0
    for raw in (vstream.get("duration"), fmt.get("duration")):
        try:
            if raw not in (None, "N/A"):
                duration = max(duration, float(raw))
        except (TypeError, ValueError):
            pass
    nb_frames = 0
    try:
        nb_frames = int(vstream.get("nb_frames") or 0)
    except (TypeError, ValueError):
        nb_frames = 0
    if nb_frames <= 0 and duration > 0:
        nb_frames = max(1, int(round(duration * fps)))

    return VideoInfo(
        path=p,
        width=width,
        height=height,
        rotation=rotation,
        fps=fps,
        fps_str=fps_str,
        duration=duration,
        nb_frames=nb_frames,
        has_audio=astream is not None,
        audio_codec=str((astream or {}).get("codec_name", "")),
        video_codec=str(vstream.get("codec_name", "")),
        pix_fmt=str(vstream.get("pix_fmt", "")),
        container=str(fmt.get("format_name", "")),
    )


def extract_frame(
    path: str | os.PathLike[str],
    time_sec: float,
    width: int,
    height: int,
) -> np.ndarray:
    """用 ffmpeg 抽取指定时间的一帧，返回显示方向的 RGB uint8 数组。"""
    cmd = [
        find_ffmpeg(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, float(time_sec)):.3f}",
        "-i",
        str(path),
        "-frames:v",
        "1",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    expected = width * height * 3
    if proc.returncode != 0 or len(proc.stdout) < expected:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        # 片尾时间可能取不到帧，回退到 0 秒
        if time_sec > 0.05:
            return extract_frame(path, 0.0, width, height)
        raise FFmpegError(f"取帧失败：{err[:300] or '无画面数据'}")
    buf = np.frombuffer(proc.stdout[:expected], dtype=np.uint8)
    return buf.reshape(height, width, 3).copy()


def open_raw_reader(path: str | os.PathLike[str], width: int, height: int) -> subprocess.Popen[bytes]:
    """启动 ffmpeg 解码为 rgb24 rawvideo，经 stdout 管道逐帧读取（自动旋转）。"""
    cmd = [
        find_ffmpeg(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-map",
        "0:v:0",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=width * height * 3 * 4)


def open_chunk_writer(
    output_path: str | os.PathLike[str],
    width: int,
    height: int,
    fps_str: str,
    *,
    crf: int = 18,
    preset: str = "medium",
) -> subprocess.Popen[bytes]:
    """启动 ffmpeg 把 rawvideo 管道编码为无声视频分片（H.264 / yuv420p），用于断点续跑。"""
    vf_args: list[str] = []
    if width % 2 or height % 2:
        vf_args = ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
    cmd = [
        find_ffmpeg(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        fps_str,
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(int(crf)),
        "-pix_fmt",
        "yuv420p",
        *vf_args,
        str(output_path),
    ]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def concat_chunks(
    list_file: str | os.PathLike[str],
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    has_audio: bool,
    audio_codec: str = "",
) -> None:
    """拼接视频分片（-c:v copy）并从原视频合并音轨，输出到 output_path。"""
    cmd = [
        find_ffmpeg(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_file),
    ]
    if has_audio:
        cmd += ["-i", str(input_path)]
    cmd += ["-map", "0:v:0"]
    if has_audio:
        cmd += ["-map", "1:a:0?"]
        if str(audio_codec).lower() in ("aac", "mp3"):
            cmd += ["-c:a", "copy"]
        else:
            cmd += ["-c:a", "aac", "-b:a", "192k"]
        cmd += ["-shortest"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "copy", "-movflags", "+faststart", str(output_path)]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise FFmpegError(f"分片拼接失败（{proc.returncode}）：{err[:400] or '未知错误'}")


def open_raw_writer(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    width: int,
    height: int,
    fps_str: str,
    has_audio: bool,
    audio_codec: str,
    crf: int = 18,
    preset: str = "medium",
) -> subprocess.Popen[bytes]:
    """启动 ffmpeg 从 stdin 接收 rgb24 rawvideo 并编码为 MP4，保留原音频。"""
    audio_args: list[str] = []
    if has_audio:
        audio_args = ["-map", "1:a:0"]
        if audio_codec.lower() in ("aac", "mp3"):
            audio_args += ["-c:a", "copy"]
        else:
            audio_args += ["-c:a", "aac", "-b:a", "192k"]
    vf_args: list[str] = []
    if width % 2 or height % 2:
        vf_args = ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
    cmd = [
        find_ffmpeg(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        fps_str,
        "-i",
        "pipe:0",
        "-i",
        str(input_path),
        "-map",
        "0:v:0",
        *audio_args,
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(int(crf)),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        *vf_args,
        str(output_path),
    ]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)