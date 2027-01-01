"""创意画布连线图元（v0.12 M2）：三次贝塞尔曲线，随节点移动实时更新。"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPathItem, QStyleOptionGraphicsItem

from app.canvas.model import Edge, NODE_TYPES
from app.ui.graph.node_item import PORT_COLORS, SELECT_COLOR


class EdgeItem(QGraphicsPathItem):
    def __init__(self, scene_ref, edge: Edge, *, preview_color: QColor | None = None) -> None:
        super().__init__()
        self.scene_ref = scene_ref
        self.edge = edge
        self._preview_color = preview_color
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, preview_color is None)
        self.setZOrderValue(-1)
        self.setAcceptHoverEvents(False)
        self.update_path()

    def setZOrderValue(self, z: float) -> None:
        self.setZValue(z)

    def boundingRect(self) -> QRectF:  # noqa: N802
        return super().boundingRect().adjusted(-16.0, -16.0, 16.0, 16.0)

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(14.0)
        return stroker.createStroke(self.path())

    def endpoint_positions(self) -> tuple[QPointF | None, QPointF | None]:
        scene = self.scene_ref
        if scene is None:
            return None, None
        src_item = scene.node_item(self.edge.src)
        dst_item = scene.node_item(self.edge.dst)
        if src_item is None or dst_item is None:
            return None, None
        p1 = src_item.port_pos(self.edge.src_port, True)
        p2 = dst_item.port_pos(self.edge.dst_port, False)
        return p1, p2

    def update_path(self, end_point: QPointF | None = None) -> None:
        p1, p2 = self.endpoint_positions()
        if p1 is None:
            return
        if end_point is not None:
            p2 = end_point
        if p2 is None:
            return
        dx = max(40.0, abs(p2.x() - p1.x()) * 0.5)
        path = QPainterPath(p1)
        path.cubicTo(QPointF(p1.x() + dx, p1.y()), QPointF(p2.x() - dx, p2.y()), p2)
        self.setPath(path)

    def _color(self) -> QColor:
        if self._preview_color is not None:
            return self._preview_color
        if self.isSelected():
            return SELECT_COLOR
        try:
            node = self.scene_ref.graph.node(self.edge.src) if self.scene_ref is not None else None
        except Exception:
            node = None
        if node is not None:
            spec = NODE_TYPES.get(node.type)
            ptype = spec.output_type(self.edge.src_port) if spec is not None else None
            if ptype in PORT_COLORS:
                return PORT_COLORS[ptype]
        return QColor("#7c889b")

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem, widget=None) -> None:  # noqa: N802
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = self._color()
        width = 2.8 if self.isSelected() else 2.0
        pen = QPen(color, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if self._preview_color is not None:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(self.path())
