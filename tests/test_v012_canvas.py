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
    assert set(NODE_TYPES) == {
        "image_input",
        "text_note",
        "mask_edit",
        "inpaint_lama",
        "upscale",
        "outfit",
        "face_restore",
        "text2img",
        "video_gen",
        "export",
    }
    assert NODE_TYPES["face_restore"].default_params()["fidelity"] == 0.5
    assert NODE_TYPES["text2img"].default_params()["ratio"] == "1:1（512×512）"
    assert NODE_TYPES["video_gen"].outputs == ()
    assert NODE_TYPES["video_gen"].default_params()["resolution"] == "480p"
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

# ---------------- M4 执行器与缓存 ----------------
def _chain_graph() -> tuple[Graph, dict[str, Node]]:
    g = Graph(app_version="0.12.0-test")
    n1 = g.add_node("image_input", (0, 0))
    n2 = g.add_node("inpaint_lama", (300, 0))
    n3 = g.add_node("upscale", (600, 0))
    n4 = g.add_node("export", (900, 0))
    g.connect(n1.id, "image", n2.id, "image")
    g.connect(n2.id, "image", n3.id, "image")
    g.connect(n3.id, "image", n4.id, "image")
    return g, {"in": n1, "lama": n2, "up": n3, "out": n4}


def test_cache_key_sensitivity() -> None:
    from app.canvas.cache import clean_params, compute_cache_key

    base = compute_cache_key("inpaint_lama", {"dilate": 4, "model_key": "lama"}, {"image": "abc"}, "lama:1:2")
    assert base == compute_cache_key("inpaint_lama", {"model_key": "lama", "dilate": 4}, {"image": "abc"}, "lama:1:2")
    assert base != compute_cache_key("inpaint_lama", {"dilate": 8, "model_key": "lama"}, {"image": "abc"}, "lama:1:2")
    assert base != compute_cache_key("inpaint_lama", {"dilate": 4, "model_key": "lama"}, {"image": "xyz"}, "lama:1:2")
    assert base != compute_cache_key("inpaint_lama", {"dilate": 4, "model_key": "lama"}, {"image": "abc"}, "lama:1:3")
    assert base != compute_cache_key("upscale", {"dilate": 4, "model_key": "lama"}, {"image": "abc"}, "lama:1:2")
    # 临时字段不影响缓存键
    assert clean_params({"a": 1, "error": "x", "_progress": 0.5}) == {"a": 1}


def test_cache_store_put_get_prune(tmp_path) -> None:
    import os
    import time as _time

    import numpy as np

    from app.canvas.cache import CacheStore

    store = CacheStore(tmp_path / "cache", limit_mb=10)
    arr = np.zeros((8, 8, 3), dtype=np.uint8)
    p1 = store.put("a" * 64, arr, node_type="inpaint_lama")
    p2 = store.put("b" * 64, arr, node_type="upscale")
    p3 = store.put("c" * 64, arr, node_type="upscale")
    assert store.get("a" * 64) == p1 and store.get("missing") is None
    assert store.info()["files"] == 3
    # 伪造访问时间：a 最旧、c 最新
    now = _time.time()
    os.utime(p1, (now - 300, now - 300))
    os.utime(p2, (now - 200, now - 200))
    os.utime(p3, (now - 100, now - 100))
    size = p1.stat().st_size
    removed = store.prune(limit_bytes=size * 2 + 10)
    assert len(removed) == 1 and removed[0] == "a" * 16
    assert not p1.exists() and p2.exists() and p3.exists()
    assert store.get("a" * 64) is None
    assert store.clear() == 2 and store.info()["files"] == 0


def test_runner_executes_and_caches(tmp_path) -> None:
    import numpy as np

    from app.canvas.runner import run_chain

    g, nodes = _chain_graph()
    calls: dict[str, int] = {"in": 0, "lama": 0, "up": 0, "out": 0}

    def fake_input(node, inputs, ctx):
        calls["in"] += 1
        return np.full((16, 16, 3), 10, dtype=np.uint8)

    def fake_lama(node, inputs, ctx):
        calls["lama"] += 1
        ctx.progress(50, "修复中")
        return inputs["image"].astype(np.int32).__add__(1).astype(np.uint8)

    def fake_up(node, inputs, ctx):
        calls["up"] += 1
        return inputs["image"].astype(np.int32).__add__(10).astype(np.uint8)

    def fake_export(node, inputs, ctx):
        calls["out"] += 1
        return {"image": inputs["image"], "path": str(ctx.project_dir / "exports" / "fake.png")}

    engines = {"image_input": fake_input, "inpaint_lama": fake_lama, "upscale": fake_up, "export": fake_export}
    progress_log: list[tuple[int, int, str]] = []
    res = run_chain(g, tmp_path / "proj", engines=engines, progress=lambda d, t, m: progress_log.append((d, t, m)))
    assert res["ok"] is True and res["error"] == ""
    assert res["order"] == [nodes["in"].id, nodes["lama"].id, nodes["up"].id, nodes["out"].id]
    assert calls == {"in": 1, "lama": 1, "up": 1, "out": 1}
    assert all(g.node(n.id).status == "done" for n in nodes.values())
    assert g.node(nodes["lama"].id).cache_key and g.node(nodes["up"].id).cache_key
    assert res["results"][nodes["out"].id].endswith("fake.png")
    assert progress_log and progress_log[-1][0] == 100
    assert any("缓存" in m or "完成" in m for _, _, m in progress_log)
    # 二次执行：可缓存节点命中缓存，不再调用引擎
    res2 = run_chain(g, tmp_path / "proj", engines=engines)
    assert res2["ok"] is True
    assert calls == {"in": 2, "lama": 1, "up": 1, "out": 2}
    assert set(res2["cached"]) == {nodes["lama"].id, nodes["up"].id}
    # 修改参数：仅该节点及下游失效重算
    g.node(nodes["lama"].id).params["dilate"] = 8
    res3 = run_chain(g, tmp_path / "proj", engines=engines)
    assert res3["ok"] is True
    assert calls == {"in": 3, "lama": 2, "up": 2, "out": 3}


def test_runner_failure_and_cancel(tmp_path) -> None:
    import threading

    import numpy as np
    import pytest as _pytest

    from app.engines.common import CancelledError
    from app.canvas.runner import run_chain

    # 失败节点阻断下游
    g, nodes = _chain_graph()
    seen: list[str] = []

    def fake_input(node, inputs, ctx):
        seen.append("in")
        return np.zeros((8, 8, 3), dtype=np.uint8)

    def bad_lama(node, inputs, ctx):
        seen.append("lama")
        raise RuntimeError("模型文件损坏")

    def fake_export(node, inputs, ctx):
        seen.append("out")
        return {"image": inputs.get("image")}

    res = run_chain(g, tmp_path / "p1", engines={"image_input": fake_input, "inpaint_lama": bad_lama, "export": fake_export})
    assert res["ok"] is False and res["failed_node"] == nodes["lama"].id
    assert "模型文件损坏" in res["error"]
    assert g.node(nodes["lama"].id).status == "failed"
    assert "模型文件损坏" in g.node(nodes["lama"].id).params.get("error", "")
    assert g.node(nodes["up"].id).status == "idle" and "out" not in seen and seen == ["in", "lama"]

    # 取消：开始前已置位
    g2, nodes2 = _chain_graph()
    ev = threading.Event()
    ev.set()
    with _pytest.raises(CancelledError):
        run_chain(g2, tmp_path / "p2", engines={"image_input": fake_input}, cancel_event=ev)
    assert g2.node(nodes2["in"].id).status == "idle"

    # 取消：引擎执行中途置位
    g3, nodes3 = _chain_graph()
    ev3 = threading.Event()

    def cancel_mid(node, inputs, ctx):
        ev3.set()
        return np.zeros((4, 4, 3), dtype=np.uint8)

    with _pytest.raises(CancelledError):
        run_chain(g3, tmp_path / "p3", engines={"image_input": cancel_mid}, cancel_event=ev3)
    assert g3.node(nodes3["in"].id).status == "idle"
    assert g3.node(nodes3["lama"].id).status == "queued"


def test_runner_rejects_invalid_chain(tmp_path) -> None:
    from app.canvas.runner import run_chain

    g = Graph()
    g.add_node("image_input")
    g.add_node("image_input")
    res = run_chain(g, tmp_path / "p", engines={})
    assert res["ok"] is False and "起始节点" in res["error"] and res["order"] == []

# ---------------- M3/M5 页面、资源导入、蒙版与运行 ----------------
def _make_page(qtbot, tmp_path):
    from app.ui.pages.canvas_page import CanvasPage

    page = CanvasPage()
    page.canvas_base_dir = lambda: tmp_path / "canvas_base"
    qtbot.addWidget(page)
    page.resize(1100, 700)
    page.show()
    qtbot.wait(30)
    return page


def test_canvas_page_project_lifecycle(qtbot, tmp_path) -> None:
    from PIL import Image

    from app.canvas import io as cio

    page = _make_page(qtbot, tmp_path)
    src = tmp_path / "src.png"
    Image.new("RGB", (40, 30), (200, 100, 50)).save(src)
    n1 = page.add_node("image_input", (0, 0))
    n2 = page.add_node("export", (420, 0))
    assert n1 is not None and n2 is not None
    page.assign_asset(n1.id, "asset_id", src)
    assert page.project_dir is not None and page.project_dir.exists()
    aid = page.scene.graph.node(n1.id).params["asset_id"]
    asset = page.scene.graph.asset(aid)
    assert (page.project_dir / asset.rel_path).is_file()
    edge = page.scene.request_edge(n1.id, "image", n2.id, "image")
    assert edge is not None
    saved = page.save_project()
    assert saved is not None and (saved / cio.PROJECT_FILENAME).is_file()
    assert not page.is_dirty()
    saved_nodes = len(page.scene.graph.nodes)
    page.new_project(force=True)
    assert not page.scene.graph.nodes and page.project_dir is None
    assert page.open_project(saved, ask_restore=False) is True
    assert len(page.scene.graph.nodes) == saved_nodes
    assert len(page.scene.graph.edges) == 1
    assert page.scene.node_item(n1.id) is not None
    # 属性面板：选中节点后生成参数控件与缩略图
    page.scene.clearSelection()
    page.scene.node_item(n1.id).setSelected(True)
    qtbot.wait(20)
    assert page._selected_node_id == n1.id
    assert page.thumb_label.pixmap() is not None and not page.thumb_label.pixmap().isNull()
    page.scene.clearSelection()
    page.scene.node_item(n2.id).setSelected(True)
    qtbot.wait(20)
    assert page._selected_node_id == n2.id


def test_canvas_page_run_with_fake_engines(qtbot, tmp_path) -> None:
    from PIL import Image
    import numpy as np

    page = _make_page(qtbot, tmp_path)
    src = tmp_path / "run_src.png"
    Image.new("RGB", (24, 20), (30, 60, 90)).save(src)
    n1 = page.add_node("image_input", (0, 0))
    n2 = page.add_node("inpaint_lama", (360, 0))
    n3 = page.add_node("export", (720, 0))
    page.assign_asset(n1.id, "asset_id", src)
    assert page.scene.request_edge(n1.id, "image", n2.id, "image") is not None
    assert page.scene.request_edge(n2.id, "image", n3.id, "image") is not None
    calls = {"lama": 0}

    def fake_lama(node, inputs, ctx):
        calls["lama"] += 1
        img = inputs["image"].astype(np.int32) + 5
        return img.astype(np.uint8)

    page._engine_overrides = {"inpaint_lama": fake_lama}
    page.run_pipeline()
    qtbot.waitUntil(lambda: not page._busy and page._worker is None, timeout=15000)
    assert page.scene.graph.node(n2.id).status == "done"
    assert page.scene.graph.node(n3.id).status == "done"
    out_file = page.project_dir / "exports" / "output.png"
    assert out_file.is_file()
    assert "运行完成" in page.status_label.text()
    assert str(out_file) in page.export_label.text()
    # 二次运行命中缓存
    page.run_pipeline()
    qtbot.waitUntil(lambda: not page._busy and page._worker is None, timeout=15000)
    assert calls["lama"] == 1
    assert "缓存命中 1" in page.status_label.text()


def test_mask_edit_dialog_and_writeback(qtbot, tmp_path) -> None:
    from PIL import Image
    import numpy as np

    from app.ui.graph.mask_dialog import MaskEditDialog

    # 对话框：无底图不可确认；有底图可涂抹
    dlg_empty = MaskEditDialog(None)
    assert not dlg_empty.ok_btn.isEnabled()
    rgb = np.zeros((64, 64, 3), dtype=np.uint8)
    dlg = MaskEditDialog(rgb)
    qtbot.addWidget(dlg)
    assert dlg.ok_btn.isEnabled() and not dlg.has_mask()
    dlg.canvas.mask[8:24, 8:24] = 255
    assert dlg.has_mask() and dlg.mask().shape[:2] == (64, 64)
    dlg.close()

    # 写回蒙版并跑通 输入图 → 蒙版编辑 → 去水印(假引擎) → 导出(假引擎)
    page = _make_page(qtbot, tmp_path)
    src = tmp_path / "mask_src.png"
    Image.new("RGB", (32, 32), (120, 130, 140)).save(src)
    n1 = page.add_node("image_input", (0, 0))
    n2 = page.add_node("mask_edit", (320, 0))
    n3 = page.add_node("inpaint_lama", (640, 0))
    n4 = page.add_node("export", (960, 0))
    page.assign_asset(n1.id, "asset_id", src)
    page.scene.request_edge(n1.id, "image", n2.id, "image")
    page.scene.request_edge(n2.id, "image", n3.id, "image")
    page.scene.request_edge(n2.id, "mask", n3.id, "mask")
    page.scene.request_edge(n3.id, "image", n4.id, "image")
    mask = np.zeros((32, 32), dtype=np.uint8)
    mask[4:12, 6:16] = 255
    asset = page.assign_mask_array(n2.id, mask)
    assert page.scene.graph.node(n2.id).params["mask_asset_id"] == asset.id
    assert (page.project_dir / asset.rel_path).is_file()
    assert page.scene.graph.node(n3.id).status == "stale"
    seen = {}

    def fake_lama(node, inputs, ctx):
        seen["mask"] = inputs.get("mask")
        seen["image"] = inputs.get("image")
        return inputs["image"]

    def fake_export(node, inputs, ctx):
        return {"image": inputs.get("image"), "path": str(ctx.project_dir / "exports" / "m.png")}

    page._engine_overrides = {"inpaint_lama": fake_lama, "export": fake_export}
    page.run_pipeline()
    qtbot.waitUntil(lambda: not page._busy and page._worker is None, timeout=15000)
    assert "mask" in seen and seen["mask"] is not None and seen["mask"].any()
    assert seen["mask"][6, 10] > 0 and seen["image"].shape == (32, 32, 3)
    assert page.scene.graph.node(n2.id).status == "done"
    assert "运行完成" in page.status_label.text()

def test_canvas_autosave_and_cache_limit_setting(qtbot, tmp_path) -> None:
    from PIL import Image

    from app.canvas import io as cio
    from app.ui.pages.canvas_page import SETTINGS_KEY_CACHE_MB

    page = _make_page(qtbot, tmp_path)
    orig = page.cache_limit_mb()
    try:
        page.cache_limit_spin.setValue(128)
        assert page.cache_limit_mb() == 128
        assert int(page.settings.value(SETTINGS_KEY_CACHE_MB, 0)) == 128
    finally:
        page.cache_limit_spin.setValue(orig)
    # 自动保存：工程保存后改动参数 → _do_autosave 写出较新的恢复文件
    src = tmp_path / "a.png"
    Image.new("RGB", (16, 16), (1, 2, 3)).save(src)
    n1 = page.add_node("image_input", (0, 0))
    page.assign_asset(n1.id, "asset_id", src)
    note = page.add_node("text_note", (300, 0))
    page.save_project()
    assert cio.autosave_info(page.project_dir) is None or not cio.autosave_info(page.project_dir)["newer_than_main"]
    page.scene.set_param(note.id, "text", "自动保存内容")
    page._do_autosave()
    info = cio.autosave_info(page.project_dir)
    assert info is not None and info["newer_than_main"] is True
    g = cio.load_autosave(page.project_dir)
    assert g.node(note.id).params["text"] == "自动保存内容"
    # 清理缓存按钮
    page.clear_cache()
    assert "清理画布缓存" in page.status_label.text()
