"""创意画布节点图元（v0.12 M2）：圆角卡片 + 标题栏 + 缩略图 + 左右端口圆点。"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QStyleOptionGraphicsItem

from app.canvas.model import NODE_TYPES, Node

# ---- 配色 ----
PORT_COLORS = {
    "image": QColor("#4f8ef7"),
    "mask": QColor("#f59e0b"),
    "text": QColor("#34d399"),
}
STATUS_COLORS = {
    "idle": QColor("#8a94a6"),
    "queued": QColor("#3b82f6"),
    "running": QColor("#eab308"),
    "done": QColor("#22c55e"),
    "failed": QColor("#ef4444"),
    "stale": QColor("#f97316"),
}
STATUS_LABELS = {
    "idle": "待运行",
    "queued": "排队中",
    "running": "运行中",
    "done": "已完成",
    "failed": "失败",
    "stale": "需重算",
}
CARD_BG = QColor("#ffffff")
CARD_BG_DARK = QColor("#f4f6fb")
TITLE_BG = QColor("#eef2fa")
TEXT_COLOR = QColor("#1f2937")
MUTED_COLOR = QColor("#6b7a90")
SELECT_COLOR = QColor("#2563eb")


class NodeItem(QGraphicsObject):
    HEADER_H = 30.0
    PORT_R = 5.5
    PAD = 8.0
    THUMB_H = 96.0

    def __init__(self, scene_ref, node: Node) -> None:
        super().__init__()
        self.scene_ref = scene_ref
        self.node = node
        self._thumb: QPixmap | None = None
        self._press_pos: tuple[float, float] | None = None
        self.setPos(QPointF(node.pos[0], node.pos[1]))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setAcceptHoverEvents(True)
        self.setZValue(2)
        self.setToolTip(self._tooltip_text())

    # ---- 几何 ----
    @property
    def width(self) -> float:
        return float(self.node.size[0])

    @property
    def height(self) -> float:
        return float(self.node.size[1])

    def boundingRect(self) -> QRectF:  # noqa: N802
        return QRectF(-3.0, -3.0, self.width + 6.0, self.height + 6.0)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.0, 0.0, self.width, self.height), 10.0, 10.0)
        # 端口圆点略微凸出卡片，用加宽描边让点击热区包含端口
        stroker_path = QPainterPath()
        stroker_path.addRect(QRectF(-8.0, 0.0, self.width + 16.0, self.height))
        return path.united(stroker_path)

    def input_ports(self) -> list[tuple[str, str]]:
        return list(NODE_TYPES[self.node.type].inputs)

    def output_ports(self) -> list[tuple[str, str]]:
        return list(NODE_TYPES[self.node.type].outputs)

    def _port_local(self, name: str, is_output: bool) -> QPointF | None:
        ports = self.output_ports() if is_output else self.input_ports()
        for i, (pname, _ptype) in enumerate(ports):
            if pname == name:
                y = self.HEADER_H + 22.0 + i * 22.0
                x = self.width if is_output else 0.0
                return QPointF(x, y)
        return None

    def port_pos(self, name: str, is_output: bool) -> QPointF:
        local = self._port_local(name, is_output)
        if local is None:
            return self.mapToScene(QPointF(self.width if is_output else 0.0, self.height / 2.0))
        return self.mapToScene(local)

    def port_at(self, scene_pos: QPointF, radius: float = 12.0) -> tuple[str, bool] | None:
        local = self.mapFromScene(scene_pos)
        for is_output in (True, False):
            ports = self.output_ports() if is_output else self.input_ports()
            for pname, _ptype in ports:
                lp = self._port_local(pname, is_output)
                if lp is not None and (lp.x() - local.x()) ** 2 + (lp.y() - local.y()) ** 2 <= radius * radius:
                    return pname, is_output
        return None

    # ---- 状态/缩略图 ----
    def refresh(self) -> None:
        self.setToolTip(self._tooltip_text())
        self.update()

    def set_thumbnail(self, pixmap: QPixmap | None) -> None:
        self._thumb = pixmap
        self.update()

    def _tooltip_text(self) -> str:
        spec = NODE_TYPES[self.node.type]
        lines = [f"{self.node.title or spec.label}（{self.node.type}）", f"状态：{STATUS_LABELS.get(self.node.status, self.node.status)}"]
        if self.node.cache_key:
            lines.append(f"缓存键：{self.node.cache_key[:16]}")
        extra = self.node.params.get("error") if isinstance(self.node.params, dict) else None
        if extra:
            lines.append(f"错误：{extra}")
        return "\n".join(lines)

    # ---- 交互 ----
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = (float(self.node.pos[0]), float(self.node.pos[1]))
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self._press_pos is not None:
            old = self._press_pos
            self._press_pos = None
            new = (round(float(self.pos().x()), 2), round(float(self.pos().y()), 2))
            if abs(new[0] - old[0]) > 0.5 or abs(new[1] - old[1]) > 0.5:
                self.scene_ref.commit_node_move(self.node.id, old, new)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.scene_ref.node_double_clicked.emit(self.node.id)
        event.accept()

    def itemChange(self, change, value):  # noqa: N802
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            if self.scene_ref is not None and not getattr(self.scene_ref, "_syncing", False):
                self.scene_ref.update_edges_for_node(self.node.id)
        elif change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.update()
        return super().itemChange(change, value)

    # ---- 绘制 ----
    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget=None) -> None:  # noqa: N802
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width, self.height
        card = QRectF(0.0, 0.0, w, h)
        scale = option.levelOfDetailFromTransform(painter.worldTransform()) if option is not None else 1.0
        selected = self.isSelected()

        # 卡片背景
        bg = CARD_BG
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(bg))
        painter.drawRoundedRect(card, 10.0, 10.0)

        # 标题栏
        header_path = QPainterPath()
        header_path.addRoundedRect(QRectF(0.0, 0.0, w, self.HEADER_H), 10.0, 10.0)
        header_clip = QPainterPath()
        header_clip.addRect(QRectF(0.0, 0.0, w, self.HEADER_H))
        painter.setBrush(QBrush(TITLE_BG))
        painter.drawPath(header_path.intersected(header_clip))
        painter.setPen(QPen(QColor("#d8e0ee"), 1.0))
        painter.drawLine(QPointF(0.0, self.HEADER_H), QPointF(w, self.HEADER_H))

        # 标题
        title_font = QFont(painter.font())
        title_font.setBold(True)
        title_font.setPointSizeF(max(7.0, 9.5))
        painter.setFont(title_font)
        painter.setPen(TEXT_COLOR)
        title = self.node.title or NODE_TYPES[self.node.type].label
        dot_w = 16.0
        fm = QFontMetrics(title_font)
        elided = fm.elidedText(title, Qt.TextElideMode.ElideRight, int(w - 16.0 - dot_w - 40.0))
        painter.drawText(QRectF(10.0, 0.0, w - 16.0 - dot_w - 40.0, self.HEADER_H), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), elided)

        # 类型小字
        small_font = QFont(painter.font())
        small_font.setBold(False)
        small_font.setPointSizeF(max(6.5, 8.0))
        painter.setFont(small_font)
        painter.setPen(MUTED_COLOR)
        painter.drawText(QRectF(w - 16.0 - 40.0, 0.0, 40.0, self.HEADER_H), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), self.node.type[:6])

        # 状态圆点
        status_color = STATUS_COLORS.get(self.node.status, STATUS_COLORS["idle"])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(status_color))
        painter.drawEllipse(QPointF(w - 13.0, self.HEADER_H / 2.0), 4.5, 4.5)

        # 内容区
        body = QRectF(self.PAD, self.HEADER_H + self.PAD, w - self.PAD * 2, h - self.HEADER_H - self.PAD * 2)
        if self.node.type == "text_note":
            painter.setFont(small_font)
            painter.setPen(TEXT_COLOR)
            text = str(self.node.params.get("text") or "")
            painter.drawText(body, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap), text[:300])
        elif self._thumb is not None and not self._thumb.isNull():
            thumb_rect = QRectF(body.left(), body.top(), body.width(), min(self.THUMB_H, body.height() - 20.0))
            scaled = self._thumb.scaled(
                int(thumb_rect.width() * 2), int(thumb_rect.height() * 2),
                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(2.0)
            dw, dh = scaled.width() / 2.0, scaled.height() / 2.0
            tx = thumb_rect.left() + (thumb_rect.width() - dw) / 2.0
            ty = thumb_rect.top() + (thumb_rect.height() - dh) / 2.0
            painter.drawPixmap(QPointF(tx, ty), scaled)
            self._paint_summary(painter, small_font, QRectF(body.left(), body.bottom() - 18.0, body.width(), 18.0))
        else:
            placeholder = QRectF(body.left(), body.top(), body.width(), min(self.THUMB_H, body.height() - 22.0))
            painter.setPen(QPen(QColor("#c3cede"), 1.2, Qt.PenStyle.DashLine))
            painter.setBrush(QBrush(CARD_BG_DARK))
            painter.drawRoundedRect(placeholder, 6.0, 6.0)
            hint_font = QFont(small_font)
            hint_font.setPointSizeF(max(7.0, 8.5))
            painter.setFont(hint_font)
            painter.setPen(MUTED_COLOR)
            spec = NODE_TYPES[self.node.type]
            hint = "双击编辑" if self.node.type in ("mask_edit", "image_input") else spec.category
            painter.drawText(placeholder, int(Qt.AlignmentFlag.AlignCenter), hint)
            self._paint_summary(painter, small_font, QRectF(body.left(), body.bottom() - 18.0, body.width(), 18.0))

        # 端口圆点 + 名称
        painter.setFont(small_font)
        for is_output in (True, False):
            ports = self.output_ports() if is_output else self.input_ports()
            for pname, ptype in ports:
                lp = self._port_local(pname, is_output)
                if lp is None:
                    continue
                color = PORT_COLORS.get(ptype, QColor("#94a3b8"))
                painter.setPen(QPen(QColor("#ffffff"), 1.0))
                painter.setBrush(QBrush(color))
                painter.drawEllipse(lp, self.PORT_R, self.PORT_R)
                painter.setPen(MUTED_COLOR)
                if is_output:
                    rect = QRectF(w - 58.0, lp.y() - 9.0, 46.0, 18.0)
                    align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                else:
                    rect = QRectF(10.0, lp.y() - 9.0, 50.0, 18.0)
                    align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                painter.drawText(rect, int(align), pname)

        # 边框（状态色 + 选中高亮）
        pen_color = status_color if self.node.status not in ("idle",) else QColor("#c3cede")
        if self.node.status == "stale":
            pen = QPen(pen_color, 2.0 if selected else 1.6, Qt.PenStyle.DashLine)
        elif self.node.status in ("running", "failed"):
            pen = QPen(pen_color, 2.4 if selected else 1.8)
        else:
            pen = QPen(pen_color, 1.4)
        if selected:
            pen = QPen(SELECT_COLOR, 2.2)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(card, 10.0, 10.0)

        # 运行中进度条
        if self.node.status == "running":
            bar = QRectF(8.0, h - 6.0, w - 16.0, 3.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor("#e8edf6")))
            painter.drawRoundedRect(bar, 1.5, 1.5)
            progress = float(self.node.params.get("_progress", 0.0) or 0.0)
            progress = min(1.0, max(0.0, progress))
            if progress > 0:
                painter.setBrush(QBrush(STATUS_COLORS["running"]))
                painter.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * progress, bar.height()), 1.5, 1.5)

    def _paint_summary(self, painter: QPainter, font: QFont, rect: QRectF) -> None:
        params = self.node.params or {}
        skip = {"asset_id", "mask_asset_id", "_progress", "error"}
        parts = [f"{k}={params[k]}" for k in sorted(params) if k not in skip and not str(k).startswith("_")]
        summary = "  ".join(parts) or STATUS_LABELS.get(self.node.status, "")
        painter.setFont(font)
        painter.setPen(MUTED_COLOR)
        fm = QFontMetrics(font)
        painter.drawText(rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), fm.elidedText(summary, Qt.TextElideMode.ElideRight, int(rect.width())))
