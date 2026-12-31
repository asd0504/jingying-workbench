"""创意画布小地图（v0.12 M2）：显示节点包围盒与当前视口矩形，点击/拖动跳转。"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from app.ui.graph.node_item import STATUS_COLORS


class Minimap(QWidget):
    WIDTH = 180
    HEIGHT = 120

    def __init__(self, view, parent=None) -> None:
        super().__init__(parent)
        self.view = view
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("小地图：点击或拖动跳转视口")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)

    def refresh(self) -> None:
        self.update()

    # ---- 坐标映射 ----
    def _layout(self) -> tuple[QRectF, float, float, float] | None:
        scene = self.view.scene()
        if scene is None:
            return None
        scene_rect = scene.sceneRect()
        if scene_rect.isEmpty():
            return None
        # 以节点包围盒 + 视口为主，场景矩形可能随节点外扩很大，这里用节点范围裁剪更稳定
        world: QRectF | None = None
        for item in scene.node_items():
            r = item.sceneBoundingRect()
            world = r if world is None else world.united(r)
        view_rect = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        world = view_rect if world is None else world.united(view_rect)
        if world.width() <= 1e-6 or world.height() <= 1e-6:
            return None
        world = world.adjusted(-60.0, -60.0, 60.0, 60.0)
        scale = min((self.WIDTH - 8.0) / world.width(), (self.HEIGHT - 8.0) / world.height())
        ox = (self.WIDTH - world.width() * scale) / 2.0 - world.left() * scale
        oy = (self.HEIGHT - world.height() * scale) / 2.0 - world.top() * scale
        return world, scale, ox, oy

    @staticmethod
    def _to_widget(rect: QRectF, scale: float, ox: float, oy: float) -> QRectF:
        return QRectF(
            rect.left() * scale + ox,
            rect.top() * scale + oy,
            max(1.5, rect.width() * scale),
            max(1.5, rect.height() * scale),
        )

    # ---- 绘制 ----
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(20, 26, 38, 200)))
        painter.drawRoundedRect(QRectF(self.rect()), 8.0, 8.0)

        layout = self._layout()
        scene = self.view.scene()
        if layout is None or scene is None:
            painter.setPen(QColor("#cbd5e1"))
            painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), "画布为空")
            return
        _world, scale, ox, oy = layout
        for item in scene.node_items():
            r = self._to_widget(item.sceneBoundingRect(), scale, ox, oy)
            color = STATUS_COLORS.get(item.node.status, STATUS_COLORS["idle"])
            fill = QColor(color)
            fill.setAlpha(120)
            painter.setPen(QPen(color, 1.0))
            painter.setBrush(QBrush(fill))
            painter.drawRoundedRect(r, 2.0, 2.0)
        view_rect = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        vr = self._to_widget(view_rect, scale, ox, oy)
        pen = QPen(QColor("#f8fafc"), 1.4)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(vr)

    # ---- 交互 ----
    def _center_at(self, pos: QPointF) -> None:
        layout = self._layout()
        if layout is None:
            return
        _world, scale, ox, oy = layout
        if scale <= 1e-9:
            return
        sx = (pos.x() - ox) / scale
        sy = (pos.y() - oy) / scale
        self.view.centerOn(QPointF(sx, sy))
        self.refresh()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._center_at(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._center_at(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)
