"""v0.12 创意画布 M1：数据模型与工程文件读写测试（不依赖 Qt）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.canvas import io as cio
from app.canvas.model import (
    NODE_TYPES,
    SCHEMA_VERSION,
    Edge,
    Graph,
    GraphError,
    Node,
    primary_chain,
    validate_graph,
)


def _build_chain() -> tuple[Graph, dict[str, Node]]:
    g = Graph(app_version="0.11.3-test")
    src = g.add_node("image_input", (0, 0))
    mask = g.add_node("mask_edit", (260, 0))
    lama = g.add_node("inpaint_lama", (520, 0))
    up = g.add_node("upscale", (780, 0))
    exp = g.add_node("export", (1040, 0))
    exp.params["filename"] = "out.png"
    g.connect(src.id, "image", mask.id, "image")
    g.connect(mask.id, "image", lama.id, "image")
    g.connect(mask.id, "mask", lama.id, "mask")
    g.connect(lama.id, "image", up.id, "image")
    g.connect(up.id, "image", exp.id, "image")
    return g, {"src": src, "mask": mask, "lama": lama, "up": up, "exp": exp}


# ---------------- 节点类型注册表 ----------------
def test_node_type_registry_defaults() -> None:
    assert set(NODE_TYPES) == {"image_input", "text_note", "mask_edit", "inpaint_lama", "upscale", "outfit", "export"}
    assert NODE_TYPES["export"].outputs == ()
    assert NODE_TYPES["text_note"].runnable is False
    assert NODE_TYPES["inpaint_lama"].default_params()["dilate"] == 4
    assert NODE_TYPES["upscale"].default_params()["scale"] == 4
    assert NODE_TYPES["export"].default_params()["format"] == "png"
    assert NODE_TYPES["outfit"].default_params()["strength"] == 0.75
    # 端口类型合法
    for spec in NODE_TYPES.values():
        for name, ptype in (*spec.inputs, *spec.outputs):
            assert name and ptype in ("image", "mask", "text")


# ---------------- 节点/连线增删与序列化 ----------------
def test_graph_build_roundtrip() -> None:
    g, nodes = _build_chain()
    validate_graph(g)
    assert primary_chain(g) == [nodes["src"].id, nodes["mask"].id, nodes["lama"].id, nodes["up"].id, nodes["exp"].id]
    data = g.to_dict()
    assert data["schema_version"] == SCHEMA_VERSION
    g2 = Graph.from_dict(json.loads(json.dumps(data, ensure_ascii=False)))
    assert g2.to_dict() == data
    assert g2.app_version == "0.11.3-test"
    assert g2.node(nodes["exp"].id).params["filename"] == "out.png"


def test_remove_node_drops_edges() -> None:
    g, nodes = _build_chain()
    before = len(g.edges)
    g.remove_node(nodes["lama"].id)
    assert len(g.edges) == before - 3
    assert all(e.src != nodes["lama"].id and e.dst != nodes["lama"].id for e in g.edges)
    with pytest.raises(GraphError):
        g.node(nodes["lama"].id)


def test_connect_rejects_bad_edges() -> None:
    g, nodes = _build_chain()
    extra = g.add_node("text_note")
    with pytest.raises(GraphError, match="没有输出端口"):
        g.connect(extra.id, "out", nodes["exp"].id, "image")
    with pytest.raises(GraphError, match="没有输入端口"):
        g.connect(nodes["up"].id, "image", extra.id, "in")
    # 类型不匹配：把 mask 端口连到 image 输入端口
    m = g.add_node("mask_edit")
    with pytest.raises(GraphError, match="端口类型不匹配"):
        g.connect(m.id, "mask", nodes["up"].id, "image")
    # 自环
    with pytest.raises(GraphError, match="自身"):
        g.connect(nodes["up"].id, "image", nodes["up"].id, "image")
    # 重复连线 / 目标端口被占用（另一来源）
    with pytest.raises(GraphError, match="重复连线"):
        g.connect(nodes["src"].id, "image", nodes["mask"].id, "image")
    another = g.add_node("image_input")
    with pytest.raises(GraphError, match="目标端口已被占用"):
        g.connect(another.id, "image", nodes["mask"].id, "image")


def test_graph_validation_detects_cycle_and_dup() -> None:
    g, nodes = _build_chain()
    # 手工塞入反向边制造环
    bad = Graph.from_dict(g.to_dict())
    bad.edges.append(Edge(id="e99", src=nodes["up"].id, src_port="image", dst=nodes["src"].id, dst_port="image"))
    with pytest.raises(GraphError):
        validate_graph(bad)
    dup = Graph.from_dict(g.to_dict())
    dup.nodes.append(Node(id=nodes["src"].id, type="image_input"))
    with pytest.raises(GraphError, match="重复"):
        validate_graph(dup)
    bad_status = Graph.from_dict(g.to_dict())
    bad_status.nodes[0].status = "weird"
    with pytest.raises(GraphError, match="状态"):
        validate_graph(bad_status)


def test_primary_chain_rejects_ambiguous_graphs() -> None:
    # 两个根
    g = Graph()
    a = g.add_node("image_input")
    b = g.add_node("image_input")
    e = g.add_node("export")
    g.connect(a.id, "image", e.id, "image")
    with pytest.raises(GraphError, match="恰好一个起始节点"):
        primary_chain(g)
    # 未连接主输出（有输出端口的节点悬空）
    g2 = Graph()
    src = g2.add_node("image_input")
    m = g2.add_node("mask_edit")
    g2.connect(src.id, "image", m.id, "image")
    with pytest.raises(GraphError, match="主输出未连接"):
        primary_chain(g2)
    # 多个孤立可执行节点 → 多个起始节点
    g3 = Graph()
    g3.add_node("image_input")
    g3.add_node("upscale")
    with pytest.raises(GraphError, match="恰好一个起始节点"):
        primary_chain(g3)
    # 空图
    with pytest.raises(GraphError, match="还没有可执行"):
        primary_chain(Graph())


def test_mask_edge_from_downstream_is_rejected() -> None:
    g = Graph()
    src = g.add_node("image_input")
    lama = g.add_node("inpaint_lama")
    mask = g.add_node("mask_edit")
    exp = g.add_node("export")
    g.connect(src.id, "image", lama.id, "image")
    g.connect(lama.id, "image", mask.id, "image")
    g.connect(mask.id, "image", exp.id, "image")
    # mask 来自下游会形成环，connect 阶段即被拒绝
    with pytest.raises(GraphError, match="成环"):
        g.connect(mask.id, "mask", lama.id, "mask")


# ---------------- 工程文件 IO ----------------
def test_new_project_and_roundtrip(tmp_path: Path) -> None:
    g, pdir = cio.new_project(tmp_path, "测试 工程/01", app_version="0.11.3")
    assert pdir.name == "测试 工程_01"
    for sub in cio.SUBDIRS:
        assert (pdir / sub).is_dir()
    assert (pdir / cio.PROJECT_FILENAME).exists()
    g.add_node("image_input")
    cio.save_project(g, pdir)
    g2 = cio.load_project(pdir)
    assert g2.to_dict() == g.to_dict()


def test_save_rotates_backups(tmp_path: Path) -> None:
    g, pdir = cio.new_project(tmp_path, "bak")
    for i in range(7):
        g.viewport["zoom"] = 1.0 + i * 0.1
        cio.save_project(g, pdir)
    for i in range(1, cio.MAX_BACKUPS + 1):
        assert (pdir / f"{cio.BACKUP_PREFIX}{i}").exists()
    assert not (pdir / f"{cio.BACKUP_PREFIX}{cio.MAX_BACKUPS + 1}").exists()
    # 最新主文件是最近一次保存
    assert cio.load_project(pdir).viewport["zoom"] == pytest.approx(1.6)


def test_load_errors(tmp_path: Path) -> None:
    with pytest.raises(cio.ProjectError, match="不存在"):
        cio.load_project(tmp_path / "nope")
    d = tmp_path / "broken"
    d.mkdir()
    (d / cio.PROJECT_FILENAME).write_text("{not json", encoding="utf-8")
    with pytest.raises(cio.ProjectError, match="合法 JSON"):
        cio.load_project(d)
    (d / cio.PROJECT_FILENAME).write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
    with pytest.raises(cio.ProjectError, match="不支持"):
        cio.load_project(d)
    # 保存非法图（重复 id）被拒
    g = Graph()
    g.nodes.append(Node(id="n1", type="image_input"))
    g.nodes.append(Node(id="n1", type="image_input"))
    with pytest.raises(cio.ProjectError, match="重复"):
        cio.save_project(g, tmp_path / "badsave")


def test_sanitize_name_and_resolve_asset(tmp_path: Path) -> None:
    assert cio.sanitize_name(" a:b/c*d ") == "a_b_c_d"
    for bad in ("", "  ", "..", "///"):
        with pytest.raises(cio.ProjectError):
            cio.sanitize_name(bad)
    with pytest.raises(cio.ProjectError, match="越出|相对路径|不允许"):
        cio.resolve_asset(tmp_path, cio.Asset(id="a1", rel_path="../evil.png"))
    with pytest.raises(cio.ProjectError):
        cio.resolve_asset(tmp_path, cio.Asset(id="a1", rel_path="C:/Windows/win.ini"))
    with pytest.raises(cio.ProjectError):
        cio.resolve_asset(tmp_path, cio.Asset(id="a1", rel_path="/etc/passwd"))
    ok = cio.resolve_asset(tmp_path, cio.Asset(id="a1", rel_path="assets/ok.png"))
    assert ok == (tmp_path.resolve() / "assets" / "ok.png")


def test_import_asset_and_autosave(tmp_path: Path) -> None:
    from PIL import Image

    g, pdir = cio.new_project(tmp_path, "proj")
    src = tmp_path / "源 图.png"
    Image.new("RGB", (32, 20), (10, 20, 30)).save(src)
    a = cio.import_asset(g, pdir, src)
    assert a.rel_path.startswith("assets/") and a.rel_path.endswith(".png")
    assert (a.w, a.h) == (32, 20)
    assert a.sha256 == cio.sha256_file(pdir / a.rel_path)
    assert cio.resolve_asset(pdir, a).exists()
    assert a.id == "a1"

    assert cio.autosave_info(pdir) is None
    cio.save_autosave(g, pdir)
    info = cio.autosave_info(pdir)
    assert info is not None and info["newer_than_main"] is True
    assert cio.load_autosave(pdir).to_dict() == g.to_dict()

    g.add_node("image_input")
    cio.save_project(g, pdir)
    assert cio.autosave_info(pdir)["newer_than_main"] is False


def test_list_projects(tmp_path: Path) -> None:
    cio.new_project(tmp_path, "p1")
    g2, p2 = cio.new_project(tmp_path, "p2")
    g2.add_node("text_note")
    cio.save_project(g2, p2)
    rows = cio.list_projects(tmp_path, limit=5)
    names = [r["name"] for r in rows]
    assert set(names) == {"p1", "p2"}
    assert rows[0]["name"] == "p2"

# ---------------- M2 画布图元与撤销栈（offscreen GUI） ----------------
def _make_view(qtbot):
    from app.ui.graph import GraphScene, GraphView, Minimap

    scene = GraphScene()
    view = GraphView(scene)
    mini = Minimap(view)
    view.minimap = mini
    scene._mini = mini  # 防止被 GC
    view.resize(900, 620)
    view.show()
    qtbot.wait(30)
    return scene, view, mini


def test_scene_items_and_edges(qtbot) -> None:
    scene, view, mini = _make_view(qtbot)
    n1 = scene.create_node("image_input", (0, 0))
    n2 = scene.create_node("mask_edit", (360, 0))
    n3 = scene.create_node("export", (720, 0))
    assert scene.node_item(n1.id) is not None and scene.node_item(n2.id) is not None
    e1 = scene.request_edge(n1.id, "image", n2.id, "image")
    e2 = scene.request_edge(n2.id, "image", n3.id, "image")
    assert e1 is not None and e2 is not None
    ei = scene.edge_item(e1.id)
    assert ei is not None and not ei.path().isEmpty()
    # 非法连接：重复边 / 类型不符 / 自环 均返回 None 且发出提示
    msgs: list[str] = []
    scene.edgeRejected.connect(msgs.append)
    assert scene.request_edge(n1.id, "image", n2.id, "image") is None
    assert scene.request_edge(n2.id, "mask", n3.id, "image") is None
    assert scene.request_edge(n2.id, "image", n2.id, "image") is None
    assert len(msgs) == 3
    # 节点移动后连线路径端点跟随
    before = ei.path().pointAtPercent(1.0)
    ni = scene.node_item(n2.id)
    ni.setPos(360, 220)
    scene.commit_node_move(n2.id, (360, 0), (360, 220))
    after = ei.path().pointAtPercent(1.0)
    assert abs(after.y() - before.y()) > 20
    # 缩略图与状态刷新
    from PySide6.QtGui import QPixmap

    pm = QPixmap(64, 48)
    pm.fill()
    ni.set_thumbnail(pm)
    scene.set_node_status(n2.id, "done", "abc123")
    assert scene.graph.node(n2.id).status == "done"
    assert "abc123" in ni.toolTip()
    # 视图缩放限幅与小地图绘制
    view.set_zoom(0.01)
    assert view.zoom == pytest.approx(0.1)
    view.set_zoom(99)
    assert view.zoom == pytest.approx(4.0)
    view.reset_view()
    mini.refresh()
    assert not view.grab().isNull() and not mini.grab().isNull()


def test_undo_redo_stack(qtbot) -> None:
    scene, _view, _mini = _make_view(qtbot)
    n1 = scene.create_node("image_input", (10, 20))
    assert scene.graph.nodes and scene.node_item(n1.id) is not None
    scene.undo_stack.undo()
    assert not scene.graph.nodes and scene.node_item(n1.id) is None
    scene.undo_stack.redo()
    assert len(scene.graph.nodes) == 1 and scene.node_item(n1.id) is not None

    n2 = scene.create_node("mask_edit", (300, 20))
    edge = scene.request_edge(n1.id, "image", n2.id, "image")
    assert edge is not None
    scene.remove_node(n1.id)
    assert len(scene.graph.nodes) == 1 and not scene.graph.edges and scene.edge_item(edge.id) is None
    scene.undo_stack.undo()
    assert len(scene.graph.nodes) == 2 and len(scene.graph.edges) == 1
    assert scene.node_item(n1.id) is not None and scene.edge_item(edge.id) is not None

    # 参数修改与合并撤销
    scene.set_param(n2.id, "mask_asset_id", "a1")
    assert scene.graph.node(n2.id).params["mask_asset_id"] == "a1"
    scene.undo_stack.undo()
    assert scene.graph.node(n2.id).params["mask_asset_id"] == ""

    # 改名
    scene.rename_node(n2.id, "我的蒙版")
    assert scene.graph.node(n2.id).title == "我的蒙版"
    scene.undo_stack.undo()
    assert scene.graph.node(n2.id).title == "蒙版编辑"


def test_move_commands_merge(qtbot) -> None:
    scene, _view, _mini = _make_view(qtbot)
    n1 = scene.create_node("image_input", (0, 0))
    count0 = scene.undo_stack.count()
    scene.commit_node_move(n1.id, (0, 0), (50, 60))
    assert scene.graph.node(n1.id).pos == (50, 60)
    assert scene.node_item(n1.id).pos().x() == pytest.approx(50)
    scene.commit_node_move(n1.id, (50, 60), (80, 90))
    assert scene.undo_stack.count() == count0 + 1  # 连续移动合并为一步
    assert scene.graph.node(n1.id).pos == (80, 90)
    scene.undo_stack.undo()
    assert scene.graph.node(n1.id).pos == (0, 0)
    assert scene.node_item(n1.id).pos().x() == pytest.approx(0)


def test_delete_selected_and_save_load_scene(qtbot, tmp_path) -> None:
    from app.canvas import io as cio

    scene, _view, _mini = _make_view(qtbot)
    g, pdir = cio.new_project(tmp_path, "ui")
    scene.load_graph(g)
    n1 = scene.create_node("image_input", (0, 0))
    n2 = scene.create_node("export", (400, 0))
    scene.request_edge(n1.id, "image", n2.id, "image")
    scene.node_item(n1.id).setSelected(True)
    scene.delete_selected()
    assert len(scene.graph.nodes) == 1 and not scene.graph.edges
    scene.undo_stack.undo()
    assert len(scene.graph.nodes) == 2 and len(scene.graph.edges) == 1
    cio.save_project(scene.graph, pdir)
    g2 = cio.load_project(pdir)
    scene.load_graph(g2)
    assert len(scene.node_items()) == 2 and len(scene.edge_items()) == 1
    assert scene.undo_stack.count() == 0
