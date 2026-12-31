"""创意画布视图（v0.12 M2）：缩放、平移、框选、端口拖线预览与快捷键。"""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QGraphicsPathItem, QGraphicsView

from app.ui.graph.node_item import NodeItem
from app.ui.graph.scene import GraphScene

MIN_ZOOM = 0.1
MAX_ZOOM = 4.0
WHEEL_STEP = 1.15


class GraphView(QGraphicsView):
    saveRequested = Signal()
    runRequested = Signal()

    def __init__(self, scene: GraphScene, parent=None) -> None:
        super().__init__(scene, parent)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.BoundingRectViewportUpdate)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(320, 240)
        self._zoom = 1.0
        self.minimap = None
        self._link_src: tuple[str, str] | None = None
        self._preview: QGraphicsPathItem | None = None
        self._panning = False
        self._space_down = False
        self._last_pan_pos: QPointF | None = None

    # ---- 缩放/视口 ----
    @property
    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, zoom: float) -> None:
        zoom = min(MAX_ZOOM, max(MIN_ZOOM, float(zoom)))
        if abs(zoom - self._zoom) < 1e-6:
            return
        self.setTransform(QTransform.fromScale(zoom, zoom))
        self._zoom = zoom
        self._refresh_minimap()

    def zoom_by(self, factor: float) -> None:
        self.set_zoom(self._zoom * factor)

    def reset_view(self) -> None:
        self.set_zoom(1.0)
        self.centerOn(0.0, 0.0)
        self._refresh_minimap()

    def fit_nodes(self) -> None:
        scene = self.scene()
        if not isinstance(scene, GraphScene):
            return
        items = scene.node_items()
        if not items:
            self.reset_view()
            return
        rect = items[0].sceneBoundingRect()
        for it in items[1:]:
            rect = rect.united(it.sceneBoundingRect())
        self.set_zoom(1.0)
        self.fitInView(rect.adjusted(-60, -60, 60, 60), Qt.AspectRatioMode.KeepAspectRatio)
        # fitInView 会改变换矩阵，反推当前缩放
        self._zoom = min(MAX_ZOOM, max(MIN_ZOOM, float(self.transform().m11())))
        self._refresh_minimap()

    def _refresh_minimap(self) -> None:
        if self.minimap is not None:
            self.minimap.refresh()

    def scrollContentsBy(self, dx: int, dy: int) -> None:  # noqa: N802
        super().scrollContentsBy(dx, dy)
        self._refresh_minimap()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._refresh_minimap()

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta == 0:
            super().wheelEvent(event)
            return
        self.zoom_by(WHEEL_STEP if delta > 0 else 1.0 / WHEEL_STEP)
        event.accept()

    # ---- 端口探测 ----
    def _port_at(self, view_pos: QPointF) -> tuple[NodeItem, str, bool] | None:
        scene = self.scene()
        if not isinstance(scene, GraphScene):
            return None
        scene_pos = self.mapToScene(view_pos.toPoint())
        best: tuple[NodeItem, str, bool] | None = None
        best_dist = 1e9
        for item in scene.node_items():
            hit = item.port_at(scene_pos, radius=13.0)
            if hit is not None:
                lp = item._port_local(hit[0], hit[1])
                if lp is not None:
                    sp = item.mapToScene(lp)
                    dist = (sp.x() - scene_pos.x()) ** 2 + (sp.y() - scene_pos.y()) ** 2
                    if dist < best_dist:
                        best_dist = dist
                        best = (item, hit[0], hit[1])
        return best

    def _link_endpoint(self) -> QPointF | None:
        if self._link_src is None:
            return None
        scene = self.scene()
        if not isinstance(scene, GraphScene):
            return None
        item = scene.node_item(self._link_src[0])
        if item is None:
            return None
        return item.port_pos(self._link_src[1], True)

    def _update_preview(self, mouse_scene_pos: QPointF) -> None:
        if self._preview is None:
            return
        start = self._link_endpoint()
        if start is None:
            return
        dx = max(40.0, abs(mouse_scene_pos.x() - start.x()) * 0.5)
        path = QPainterPath(start)
        path.cubicTo(
            QPointF(start.x() + dx, start.y()),
            QPointF(mouse_scene_pos.x() - dx, mouse_scene_pos.y()),
            mouse_scene_pos,
        )
        self._preview.setPath(path)

    def _cancel_link(self) -> None:
        if self._preview is not None:
            scene = self.scene()
            if scene is not None and self._preview.scene() is scene:
                scene.removeItem(self._preview)
        self._preview = None
        self._link_src = None
        self.viewport().unsetCursor()

    def is_linking(self) -> bool:
        return self._link_src is not None

    # ---- 鼠标 ----
    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        if event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton) or (
            event.button() == Qt.MouseButton.LeftButton and self._space_down
        ):
            self._panning = True
            self._last_pan_pos = pos
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._port_at(pos)
            if hit is not None:
                item, port_name, is_output = hit
                if is_output:
                    self._link_src = (item.node.id, port_name)
                    preview = QGraphicsPathItem()
                    pen = QPen(QColor("#2563eb"), 2.0, Qt.PenStyle.DashLine)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    preview.setPen(pen)
                    preview.setZValue(20)
                    scene = self.scene()
                    if scene is not None:
                        scene.addItem(preview)
                    self._preview = preview
                    self._update_preview(self.mapToScene(pos.toPoint()))
                    self.viewport().setCursor(Qt.CursorShape.CrossCursor)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        if self._panning and self._last_pan_pos is not None:
            delta = pos - self._last_pan_pos
            self._last_pan_pos = pos
            h = self.horizontalScrollBar()
            v = self.verticalScrollBar()
            h.setValue(h.value() - int(delta.x()))
            v.setValue(v.value() - int(delta.y()))
            event.accept()
            return
        if self._link_src is not None:
            self._update_preview(self.mapToScene(pos.toPoint()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._panning and event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton, Qt.MouseButton.LeftButton):
            self._panning = False
            self._last_pan_pos = None
            self.viewport().unsetCursor()
            event.accept()
            return
        if self._link_src is not None and event.button() == Qt.MouseButton.LeftButton:
            hit = self._port_at(event.position())
            src_node, src_port = self._link_src
            self._cancel_link()
            scene = self.scene()
            if hit is not None and isinstance(scene, GraphScene):
                target_item, port_name, is_output = hit
                if not is_output:
                    scene.request_edge(src_node, src_port, target_item.node.id, port_name)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # ---- 键盘 ----
    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        mods = event.modifiers()
        scene = self.scene()
        if key == Qt.Key.Key_Escape:
            if self._link_src is not None:
                self._cancel_link()
                event.accept()
                return
            if isinstance(scene, GraphScene):
                scene.clearSelection()
        elif key == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_down = True
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if isinstance(scene, GraphScene):
                scene.delete_selected()
                event.accept()
                return
        elif key == Qt.Key.Key_Z and mods & Qt.KeyboardModifier.ControlModifier:
            if isinstance(scene, GraphScene):
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    scene.undo_stack.redo()
                else:
                    scene.undo_stack.undo()
                event.accept()
                return
        elif key == Qt.Key.Key_Y and mods & Qt.KeyboardModifier.ControlModifier:
            if isinstance(scene, GraphScene):
                scene.undo_stack.redo()
                event.accept()
                return
        elif key == Qt.Key.Key_S and mods & Qt.KeyboardModifier.ControlModifier:
            self.saveRequested.emit()
            event.accept()
            return
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and mods & Qt.KeyboardModifier.ControlModifier:
            self.runRequested.emit()
            event.accept()
            return
        elif key in (Qt.Key.Key_0,) and mods & Qt.KeyboardModifier.ControlModifier:
            self.reset_view()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_down = False
            if not self._panning:
                self.viewport().unsetCursor()
            event.accept()
            return
        super().keyReleaseEvent(event)
