"""创意画布数据模型：节点类型注册表、Graph/Node/Edge/Asset 数据类与图校验（v0.12 M1）。

设计要点：
- 与 Qt 完全解耦，便于单测与后续 runner 复用；
- 节点类型集中在 NODE_TYPES（端口、参数默认值、是否可执行）；
- 端口类型必须匹配（image / mask / text），每个目标端口最多一条入边、每个源端口最多一条出边；
- 第一版只支持「单链」：一个根节点，沿主端口（image）线性走到终点，mask 辅助输入必须来自链上游。
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = 1

# ---------------- 端口数据类型 ----------------
PORT_IMAGE = "image"
PORT_MASK = "mask"
PORT_TEXT = "text"

# ---------------- 节点状态 ----------------
NODE_STATUSES = ("idle", "queued", "running", "done", "failed", "stale")

# ---------------- 节点类型注册表 ----------------


@dataclass(frozen=True)
class NodeType:
    type: str
    label: str
    category: str
    inputs: tuple[tuple[str, str], ...] = ()
    outputs: tuple[tuple[str, str], ...] = ()
    params: dict[str, dict[str, Any]] = field(default_factory=dict)
    runnable: bool = True

    def default_params(self) -> dict[str, Any]:
        return {k: copy.deepcopy(v.get("default")) for k, v in self.params.items()}

    def input_type(self, port: str) -> str | None:
        return dict(self.inputs).get(port)

    def output_type(self, port: str) -> str | None:
        return dict(self.outputs).get(port)


NODE_TYPES: dict[str, NodeType] = {
    "image_input": NodeType(
        type="image_input",
        label="输入图",
        category="输入",
        inputs=(),
        outputs=(("image", PORT_IMAGE),),
        params={"asset_id": {"type": "asset", "default": ""}},
    ),
    "text_note": NodeType(
        type="text_note",
        label="文本备注",
        category="备注",
        inputs=(),
        outputs=(),
        params={"text": {"type": "str", "default": ""}},
        runnable=False,
    ),
    "mask_edit": NodeType(
        type="mask_edit",
        label="蒙版编辑",
        category="编辑",
        inputs=(("image", PORT_IMAGE),),
        outputs=(("image", PORT_IMAGE), ("mask", PORT_MASK)),
        params={"mask_asset_id": {"type": "asset", "default": ""}},
    ),
    "inpaint_lama": NodeType(
        type="inpaint_lama",
        label="去水印 / 修复",
        category="修复",
        inputs=(("image", PORT_IMAGE), ("mask", PORT_MASK)),
        outputs=(("image", PORT_IMAGE),),
        params={
            "dilate": {"type": "int", "default": 4, "min": 0, "max": 64},
            "model_key": {"type": "str", "default": "lama"},
        },
    ),
    "upscale": NodeType(
        type="upscale",
        label="超分 / 高清",
        category="增强",
        inputs=(("image", PORT_IMAGE),),
        outputs=(("image", PORT_IMAGE),),
        params={
            "scale": {"type": "choice", "default": 4, "choices": [2, 4]},
            "model_key": {"type": "str", "default": "real-esrgan-x4plus"},
        },
    ),
    "outfit": NodeType(
        type="outfit",
        label="AI 换装",
        category="生成",
        inputs=(("image", PORT_IMAGE), ("mask", PORT_MASK)),
        outputs=(("image", PORT_IMAGE),),
        params={
            "prompt": {"type": "str", "default": ""},
            "steps": {"type": "int", "default": 20, "min": 1, "max": 100},
            "strength": {"type": "float", "default": 0.75, "min": 0.05, "max": 1.0},
            "seed": {"type": "int", "default": -1, "min": -1, "max": 2**31 - 1},
        },
    ),
    "face_restore": NodeType(
        type="face_restore",
        label="人脸增强",
        category="增强",
        inputs=(("image", PORT_IMAGE),),
        outputs=(("image", PORT_IMAGE),),
        params={
            "fidelity": {"type": "float", "default": 0.5, "min": 0.0, "max": 1.0},
            "model_key": {"type": "str", "default": "codeformer-v010"},
        },
    ),
    "text2img": NodeType(
        type="text2img",
        label="文生图",
        category="生成",
        inputs=(),
        outputs=(("image", PORT_IMAGE),),
        params={
            "prompt": {"type": "text", "default": ""},
            "negative_prompt": {"type": "text", "default": ""},
            "ratio": {
                "type": "choice",
                "default": "1:1（512×512）",
                "choices": ["1:1（512×512）", "3:4（512×768）", "4:3（768×512）", "16:9（768×432）", "9:16（432×768）"],
            },
            "steps": {"type": "int", "default": 20, "min": 1, "max": 60},
            "guidance": {"type": "float", "default": 7.0, "min": 1.0, "max": 20.0},
            "seed": {"type": "int", "default": -1, "min": -1, "max": 2**31 - 1},
        },
    ),
    "video_gen": NodeType(
        type="video_gen",
        label="文生视频",
        category="生成",
        inputs=(),
        outputs=(),
        params={
            "prompt": {"type": "text", "default": ""},
            "negative_prompt": {"type": "text", "default": ""},
            "ratio": {"type": "choice", "default": "16:9", "choices": ["16:9", "9:16", "1:1", "4:3", "3:4"]},
            "resolution": {"type": "choice", "default": "480p", "choices": ["480p", "720p"]},
            "duration": {"type": "int", "default": 5, "min": 1, "max": 10},
            "fps": {"type": "int", "default": 16, "min": 8, "max": 30},
            "steps": {"type": "int", "default": 25, "min": 1, "max": 80},
            "guidance": {"type": "float", "default": 5.0, "min": 1.0, "max": 20.0},
            "seed": {"type": "int", "default": -1, "min": -1, "max": 2**31 - 1},
        },
    ),
    "export": NodeType(
        type="export",
        label="导出",
        category="输出",
        inputs=(("image", PORT_IMAGE),),
        outputs=(),
        params={
            "format": {"type": "choice", "default": "png", "choices": ["png", "jpg"]},
            "filename": {"type": "str", "default": "output.png"},
            "with_alpha": {"type": "bool", "default": True},
        },
    ),
}

# 主链路端口：单链校验沿该端口前进
PRIMARY_PORT = "image"


class GraphError(ValueError):
    """图结构或端口连接非法。"""


def _now_iso() -> str:
    from datetime import datetime

    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass
class Node:
    id: str
    type: str
    title: str = ""
    pos: tuple[float, float] = (0.0, 0.0)
    size: tuple[float, float] = (240.0, 180.0)
    params: dict[str, Any] = field(default_factory=dict)
    status: str = "idle"
    cache_key: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "title": self.title,
            "pos": [float(self.pos[0]), float(self.pos[1])],
            "size": [float(self.size[0]), float(self.size[1])],
            "params": copy.deepcopy(self.params),
            "status": self.status,
            "cache_key": self.cache_key,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Node":
        if not isinstance(data, dict):
            raise GraphError("节点数据必须是对象")
        node_id = str(data.get("id") or "").strip()
        node_type = str(data.get("type") or "").strip()
        if not node_id:
            raise GraphError("节点缺少 id")
        if node_type not in NODE_TYPES:
            raise GraphError(f"未知节点类型：{node_type!r}")
        pos = data.get("pos") or [0.0, 0.0]
        size = data.get("size") or [240.0, 180.0]
        try:
            pos_t = (float(pos[0]), float(pos[1]))
            size_t = (float(size[0]), float(size[1]))
        except (TypeError, ValueError, IndexError) as exc:
            raise GraphError(f"节点 {node_id} 的 pos/size 非法") from exc
        status = str(data.get("status") or "idle")
        if status not in NODE_STATUSES:
            status = "idle"
        params = data.get("params") if isinstance(data.get("params"), dict) else {}
        return cls(
            id=node_id,
            type=node_type,
            title=str(data.get("title") or ""),
            pos=pos_t,
            size=size_t,
            params=copy.deepcopy(params),
            status=status,
            cache_key=str(data.get("cache_key") or ""),
        )


@dataclass
class Edge:
    id: str
    src: str
    src_port: str
    dst: str
    dst_port: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "src": self.src,
            "src_port": self.src_port,
            "dst": self.dst,
            "dst_port": self.dst_port,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Edge":
        try:
            edge_id = str(data["id"])
            src = str(data["src"])
            src_port = str(data["src_port"])
            dst = str(data["dst"])
            dst_port = str(data["dst_port"])
        except (KeyError, TypeError, ValueError) as exc:
            raise GraphError(f"连线字段不完整：{data!r}") from exc
        return cls(id=edge_id, src=src, src_port=src_port, dst=dst, dst_port=dst_port)


@dataclass
class Asset:
    id: str
    rel_path: str
    sha256: str = ""
    w: int = 0
    h: int = 0
    kind: str = "image"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "rel_path": self.rel_path,
            "sha256": self.sha256,
            "w": int(self.w),
            "h": int(self.h),
            "kind": self.kind,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Asset":
        if not isinstance(data, dict):
            raise GraphError("资源数据必须是对象")
        asset_id = str(data.get("id") or "").strip()
        rel_path = str(data.get("rel_path") or "").strip()
        if not asset_id or not rel_path:
            raise GraphError("资源缺少 id 或 rel_path")
        return cls(
            id=asset_id,
            rel_path=rel_path,
            sha256=str(data.get("sha256") or ""),
            w=int(data.get("w") or 0),
            h=int(data.get("h") or 0),
            kind=str(data.get("kind") or "image"),
        )


@dataclass
class Graph:
    schema_version: int = SCHEMA_VERSION
    app_version: str = ""
    project_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)
    viewport: dict[str, float] = field(default_factory=lambda: {"x": 0.0, "y": 0.0, "zoom": 1.0})
    assets: list[Asset] = field(default_factory=list)
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)

    # ---------- 查询 ----------
    def node(self, node_id: str) -> Node:
        for n in self.nodes:
            if n.id == node_id:
                return n
        raise GraphError(f"节点不存在：{node_id}")

    def edge(self, edge_id: str) -> Edge:
        for e in self.edges:
            if e.id == edge_id:
                return e
        raise GraphError(f"连线不存在：{edge_id}")

    def asset(self, asset_id: str) -> Asset:
        for a in self.assets:
            if a.id == asset_id:
                return a
        raise GraphError(f"资源不存在：{asset_id}")

    def next_id(self, prefix: str, existing: set[str]) -> str:
        n = len(existing) + 1
        while f"{prefix}{n}" in existing:
            n += 1
        return f"{prefix}{n}"

    # ---------- 增删改 ----------
    def add_node(
        self,
        node_type: str,
        pos: tuple[float, float] = (0.0, 0.0),
        *,
        title: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> Node:
        if node_type not in NODE_TYPES:
            raise GraphError(f"未知节点类型：{node_type!r}")
        spec = NODE_TYPES[node_type]
        merged = spec.default_params()
        if params:
            merged.update(copy.deepcopy(params))
        node_id = self.next_id("n", {n.id for n in self.nodes})
        node = Node(
            id=node_id,
            type=node_type,
            title=title if title is not None else spec.label,
            pos=(float(pos[0]), float(pos[1])),
            params=merged,
        )
        self.nodes.append(node)
        self.touch()
        return node

    def remove_node(self, node_id: str) -> None:
        self.node(node_id)  # 不存在时抛错
        self.nodes = [n for n in self.nodes if n.id != node_id]
        self.edges = [e for e in self.edges if e.src != node_id and e.dst != node_id]
        self.touch()

    def connect(self, src: str, src_port: str, dst: str, dst_port: str) -> Edge:
        """创建连线并立即校验；校验失败则回滚，不留下半成品。"""
        src_node = self.node(src)
        dst_node = self.node(dst)
        if src == dst:
            raise GraphError("不能把节点连到自身")
        src_type = NODE_TYPES[src_node.type].output_type(src_port)
        if src_type is None:
            raise GraphError(f"节点 {src}（{src_node.type}）没有输出端口 {src_port!r}")
        dst_type = NODE_TYPES[dst_node.type].input_type(dst_port)
        if dst_type is None:
            raise GraphError(f"节点 {dst}（{dst_node.type}）没有输入端口 {dst_port!r}")
        if src_type != dst_type:
            raise GraphError(f"端口类型不匹配：{src_port}({src_type}) → {dst_port}({dst_type})")
        for e in self.edges:
            if e.src == src and e.src_port == src_port and e.dst == dst and e.dst_port == dst_port:
                raise GraphError("重复连线")
        edge = Edge(
            id=self.next_id("e", {e.id for e in self.edges}),
            src=src,
            src_port=src_port,
            dst=dst,
            dst_port=dst_port,
        )
        self.edges.append(edge)
        try:
            validate_graph(self)
        except GraphError:
            self.edges.pop()
            raise
        self.touch()
        return edge

    def disconnect(self, edge_id: str) -> None:
        self.edge(edge_id)
        self.edges = [e for e in self.edges if e.id != edge_id]
        self.touch()

    def touch(self) -> None:
        self.updated_at = _now_iso()

    # ---------- 序列化 ----------
    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": int(self.schema_version),
            "app_version": self.app_version,
            "project_id": self.project_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "viewport": {k: float(v) for k, v in self.viewport.items()},
            "assets": [a.to_dict() for a in self.assets],
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Graph":
        if not isinstance(data, dict):
            raise GraphError("工程数据必须是 JSON 对象")
        version = data.get("schema_version")
        if version != SCHEMA_VERSION:
            raise GraphError(f"不支持的工程版本：{version!r}（当前支持 {SCHEMA_VERSION}）")
        vp = data.get("viewport") if isinstance(data.get("viewport"), dict) else {}
        try:
            viewport = {
                "x": float(vp.get("x", 0.0)),
                "y": float(vp.get("y", 0.0)),
                "zoom": float(vp.get("zoom", 1.0)),
            }
        except (TypeError, ValueError) as exc:
            raise GraphError("viewport 非法") from exc
        if not (0.1 <= viewport["zoom"] <= 4.0):
            viewport["zoom"] = min(4.0, max(0.1, viewport["zoom"]))
        g = cls(
            schema_version=SCHEMA_VERSION,
            app_version=str(data.get("app_version") or ""),
            project_id=str(data.get("project_id") or uuid.uuid4().hex[:8]),
            created_at=str(data.get("created_at") or _now_iso()),
            updated_at=str(data.get("updated_at") or _now_iso()),
            viewport=viewport,
            assets=[Asset.from_dict(a) for a in (data.get("assets") or [])],
            nodes=[Node.from_dict(n) for n in (data.get("nodes") or [])],
            edges=[Edge.from_dict(e) for e in (data.get("edges") or [])],
        )
        return g


def new_graph(app_version: str = "") -> Graph:
    g = Graph(app_version=app_version)
    g.touch()
    return g


# ---------------- 图校验 ----------------
def _outgoing(g: Graph, node_id: str) -> list[Edge]:
    return [e for e in g.edges if e.src == node_id]


def _incoming(g: Graph, node_id: str) -> list[Edge]:
    return [e for e in g.edges if e.dst == node_id]


def validate_graph(graph: Graph) -> None:
    """校验节点/连线合法性与单链约束，失败抛 GraphError。"""
    ids: set[str] = set()
    for n in graph.nodes:
        if n.id in ids:
            raise GraphError(f"节点 id 重复：{n.id}")
        ids.add(n.id)
        if n.type not in NODE_TYPES:
            raise GraphError(f"节点 {n.id} 类型未知：{n.type!r}")
        if n.status not in NODE_STATUSES:
            raise GraphError(f"节点 {n.id} 状态非法：{n.status!r}")

    seen_edges: set[str] = set()
    dst_ports: set[tuple[str, str]] = set()
    adj: dict[str, list[str]] = {n.id: [] for n in graph.nodes}
    for e in graph.edges:
        if e.id in seen_edges:
            raise GraphError(f"连线 id 重复：{e.id}")
        seen_edges.add(e.id)
        if e.src not in ids:
            raise GraphError(f"连线 {e.id} 的源节点不存在：{e.src}")
        if e.dst not in ids:
            raise GraphError(f"连线 {e.id} 的目标节点不存在：{e.dst}")
        if e.src == e.dst:
            raise GraphError(f"连线 {e.id} 形成自环")
        src_type = NODE_TYPES[graph.node(e.src).type].output_type(e.src_port)
        dst_type = NODE_TYPES[graph.node(e.dst).type].input_type(e.dst_port)
        if src_type is None:
            raise GraphError(f"连线 {e.id} 的源端口不存在：{e.src}.{e.src_port}")
        if dst_type is None:
            raise GraphError(f"连线 {e.id} 的目标端口不存在：{e.dst}.{e.dst_port}")
        if src_type != dst_type:
            raise GraphError(f"连线 {e.id} 端口类型不匹配：{src_type} → {dst_type}")
        if (e.dst, e.dst_port) in dst_ports:
            raise GraphError(f"目标端口已被占用：{e.dst}.{e.dst_port}")
        dst_ports.add((e.dst, e.dst_port))
        adj[e.src].append(e.dst)

    # 环检测（三色 DFS）
    color: dict[str, int] = {n.id: 0 for n in graph.nodes}

    def dfs(u: str) -> None:
        color[u] = 1
        for v in adj[u]:
            if color[v] == 1:
                raise GraphError(f"连线成环：{u} → {v}")
            if color[v] == 0:
                dfs(v)
        color[u] = 2

    for nid in list(color):
        if color[nid] == 0:
            dfs(nid)


def execution_plan(graph: Graph) -> list[str]:
    """返回从唯一起始节点出发的拓扑执行顺序（支持同一输出端口扇出到多条分支）。

    约束：
    - 可执行节点中恰好一个起始节点（无任何入边），其余可执行节点都必须接入；
    - 带 image 主输出的节点，其主输出必须至少连接一条下游边；
    - mask 辅助输入必须来自拓扑顺序更早的节点（即上游分支）。
    """
    validate_graph(graph)
    runnable = [n for n in graph.nodes if NODE_TYPES[n.type].runnable]
    if not runnable:
        raise GraphError("画布中还没有可执行的节点")
    runnable_ids = {n.id for n in runnable}
    edges = [e for e in graph.edges if e.src in runnable_ids and e.dst in runnable_ids]

    indeg: dict[str, int] = {nid: 0 for nid in runnable_ids}
    adj: dict[str, list[str]] = {nid: [] for nid in runnable_ids}
    for e in edges:
        adj[e.src].append(e.dst)
        indeg[e.dst] += 1
    roots = [n.id for n in runnable if indeg[n.id] == 0]
    if len(roots) != 1:
        raise GraphError(f"要求恰好一个起始节点，当前有 {len(roots)} 个")

    order: list[str] = []
    visited: set[str] = set()

    def dfs(u: str) -> None:
        visited.add(u)
        for v in adj[u]:
            if v not in visited:
                dfs(v)
        order.append(u)

    dfs(roots[0])
    order.reverse()

    missing = runnable_ids - set(order)
    if missing:
        raise GraphError(f"存在未接入起始链的节点：{'、'.join(sorted(missing))}")

    # 带 image 主输出的节点必须继续连接到下游
    for nid in order:
        spec = NODE_TYPES[graph.node(nid).type]
        if PRIMARY_PORT in dict(spec.outputs):
            if not any(e.src == nid and e.src_port == PRIMARY_PORT for e in edges):
                raise GraphError(f"节点 {nid}（{spec.label}）的主输出未连接")

    position = {nid: i for i, nid in enumerate(order)}
    for e in edges:
        if e.dst_port == "mask":
            if position[e.src] >= position[e.dst]:
                raise GraphError(f"mask 连线 {e.id} 必须来自链上游节点")
    return order


def primary_chain(graph: Graph) -> list[str]:
    """v0.12 兼容名：等价于 execution_plan（单链同样是一条拓扑执行顺序）。"""
    return execution_plan(graph)
