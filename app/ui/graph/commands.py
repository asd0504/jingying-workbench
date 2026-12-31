"""创意画布撤销/重做命令（v0.12 M2）。

所有命令只操作 GraphScene 提供的低层图元挂接方法，redo/undo 都保持数据模型与图元同步。
"""

from __future__ import annotations

import zlib
from typing import Any

from PySide6.QtGui import QUndoCommand

from app.canvas.model import Edge, Node, validate_graph


class _SceneCommand(QUndoCommand):
    def __init__(self, scene, text: str) -> None:
        super().__init__(text)
        self.scene = scene


class AddNodeCommand(_SceneCommand):
    def __init__(self, scene, node: Node) -> None:
        super().__init__(scene, f"添加节点：{node.title or node.type}")
        self.node = node

    def redo(self) -> None:
        if self.node not in self.scene.graph.nodes:
            self.scene.graph.nodes.append(self.node)
        self.scene.graph.touch()
        self.scene._attach_node_item(self.node)
        self.scene._refresh_scene_rect()
        self.scene.notify_changed()

    def undo(self) -> None:
        self.scene._detach_node_item(self.node.id)
        if self.node in self.scene.graph.nodes:
            self.scene.graph.nodes.remove(self.node)
        self.scene.graph.touch()
        self.scene._refresh_scene_rect()
        self.scene.notify_changed()


class RemoveNodeCommand(_SceneCommand):
    def __init__(self, scene, node: Node, edges: list[Edge]) -> None:
        super().__init__(scene, f"删除节点：{node.title or node.type}")
        self.node = node
        self.edges = list(edges)

    def redo(self) -> None:
        for e in self.edges:
            self.scene._detach_edge_item(e.id)
            if e in self.scene.graph.edges:
                self.scene.graph.edges.remove(e)
        self.scene._detach_node_item(self.node.id)
        if self.node in self.scene.graph.nodes:
            self.scene.graph.nodes.remove(self.node)
        self.scene.graph.touch()
        self.scene._refresh_scene_rect()
        self.scene.notify_changed()

    def undo(self) -> None:
        if self.node not in self.scene.graph.nodes:
            self.scene.graph.nodes.append(self.node)
        self.scene.graph.touch()
        self.scene._attach_node_item(self.node)
        for e in self.edges:
            if e not in self.scene.graph.edges:
                self.scene.graph.edges.append(e)
            self.scene._attach_edge_item(e)
        self.scene._refresh_scene_rect()
        self.scene.notify_changed()


class MoveNodeCommand(_SceneCommand):
    def __init__(self, scene, node_id: str, old_pos: tuple[float, float], new_pos: tuple[float, float]) -> None:
        super().__init__(scene, "移动节点")
        self.node_id = node_id
        self.old_pos = (float(old_pos[0]), float(old_pos[1]))
        self.new_pos = (float(new_pos[0]), float(new_pos[1]))

    def id(self) -> int:
        return 0x1000 + (zlib.crc32(self.node_id.encode("utf-8")) & 0xFFFFF)

    def mergeWith(self, other: QUndoCommand) -> bool:
        if isinstance(other, MoveNodeCommand) and other.node_id == self.node_id:
            self.new_pos = other.new_pos
            return True
        return False

    def _apply(self, pos: tuple[float, float]) -> None:
        node = self.scene.graph.node(self.node_id)
        node.pos = pos
        self.scene.graph.touch()
        item = self.scene.node_item(self.node_id)
        if item is not None:
            self.scene._syncing = True
            try:
                item.setPos(pos[0], pos[1])
            finally:
                self.scene._syncing = False
            self.scene.update_edges_for_node(self.node_id)
        self.scene._refresh_scene_rect()
        self.scene.notify_changed()

    def redo(self) -> None:
        self._apply(self.new_pos)

    def undo(self) -> None:
        self._apply(self.old_pos)


class AddEdgeCommand(_SceneCommand):
    def __init__(self, scene, edge: Edge) -> None:
        super().__init__(scene, "添加连线")
        self.edge = edge

    def redo(self) -> None:
        self.scene.graph.edges.append(self.edge)
        try:
            validate_graph(self.scene.graph)
        except Exception:
            self.scene.graph.edges.remove(self.edge)
            raise
        self.scene.graph.touch()
        self.scene._attach_edge_item(self.edge)
        self.scene.notify_changed()

    def undo(self) -> None:
        self.scene._detach_edge_item(self.edge.id)
        if self.edge in self.scene.graph.edges:
            self.scene.graph.edges.remove(self.edge)
        self.scene.graph.touch()
        self.scene.notify_changed()


class RemoveEdgeCommand(_SceneCommand):
    def __init__(self, scene, edge: Edge) -> None:
        super().__init__(scene, "删除连线")
        self.edge = edge

    def redo(self) -> None:
        self.scene._detach_edge_item(self.edge.id)
        if self.edge in self.scene.graph.edges:
            self.scene.graph.edges.remove(self.edge)
        self.scene.graph.touch()
        self.scene.notify_changed()

    def undo(self) -> None:
        if self.edge not in self.scene.graph.edges:
            self.scene.graph.edges.append(self.edge)
        self.scene.graph.touch()
        self.scene._attach_edge_item(self.edge)
        self.scene.notify_changed()


class ChangeParamCommand(_SceneCommand):
    def __init__(self, scene, node_id: str, key: str, old_value: Any, new_value: Any) -> None:
        super().__init__(scene, f"修改参数：{key}")
        self.node_id = node_id
        self.key = key
        self.old_value = old_value
        self.new_value = new_value

    def id(self) -> int:
        return 0x2000 + (zlib.crc32(f"{self.node_id}:{self.key}".encode("utf-8")) & 0xFFFFF)

    def mergeWith(self, other: QUndoCommand) -> bool:
        if isinstance(other, ChangeParamCommand) and other.node_id == self.node_id and other.key == self.key:
            self.new_value = other.new_value
            return True
        return False

    def _apply(self, value: Any) -> None:
        node = self.scene.graph.node(self.node_id)
        node.params[self.key] = value
        self.scene.graph.touch()
        item = self.scene.node_item(self.node_id)
        if item is not None:
            item.refresh()
        self.scene.notify_changed()

    def redo(self) -> None:
        self._apply(self.new_value)

    def undo(self) -> None:
        self._apply(self.old_value)


class RenameCommand(_SceneCommand):
    def __init__(self, scene, node_id: str, old_title: str, new_title: str) -> None:
        super().__init__(scene, "重命名节点")
        self.node_id = node_id
        self.old_title = old_title
        self.new_title = new_title

    def id(self) -> int:
        return 0x3000 + (zlib.crc32(self.node_id.encode("utf-8")) & 0xFFFFF)

    def mergeWith(self, other: QUndoCommand) -> bool:
        if isinstance(other, RenameCommand) and other.node_id == self.node_id:
            self.new_title = other.new_title
            return True
        return False

    def _apply(self, title: str) -> None:
        node = self.scene.graph.node(self.node_id)
        node.title = title
        self.scene.graph.touch()
        item = self.scene.node_item(self.node_id)
        if item is not None:
            item.refresh()
        self.scene.notify_changed()

    def redo(self) -> None:
        self._apply(self.new_title)

    def undo(self) -> None:
        self._apply(self.old_title)
