"""移动水印跟踪：模板匹配 + 位置平滑 + 场景切换保护。

输入首帧（或用户当前画面）中的选区矩形，逐帧在局部搜索窗口内用归一化模板相关
寻找同一水印的新位置；匹配分数过低（遮挡/场景切换）时保持/外推上一位置并标记
置信度，避免框突然跳到画面其他位置。
"""

from __future__ import annotations

import cv2
import numpy as np


def normalize_box(
    box: tuple[float, float, float, float], width: int, height: int
) -> tuple[int, int, int, int]:
    x, y, w, h = box
    x0 = max(0, min(width - 1, int(round(x))))
    y0 = max(0, min(height - 1, int(round(y))))
    bw = max(2, min(width - x0, int(round(w))))
    bh = max(2, min(height - y0, int(round(h))))
    return x0, y0, bw, bh


class TemplateTracker:
    """轻量模板跟踪器：在上一位置周围搜索，支持缓慢更新模板与速度外推。"""

    def __init__(
        self,
        frame_rgb: np.ndarray,
        box: tuple[float, float, float, float],
        *,
        search_pad_ratio: float = 0.9,
        min_score: float = 0.35,
        smooth: float = 0.85,
        update_template: bool = True,
    ) -> None:
        if frame_rgb is None or getattr(frame_rgb, "ndim", 0) != 3:
            raise ValueError("跟踪器需要 RGB 帧")
        self.h, self.w = frame_rgb.shape[:2]
        self.box = normalize_box(box, self.w, self.h)
        x, y, w, h = self.box
        gray = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2GRAY)
        self.template = gray[y : y + h, x : x + w].copy()
        if self.template.shape[0] < 4 or self.template.shape[1] < 4:
            self.template = cv2.resize(self.template, (max(4, w), max(4, h)), interpolation=cv2.INTER_LINEAR)
        self.search_pad_ratio = float(search_pad_ratio)
        self.min_score = float(min_score)
        self.smooth = float(np.clip(smooth, 0.0, 1.0))
        self.update_template = bool(update_template)
        self.vx = 0.0
        self.vy = 0.0
        self.confidence = 1.0
        self.lost = 0

    def update(self, frame_rgb: np.ndarray) -> tuple[int, int, int, int]:
        """输入下一帧，返回更新后的 (x, y, w, h)。"""
        if frame_rgb is None or getattr(frame_rgb, "ndim", 0) != 3:
            return self.box
        h, w = frame_rgb.shape[:2]
        if (w, h) != (self.w, self.h):
            # 尺寸变化时同步缩放坐标与模板
            sx, sy = w / float(self.w), h / float(self.h)
            x, y, bw, bh = self.box
            self.box = normalize_box((x * sx, y * sy, bw * sx, bh * sy), w, h)
            self.w, self.h = w, h
            self.template = cv2.resize(
                self.template,
                (max(4, int(round(self.template.shape[1] * sx))), max(4, int(round(self.template.shape[0] * sy)))),
                interpolation=cv2.INTER_LINEAR,
            )

        x, y, bw, bh = self.box
        gray = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2GRAY)
        pad = max(8, int(round(max(bw, bh) * self.search_pad_ratio)))
        sx0 = max(0, int(round(x + self.vx)) - pad)
        sy0 = max(0, int(round(y + self.vy)) - pad)
        sx1 = min(w, int(round(x + self.vx)) + bw + pad)
        sy1 = min(h, int(round(y + self.vy)) + bh + pad)
        if sx1 - sx0 < 4 or sy1 - sy0 < 4:
            return self.box
        search = gray[sy0:sy1, sx0:sx1]
        th, tw = self.template.shape[:2]
        if search.shape[0] < th or search.shape[1] < tw:
            self.lost += 1
            self.confidence = 0.0
            return self.box
        res = cv2.matchTemplate(search, self.template, cv2.TM_CCOEFF_NORMED)
        _min_v, max_v, _min_l, max_l = cv2.minMaxLoc(res)
        score = float(max_v)
        self.confidence = score
        old_x, old_y = float(x), float(y)
        if score >= self.min_score:
            nx = float(sx0 + max_l[0])
            ny = float(sy0 + max_l[1])
            # 与新位置做平滑；同时记录速度用于短暂丢失时外推
            sm = self.smooth
            fx = old_x * (1.0 - sm) + nx * sm
            fy = old_y * (1.0 - sm) + ny * sm
            self.vx = 0.6 * self.vx + 0.4 * (fx - old_x)
            self.vy = 0.6 * self.vy + 0.4 * (fy - old_y)
            self.box = normalize_box((fx, fy, bw, bh), w, h)
            if self.update_template and score > 0.72:
                tx, ty, twb, thb = self.box
                patch = gray[ty : ty + thb, tx : tx + twb]
                if patch.shape == self.template.shape:
                    self.template = cv2.addWeighted(self.template, 0.9, patch, 0.1, 0)
            self.lost = 0
        else:
            # 不匹配时按速度外推一帧，连续丢失则停止外推
            self.lost += 1
            if self.lost <= 4:
                self.box = normalize_box(
                    (old_x + self.vx, old_y + self.vy, bw, bh), w, h
                )
            else:
                self.vx = self.vy = 0.0
        return self.box


def track_sequence(
    frames,
    box: tuple[float, float, float, float],
    *,
    search_pad_ratio: float = 0.9,
    min_score: float = 0.35,
) -> list[tuple[int, int, int, int]]:
    """对帧序列做跟踪，返回每帧矩形（第一帧即初始框）。"""
    boxes: list[tuple[int, int, int, int]] = []
    tracker: TemplateTracker | None = None
    for frame in frames:
        if tracker is None:
            tracker = TemplateTracker(frame, box, search_pad_ratio=search_pad_ratio, min_score=min_score)
            boxes.append(tracker.box)
        else:
            boxes.append(tracker.update(frame))
    return boxes


def keyframes_from_boxes(
    boxes: list[tuple[int, int, int, int]],
    times: list[float] | None = None,
    *,
    min_move: float = 6.0,
    max_keyframes: int = 16,
) -> list[dict]:
    """把逐帧跟踪结果压缩为关键帧列表，便于检查移动轨迹。"""
    if not boxes:
        return []
    times = times or [float(i) for i in range(len(boxes))]
    out: list[dict] = []
    last: tuple[int, int, int, int] | None = None
    for i, (box, t) in enumerate(zip(boxes, times)):
        if last is None or i == len(boxes) - 1:
            keep = True
        else:
            dx = box[0] - last[0]
            dy = box[1] - last[1]
            keep = (dx * dx + dy * dy) ** 0.5 >= float(min_move)
        if keep:
            out.append({"t": round(float(t), 3), "box": list(map(int, box))})
            last = box
    if len(out) > max_keyframes:
        step = len(out) / float(max_keyframes - 1)
        picked = [out[min(len(out) - 1, int(round(i * step)))] for i in range(max_keyframes - 1)]
        out = picked + [out[-1]]
    return out