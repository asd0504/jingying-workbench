"""v0.13 创意画布 M9：分支扇出、多分支对比、批量运行与生成节点测试。"""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.canvas import io as cio
from app.canvas.model import NODE_TYPES, Graph, GraphError, execution_plan, primary_chain, validate_graph
from app.canvas.runner import run_batch, run_chain


def _png(path: Path, color=(30, 60, 90), size=(16, 16)) -> Path:
    Image.new("RGB", size, color).save(path)
    return path


def _make_page(qtbot, tmp_path):
    from app.ui.pages.canvas_page import CanvasPage

    page = CanvasPage()
    page.canvas_base_dir = lambda: tmp_path / "canvas_base"
    qtbot.addWidget(page)
    page.resize(1100, 700)
    page.show()
    qtbot.wait(30)
    return page


# ---------------- 图模型：扇出与拓扑顺序 ----------------
def test_execution_plan_supports_fanout_and_topological_order() -> None:
    g = Graph()
    src = g.add_node("image_input")
    up1 = g.add_node("upscale")
    up2 = g.add_node("face_restore")
    exp1 = g.add_node("export")
    exp2 = g.add_node("export")
    e1 = g.connect(src.id, "image", up1.id, "image")
    e2 = g.connect(src.id, "image", up2.id, "image")
    g.connect(up1.id, "image", exp1.id, "image")
    g.connect(up2.id, "image", exp2.id, "image")
    assert e1.src_port == e2.src_port == "image"
    validate_graph(g)
    order = execution_plan(g)
    assert set(order) == {src.id, up1.id, up2.id, exp1.id, exp2.id}
    pos = {nid: i for i, nid in enumerate(order)}
    assert pos[src.id] < pos[up1.id] < pos[exp1.id]
    assert pos[src.id] < pos[up2.id] < pos[exp2.id]
    assert primary_chain(g) == order


def test_execution_plan_rejects_unconnected_main_output_and_mask_downstream() -> None:
    g = Graph()
    src = g.add_node("image_input")
    up = g.add_node("upscale")
    g.connect(src.id, "image", up.id, "image")
    with pytest.raises(GraphError, match="主输出未连接"):
        execution_plan(g)

    # 两分支里 mask 来自下游仍应被拒（成环在 connect 阶段被拒）
    g2 = Graph()
    s = g2.add_node("image_input")
    m = g2.add_node("mask_edit")
    lama = g2.add_node("inpaint_lama")
    g2.connect(s.id, "image", lama.id, "image")
    g2.connect(lama.id, "image", m.id, "image")
    with pytest.raises(GraphError, match="成环"):
        g2.connect(m.id, "mask", lama.id, "mask")


# ---------------- 执行器：扇出 + 缓存键随输入/蒙版变化 ----------------
def test_runner_fanout_executes_all_branches(tmp_path: Path) -> None:
    g, pdir = cio.new_project(tmp_path, "fanout")
    src = g.add_node("image_input")
    up1 = g.add_node("upscale")
    up2 = g.add_node("upscale")
    up2.params["scale"] = 2
    exp1 = g.add_node("export")
    exp2 = g.add_node("export")
    exp1.params["filename"] = "a.png"
    exp2.params["filename"] = "b.png"
    a = cio.import_asset(g, pdir, _png(tmp_path / "in.png"))
    src.params["asset_id"] = a.id
    g.connect(src.id, "image", up1.id, "image")
    g.connect(src.id, "image", up2.id, "image")
    g.connect(up1.id, "image", exp1.id, "image")
    g.connect(up2.id, "image", exp2.id, "image")

    def fake_up(node, inputs, ctx):
        img = inputs["image"].astype(np.int32)
        delta = 10 if node.id == up1.id else 20
        return (img + delta).astype(np.uint8)

    calls = []
    def counted(node, inputs, ctx):
        calls.append(node.id)
        return fake_up(node, inputs, ctx)

    rep = run_chain(g, pdir, engines={"upscale": counted})
    assert rep["ok"] and len(calls) == 2
    pa = pdir / "exports" / "a.png"
    pb = pdir / "exports" / "b.png"
    assert pa.is_file() and pb.is_file()
    assert np.asarray(Image.open(pa).convert("RGB"))[0, 0, 0] == 40
    assert np.asarray(Image.open(pb).convert("RGB"))[0, 0, 0] == 50
    assert len(rep["results"]) == 2
    # 二次运行两条分支均命中缓存
    rep2 = run_chain(g, pdir, engines={"upscale": counted})
    assert rep2["ok"] and len(calls) == 2 and len(rep2["cached"]) == 2


def test_runner_cache_key_changes_with_asset_and_mask(tmp_path: Path) -> None:
    g, pdir = cio.new_project(tmp_path, "keychange")
    src = g.add_node("image_input")
    mask = g.add_node("mask_edit")
    up = g.add_node("upscale")
    exp = g.add_node("export")
    a1 = cio.import_asset(g, pdir, _png(tmp_path / "one.png", (10, 10, 10)))
    a2 = cio.import_asset(g, pdir, _png(tmp_path / "two.png", (200, 10, 10)))
    m1 = cio.import_asset(g, pdir, _png(tmp_path / "m1.png", (0, 0, 0)), kind="mask")
    m2 = cio.import_asset(g, pdir, _png(tmp_path / "m2.png", (255, 255, 255)), kind="mask")
    src.params["asset_id"] = a1.id
    mask.params["mask_asset_id"] = m1.id
    g.connect(src.id, "image", mask.id, "image")
    g.connect(mask.id, "image", up.id, "image")
    g.connect(up.id, "image", exp.id, "image")

    def fake_up(node, inputs, ctx):
        return inputs["image"].astype(np.int32) + 1

    run_chain(g, pdir, engines={"upscale": fake_up})
    k1 = g.node(up.id).cache_key
    g.node(src.id).params["asset_id"] = a2.id
    run_chain(g, pdir, engines={"upscale": fake_up})
    k2 = g.node(up.id).cache_key
    g.node(mask.id).params["mask_asset_id"] = m2.id
    run_chain(g, pdir, engines={"upscale": fake_up})
    k3 = g.node(up.id).cache_key
    assert k1 and k2 and k3 and len({k1, k2, k3}) == 3


# ---------------- 批量运行 ----------------
def test_run_batch_exports_per_item_and_restores_input(tmp_path: Path) -> None:
    g, pdir = cio.new_project(tmp_path, "batch")
    src = g.add_node("image_input")
    up = g.add_node("upscale")
    exp = g.add_node("export")
    exp.params["filename"] = "out.png"
    a1 = cio.import_asset(g, pdir, _png(tmp_path / "red.png", (10, 20, 30)))
    a2 = cio.import_asset(g, pdir, _png(tmp_path / "blue.png", (40, 50, 60)))
    src.params["asset_id"] = a1.id
    g.connect(src.id, "image", up.id, "image")
    g.connect(up.id, "image", exp.id, "image")

    seen_assets = []

    def fake_up(node, inputs, ctx):
        seen_assets.append(g.node(src.id).params["asset_id"])
        return inputs["image"].astype(np.int32) + 5

    seen_progress = []
    rep = run_batch(
        g,
        pdir,
        src.id,
        [a1.id, a2.id],
        engines={"upscale": fake_up},
        progress=lambda d, t, msg: seen_progress.append((d, t, msg)),
    )
    assert rep["ok"] and rep["batch"] is True and rep["success"] == 2 and rep["failed"] == 0
    assert rep["total"] == 2 and len(rep["items"]) == 2
    assert g.node(src.id).params["asset_id"] == a1.id
    assert seen_assets == [a1.id, a2.id]
    paths = [list(item["results"].values())[-1] for item in rep["items"]]
    assert all(Path(p).is_file() for p in paths)
    assert len(set(paths)) == 2
    assert Path(paths[0]).parent.parent.name == "batch"
    assert Path(paths[0]).parent.name.startswith("01_")
    assert Path(paths[1]).parent.name.startswith("02_")
    assert seen_progress and seen_progress[-1][0] == 100


def test_run_batch_continues_after_one_failure(tmp_path: Path) -> None:
    g, pdir = cio.new_project(tmp_path, "batchfail")
    src = g.add_node("image_input")
    up = g.add_node("upscale")
    exp = g.add_node("export")
    exp.params["filename"] = "out.png"
    a1 = cio.import_asset(g, pdir, _png(tmp_path / "ok.png", (10, 10, 10)))
    a2 = cio.import_asset(g, pdir, _png(tmp_path / "bad.png", (99, 99, 99)))
    src.params["asset_id"] = a1.id
    g.connect(src.id, "image", up.id, "image")
    g.connect(up.id, "image", exp.id, "image")

    def flaky_up(node, inputs, ctx):
        if int(inputs["image"][0, 0, 0]) == 99:
            raise RuntimeError("模拟失败")
        return inputs["image"]

    rep = run_batch(g, pdir, src.id, [a1.id, a2.id], engines={"upscale": flaky_up})
    assert rep["ok"] is False and rep["success"] == 1 and rep["failed"] == 1
    assert rep["items"][0]["ok"] is True and rep["items"][1]["ok"] is False
    assert "模拟失败" in rep["items"][1]["error"]
    assert Path(next(iter(rep["items"][0]["results"].values()))).is_file()


def test_run_batch_requires_valid_input_node_and_rejects_empty(tmp_path: Path) -> None:
    g, pdir = cio.new_project(tmp_path, "badbatch")
    src = g.add_node("image_input")
    up = g.add_node("upscale")
    exp = g.add_node("export")
    g.connect(src.id, "image", up.id, "image")
    g.connect(up.id, "image", exp.id, "image")
    rep = run_batch(g, pdir, up.id, [])
    assert rep["ok"] is False and "图像输入节点" in rep["error"]
    rep2 = run_batch(g, pdir, src.id, [])
    assert rep2["ok"] is False and "未选择" in rep2["error"]


# ---------------- 生成节点（假引擎/桩） ----------------
def test_face_restore_node_engine_with_stub(monkeypatch, tmp_path: Path) -> None:
    from app.engines import face_restore as fr
    from app.engines import model_manager as mm

    weights = tmp_path / "codeformer.pth"
    weights.write_bytes(b"stub")
    monkeypatch.setattr(mm, "model_path", lambda key: weights)

    class _Restorer:
        def __init__(self, path):
            self.path = path

    def _restore(img, restorer, *, fidelity=0.5, progress_cb=None, cancel_event=None, face_detector=None):
        if progress_cb:
            progress_cb(1, 1, "done")
        out = img.astype(np.int32) + int(round(fidelity * 10))
        return np.clip(out, 0, 255).astype(np.uint8), []

    monkeypatch.setattr(fr, "CodeFormerRestorer", _Restorer)
    monkeypatch.setattr(fr, "restore_image_array", _restore)
    g, pdir = cio.new_project(tmp_path, "face")
    src = g.add_node("image_input")
    face = g.add_node("face_restore")
    face.params["fidelity"] = 0.5
    exp = g.add_node("export")
    exp.params["filename"] = "f.png"
    a = cio.import_asset(g, pdir, _png(tmp_path / "face.png", (100, 100, 100)))
    src.params["asset_id"] = a.id
    g.connect(src.id, "image", face.id, "image")
    g.connect(face.id, "image", exp.id, "image")
    rep = run_chain(g, pdir)
    assert rep["ok"], rep
    out = np.asarray(Image.open(pdir / "exports" / "f.png").convert("RGB"))
    assert int(out[0, 0, 0]) == 105
    # 二次运行命中缓存
    rep2 = run_chain(g, pdir)
    assert rep2["ok"] and face.id in rep2["cached"]


def test_text2img_and_video_gen_engines_with_stub(monkeypatch, tmp_path: Path) -> None:
    from app.engines import text2img as t2i
    from app.engines import video_gen as vg

    gen_dir = tmp_path / "gen"
    gen_dir.mkdir()

    def fake_text2img(prompt, **kwargs):
        out = gen_dir / "t.png"
        Image.new("RGB", (8, 8), (7, 8, 9)).save(out)
        return {"paths": [str(out)], "seed": 1}

    def fake_video(prompt, **kwargs):
        out = gen_dir / "v.mp4"
        out.write_bytes(b"mp4")
        return {"path": str(out)}

    monkeypatch.setattr(t2i, "generate_local_images", fake_text2img)
    monkeypatch.setattr(vg, "generate_local_video", fake_video)

    g, pdir = cio.new_project(tmp_path, "genimg")
    t = g.add_node("text2img")
    t.params["prompt"] = "一只猫"
    exp = g.add_node("export")
    exp.params["filename"] = "t.png"
    g.connect(t.id, "image", exp.id, "image")
    rep = run_chain(g, pdir)
    assert rep["ok"], rep
    assert (pdir / "exports" / "t.png").is_file()
    assert g.node(t.id).cache_key

    g2, pdir2 = cio.new_project(tmp_path, "genvideo")
    v = g2.add_node("video_gen")
    v.params["prompt"] = "一只猫在跑"
    v.params["duration"] = 2
    rep2 = run_chain(g2, pdir2)
    assert rep2["ok"], rep2
    assert len(rep2["results"]) == 1 and Path(rep2["results"][v.id]).name.endswith(".mp4")


# ---------------- UI：分支对比与页面批量运行 ----------------
def test_compare_dialog_renders_outputs(qtbot) -> None:
    from app.ui.graph.compare_dialog import CompareDialog

    items = [("分支 A", np.full((16, 16, 3), 50, dtype=np.uint8)), ("分支 B", np.full((16, 16, 3), 200, dtype=np.uint8))]
    dlg = CompareDialog(items)
    qtbot.addWidget(dlg)
    assert dlg.count() == 2
    assert dlg.labels() == ["分支 A", "分支 B"]


def test_canvas_page_fanout_run_and_compare(qtbot, tmp_path: Path) -> None:
    page = _make_page(qtbot, tmp_path)
    src = page.add_node("image_input", (0, 0))
    up1 = page.add_node("upscale", (320, -120))
    up2 = page.add_node("upscale", (320, 120))
    page.scene.set_param(up2.id, "scale", 2)
    exp1 = page.add_node("export", (640, -120))
    exp2 = page.add_node("export", (640, 120))
    exp1.params["filename"] = "left.png"
    exp2.params["filename"] = "right.png"
    page.assign_asset(src.id, "asset_id", _png(tmp_path / "src.png"))
    assert page.scene.request_edge(src.id, "image", up1.id, "image") is not None
    assert page.scene.request_edge(src.id, "image", up2.id, "image") is not None
    assert page.scene.request_edge(up1.id, "image", exp1.id, "image") is not None
    assert page.scene.request_edge(up2.id, "image", exp2.id, "image") is not None

    def fake_up(node, inputs, ctx):
        delta = 3 if node.id == up1.id else 9
        return inputs["image"].astype(np.int32) + delta

    page._engine_overrides = {"upscale": fake_up}
    page.run_pipeline()
    qtbot.waitUntil(lambda: not page._busy and page._worker is None, timeout=15000)
    assert (page.project_dir / "exports" / "left.png").is_file()
    assert (page.project_dir / "exports" / "right.png").is_file()
    assert "共导出 2 个结果" in page.status_label.text()
    items = page.collect_compare_items()
    assert len(items) == 2
    dlg = page.open_compare_dialog()
    assert dlg is not None and dlg.count() == 2
    dlg.close()


def test_canvas_page_batch_run(qtbot, tmp_path: Path) -> None:
    page = _make_page(qtbot, tmp_path)
    src = page.add_node("image_input", (0, 0))
    up = page.add_node("upscale", (320, 0))
    exp = page.add_node("export", (640, 0))
    exp.params["filename"] = "out.png"
    page.scene.request_edge(src.id, "image", up.id, "image")
    page.scene.request_edge(up.id, "image", exp.id, "image")
    f1 = _png(tmp_path / "p1.png", (1, 2, 3))
    f2 = _png(tmp_path / "p2.png", (4, 5, 6))

    def fake_up(node, inputs, ctx):
        return inputs["image"]

    page._engine_overrides = {"upscale": fake_up}
    assert page.run_batch_files([str(f1), str(f2)]) is True
    qtbot.waitUntil(lambda: not page._busy and page._worker is None, timeout=15000)
    assert "批量运行完成：成功 2/2" in page.status_label.text()
    assert page.scene.graph.node(src.id).params["asset_id"] == ""
    batch_dir = page.project_dir / "exports" / "batch"
    assert batch_dir.is_dir()
    subdirs = sorted(p for p in batch_dir.iterdir() if p.is_dir())
    assert len(subdirs) == 2
    assert all((d / "out.png").is_file() for d in subdirs)
