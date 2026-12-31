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
