"""隐私打码引擎：人脸检测 + OCR 敏感文字识别 + 马赛克/模糊/纯色遮挡（图片/视频）。

- 人脸检测：优先 OpenCV YuNet（若本地放有 ONNX 模型），否则回退 OpenCV 自带
  Haar 级联分类器，不联网、不依赖额外模型下载。
- 敏感文字：复用 RapidOCR 模型（按需下载），识别手机号、身份证号、银行卡号、
  邮箱与车牌号，直接遮挡整行文字框。
- 遮挡样式：马赛克（块大小可调）、高斯模糊（半径可调）、纯色块。
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from app.engines.common import CancelledError
from app.engines.image_ops import load_image, save_image
from app.engines.ocr import OcrLine, merge_boxes
from app.runtime.ffmpeg import (
    FFmpegError,
    open_raw_reader,
    open_raw_writer,
    probe_video,
)

ProgressCallback = Callable[[int, int], None]

SENSITIVE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("id_card", re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)")),
    ("phone", re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")),
    ("bank_card", re.compile(r"(?<!\d)(?:\d[ -]?){16,19}(?!\d)")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("license_plate", re.compile(r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领][A-Z][A-Z0-9]{4,6}")),
]
SENSITIVE_LABELS = {
    "phone": "手机号",
    "id_card": "身份证号",
    "bank_card": "银行卡号",
    "email": "邮箱",
    "license_plate": "车牌号",
}
MASK_STYLES = {"mosaic": "马赛克", "blur": "高斯模糊", "solid": "纯色遮挡"}


@dataclass
class SensitiveMatch:
    kind: str
    label: str
    text: str
    score: float
    box: tuple[int, int, int, int]

    def as_dict(self) -> dict:
        return asdict(self)


def expand_region(box: tuple[float, float, float, float], width: int, height: int, pad: int = 0) -> tuple[int, int, int, int]:
    x, y, w, h = box
    x0 = max(0, int(round(min(x, x + w))) - int(pad))
    y0 = max(0, int(round(min(y, y + h))) - int(pad))
    x1 = min(width, int(round(max(x, x + w))) + int(pad))
    y1 = min(height, int(round(max(y, y + h))) + int(pad))
    return x0, y0, max(0, x1 - x0), max(0, y1 - y0)


def parse_manual_regions(text: str) -> list[tuple[int, int, int, int]]:
    """解析手动区域输入：``x,y,w,h``，可用分号/换行分隔多个矩形。"""
    out: list[tuple[int, int, int, int]] = []
    raw = (text or "").replace("；", ";").replace("\n", ";").strip()
    if not raw:
        return out
    for part in raw.split(";"):
        part = part.strip()
        if not part:
            continue
        fields = [p.strip() for p in re.split(r"[,，\s]+", part) if p.strip()]
        if len(fields) != 4:
            raise ValueError(f"手动区域格式应为 x,y,w,h：{part}")
        try:
            x, y, w, h = (int(float(v)) for v in fields)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"手动区域包含非数字：{part}") from exc
        if w <= 0 or h <= 0:
            raise ValueError(f"手动区域宽高必须大于 0：{part}")
        out.append((max(0, x), max(0, y), w, h))
    return out


def merge_privacy_regions(
    regions: list[tuple[float, float, float, float]], width: int, height: int, *, pad: int = 0
) -> list[tuple[int, int, int, int]]:
    boxes = []
    for reg in regions:
        x0, y0, w, h = expand_region(reg, width, height, pad)
        if w >= 2 and h >= 2:
            boxes.append((x0, y0, w, h))
    merged = merge_boxes(boxes, iou_threshold=0.08, pad=0)
    return [expand_region(b, width, height, 0) for b in merged]


class FaceDetector:
    """OpenCV 人脸检测：YuNet（可选）或 Haar 级联（内置，零额外下载）。"""

    def __init__(self, *, min_face: int = 28, score_threshold: float = 0.55) -> None:
        self.min_face = int(min_face)
        self.score_threshold = float(score_threshold)
        self._yunet_path: Path | None = None
        self._yunet = None
        self._haar = None
        self._load_lock = threading.Lock()

    def _find_yunet(self) -> Path | None:
        env = os.environ.get("JINGYING_YUNET_PATH", "").strip()
        candidates = [Path(env)] if env else []
        try:
            from app.engines.model_manager import model_path

            candidates.append(model_path("yunet-face"))
        except Exception:  # noqa: BLE001
            pass
        from app.runtime.paths import models_dir

        candidates += [
            models_dir() / "face_detection_yunet_2023mar.onnx",
            Path(__file__).resolve().parents[2] / "models" / "face_detection_yunet_2023mar.onnx",
        ]
        for p in candidates:
            if p.exists():
                return p
        return None

    def _ensure_loaded(self) -> None:
        if self._yunet is not None or self._haar is not None:
            return
        with self._load_lock:
            if self._yunet is not None or self._haar is not None:
                return
            path = self._find_yunet()
            if path is not None:
                try:
                    self._yunet_path = path
                    self._yunet = cv2.FaceDetectorYN.create(
                        str(path), "", (320, 320), self.score_threshold, 0.3, 5000
                    )
                    return
                except Exception:  # noqa: BLE001
                    self._yunet = None
            xml = Path(getattr(cv2, "data", None).haarcascades) / "haarcascade_frontalface_default.xml" if getattr(cv2, "data", None) else None
            if xml is not None and xml.exists():
                cascade = cv2.CascadeClassifier(str(xml))
                if not cascade.empty():
                    self._haar = cascade

    def backend(self) -> str:
        self._ensure_loaded()
        if self._yunet is not None:
            return "yunet"
        if self._haar is not None:
            return "haar"
        return "none"

    def detect(self, rgb: np.ndarray, *, expand: float = 0.12) -> list[tuple[int, int, int, int]]:
        if rgb is None or getattr(rgb, "ndim", 0) != 3:
            return []
        h, w = rgb.shape[:2]
        if h < 8 or w < 8:
            return []
        self._ensure_loaded()
        boxes: list[tuple[int, int, int, int]] = []
        if self._yunet is not None:
            try:
                self._yunet.setInputSize((w, h))
                _rc, faces = self._yunet.detect(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
                if faces is not None:
                    for row in faces:
                        vals = [float(v) for v in row[:15]]
                        x, y, bw, bh = vals[0], vals[1], vals[2], vals[3]
                        score = vals[14] if len(vals) > 14 else 1.0
                        if score < self.score_threshold:
                            continue
                        boxes.append(expand_region((x, y, bw, bh), w, h, 0))
            except Exception:  # noqa: BLE001
                boxes = []
        elif self._haar is not None:
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            faces = self._haar.detectMultiScale(
                gray,
                scaleFactor=1.1,
                minNeighbors=4,
                minSize=(self.min_face, self.min_face),
            )
            for x, y, bw, bh in faces:
                boxes.append(expand_region((float(x), float(y), float(bw), float(bh)), w, h, 0))
        if not boxes:
            return []
        scaled = []
        for x, y, bw, bh in boxes:
            ex = int(round(bw * expand))
            ey = int(round(bh * expand))
            scaled.append((max(0, x - ex), max(0, y - ey), bw + 2 * ex, bh + 2 * ey))
        return merge_boxes(scaled, iou_threshold=0.2, pad=2)


def detect_sensitive_text(
    lines: list[OcrLine],
    *,
    kinds: list[str] | None = None,
    min_score: float = 0.45,
) -> list[SensitiveMatch]:
    """在 OCR 文字行中查找敏感信息，返回按文字行框定位的匹配列表。"""
    allowed = set(kinds) if kinds else {k for k, _ in SENSITIVE_PATTERNS}
    out: list[SensitiveMatch] = []
    seen: set[tuple[int, int, int, int]] = set()
    for line in lines:
        if line.score < float(min_score):
            continue
        text = line.text.strip()
        if not text:
            continue
        for kind, pattern in SENSITIVE_PATTERNS:
            if kind not in allowed:
                continue
            m = pattern.search(text)
            if not m:
                continue
            key = line.box
            if key in seen:
                break
            seen.add(key)
            out.append(
                SensitiveMatch(
                    kind=kind,
                    label=SENSITIVE_LABELS.get(kind, kind),
                    text=m.group(0),
                    score=round(float(line.score), 3),
                    box=tuple(int(v) for v in line.box),  # type: ignore[arg-type]
                )
            )
            break
    return out


def detect_privacy_targets(
    rgb: np.ndarray,
    *,
    detect_faces: bool = True,
    detect_text: bool = True,
    sensitive_kinds: list[str] | None = None,
    face_detector: FaceDetector | None = None,
    ocr_engine=None,
) -> dict:
    """对单帧执行人脸/敏感文字检测，返回详情与合并后的区域。"""
    h, w = rgb.shape[:2]
    faces: list[tuple[int, int, int, int]] = []
    matches: list[SensitiveMatch] = []
    lines: list[OcrLine] = []
    if detect_faces:
        detector = face_detector or FaceDetector()
        faces = detector.detect(rgb)
    if detect_text:
        from app.engines.ocr import get_ocr_engine

        engine = ocr_engine or get_ocr_engine()
        lines = engine.recognize(rgb)
        matches = detect_sensitive_text(lines, kinds=sensitive_kinds)
    regions = list(faces) + [m.box for m in matches]
    merged = merge_privacy_regions(regions, w, h, pad=0)
    return {
        "faces": faces,
        "text_matches": matches,
        "ocr_lines": lines,
        "regions": merged,
    }


def apply_privacy_mask(
    rgb: np.ndarray,
    regions: list[tuple[float, float, float, float]],
    *,
    style: str = "mosaic",
    block: int = 16,
    radius: int = 18,
    color: tuple[int, int, int] = (15, 15, 15),
    padding: int = 0,
) -> np.ndarray:
    """对若干矩形区域打码/模糊/纯色遮挡，返回新 RGB 数组（不修改输入）。"""
    if style not in MASK_STYLES:
        raise ValueError(f"未知打码样式：{style}")
    if rgb is None or getattr(rgb, "ndim", 0) != 3:
        raise ValueError("输入必须是 RGB 图像")
    out = np.ascontiguousarray(rgb[:, :, :3]).copy()
    h, w = out.shape[:2]
    for reg in regions:
        x0, y0, bw, bh = expand_region(reg, w, h, padding)
        if bw < 2 or bh < 2:
            continue
        roi = out[y0 : y0 + bh, x0 : x0 + bw]
        if style == "solid":
            roi[:, :] = np.asarray(color, dtype=np.uint8)[:3]
            continue
        if style == "mosaic":
            bs = max(2, int(block))
            sw = max(1, int(np.ceil(bw / bs)))
            sh = max(1, int(np.ceil(bh / bs)))
            small = cv2.resize(roi, (sw, sh), interpolation=cv2.INTER_AREA)
            pixel = cv2.resize(small, (bw, bh), interpolation=cv2.INTER_NEAREST)
            out[y0 : y0 + bh, x0 : x0 + bw] = pixel
            continue
        # 高斯模糊：对较大区域做多次模糊以彻底隐藏细节
        r = max(1, int(radius))
        k = r * 2 + 1
        if k > 1 and (k % 2) == 0:
            k += 1
        # 高斯核过大时先缩小再模糊，避免性能骤降
        work = roi
        down = 1
        max_k = 61
        if k > max_k:
            down = int(np.ceil(k / float(max_k)))
            work = cv2.resize(roi, (max(1, bw // down), max(1, bh // down)), interpolation=cv2.INTER_AREA)
            k2 = max(3, (k // down) | 1)
        else:
            k2 = k
        blurred = cv2.GaussianBlur(work, (k2, k2), 0)
        if down > 1:
            blurred = cv2.resize(blurred, (bw, bh), interpolation=cv2.INTER_LINEAR)
        out[y0 : y0 + bh, x0 : x0 + bw] = blurred
    return out


def mask_image_file(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    regions: list[tuple[float, float, float, float]] | None = None,
    *,
    detect_faces: bool = False,
    detect_text: bool = False,
    sensitive_kinds: list[str] | None = None,
    style: str = "mosaic",
    block: int = 16,
    radius: int = 18,
    color: tuple[int, int, int] = (15, 15, 15),
    padding: int = 4,
) -> dict:
    """对图片执行隐私打码并导出；regions 为手动框，另外可叠加自动检测。"""
    src = Path(input_path)
    dst = Path(output_path)
    if src.resolve() == dst.resolve():
        raise ValueError("输出路径不能与原图相同，请另存为新文件")
    rgb, alpha, _fmt = load_image(src)
    h, w = rgb.shape[:2]
    boxes: list[tuple[float, float, float, float]] = list(regions or [])
    info = {"faces": [], "text_matches": []}
    if detect_faces or detect_text:
        found = detect_privacy_targets(
            rgb, detect_faces=detect_faces, detect_text=detect_text, sensitive_kinds=sensitive_kinds
        )
        boxes += list(found["regions"])
        info = found
    merged = merge_privacy_regions(boxes, w, h, pad=int(padding))
    if not merged:
        raise ValueError("未检测到或未指定需要打码的区域")
    result = apply_privacy_mask(
        rgb, merged, style=style, block=block, radius=radius, color=color, padding=0
    )
    saved = save_image(dst, result, alpha=alpha, quality=95)
    return {
        "output": str(saved),
        "regions": merged,
        "faces": info.get("faces", []),
        "text_matches": [m.as_dict() if hasattr(m, "as_dict") else m for m in info.get("text_matches", [])],
    }


def mask_video_file(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    regions: list[tuple[float, float, float, float]] | None = None,
    *,
    detect_faces: bool = True,
    detect_text: bool = False,
    sensitive_kinds: list[str] | None = None,
    style: str = "mosaic",
    block: int = 16,
    radius: int = 18,
    color: tuple[int, int, int] = (15, 15, 15),
    padding: int = 4,
    face_interval: int = 5,
    text_interval: int = 30,
    crf: int = 18,
    preset: str = "medium",
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> dict:
    """对视频逐帧打码，保留原音频；人脸/敏感文字按间隔抽帧检测并复用结果。"""
    src = Path(input_path)
    dst = Path(output_path)
    if src.resolve() == dst.resolve():
        raise ValueError("输出路径不能与原视频相同，请另存为新文件")
    info = probe_video(src)
    w, h = int(info.width), int(info.height)
    total = int(info.nb_frames) or 0
    manual = [tuple(map(float, r)) for r in (regions or [])]
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst.with_name(f"{dst.stem}.privacy{dst.suffix or '.mp4'}")
    if tmp_path.exists():
        tmp_path.unlink()
    reader = writer = None
    frame_bytes = w * h * 3
    face_det = FaceDetector() if detect_faces else None
    last_faces: list[tuple[int, int, int, int]] = []
    last_text: list[tuple[int, int, int, int]] = []
    done = 0
    found_faces: set = set()
    found_text: dict = {}
    try:
        reader = open_raw_reader(src, w, h)
        writer = open_raw_writer(
            src,
            tmp_path,
            w,
            h,
            info.fps_str,
            info.has_audio,
            info.audio_codec,
            crf=crf,
            preset=preset,
        )
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise CancelledError("已取消")
            raw = reader.stdout.read(frame_bytes) if reader.stdout else b""
            if not raw:
                break
            if len(raw) < frame_bytes:
                raise FFmpegError("解码帧数据不完整，处理中止")
            frame = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3).copy()
            current: list[tuple[float, float, float, float]] = list(manual)
            if detect_faces and face_det is not None and (done % max(1, face_interval) == 0):
                last_faces = face_det.detect(frame)
                for fb in last_faces:
                    found_faces.add(fb)
            if detect_text and (done % max(1, text_interval) == 0):
                from app.engines.ocr import get_ocr_engine

                try:
                    lines = get_ocr_engine().recognize(frame)
                except FileNotFoundError:
                    lines = []
                matches = detect_sensitive_text(lines, kinds=sensitive_kinds)
                last_text = [m.box for m in matches]
                for m in matches:
                    found_text[m.box] = m
            if detect_faces:
                current += list(last_faces)
            if detect_text:
                current += list(last_text)
            merged = merge_privacy_regions(current, w, h, pad=0)
            result = apply_privacy_mask(
                frame, merged, style=style, block=block, radius=radius, color=color, padding=padding
            )
            try:
                writer.stdin.write(result.tobytes())  # type: ignore[union-attr]
            except BrokenPipeError as exc:
                err = ""
                try:
                    err = writer.stderr.read().decode("utf-8", errors="replace") if writer.stderr else ""
                except Exception:  # noqa: BLE001
                    pass
                raise FFmpegError(f"FFmpeg 编码进程提前退出：{err.strip()[:400]}") from exc
            done += 1
            if progress_cb:
                progress_cb(done, total or done)
        if writer.stdin:
            writer.stdin.close()
        w_rc = writer.wait()
        try:
            reader.wait(timeout=10)
        except Exception:  # noqa: BLE001
            pass
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("已取消")
        if w_rc != 0:
            err = writer.stderr.read().decode("utf-8", errors="replace").strip() if writer.stderr else ""
            raise FFmpegError(f"FFmpeg 编码失败（{w_rc}）：{err[:400] or '未知错误'}")
        if not tmp_path.exists() or tmp_path.stat().st_size == 0:
            raise FFmpegError("导出失败：输出文件为空")
        os.replace(tmp_path, dst)
        return {
            "output": str(dst),
            "frames": done,
            "faces": len(found_faces),
            "text_matches": len(found_text),
        }
    except BaseException:
        for proc in (writer, reader):
            if proc is None:
                continue
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except Exception:  # noqa: BLE001
                        proc.kill()
            except Exception:  # noqa: BLE001
                pass
            for attr in ("stdin", "stdout", "stderr"):
                stream = getattr(proc, attr, None)
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:  # noqa: BLE001
                        pass
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise