"""批量任务与预设工作流引擎。

- 支持单个模块批量执行：快速高清 / 格式转换 / 文稿净化 / 分离音视频；
- 支持固定串联工作流（预设）：图片高清→WebP、文稿净化→HTML；
- 支持暂停（当前文件完成后）、取消、失败项重试；
- 任务参数可保存为 `.jingying.json` 工程（由 GUI 负责读写，引擎只处理任务）。
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from app.engines.common import CancelledError, unique_path
from app.engines.convert import (
    AUDIO_SUFFIXES,
    DOCUMENT_SUFFIXES,
    IMAGE_SUFFIXES,
    VIDEO_SUFFIXES,
    convert_file,
    media_kind,
    target_kind,
)
from app.engines.doc_clean import SUPPORTED_DOC_SUFFIXES, clean_document_file

# 预设工作流：id -> 描述 / 默认参数 / 步骤
WORKFLOWS: dict[str, dict] = {
    "hd": {
        "label": "快速高清（图片 / 视频）",
        "prefix": "hd",
        "suffix": "_hd",
        "param_kind": "hd",
        "default_params": {"short_side": 1080, "scale": None, "sharpen": True, "crf": 18},
        "steps": [{"module": "hd"}],
    },
    "ai_superres": {
        "label": "AI 超分（Real-ESRGAN，模型需先下载）",
        "prefix": "ai_sr",
        "suffix": "_ai_hd",
        "param_kind": "hd",
        "note": "AI 超分：使用 Real-ESRGAN x4plus 处理图片与视频（分块推理、保留原音轨）；模型不随包下载，请先在「设置与模型」或「快速高清」页下载；输出后缀 _ai_hd",
        "default_params": {"model_key": "real-esrgan-x4plus", "short_side": 1080, "scale": None, "sharpen": False, "crf": 18},
        "steps": [{"module": "superres"}],
    },
    "privacy_mask": {
        "label": "隐私打码（自动人脸 / 敏感文字）",
        "prefix": "privacy",
        "suffix": "_privacy",
        "param_kind": "none",
        "note": "固定流程：自动检测人脸与手机号/证件/银行卡/邮箱/车牌等敏感文字，使用马赛克遮挡（块 16px、外扩 4px，保留原音轨）；模型需先按需下载 YuNet + RapidOCR，输出后缀 _privacy",
        "default_params": {"style": "mosaic", "block": 16, "radius": 18, "padding": 4, "detect_faces": True, "detect_text": True},
        "steps": [{"module": "privacy"}],
    },
    "convert": {
        "label": "格式转换（图片 / 音频 / 视频 / 文稿）",
        "prefix": "convert",
        "suffix": "_converted",
        "param_kind": "convert",
        "default_params": {"target_format": "auto", "fast_copy": True, "quality": 92},
        "steps": [{"module": "convert"}],
    },
    "doc_clean": {
        "label": "文稿净化（格式修正 + 去 AI 格式与水印）",
        "prefix": "doc",
        "suffix": "_净化",
        "param_kind": "doc_clean",
        "default_params": {"fix_format": True, "remove_ai": True, "output_format": "docx"},
        "steps": [{"module": "doc_clean"}],
    },
    "av_split": {
        "label": "分离音视频",
        "prefix": "av",
        "suffix": "",
        "param_kind": "av_split",
        "default_params": {"export_video": True, "export_audio": True, "audio_format": "copy", "audio_track": 0},
        "steps": [{"module": "av_split"}],
    },
    "hd_webp": {
        "label": "预设：图片高清 1080p → WebP",
        "prefix": "preset",
        "suffix": "_hd",
        "param_kind": "none",
        "note": "固定流程：短边 1080 Lanczos 放大 + 轻度锐化 → WebP 质量 90（仅图片；原图短边已达 1080 时跳过放大直接转 WebP）",
        "default_params": {},
        "steps": [
            {"module": "hd", "params": {"short_side": 1080, "scale": None, "sharpen": True, "crf": 18}},
            {"module": "convert", "params": {"target_format": ".webp", "quality": 90, "fast_copy": True}},
        ],
    },
    "doc_html": {
        "label": "预设：文稿净化 → HTML",
        "prefix": "preset",
        "suffix": "_净化",
        "param_kind": "none",
        "note": "固定流程：格式修正 + 去 AI 格式与水印 → 标准 DOCX → HTML（仅文稿）",
        "default_params": {},
        "steps": [
            {"module": "doc_clean", "params": {"fix_format": True, "remove_ai": True, "output_format": "docx"}},
            {"module": "convert", "params": {"target_format": ".html", "fast_copy": True, "quality": 92}},
        ],
    },
}

ALL_INPUT_SUFFIXES = IMAGE_SUFFIXES | AUDIO_SUFFIXES | VIDEO_SUFFIXES | {".gif"} | DOCUMENT_SUFFIXES


@dataclass
class BatchTask:
    uid: int
    input_path: str
    workflow: str
    params: dict = field(default_factory=dict)
    status: str = "pending"  # pending / running / done / failed / cancelled
    message: str = ""
    outputs: list[str] = field(default_factory=list)


_STEP_MODULES = {"hd", "superres", "privacy", "convert", "doc_clean", "av_split"}


def _merged_steps(workflow_id: str, params: dict | None = None) -> list[dict]:
    if workflow_id not in WORKFLOWS:
        raise ValueError(f"未知工作流：{workflow_id}")
    wf = WORKFLOWS[workflow_id]
    base = {**wf.get("default_params", {}), **(params or {})}
    steps = []
    for step in wf["steps"]:
        module = step["module"]
        if module not in _STEP_MODULES:
            raise ValueError(f"未知步骤模块：{module}")
        sp = {**base, **step.get("params", {})}
        steps.append({"module": module, "params": sp})
    if len(steps) > 1 and any(s["module"] == "av_split" for s in steps):
        raise ValueError("分离音视频不支持与其他步骤串联")
    return steps


def auto_target_format(src: str | os.PathLike[str]) -> str:
    """按源文件类型给出批量的默认目标格式。"""
    p = Path(src)
    kind = media_kind(p)
    s = p.suffix.lower()
    if kind == "image":
        return ".jpg" if s == ".png" else ".png"
    if kind == "audio":
        return ".m4a" if s == ".mp3" else ".mp3"
    if kind == "video":
        return ".mkv" if s == ".mp4" else ".mp4"
    if kind == "document":
        return ".txt" if s == ".docx" else ".docx"
    raise ValueError(f"不支持的源文件类型：{s or '无扩展名'}")


def _final_ext(module: str, sp: dict, current: Path) -> str:
    kind = media_kind(current)
    if module in ("hd", "superres"):
        if kind == "image":
            ext = current.suffix.lower()
            return ext if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff") else ".png"
        if kind == "video":
            return ".mp4"
        raise ValueError("快速高清 / AI 超分仅支持图片或视频文件")
    if module == "privacy":
        if kind == "image":
            ext = current.suffix.lower()
            return ext if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp") else ".png"
        if kind == "video":
            return ".mp4"
        raise ValueError("隐私打码仅支持图片或视频文件")
    if module == "convert":
        target = str(sp.get("target_format") or "auto").strip().lower()
        if target == "auto":
            return auto_target_format(current)
        if not target.startswith("."):
            target = "." + target
        if target_kind(target) == "unknown":
            raise ValueError(f"不支持的目标格式：{target}")
        return target
    if module == "doc_clean":
        fmt = str(sp.get("output_format") or "docx").strip().lower().lstrip(".")
        if fmt not in ("docx", "txt"):
            raise ValueError("文稿净化仅支持输出 docx 或 txt")
        return "." + fmt
    raise ValueError(f"模块不支持单文件输出：{module}")


def _intermediate_ext(module: str, sp: dict, current: Path) -> str:
    if module in ("hd", "superres"):
        return ".png" if media_kind(current) == "image" else ".mp4"
    if module == "privacy":
        return ".png" if media_kind(current) == "image" else ".mp4"
    return _final_ext(module, sp, current)


def _run_step(
    module: str,
    sp: dict,
    src: Path,
    dst: Path,
    *,
    progress_cb: Callable[[int, str], None] | None,
    cancel_event: threading.Event | None,
) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("已取消")
    if module == "hd":
        from app.engines.quick_hd import quick_hd

        kind = media_kind(src)
        if kind not in ("image", "video"):
            raise ValueError("快速高清仅支持图片或视频文件")
        kw = {
            "sharpen": bool(sp.get("sharpen", True)),
            "crf": int(sp.get("crf", 18)),
            "quality": int(sp.get("quality", 95)),
        }
        scale = sp.get("scale")
        short_side = sp.get("short_side")
        if scale not in (None, ""):
            kw["scale"] = float(scale)
        else:
            kw["short_side"] = int(short_side) if short_side not in (None, "") else 1080
        quick_hd(src, dst, progress_cb=progress_cb, cancel_event=cancel_event, **kw)
    elif module == "superres":
        from app.engines.model_manager import model_path
        from app.engines.quick_hd import compute_target
        from app.engines.superres import upscale_image_file, upscale_video_file
        from app.runtime.ffmpeg import probe_video

        kind = media_kind(src)
        if kind not in ("image", "video"):
            raise ValueError("AI 超分仅支持图片或视频文件")
        key = str(sp.get("model_key") or "real-esrgan-x4plus")
        if key not in ("real-esrgan-x4plus", "real-esrgan-x4v3"):
            raise ValueError(f"不支持的 AI 超分模型：{key}")
        weights = Path(model_path(key))
        if not weights.exists():
            raise ValueError("AI 超分模型尚未下载，请先在「设置与模型」或「快速高清」页下载 Real-ESRGAN 模型")
        if kind == "image":
            from PIL import Image, ImageOps

            with Image.open(src) as im:
                w, h = ImageOps.exif_transpose(im).size
        else:
            info = probe_video(src)
            w, h = info.width, info.height
        scale = sp.get("scale")
        short_side = sp.get("short_side")
        if scale not in (None, ""):
            tw, _th = compute_target(w, h, scale=float(scale))
        else:
            tw, _th = compute_target(w, h, short_side=int(short_side) if short_side not in (None, "") else 1080)
        arch = "x4plus" if key == "real-esrgan-x4plus" else "x4v3"
        if kind == "image":
            upscale_image_file(
                src, dst, weights_path=str(weights), arch=arch, out_scale=tw / float(w),
                sharp=bool(sp.get("sharpen", False)), progress_cb=progress_cb, cancel_event=cancel_event,
            )
        else:
            upscale_video_file(
                src, dst, weights_path=str(weights), arch=arch, scale=tw / float(w),
                crf=int(sp.get("crf", 18)), progress_cb=progress_cb, cancel_event=cancel_event,
            )
    elif module == "privacy":
        from app.engines.privacy import mask_image_file, mask_video_file

        kind = media_kind(src)
        if kind not in ("image", "video"):
            raise ValueError("隐私打码仅支持图片或视频文件")
        kw = {
            "detect_faces": bool(sp.get("detect_faces", True)),
            "detect_text": bool(sp.get("detect_text", True)),
            "style": str(sp.get("style") or "mosaic"),
            "block": int(sp.get("block", 16)),
            "radius": int(sp.get("radius", 18)),
            "padding": int(sp.get("padding", 4)),
        }
        try:
            if kind == "image":
                if progress_cb:
                    progress_cb(10, "正在检测并打码图片…")
                mask_image_file(src, dst, None, **kw)
                if progress_cb:
                    progress_cb(100, "隐私打码完成")
            else:
                def on_frame(done_n: int, total_n: int) -> None:
                    if progress_cb:
                        pct = int(done_n * 100 / max(1, total_n))
                        progress_cb(pct, f"打码视频 {done_n}/{total_n} 帧")

                mask_video_file(src, dst, None, progress_cb=on_frame, cancel_event=cancel_event, **kw)
        except FileNotFoundError as exc:
            raise ValueError(f"隐私打码模型尚未下载，请先在「设置与模型」页按需下载 YuNet 人脸与 RapidOCR 模型（{exc}）") from exc
    elif module == "convert":
        target = str(sp.get("target_format") or "auto").strip().lower()
        if target == "auto":
            target = auto_target_format(src)
        if not target.startswith("."):
            target = "." + target
        if target_kind(target) == "unknown":
            raise ValueError(f"不支持的目标格式：{target}")
        convert_file(
            src,
            dst,
            fast_copy=bool(sp.get("fast_copy", True)),
            quality=int(sp.get("quality", 92)),
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
    elif module == "doc_clean":
        if src.suffix.lower() not in SUPPORTED_DOC_SUFFIXES:
            raise ValueError(f"文稿净化仅支持 .docx/.txt/.md，当前为 {src.suffix.lower() or '未知格式'}")
        fix_format = bool(sp.get("fix_format", True))
        remove_ai = bool(sp.get("remove_ai", True))
        if not fix_format and not remove_ai:
            raise ValueError("请至少启用「格式修正」或「去 AI 格式与水印」中的一项")
        if progress_cb:
            progress_cb(20, "正在净化文稿…")
        clean_document_file(src, dst, fix_format=fix_format, remove_ai=remove_ai)
        if progress_cb:
            progress_cb(100, "文稿净化完成")
    else:  # pragma: no cover
        raise ValueError(f"未知步骤模块：{module}")


def _run_av_split(
    src: Path,
    sp: dict,
    output_dir: Path,
    *,
    progress_cb: Callable[[int, str], None] | None,
    cancel_event: threading.Event | None,
) -> list[str]:
    from app.engines.av_split import split_av

    export_video = bool(sp.get("export_video", True))
    export_audio = bool(sp.get("export_audio", True))
    if not export_video and not export_audio:
        raise ValueError("请至少选择导出无声视频或导出音频")
    res = split_av(
        src,
        export_video=export_video,
        export_audio=export_audio,
        audio_format=str(sp.get("audio_format") or "copy"),
        audio_track=int(sp.get("audio_track") or 0),
        output_dir=output_dir,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )
    return [p for p in (res.get("video"), res.get("audio")) if p]


def run_workflow(
    input_path: str | os.PathLike[str],
    workflow_id: str,
    params: dict | None = None,
    *,
    output_dir: str | os.PathLike[str] | None = None,
    work_dir: str | os.PathLike[str] | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> list[str]:
    """对单个文件执行工作流，返回输出文件路径列表。不修改源文件。"""
    src = Path(input_path)
    if not src.exists() or not src.is_file():
        raise ValueError(f"文件不存在：{src}")
    steps = _merged_steps(workflow_id, params)
    wf = WORKFLOWS[workflow_id]
    out_base = Path(output_dir) if output_dir else src.parent
    out_base.mkdir(parents=True, exist_ok=True)

    if workflow_id == "hd_webp":
        if media_kind(src) != "image":
            raise ValueError("该预设仅支持图片文件（PNG / JPG / WebP / BMP / TIFF）")
        try:
            from PIL import Image

            with Image.open(src) as im:
                w, h = im.size
            if min(w, h) >= 1080:
                # 已经达到 1080p 短边：跳过放大步骤，直接转 WebP
                steps = [steps[-1]]
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"读取图片失败：{exc}") from exc
    if workflow_id == "doc_html":
        if src.suffix.lower() not in SUPPORTED_DOC_SUFFIXES:
            raise ValueError("该预设仅支持 .docx / .txt / .md 文稿")

    if len(steps) == 1 and steps[0]["module"] == "av_split":
        return _run_av_split(src, steps[0]["params"], out_base, progress_cb=progress_cb, cancel_event=cancel_event)

    if work_dir:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="jingying_batch_", dir=str(work_dir) if work_dir else None))
    current = src
    try:
        last_dest: Path | None = None
        for idx, step in enumerate(steps):
            module = step["module"]
            sp = step["params"]
            last = idx == len(steps) - 1
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError("已取消")
            if last:
                ext = _final_ext(module, sp, current)
                suffix = str(wf.get("suffix") or "")
                dest = unique_path(out_base / f"{src.stem}{suffix}{ext}")
            else:
                ext = _intermediate_ext(module, sp, current)
                dest = tmp_dir / f"{idx:02d}_{src.stem}{ext}"
            _run_step(module, sp, current, dest, progress_cb=progress_cb, cancel_event=cancel_event)
            if not dest.exists():
                raise RuntimeError(f"步骤未生成输出文件：{dest}")
            current = dest
            last_dest = dest
        return [str(last_dest)] if last_dest else []
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def run_batch(
    tasks: list[BatchTask],
    *,
    output_dir: str | os.PathLike[str] | None = None,
    work_dir: str | os.PathLike[str] | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    task_cb: Callable[[int, str, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    pause_event: threading.Event | None = None,
) -> dict:
    """顺序执行批量任务。

    progress_cb(done, total, msg)：跨任务总体进度（total = 任务数 × 100）；
    task_cb(uid, status, message)：任务状态变化；
    pause_event：在两个文件之间等待暂停；cancel_event：中断当前文件并取消剩余任务。
    返回统计 {"total","done","failed","cancelled"}。
    """
    todo = [t for t in tasks if t.status in ("pending", "failed", "running")]
    total = len(todo)
    if progress_cb:
        progress_cb(0, max(1, total * 100), f"共 {total} 个文件，准备开始…")

    def emit(uid: int, status: str, message: str = "") -> None:
        if task_cb:
            task_cb(uid, status, message)

    for i, task in enumerate(todo):
        # 取消或暂停（仅任务间隙生效）
        while True:
            if cancel_event is not None and cancel_event.is_set():
                task.status = "cancelled"
                task.message = "已取消"
                emit(task.uid, task.status, task.message)
                for rest in todo[i + 1 :]:
                    rest.status = "cancelled"
                    rest.message = "队列已取消"
                    emit(rest.uid, rest.status, rest.message)
                if progress_cb:
                    progress_cb(total * 100, max(1, total * 100), f"已取消（完成 {i}/{total} 个）")
                return _summarize(tasks)
            if pause_event is not None and pause_event.is_set():
                time.sleep(0.05)
                continue
            break

        task.status = "running"
        task.message = ""
        task.outputs = []
        emit(task.uid, task.status, "处理中")
        base = i * 100

        def on_step_progress(pct: int, msg: str = "", _task=task, _i=i, _base=base) -> None:
            if progress_cb:
                pct_i = max(0, min(100, int(pct)))
                progress_cb(_base + pct_i, max(1, total * 100), f"[{_i + 1}/{total}] {_task.input_path.split(os.sep)[-1]} · {msg or f'{pct_i}%'}")

        try:
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError("已取消")
            outs = run_workflow(
                task.input_path,
                task.workflow,
                task.params,
                output_dir=output_dir,
                work_dir=work_dir,
                progress_cb=on_step_progress,
                cancel_event=cancel_event,
            )
            task.outputs = list(outs)
            task.status = "done"
            task.message = "；".join(Path(o).name for o in outs) or "完成"
            emit(task.uid, task.status, task.message)
            if progress_cb:
                progress_cb(base + 100, max(1, total * 100), f"[{i + 1}/{total}] 完成：{Path(task.input_path).name}")
        except CancelledError:
            task.status = "cancelled"
            task.message = "已取消"
            emit(task.uid, task.status, task.message)
            for rest in todo[i + 1 :]:
                rest.status = "cancelled"
                rest.message = "队列已取消"
                emit(rest.uid, rest.status, rest.message)
            if progress_cb:
                progress_cb(base + 100, max(1, total * 100), f"已取消（完成 {i}/{total} 个）")
            return _summarize(tasks)
        except Exception as exc:  # noqa: BLE001 - 单文件失败不中断队列
            task.status = "failed"
            task.message = str(exc) or exc.__class__.__name__
            emit(task.uid, task.status, task.message)
            if progress_cb:
                progress_cb(base + 100, max(1, total * 100), f"[{i + 1}/{total}] 失败：{Path(task.input_path).name} · {task.message[:80]}")

    summary = _summarize(tasks)
    if progress_cb:
        progress_cb(total * 100, max(1, total * 100), "批量处理完成")
    return summary


def _summarize(tasks: list[BatchTask]) -> dict:
    return {
        "total": len(tasks),
        "done": sum(1 for t in tasks if t.status == "done"),
        "failed": sum(1 for t in tasks if t.status == "failed"),
        "cancelled": sum(1 for t in tasks if t.status == "cancelled"),
        "pending": sum(1 for t in tasks if t.status == "pending"),
    }


def collect_input_files(paths: list[str | os.PathLike[str]], *, recursive: bool = True) -> list[str]:
    """把文件/文件夹列表展开为去重后的受支持文件列表（目录递归）。"""
    out: list[str] = []
    seen: set[str] = set()
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            candidates = [p]
        elif p.is_dir():
            candidates = sorted(p.rglob("*") if recursive else p.glob("*"))
        else:
            continue
        for c in candidates:
            if not c.is_file():
                continue
            if c.suffix.lower() not in ALL_INPUT_SUFFIXES:
                continue
            key = str(c.resolve())
            if key not in seen:
                seen.add(key)
                out.append(str(c))
    return out