"""格式转换引擎：图片用 Pillow，音视频用 FFmpeg（支持快速无损复制与重新编码）。"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from PIL import Image, ImageOps

from app.engines.common import (
    CancelledError,
    ProgressFn,
    atomic_output,
    probe_av,
    run_ffmpeg,
    unique_path,
)
from app.runtime.ffmpeg import FFmpegError

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".avif", ".gif"}
AUDIO_SUFFIXES = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv", ".mpg", ".mpeg", ".ts"}
DOCUMENT_SUFFIXES = {".docx", ".txt", ".md", ".markdown", ".html", ".htm", ".rtf"}

IMAGE_LABELS = {
    ".png": "PNG 图片",
    ".jpg": "JPEG 图片",
    ".jpeg": "JPEG 图片",
    ".webp": "WebP 图片",
    ".bmp": "BMP 图片",
    ".tif": "TIFF 图片",
    ".tiff": "TIFF 图片",
    ".avif": "AVIF 图片",
    ".gif": "GIF 图片",
}
AUDIO_LABELS = {
    ".mp3": "MP3 音频",
    ".wav": "WAV 音频",
    ".flac": "FLAC 无损音频",
    ".m4a": "M4A 音频",
    ".aac": "AAC 音频",
    ".ogg": "OGG 音频",
    ".opus": "Opus 音频",
    ".wma": "WMA 音频",
}
VIDEO_LABELS = {
    ".mp4": "MP4 视频",
    ".mov": "MOV 视频",
    ".mkv": "MKV 视频",
    ".avi": "AVI 视频",
    ".webm": "WebM 视频",
    ".m4v": "M4V 视频",
    ".flv": "FLV 视频",
    ".wmv": "WMV 视频",
    ".mpg": "MPEG-1/2 视频",
    ".mpeg": "MPEG-1/2 视频",
    ".ts": "TS 视频",
    ".gif": "GIF 动图",
}
DOCUMENT_LABELS = {
    ".docx": "Word 文稿",
    ".txt": "纯文本",
    ".md": "Markdown",
    ".markdown": "Markdown",
    ".html": "HTML 网页",
    ".htm": "HTML 网页",
    ".rtf": "RTF 富文本",
}


def media_kind(path: str | os.PathLike[str]) -> str:
    suffix = Path(path).suffix.lower()
    # GIF 可能是动图：统一按视频容器处理，避免被 Pillow 当作单帧静态图。
    if suffix == ".gif":
        return "video"
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix in AUDIO_SUFFIXES:
        return "audio"
    if suffix in VIDEO_SUFFIXES:
        return "video"
    if suffix in DOCUMENT_SUFFIXES:
        return "document"
    return "unknown"


def target_kind(suffix: str) -> str:
    s = suffix.lower()
    if s in IMAGE_SUFFIXES and s != ".gif":
        return "image"
    if s in AUDIO_SUFFIXES:
        return "audio"
    if s in VIDEO_SUFFIXES or s == ".gif":
        return "video"
    if s in DOCUMENT_SUFFIXES:
        return "document"
    return "unknown"


def target_formats_for_kind(kind: str) -> list[tuple[str, str]]:
    """返回 (扩展名, 说明) 列表，供 UI 下拉框使用。"""
    if kind == "image":
        return [
            (".png", "PNG（无损，支持透明）"),
            (".jpg", "JPG（通用照片格式）"),
            (".webp", "WebP（高压缩）"),
            (".avif", "AVIF（高压缩）"),
            (".tif", "TIFF（印刷/无损）"),
            (".bmp", "BMP（无压缩）"),
        ]
    if kind == "audio":
        return [
            (".mp3", "MP3（通用有损）"),
            (".m4a", "M4A / AAC（通用有损）"),
            (".wav", "WAV（无损 PCM）"),
            (".flac", "FLAC（无损压缩）"),
            (".ogg", "OGG（Vorbis）"),
            (".opus", "Opus（高压缩）"),
            (".wma", "WMA"),
        ]
    if kind == "video":
        return [
            (".mp4", "MP4（H.264 + AAC，最通用）"),
            (".mov", "MOV（H.264 + AAC）"),
            (".mkv", "MKV（H.264 + AAC，多音轨封装）"),
            (".m4v", "M4V（H.264 + AAC，苹果设备常用）"),
            (".webm", "WebM（VP9 + Opus，网页常用）"),
            (".avi", "AVI（MPEG-4 + MP3，老设备常用）"),
            (".flv", "FLV（H.264 + AAC，直播/旧网页常用）"),
            (".wmv", "WMV（WMV2 + WMA，Windows 旧格式）"),
            (".mpg", "MPG（MPEG-2 + MP2，DVD/老播放器）"),
            (".ts", "TS（H.264 + AAC，IPTV/切片流常用）"),
            (".gif", "GIF 动图（12fps / 宽 480）"),
            (".mp3", "只提取音频 → MP3"),
            (".m4a", "只提取音频 → M4A"),
            (".wav", "只提取音频 → WAV"),
        ]
    if kind == "document":
        return [
            (".docx", "Word 文稿（标准中文排版）"),
            (".txt", "纯文本（UTF-8）"),
            (".md", "Markdown 文稿"),
            (".html", "HTML 网页（可直接浏览器打开）"),
            (".rtf", "RTF 富文本（Word/WPS 可打开）"),
        ]
    return []


def describe_media(path: str | os.PathLike[str]) -> str:
    p = Path(path)
    kind = media_kind(p)
    suffix = p.suffix.lower()
    size_mb = p.stat().st_size / 1024**2 if p.exists() else 0.0
    if kind == "image":
        try:
            with Image.open(p) as im:
                w, h = ImageOps.exif_transpose(im).size
            return f"{IMAGE_LABELS.get(suffix, suffix)} · {w} × {h} · {size_mb:.2f} MB"
        except Exception:
            return f"{IMAGE_LABELS.get(suffix, suffix)} · {size_mb:.2f} MB"
    if kind in ("audio", "video"):
        try:
            info = probe_av(p)
            if kind == "audio":
                dur = info["duration"]
                return f"{AUDIO_LABELS.get(suffix, suffix)} · {dur:.1f}s · {size_mb:.2f} MB"
            v = info["video"] or {}
            vw, vh = info["width"], info["height"]
            # 处理旋转显示方向
            rot = 0
            for sd in v.get("side_data_list", []) or []:
                if "rotation" in sd:
                    try:
                        rot = int(round(float(sd["rotation"])))
                    except Exception:
                        pass
            if not rot:
                try:
                    rot = int(v.get("tags", {}).get("rotate", 0))
                except Exception:
                    rot = 0
            if abs(rot) % 180 == 90:
                vw, vh = vh, vw
            audio = info["audio_codec"] or "无音频"
            return (
                f"{VIDEO_LABELS.get(suffix, suffix)} · {vw} × {vh} · "
                f"{info['duration']:.1f}s · {audio} · {size_mb:.2f} MB"
            )
        except Exception:
            return f"{suffix} · {size_mb:.2f} MB"
    if kind == "document":
        try:
            from app.engines.doc_convert import describe_document

            return describe_document(p)
        except Exception:
            return f"{DOCUMENT_LABELS.get(suffix, suffix)} · {size_mb:.2f} MB"
    return f"{suffix or '未知格式'} · {size_mb:.2f} MB"


# ---------- 图片转换 ----------

def convert_image(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    quality: int = 92,
    cancel_event: threading.Event | None = None,
) -> Path:
    src = Path(input_path)
    dst = Path(output_path)
    if dst.resolve() == src.resolve():
        raise ValueError("输出路径不能与原文件相同")
    suffix = dst.suffix.lower()
    if suffix not in IMAGE_SUFFIXES or suffix == ".gif":
        raise ValueError(f"不支持的图片输出格式：{suffix}")
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")

    def write(tmp: Path) -> None:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            if suffix in (".jpg", ".jpeg", ".bmp"):
                if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                    rgba = im.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.getchannel("A"))
                    out = bg
                else:
                    out = im.convert("RGB")
                if suffix == ".bmp":
                    out.save(tmp, format="BMP")
                else:
                    out.save(tmp, format="JPEG", quality=int(quality), subsampling=0, optimize=True)
            elif suffix == ".png":
                out = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
                out.save(tmp, format="PNG", optimize=True)
            elif suffix == ".webp":
                out = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
                out.save(tmp, format="WEBP", quality=int(quality), method=4)
            elif suffix == ".avif":
                out = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
                try:
                    out.save(tmp, format="AVIF", quality=int(quality))
                except Exception as exc:  # noqa: BLE001
                    raise RuntimeError(f"当前 Pillow 不支持 AVIF 保存：{exc}") from exc
            elif suffix in (".tif", ".tiff"):
                out = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
                out.save(tmp, format="TIFF", compression="tiff_lzw")
            else:
                raise ValueError(f"不支持的图片输出格式：{suffix}")

    return atomic_output(dst, write)


# ---------- 音视频转换 ----------

def _audio_encode_args(suffix: str) -> list[str]:
    if suffix == ".mp3":
        return ["-c:a", "libmp3lame", "-b:a", "192k"]
    if suffix in (".m4a", ".aac"):
        return ["-c:a", "aac", "-b:a", "192k"]
    if suffix == ".wav":
        return ["-c:a", "pcm_s16le"]
    if suffix == ".flac":
        return ["-c:a", "flac"]
    if suffix == ".ogg":
        return ["-c:a", "libvorbis", "-q:a", "6"]
    if suffix == ".opus":
        return ["-c:a", "libopus", "-b:a", "128k"]
    if suffix == ".wma":
        return ["-c:a", "wmav2", "-b:a", "192k"]
    raise ValueError(f"不支持的音频输出格式：{suffix}")


def _can_copy_video(src_vcodec: str, src_acodec: str, dst_suffix: str) -> bool:
    v = src_vcodec.lower()
    a = src_acodec.lower()
    if dst_suffix in (".mp4", ".mov", ".m4v"):
        if v not in ("h264", "hevc", "av1", "mpeg4") and not v.startswith("h264"):
            return False
        if a and a not in ("aac", "mp3", "alac"):
            return False
        return True
    if dst_suffix == ".mkv":
        return True
    if dst_suffix == ".ts":
        return v in ("h264", "hevc", "mpeg2video", "mpeg1video", "av1") and (not a or a in ("aac", "mp3", "mp2", "ac3"))
    if dst_suffix == ".flv":
        return v in ("h264", "flv1") and (not a or a in ("aac", "mp3"))
    if dst_suffix == ".wmv":
        return v in ("wmv1", "wmv2", "msmpeg4v3") and (not a or a in ("wmav1", "wmav2", "mp3"))
    if dst_suffix in (".mpg", ".mpeg"):
        return v in ("mpeg2video", "mpeg1video") and (not a or a in ("mp2", "mp3", "ac3"))
    if dst_suffix == ".webm":
        return v in ("vp8", "vp9", "av1") and (not a or a in ("opus", "vorbis"))
    if dst_suffix == ".avi":
        return v in ("mpeg4", "h264", "mjpeg") and (not a or a in ("mp3", "ac3", "pcm_s16le"))
    return False


def _video_encode_args(src_suffix: str, dst_suffix: str, crf: int = 20) -> list[str]:
    crf_s = str(max(0, min(51, int(crf))))
    if dst_suffix in (".mp4", ".mov", ".m4v", ".mkv"):
        return [
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            crf_s,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
        ]
    if dst_suffix == ".ts":
        return [
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            crf_s,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-f",
            "mpegts",
        ]
    if dst_suffix == ".flv":
        return [
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            crf_s,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            "44100",
            "-f",
            "flv",
        ]
    if dst_suffix == ".wmv":
        return [
            "-c:v",
            "wmv2",
            "-q:v",
            "4",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "wmav2",
            "-b:a",
            "192k",
            "-ar",
            "44100",
        ]
    if dst_suffix in (".mpg", ".mpeg"):
        return [
            "-c:v",
            "mpeg2video",
            "-q:v",
            "4",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "mp2",
            "-b:a",
            "192k",
            "-ar",
            "44100",
            "-f",
            "mpeg",
        ]
    if dst_suffix == ".webm":
        return [
            "-c:v",
            "libvpx-vp9",
            "-crf",
            "32",
            "-b:v",
            "0",
            "-deadline",
            "good",
            "-cpu-used",
            "4",
            "-c:a",
            "libopus",
            "-b:a",
            "128k",
        ]
    if dst_suffix == ".avi":
        return ["-c:v", "mpeg4", "-q:v", "5", "-c:a", "libmp3lame", "-b:a", "192k"]
    if dst_suffix == ".gif":
        return []
    raise ValueError(f"不支持的视频输出格式：{dst_suffix}")


def convert_av(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    fast_copy: bool = True,
    quality: int = 92,
    crf: int = 20,
    progress_cb: ProgressFn | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    src = Path(input_path)
    dst = Path(output_path)
    if dst.resolve() == src.resolve():
        raise ValueError("输出路径不能与原文件相同")
    dst_suffix = dst.suffix.lower()
    dst_kind = target_kind(dst_suffix)
    if dst_kind not in ("audio", "video"):
        raise ValueError(f"不支持的输出格式：{dst_suffix}")
    info = probe_av(src)
    duration = float(info["duration"] or 0.0)
    src_vcodec = info["video_codec"]
    src_acodec = info["audio_codec"]
    src_has_video = bool(info["has_video"])
    src_has_audio = bool(info["has_audio"])

    if dst_kind == "audio":
        if not src_has_audio:
            raise ValueError("源文件没有音频流，无法转换为音频。")
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")

        def build_audio(copy_mode: bool, out_target: str) -> list[str]:
            args = ["-i", str(src), "-map", "0:a:0", "-vn"]
            if copy_mode:
                args += ["-c:a", "copy"]
                if dst_suffix == ".m4a":
                    args += ["-movflags", "+faststart"]
            else:
                args += _audio_encode_args(dst_suffix)
            args += [out_target]
            return args

        copy_ok = fast_copy and not (
            dst_suffix in (".m4a", ".aac") and src_acodec not in ("aac", "alac")
        ) and not (
            dst_suffix == ".mp3" and src_acodec != "mp3"
        ) and not (
            dst_suffix == ".wav" and not src_acodec.startswith("pcm_")
        ) and not (
            dst_suffix == ".flac" and src_acodec != "flac"
        ) and not (
            dst_suffix == ".ogg" and src_acodec not in ("vorbis", "opus")
        ) and not (
            dst_suffix == ".opus" and src_acodec != "opus"
        ) and not (
            dst_suffix == ".wma" and src_acodec != "wmav2"
        )

        def run_once(copy_mode: bool) -> None:
            def writer(tmp: Path) -> None:
                run_ffmpeg(
                    build_audio(copy_mode, str(tmp)),
                    duration=duration,
                    progress_cb=progress_cb,
                    cancel_event=cancel_event,
                )

            atomic_output(dst, writer)

        try:
            if copy_ok:
                if progress_cb:
                    progress_cb(0, "正在无损提取音频…")
                run_once(True)
            else:
                if progress_cb:
                    progress_cb(0, "正在转码音频…")
                run_once(False)
        except FFmpegError:
            if copy_ok and not (cancel_event and cancel_event.is_set()):
                if progress_cb:
                    progress_cb(0, "快速复制不兼容，自动改为转码…")
                run_once(False)
            else:
                raise
        return dst

    # 目标是视频
    if not src_has_video:
        raise ValueError("源文件没有视频流，无法转换为视频。")
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")
    if dst_suffix == ".gif":
        vf = "fps=12,scale=480:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"
        args = ["-i", str(src), "-an", "-vf", vf, str(dst)]
        def writer_gif(tmp: Path) -> None:
            run_ffmpeg(
                ["-i", str(src), "-an", "-vf", vf, str(tmp)],
                duration=duration,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )
        if progress_cb:
            progress_cb(0, "正在生成 GIF…")
        return atomic_output(dst, writer_gif)

    copy_ok = bool(fast_copy and _can_copy_video(src_vcodec, src_acodec if src_has_audio else "", dst_suffix))

    def build_video(copy_mode: bool) -> list[str]:
        args = ["-i", str(src), "-map", "0:v:0"]
        if src_has_audio:
            args += ["-map", "0:a:0"]
        if copy_mode:
            args += ["-c", "copy"]
        else:
            args += _video_encode_args(src.suffix.lower(), dst_suffix, crf)
            if not src_has_audio:
                args += ["-an"]
            if dst_suffix in (".mp4", ".mov", ".m4v"):
                args += ["-movflags", "+faststart"]
        if dst_suffix in (".mp4", ".mov", ".m4v") and copy_mode:
            args += ["-movflags", "+faststart"]
        return args

    def run_once(copy_mode: bool) -> None:
        def writer(tmp: Path) -> None:
            build_args = build_video(copy_mode)
            run_ffmpeg(
                [*build_args, str(tmp)],
                duration=duration,
                progress_cb=progress_cb,
                cancel_event=cancel_event,
            )

        atomic_output(dst, writer)

    try:
        if progress_cb:
            progress_cb(0, "正在无损封装（不重编码）…" if copy_ok else "正在重新编码视频…")
        run_once(copy_ok)
    except FFmpegError:
        if copy_ok and not (cancel_event and cancel_event.is_set()):
            if progress_cb:
                progress_cb(0, "快速封装不兼容，自动改为重新编码…")
            run_once(False)
        else:
            raise
    return dst


def convert_file(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    fast_copy: bool = True,
    quality: int = 92,
    crf: int = 20,
    progress_cb: ProgressFn | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """统一入口：按目标扩展名自动选图片 / 音频 / 视频管线。"""
    src = Path(input_path)
    dst = Path(output_path)
    if not src.exists() or not src.is_file():
        raise ValueError(f"源文件不存在：{src}")
    if dst.resolve() == src.resolve():
        raise ValueError("输出路径不能与原文件相同，请另存为新文件。")
    src_kind = media_kind(src)
    dst_suffix = dst.suffix.lower()
    dst_kind = target_kind(dst_suffix)
    if src_kind == "unknown":
        raise ValueError(f"不支持的源文件格式：{src.suffix}")
    if dst_kind == "unknown":
        raise ValueError(f"不支持的目标格式：{dst.suffix}")
    if dst_kind == "document" and src_kind != "document":
        raise ValueError("只有文稿文件（DOCX/TXT/MD/HTML/RTF）可以转换为文稿格式。")
    if src_kind == "document":
        if dst_kind != "document":
            raise ValueError("文稿只能转换为文稿格式（DOCX/TXT/MD/HTML/RTF）。")
        from app.engines.doc_convert import convert_document_file

        return convert_document_file(src, dst, progress_cb=progress_cb, cancel_event=cancel_event)
    if src_kind == "image":
        if dst_kind != "image":
            raise ValueError("图片只能转换为图片格式（PNG/JPG/WebP/AVIF/TIFF/BMP）。")
        if progress_cb:
            progress_cb(50, "正在转换图片…")
        saved = convert_image(src, dst, quality=quality, cancel_event=cancel_event)
        if progress_cb:
            progress_cb(100, "图片转换完成")
        return saved
    if src_kind == "audio" and dst_kind == "video":
        raise ValueError("音频文件不能直接转换为视频（没有画面）。")
    if src_kind == "video" and dst_kind == "image":
        raise ValueError("视频转图片请使用「快速高清」导出或先抽帧，当前格式转换不支持视频→静态图。")
    return convert_av(
        src,
        dst,
        fast_copy=fast_copy,
        quality=quality,
        crf=crf,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )