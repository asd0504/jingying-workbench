"""OCR 文字识别与水印候选框启发式规则（RapidOCR PP-OCRv4 ONNX）。

模型不随安装包分发：首次使用 OCR 自动选区/隐私打码时由统一模型弹窗按需下载
到模型目录下的 ``rapidocr-v4/``，仅 3 个 ONNX 文件（约 16.2 MB），CPU 即可运行。
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, asdict
from pathlib import Path

import cv2
import numpy as np

DET_NAME = "ch_PP-OCRv4_det_infer.onnx"
REC_NAME = "ch_PP-OCRv4_rec_infer.onnx"
CLS_NAME = "ch_ppocr_mobile_v2.0_cls_infer.onnx"
MODEL_FILES = (DET_NAME, REC_NAME, CLS_NAME)


@dataclass
class OcrLine:
    text: str
    score: float
    box: tuple[int, int, int, int]
    polygon: list[tuple[float, float]] | None = None

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class WatermarkCandidate:
    text: str
    score: float
    box: tuple[int, int, int, int]
    reason: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


_ENGINE_LOCK = threading.Lock()
_ENGINE: "OcrEngine | None" = None


def find_ocr_models() -> Path:
    """返回 OCR 模型目录；不存在或不完整时抛出带下载指引的异常。"""
    env = os.environ.get("JINGYING_OCR_DIR", "").strip()
    from app.runtime.paths import models_dir

    candidates = [Path(env)] if env else []
    candidates.append(models_dir() / "rapidocr-v4")
    candidates.append(Path(__file__).resolve().parents[2] / "models" / "rapidocr-v4")
    for root in candidates:
        if all((root / name).exists() for name in MODEL_FILES):
            return root
    raise FileNotFoundError(
        f"未找到 OCR 模型（{models_dir() / 'rapidocr-v4'}）。请在弹窗或「设置与模型」页按需下载 RapidOCR 模型（约 16.2 MB）。"
    )


def ocr_models_ready() -> bool:
    try:
        find_ocr_models()
        return True
    except FileNotFoundError:
        return False


class OcrEngine:
    """RapidOCR 的薄封装：延迟加载 onnxruntime，限制线程数降低 CPU 占用。"""

    def __init__(
        self,
        model_dir: str | os.PathLike[str] | None = None,
        *,
        text_score: float = 0.5,
        threads: int | None = None,
    ) -> None:
        self.model_dir = Path(model_dir) if model_dir else find_ocr_models()
        self.text_score = float(text_score)
        self.threads = int(threads if threads is not None else max(1, min(4, (os.cpu_count() or 2) // 2)))
        self._engine = None
        self._load_lock = threading.Lock()

    def _ensure_engine(self):
        if self._engine is None:
            with self._load_lock:
                if self._engine is None:
                    missing = [n for n in MODEL_FILES if not (self.model_dir / n).exists()]
                    if missing:
                        raise FileNotFoundError(f"OCR 模型文件缺失：{', '.join(missing)}")
                    from rapidocr_onnxruntime import RapidOCR

                    self._engine = RapidOCR(
                        det_model_path=str(self.model_dir / DET_NAME),
                        rec_model_path=str(self.model_dir / REC_NAME),
                        cls_model_path=str(self.model_dir / CLS_NAME),
                        text_score=self.text_score,
                        intra_op_num_threads=self.threads,
                        inter_op_num_threads=1,
                    )
        return self._engine

    def unload(self) -> None:
        self._engine = None

    def recognize(self, rgb: np.ndarray) -> list[OcrLine]:
        """识别 RGB 图像中的文字行，返回按从上到下排序的 OcrLine 列表。"""
        if rgb is None or getattr(rgb, "ndim", 0) != 3:
            raise ValueError("OCR 输入必须是 RGB 图像")
        arr = np.ascontiguousarray(rgb[:, :, :3])
        if arr.dtype != np.uint8:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        h, w = arr.shape[:2]
        if h < 8 or w < 8:
            return []
        scale = 1.0
        max_side = max(h, w)
        work = arr
        if max_side > 1920:
            scale = 1920.0 / float(max_side)
            work = cv2.resize(arr, (max(8, int(round(w * scale))), max(8, int(round(h * scale)))), interpolation=cv2.INTER_AREA)
        bgr = cv2.cvtColor(work, cv2.COLOR_RGB2BGR)
        engine = self._ensure_engine()
        out = engine(bgr)
        raw = out[0] if isinstance(out, tuple) else out
        lines: list[OcrLine] = []
        if not raw:
            return lines
        for item in raw:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue
            poly, text, score = item[0], str(item[1]), float(item[2])
            try:
                pts = [(float(p[0]) / scale, float(p[1]) / scale) for p in poly]
            except Exception:  # noqa: BLE001
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            x0 = max(0, int(round(min(xs))))
            y0 = max(0, int(round(min(ys))))
            x1 = min(w, int(round(max(xs))))
            y1 = min(h, int(round(max(ys))))
            if x1 - x0 < 2 or y1 - y0 < 2:
                continue
            lines.append(OcrLine(text=text.strip(), score=score, box=(x0, y0, x1 - x0, y1 - y0), polygon=pts))
        lines.sort(key=lambda ln: (ln.box[1], ln.box[0]))
        return lines


def get_ocr_engine(model_dir: str | os.PathLike[str] | None = None) -> OcrEngine:
    """进程内单例，避免重复加载 ONNX 会话。"""
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None:
            _ENGINE = OcrEngine(model_dir=model_dir)
        return _ENGINE


def reset_ocr_engine() -> None:
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is not None:
            try:
                _ENGINE.unload()
            except Exception:  # noqa: BLE001
                pass
        _ENGINE = None


def _box_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax0, ay0, aw, ah = a
    bx0, by0, bw, bh = b
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax0 + aw, bx0 + bw), min(ay0 + ah, by0 + bh)
    iw, ih = max(0, ix1 - ix0), max(0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    return inter / float(aw * ah + bw * bh - inter)


def merge_boxes(
    boxes: list[tuple[int, int, int, int]], *, iou_threshold: float = 0.15, pad: int = 0
) -> list[tuple[int, int, int, int]]:
    """合并重叠/相邻的框（按外接矩形合并）。"""
    items = []
    for x, y, w, h in boxes:
        if w <= 0 or h <= 0:
            continue
        items.append((int(x) - pad, int(y) - pad, int(w) + 2 * pad, int(h) + 2 * pad))
    merged: list[tuple[int, int, int, int]] = []
    for box in items:
        changed = True
        while changed:
            changed = False
            rest = []
            for other in merged:
                if _box_iou(box, other) >= iou_threshold or (
                    box[0] <= other[0] + other[2] + pad
                    and other[0] <= box[0] + box[2] + pad
                    and box[1] <= other[1] + other[3] + pad
                    and other[1] <= box[1] + box[3] + pad
                ):
                    x0 = min(box[0], other[0])
                    y0 = min(box[1], other[1])
                    x1 = max(box[0] + box[2], other[0] + other[2])
                    y1 = max(box[1] + box[3], other[1] + other[3])
                    box = (x0, y0, x1 - x0, y1 - y0)
                    changed = True
                else:
                    rest.append(other)
            merged = rest
        merged.append(box)
    return merged


def score_watermark_candidate(
    line: OcrLine, width: int, height: int, *, edge_ratio: float = 0.28
) -> WatermarkCandidate | None:
    """启发式判断文字行是否像水印：靠边/角、短文本、字号相对小优先。"""
    x, y, w, h = line.box
    if width <= 0 or height <= 0 or w <= 1 or h <= 1:
        return None
    text = "".join(line.text.split())
    if not text:
        return None
    cx = (x + w / 2.0) / width
    cy = (y + h / 2.0) / height
    margin_x, margin_y = edge_ratio, edge_ratio * 0.8
    near_left = cx <= margin_x
    near_right = cx >= 1.0 - margin_x
    near_top = cy <= margin_y
    near_bottom = cy >= 1.0 - margin_y
    near_any_edge = near_left or near_right or near_top or near_bottom
    near_corner = (near_left or near_right) and (near_top or near_bottom)

    score = 0.30 * max(0.0, min(1.0, float(line.score)))
    reasons: list[str] = []
    if near_corner:
        score += 0.34
        reasons.append("位于边角")
    elif near_any_edge:
        score += 0.22
        reasons.append("贴近边缘")
    if 1 <= len(text) <= 16:
        score += 0.14
        reasons.append("短文本")
    elif len(text) <= 28:
        score += 0.06
    else:
        score -= 0.18
    if h <= max(18, int(height * 0.075)):
        score += 0.10
        reasons.append("字号较小")
    if h >= height * 0.22 or w >= width * 0.72:
        score -= 0.25
    elif w >= width * 0.35:
        # 占画面宽度较大的通常是标题/正文，不像角落小水印
        score -= 0.22
        reasons.append("占宽较大")
    if line.score < 0.45:
        score -= 0.15
    if not near_any_edge:
        score -= 0.10
    score = max(0.0, min(1.0, score))
    if score < 0.48:
        return None
    return WatermarkCandidate(text=line.text, score=round(score, 3), box=(int(x), int(y), int(w), int(h)), reason="、".join(reasons))


def watermark_candidates(
    lines: list[OcrLine], width: int, height: int, *, limit: int = 12, min_score: float = 0.48
) -> list[WatermarkCandidate]:
    cands: list[WatermarkCandidate] = []
    for line in lines:
        cand = score_watermark_candidate(line, width, height)
        if cand is not None and cand.score >= min_score:
            cands.append(cand)
    cands.sort(key=lambda c: (-c.score, c.box[1], c.box[0]))
    return cands[: max(1, int(limit))]


def candidate_regions(candidates: list[WatermarkCandidate], width: int, height: int, *, pad: int = 6) -> list[tuple[int, int, int, int]]:
    """把候选框扩边并合并，得到可直接写入选区的矩形列表。"""
    raw = []
    for c in candidates:
        x, y, w, h = c.box
        x0 = max(0, x - pad)
        y0 = max(0, y - pad)
        x1 = min(width, x + w + pad)
        y1 = min(height, y + h + pad)
        if x1 - x0 >= 2 and y1 - y0 >= 2:
            raw.append((x0, y0, x1 - x0, y1 - y0))
    return merge_boxes(raw, iou_threshold=0.05, pad=2)


def detect_watermark_regions(
    rgb: np.ndarray,
    engine: OcrEngine | None = None,
    *,
    limit: int = 8,
    pad: int = 6,
) -> tuple[list[tuple[int, int, int, int]], list[WatermarkCandidate], list[OcrLine]]:
    """对单张图片/视频帧执行 OCR 并返回 (建议选区, 候选详情, 全部文字行)。"""
    h, w = rgb.shape[:2]
    eng = engine or get_ocr_engine()
    lines = eng.recognize(rgb)
    cands = watermark_candidates(lines, w, h, limit=limit)
    regions = candidate_regions(cands, w, h, pad=pad)
    return regions, cands, lines


def cluster_video_candidates(
    frame_candidates: list[list[WatermarkCandidate]],
    width: int,
    height: int,
    *,
    frame_count: int | None = None,
    min_ratio: float = 0.5,
) -> list[WatermarkCandidate]:
    """跨抽样帧聚类候选文字，保留出现频率高、位置稳定的候选（用于视频自动选区）。"""
    total = max(1, int(frame_count if frame_count is not None else len(frame_candidates)))
    clusters: list[dict] = []
    for fi, cands in enumerate(frame_candidates):
        used: set[int] = set()
        for c in cands:
            norm = "".join(c.text.split()).lower()
            cx = c.box[0] + c.box[2] / 2.0
            cy = c.box[1] + c.box[3] / 2.0
            matched = -1
            for ci, cl in enumerate(clusters):
                if ci in used:
                    continue
                if cl["norm"] != norm:
                    continue
                if _box_iou(cl["box"], c.box) >= 0.15 or (abs(cx - cl["cx"]) < width * 0.06 and abs(cy - cl["cy"]) < height * 0.06):
                    matched = ci
                    break
            if matched >= 0:
                cl = clusters[matched]
                used.add(matched)
                cl["frames"].add(fi)
                if c.score > cl["best"].score:
                    cl["best"] = c
                    cl["box"] = c.box
                    cl["cx"], cl["cy"] = cx, cy
            else:
                clusters.append({"norm": norm, "frames": {fi}, "best": c, "box": c.box, "cx": cx, "cy": cy})
    result: list[WatermarkCandidate] = []
    for cl in clusters:
        ratio = len(cl["frames"]) / float(total)
        if ratio + 1e-9 < min_ratio:
            continue
        best: WatermarkCandidate = cl["best"]
        result.append(
            WatermarkCandidate(
                text=best.text,
                score=round(min(1.0, best.score * (0.7 + 0.3 * ratio)), 3),
                box=cl["box"],
                reason=f"抽样 {len(cl['frames'])}/{total} 帧稳定出现",
            )
        )
    result.sort(key=lambda c: (-c.score, c.box[1], c.box[0]))
    return result