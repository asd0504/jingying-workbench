"""创意画布场景（v0.12 M2）：持有 Graph 数据模型、节点/连线图元与 QUndoStack。"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Signal
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QGraphicsScene

from app import __version__ as APP_VERSION
from app.canvas.model import (
    NODE_TYPES,
    Edge,
    Graph,
    GraphError,
    Node,
    new_graph,
    validate_graph,
)
from app.ui.graph.commands import (
    AddEdgeCommand,
    AddNodeCommand,
    ChangeParamCommand,
    MoveNodeCommand,
    RemoveEdgeCommand,
    RemoveNodeCommand,
    RenameCommand,
)
from app.ui.graph.edge_item import EdgeItem
from app.ui.graph.node_item import NodeItem

BASE_SCENE_RECT = QRectF(-800.0, -600.0, 1600.0, 1200.0)
SCENE_MARGIN_X = 900.0
SCENE_MARGIN_Y = 700.0


class GraphScene(QGraphicsScene):
    graphChanged = Signal()
    nodeDoubleClicked = Signal(str)
    edgeRejected = Signal(str)

    def __init__(self, graph: Graph | None = None, parent=None) -> None:
        super().__init__(parent)
        self.graph: Graph = graph if graph is not None else new_graph(APP_VERSION)
        self.undo_stack = QUndoStack(self)
        self.undo_stack.setUndoLimit(200)
        self._node_items: dict[str, NodeItem] = {}
        self._edge_items: dict[str, EdgeItem] = {}
        self._syncing = False
        self.setSceneRect(BASE_SCENE_RECT)
        self.load_graph(self.graph)

    # ---- 加载/清空 ----
    def load_graph(self, graph: Graph) -> None:
        self._syncing = True
        try:
            self.clear()
            self._node_items.clear()
            self._edge_items.clear()
            self.graph = graph
            for node in graph.nodes:
                self._attach_node_item(node)
            for edge in graph.edges:
                self._attach_edge_item(edge)
        finally:
            self._syncing = False
        self.undo_stack.clear()
        self._refresh_scene_rect()
        self.notify_changed()

    def node_items(self) -> list[NodeItem]:
        return list(self._node_items.values())

    def edge_items(self) -> list[EdgeItem]:
        return list(self._edge_items.values())

    def node_item(self, node_id: str) -> NodeItem | None:
        return self._node_items.get(node_id)

    def edge_item(self, edge_id: str) -> EdgeItem | None:
        return self._edge_items.get(edge_id)

    def new_graph(self) -> None:
        self.load_graph(new_graph(APP_VERSION))

    # ---- 低层挂接（命令回调） ----
    def _attach_node_item(self, node: Node) -> NodeItem:
        old = self._node_items.pop(node.id, None)
        if old is not None and old.scene() is self:
            self.removeItem(old)
        item = NodeItem(self, node)
        self.addItem(item)
        self._node_items[node.id] = item
        return item

    def _detach_node_item(self, node_id: str) -> None:
        item = self._node_items.pop(node_id, None)
        if item is not None and item.scene() is self:
            self.removeItem(item)
        # 防御：若还有悬挂连线图元一并移除
        for eid, eitem in list(self._edge_items.items()):
            if eitem.edge.src == node_id or eitem.edge.dst == node_id:
                self._detach_edge_item(eid)

    def _attach_edge_item(self, edge: Edge) -> EdgeItem:
        old = self._edge_items.pop(edge.id, None)
        if old is not None and old.scene() is self:
            self.removeItem(old)
        item = EdgeItem(self, edge)
        self.addItem(item)
        self._edge_items[edge.id] = item
        item.update_path()
        return item

    def _detach_edge_item(self, edge_id: str) -> None:
        item = self._edge_items.pop(edge_id, None)
        if item is not None and item.scene() is self:
            self.removeItem(item)

    def _refresh_scene_rect(self) -> None:
        rect: QRectF | None = None
        for item in self._node_items.values():
            r = item.sceneBoundingRect()
            rect = r if rect is None else rect.united(r)
        if rect is None:
            self.setSceneRect(BASE_SCENE_RECT)
            return
        self.setSceneRect(rect.adjusted(-SCENE_MARGIN_X, -SCENE_MARGIN_Y, SCENE_MARGIN_X, SCENE_MARGIN_Y))

    def notify_changed(self) -> None:
        self.graphChanged.emit()

    # ---- 高层操作（压入撤销栈） ----
    def create_node(self, node_type: str, pos: tuple[float, float] = (0.0, 0.0)) -> Node | None:
        if node_type not in NODE_TYPES:
            self.edgeRejected.emit(f"未知节点类型：{node_type}")
            return None
        spec = NODE_TYPES[node_type]
        node = Node(
            id=self.graph.next_id("n", {n.id for n in self.graph.nodes}),
            type=node_type,
            title=spec.label,
            pos=(round(float(pos[0]), 2), round(float(pos[1]), 2)),
            params=spec.default_params(),
        )
        self.undo_stack.push(AddNodeCommand(self, node))
        return node

    def remove_node(self, node_id: str) -> None:
        if node_id not in self._node_items:
            return
        node = self.graph.node(node_id)
        edges = [e for e in self.graph.edges if e.src == node_id or e.dst == node_id]
        self.undo_stack.push(RemoveNodeCommand(self, node, edges))

    def remove_edge(self, edge_id: str) -> None:
        if edge_id not in self._edge_items:
            return
        self.undo_stack.push(RemoveEdgeCommand(self, self.graph.edge(edge_id)))

    def request_edge(self, src: str, src_port: str, dst: str, dst_port: str) -> Edge | None:
        """校验并创建连线；非法连接返回 None 并发出 edgeRejected。"""
        if src == dst:
            self.edgeRejected.emit("不能把节点连到自身")
            return None
        candidate = Edge(
            id=self.graph.next_id("e", {e.id for e in self.graph.edges}),
            src=src,
            src_port=src_port,
            dst=dst,
            dst_port=dst_port,
        )
        self.graph.edges.append(candidate)
        try:
            validate_graph(self.graph)
        except GraphError as exc:
            self.graph.edges.pop()
            self.edgeRejected.emit(str(exc))
            return None
        self.graph.edges.pop()
        self.undo_stack.push(AddEdgeCommand(self, candidate))
        return candidate

    def commit_node_move(self, node_id: str, old_pos: tuple[float, float], new_pos: tuple[float, float]) -> None:
        try:
            node = self.graph.node(node_id)
        except GraphError:
            return
        if abs(new_pos[0] - old_pos[0]) <= 0.5 and abs(new_pos[1] - old_pos[1]) <= 0.5:
            self._sync_item_pos(node_id)
            return
        # 先恢复到旧位置，让命令 redo 统一写入新位置，撤销栈状态一致
        self._syncing = True
        try:
            node.pos = (float(old_pos[0]), float(old_pos[1]))
            item = self.node_item(node_id)
            if item is not None:
                item.setPos(node.pos[0], node.pos[1])
        finally:
            self._syncing = False
        self.undo_stack.push(MoveNodeCommand(self, node_id, old_pos, new_pos))

    def _sync_item_pos(self, node_id: str) -> None:
        node = self.graph.node(node_id)
        item = self.node_item(node_id)
        if item is None:
            return
        self._syncing = True
        try:
            item.setPos(node.pos[0], node.pos[1])
        finally:
            self._syncing = False
        self.update_edges_for_node(node_id)

    def set_param(self, node_id: str, key: str, value) -> None:
        try:
            node = self.graph.node(node_id)
        except GraphError:
            return
        if key not in node.params:
            node.params[key] = None
        old = node.params.get(key)
        if old == value:
            return
        self.undo_stack.push(ChangeParamCommand(self, node_id, key, old, value))

    def rename_node(self, node_id: str, title: str) -> None:
        try:
            node = self.graph.node(node_id)
        except GraphError:
            return
        title = str(title).strip()
        if not title or title == node.title:
            return
        self.undo_stack.push(RenameCommand(self, node_id, node.title, title))

    def delete_selected(self) -> None:
        selected = list(self.selectedItems())
        # 先删连线（不含将被删除节点上的连线，避免重复命令）
        node_ids = {it.node.id for it in selected if isinstance(it, NodeItem)}
        for it in selected:
            if isinstance(it, EdgeItem):
                if it.edge.src in node_ids or it.edge.dst in node_ids:
                    continue
                self.remove_edge(it.edge.id)
        for nid in node_ids:
            self.remove_node(nid)

    # ---- 状态更新 ----
    def update_edges_for_node(self, node_id: str) -> None:
        for eitem in self._edge_items.values():
            if eitem.edge.src == node_id or eitem.edge.dst == node_id:
                eitem.update_path()

    def set_node_status(self, node_id: str, status: str, cache_key: str | None = None) -> None:
        try:
            node = self.graph.node(node_id)
        except GraphError:
            return
        if status not in ("idle", "queued", "running", "done", "failed", "stale"):
            return
        node.status = status
        if cache_key is not None:
            node.cache_key = cache_key
        item = self.node_item(node_id)
        if item is not None:
            item.refresh()
        self.notify_changed()

    def selected_nodes(self) -> list[Node]:
        out: list[Node] = []
        seen: set[str] = set()
        for it in self.selectedItems():
            if isinstance(it, NodeItem) and it.node.id not in seen:
                seen.add(it.node.id)
                out.append(it.node)
        return out

    def selected_edges(self) -> list[Edge]:
        out: list[Edge] = []
        seen: set[str] = set()
        for it in self.selectedItems():
            if isinstance(it, EdgeItem) and it.edge.id not in seen:
                seen.add(it.edge.id)
                out.append(it.edge)
        return out
