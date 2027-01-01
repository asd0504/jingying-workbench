"""v0.5.0 测试：批量队列 / 预设工作流 / GIF 动图 / 模型管理 / 拖放分派 / 最近文件 / 设置页."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import wave
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtWidgets import QApplication, QFileDialog

from app.engines import model_manager
from app.engines.batch import (
    WORKFLOWS,
    BatchTask,
    auto_target_format,
    collect_input_files,
    run_batch,
    run_workflow,
)
from app.engines.common import CancelledError, probe_av
from app.engines.convert import convert_file, media_kind
from app.runtime.ffmpeg import probe_video
from app.ui import recent
from app.ui.main_window import MainWindow
from app.ui.pages import settings_page as settings_page_mod
from app.ui.theme import build_stylesheet


def _wait_batch(qtbot, page, timeout=60000) -> None:
    qtbot.waitUntil(lambda: not page._running and page._worker is None, timeout=timeout)


# ---------------- 引擎层 ----------------

def test_auto_target_and_gif_kind() -> None:
    assert media_kind("anim.gif") == "video"
    assert media_kind("a.png") == "image"
    assert auto_target_format("a.png") == ".jpg"
    assert auto_target_format("a.jpg") == ".png"
    assert auto_target_format("a.mp4") == ".mkv"
    assert auto_target_format("a.mov") == ".mp4"
    assert auto_target_format("a.mp3") == ".m4a"
    assert auto_target_format("a.wav") == ".mp3"
    assert auto_target_format("a.docx") == ".txt"
    assert auto_target_format("a.md") == ".docx"
    assert "hd_webp" in WORKFLOWS and "doc_html" in WORKFLOWS
    assert len(WORKFLOWS) == 8


def test_gif_animated_convert_to_mp4(tmp_path: Path) -> None:
    gif = tmp_path / "anim.gif"
    frames = [Image.new("RGB", (64, 48), (30 * i, 80, 180)) for i in range(4)]
    frames[0].save(gif, save_all=True, append_images=frames[1:], duration=100, loop=0)
    out = tmp_path / "anim.mp4"
    saved = convert_file(gif, out, fast_copy=False)
    assert saved == out and out.stat().st_size > 300
    info = probe_av(out)
    assert info["has_video"] and info["width"] == 64 and info["height"] == 48
    assert info["duration"] > 0


def test_batch_hd_and_preset_chain(tmp_path: Path, sample_image) -> None:
    src, _ = sample_image
    out_dir = tmp_path / "out"
    work_dir = tmp_path / "work"
    tasks = [
        BatchTask(uid=1, input_path=str(src), workflow="hd", params={"short_side": 1080, "scale": None, "sharpen": True, "crf": 18}),
        BatchTask(uid=2, input_path=str(src), workflow="hd_webp", params={}),
    ]
    progress_events: list[tuple[int, int, str]] = []
    task_events: list[tuple[int, str, str]] = []
    summary = run_batch(
        tasks,
        output_dir=out_dir,
        work_dir=work_dir,
        progress_cb=lambda d, t, m: progress_events.append((d, t, m)),
        task_cb=lambda uid, st, msg: task_events.append((uid, st, msg)),
    )
    assert summary["done"] == 2 and summary["failed"] == 0
    assert all(t.status == "done" for t in tasks)
    assert any(uid == 1 and st == "running" and msg == "处理中" for uid, st, msg in task_events)
    assert progress_events[-1][0] == progress_events[-1][1] == 200

    hd_out = out_dir / "sample_hd.jpg"
    assert hd_out.exists()
    with Image.open(hd_out) as im:
        assert im.size == (1920, 1080)
    webp_out = out_dir / "sample_hd.webp"
    assert webp_out.exists()
    with Image.open(webp_out) as im:
        assert im.format == "WEBP" and im.size == (1920, 1080)
    assert list(work_dir.glob("jingying_batch_*")) == []  # 临时目录已清理


def test_batch_preset_skips_hd_when_already_1080(tmp_path: Path) -> None:
    large = tmp_path / "large.png"
    Image.new("RGB", (1920, 1080), (20, 30, 40)).save(large)
    out = tmp_path / "out"
    res = run_workflow(large, "hd_webp", {}, output_dir=out, work_dir=tmp_path / "work")
    assert len(res) == 1 and Path(res[0]).suffix == ".webp" and Path(res[0]).exists()
    with Image.open(res[0]) as im:
        assert im.size == (1920, 1080)


def test_batch_mixed_workflows_and_failure_isolation(tmp_path: Path, sample_video) -> None:
    md = tmp_path / "note.md"
    md.write_text("# 标题(测试)\n\n这是正文,含**格式**。\n本文由AI生成\n✨ 装饰\n", encoding="utf-8")
    video, _ = sample_video
    out_dir = tmp_path / "out"
    tasks = [
        BatchTask(uid=1, input_path=str(md), workflow="doc_clean", params={"fix_format": True, "remove_ai": True, "output_format": "txt"}),
        BatchTask(uid=2, input_path=str(md), workflow="doc_html", params={}),
        BatchTask(uid=3, input_path=str(video), workflow="av_split", params={"export_video": True, "export_audio": True, "audio_format": "copy", "audio_track": 0}),
        BatchTask(uid=4, input_path=str(video), workflow="convert", params={"target_format": ".mkv", "fast_copy": True, "quality": 92}),
        BatchTask(uid=5, input_path=str(tmp_path / "missing.jpg"), workflow="hd", params={"short_side": 1080, "scale": None, "sharpen": True, "crf": 18}),
        BatchTask(uid=6, input_path=str(video), workflow="hd_webp", params={}),  # 预设仅支持图片 → 失败但不影响其他任务
    ]
    summary = run_batch(tasks, output_dir=out_dir, work_dir=tmp_path / "work")
    assert summary["done"] == 4 and summary["failed"] == 2
    by_uid = {t.uid: t for t in tasks}
    assert by_uid[5].status == "failed" and "文件不存在" in by_uid[5].message
    assert by_uid[6].status == "failed" and "仅支持图片" in by_uid[6].message

    txt = out_dir / "note_净化.txt"
    assert txt.exists()
    content = txt.read_text(encoding="utf-8-sig")
    assert "标题（测试）" in content and "AI生成" not in content and "✨" not in content
    html = out_dir / "note_净化.html"
    assert html.exists()
    html_text = html.read_text(encoding="utf-8")
    assert "标题（测试）" in html_text and "<h1>" in html_text
    videos = list(out_dir.glob("sample_无声.mp4"))
    audios = list(out_dir.glob("sample_音频.*"))
    assert len(videos) == 1 and len(audios) == 1
    mkv = out_dir / "sample_converted.mkv"
    assert mkv.exists() and probe_av(mkv)["has_video"]


def test_batch_pause_cancel_and_retry(tmp_path: Path, sample_image) -> None:
    src, _ = sample_image
    # 1) 预置取消：全部标记已取消，不产生输出
    out1 = tmp_path / "out_cancel"
    t1 = BatchTask(uid=1, input_path=str(src), workflow="hd", params={"scale": 2.0})
    t2 = BatchTask(uid=2, input_path=str(src), workflow="hd", params={"scale": 2.0})
    cancel = threading.Event()
    cancel.set()
    events: list[tuple[int, str, str]] = []
    summary = run_batch([t1, t2], output_dir=out1, task_cb=lambda uid, st, msg: events.append((uid, st, msg)), cancel_event=cancel)
    assert summary["cancelled"] == 2 and summary["done"] == 0
    assert not out1.exists() or list(out1.iterdir()) == []
    assert any(uid == 2 and st == "cancelled" and msg == "队列已取消" for uid, st, msg in events)

    # 2) 暂停：0.2 秒后恢复，任务在暂停解除后才开始
    pause = threading.Event()
    pause.set()
    threading.Timer(0.2, pause.clear).start()
    t3 = BatchTask(uid=3, input_path=str(src), workflow="hd", params={"scale": 2.0})
    t0 = time.time()
    summary = run_batch([t3], output_dir=tmp_path / "out_pause", pause_event=pause)
    elapsed = time.time() - t0
    assert summary["done"] == 1 and t3.status == "done"
    assert elapsed >= 0.18

    # 3) 失败后重试：修正输入路径后重跑同一任务对象
    broken = BatchTask(uid=4, input_path=str(tmp_path / "later.jpg"), workflow="convert", params={"target_format": ".png", "fast_copy": True, "quality": 92})
    summary = run_batch([broken], output_dir=tmp_path / "out_retry")
    assert summary["failed"] == 1 and broken.status == "failed"
    broken.input_path = str(src)
    summary = run_batch([broken], output_dir=tmp_path / "out_retry")
    assert summary["done"] == 1 and broken.status == "done" and broken.outputs and Path(broken.outputs[0]).exists()


def test_collect_input_files_recursive(tmp_path: Path) -> None:
    sub = tmp_path / "sub"
    sub.mkdir()
    Image.new("RGB", (20, 20)).save(tmp_path / "a.png")
    Image.new("RGB", (20, 20)).save(sub / "b.jpg")
    (sub / "note.md").write_text("hello", encoding="utf-8")
    (sub / "ignore.bin").write_bytes(b"x")
    found = collect_input_files([str(tmp_path)])
    names = sorted(Path(p).name for p in found)
    assert names == ["a.png", "b.jpg", "note.md"]
    assert collect_input_files([str(tmp_path), str(tmp_path / "a.png")]) == found or len(collect_input_files([str(tmp_path), str(tmp_path / "a.png")])) == 3


# ---------------- 模型管理 / 设置 ----------------

def test_model_status_missing_and_download_progress(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("JINGYING_LAMA_PATH", raising=False)
    monkeypatch.delenv("JINGYING_SD15_DIR", raising=False)
    statuses = {s["key"]: s for s in model_manager.model_status_all(deep=False)}
    assert statuses["lama"]["ok"] is False and statuses["lama"]["state"] == "missing"
    assert statuses["sd15-inpaint"]["ok"] is False and statuses["sd15-inpaint"]["state"] == "missing"
    assert len(statuses["sd15-inpaint"]["missing"]) == 13

    # 用假的下载函数验证进度回调、文件落盘与取消（不访问网络）
    import scripts.download_models as dm

    calls: list[Path] = []

    def fake_download_one(dest, size, sha256, urls, *, force, check_only, progress_cb=None, cancel_event=None):
        calls.append(Path(dest))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x" * 16)
        if progress_cb is not None:
            progress_cb(size // 2, size)
            progress_cb(size, size)
        return True

    monkeypatch.setattr(dm, "_download_one", fake_download_one)
    progress: list[tuple[int, int, str]] = []
    model_manager.download_model("lama", progress_cb=lambda p, t, m: progress.append((p, t, m)))
    assert calls and calls[0].name == "lama.pt"
    assert progress and progress[-1][0] == 100 and progress[-1][1] == 100

    calls.clear()
    progress.clear()
    model_manager.download_model("sd15-inpaint", progress_cb=lambda p, t, m: progress.append((p, t, m)))
    assert len(calls) == 13
    assert progress[-1][0] == 100
    assert any("unet/diffusion_pytorch_model.fp16.safetensors" in m for _, _, m in progress)

    cancel = threading.Event()
    cancel.set()
    with pytest.raises(CancelledError):
        model_manager.download_model("lama", cancel_event=cancel)
    with pytest.raises(ValueError):
        model_manager.download_model("not-a-model")


def test_recent_files_roundtrip(tmp_path: Path, monkeypatch) -> None:
    ini_path = tmp_path / "settings.ini"
    store = {"settings": QSettings(str(ini_path), QSettings.Format.IniFormat)}
    monkeypatch.setattr(recent, "_settings", lambda: store["settings"])
    assert recent.recent_files() == []
    paths = [str(tmp_path / f"f{i}.txt") for i in range(10)]
    for p in paths:
        recent.add_recent(p)
    items = recent.recent_files()
    assert len(items) == recent.MAX_RECENT == 8
    assert items[0] == str(Path(paths[-1]).resolve())
    assert items[-1] == str(Path(paths[2]).resolve())
    # 重复添加会提前而不是重复
    recent.add_recent(paths[2])
    items = recent.recent_files()
    assert items[0] == str(Path(paths[2]).resolve()) and len(items) == 8 and len(set(items)) == 8
    recent.clear_recent()
    assert recent.recent_files() == []


def test_settings_page_status_diagnostics_and_temp_dir(qtbot, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("JINGYING_LAMA_PATH", raising=False)
    monkeypatch.delenv("JINGYING_SD15_DIR", raising=False)
    win = MainWindow()
    qtbot.addWidget(win)
    win.show()
    qtbot.wait(50)
    sp = win.settings_page
    win.nav_buttons[12].click()
    assert "净影 · 设置与模型" in win.windowTitle()
    assert "需要处理" in sp._status_labels["lama"].text()
    assert "13" in sp._status_labels["sd15-inpaint"].text() or "缺失" in sp._status_labels["sd15-inpaint"].text()
    diag = tmp_path / "diag.txt"
    out = sp.export_diagnostics(diag)
    text = Path(out).read_text(encoding="utf-8")
    from app import __version__

    assert "净影工作台诊断信息" in text and f"版本：{__version__}" in text and "LaMa 去水印模型" in text and "FFmpeg" in text

    # 临时目录保存：写 env / tempfile.tempdir / QSettings
    class FakeSettings:
        store: dict[str, str] = {}

        def __init__(self, *a, **k):
            pass

        def setValue(self, key, value):
            FakeSettings.store[key] = str(value)

    old_tmp, old_temp, old_tmpdir = os.environ.get("TMP"), os.environ.get("TEMP"), tempfile.tempdir
    monkeypatch.setattr(settings_page_mod, "QSettings", FakeSettings)
    target_dir = tmp_path / "my_temp"
    try:
        saved = sp.set_temp_dir(target_dir)
        assert Path(saved) == target_dir.resolve()
        assert os.environ["TMP"] == saved and os.environ["TEMP"] == saved and tempfile.tempdir == saved
        assert FakeSettings.store.get("tempDir") == saved
    finally:
        if old_tmp is not None:
            os.environ["TMP"] = old_tmp
        if old_temp is not None:
            os.environ["TEMP"] = old_temp
        tempfile.tempdir = old_tmpdir
    win.close()


# ---------------- GUI：批量页 / 拖放 / 最近文件 / 主题 ----------------

def test_gui_batch_failure_and_retry(qtbot, tmp_path: Path) -> None:
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"this is not a real jpeg")
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(50)
    bp = window.batch_page
    assert bp.add_paths([str(broken)]) == 1
    bp.outdir_edit.setText(str(tmp_path / "out"))
    qtbot.mouseClick(bp.start_btn, Qt.MouseButton.LeftButton)
    _wait_batch(qtbot, bp)
    assert bp.table.item(0, 1).text() == "失败"
    assert bp.retry_btn.isEnabled() and "失败 1" in bp.status_label.text()
    assert bp.table.item(0, 2).text()
    qtbot.mouseClick(bp.retry_btn, Qt.MouseButton.LeftButton)
    _wait_batch(qtbot, bp)
    assert bp.table.item(0, 1).text() == "失败" and bp.retry_btn.isEnabled()
    assert "成功 0" in bp.status_label.text()
    window.close()


def test_gui_batch_page_end_to_end_and_project(qtbot, tmp_path: Path, sample_image) -> None:
    src, _ = sample_image
    second = tmp_path / "second.jpg"
    Image.new("RGB", (320, 180), (50, 120, 200)).save(second)
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(50)
    bp = window.batch_page
    window.nav_buttons[6].click()
    assert "净影 · 批量处理" in window.windowTitle()
    assert bp.add_paths([str(src), str(second), str(tmp_path / "missing.png")]) == 2
    assert bp.table.rowCount() == 2
    assert bp.workflow_combo.currentData() == "hd"
    out_dir = tmp_path / "batch_out"
    bp.outdir_edit.setText(str(out_dir))
    qtbot.mouseClick(bp.start_btn, Qt.MouseButton.LeftButton)
    _wait_batch(qtbot, bp)
    assert bp.table.item(0, 1).text() == "完成" and bp.table.item(1, 1).text() == "完成"
    assert "成功 2" in bp.status_label.text()
    outputs = list(out_dir.glob("*_hd.jpg"))
    assert len(outputs) == 2
    with Image.open(outputs[0]) as im:
        assert min(im.size) == 1080

    # 工程保存：包含文件清单、工作流、参数与输出目录
    project = tmp_path / "demo.jingying.json"
    saved = bp.export_project(project)
    assert Path(saved).name == "demo.jingying.json"
    payload = __import__("json").loads(Path(saved).read_text(encoding="utf-8"))
    assert payload["workflow"] == "hd" and len(payload["files"]) == 2
    assert payload["output_dir"] == str(out_dir) and payload["params"]["short_side"] == 1080

    # 改动界面后重新导入工程应恢复
    bp.workflow_combo.setCurrentIndex(bp.workflow_combo.findData("av_split"))
    bp.b_av_video.setChecked(False)
    bp.b_av_audio.setChecked(False)
    bp._clear_files()
    info = bp.import_project(saved)
    assert info["files"] == 2 and info["skipped"] == 0
    assert bp.workflow_combo.currentData() == "hd"
    assert bp.b_hd_target.currentData() == "s1080"
    assert bp.outdir_edit.text() == str(out_dir)
    assert bp.table.rowCount() == 2
    assert bp.table.item(0, 1).text() == "待处理"
    # 工程后缀自动补齐
    other = bp.export_project(tmp_path / "plain")
    assert other.endswith(".jingying.json") and Path(other).exists()
    window.close()


def test_gui_drop_dispatch_recent_and_theme(qtbot, tmp_path: Path, sample_image, monkeypatch) -> None:
    src, _ = sample_image
    md = tmp_path / "notes.md"
    md.write_text("# 标题\n\n正文。\n", encoding="utf-8")
    wav = tmp_path / "tone.wav"
    with wave.open(str(wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x00\x00" * 800)

    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(50)

    # 单个文稿 / 音频通过 load_path 分派到对应页面并写入最近文件
    window.load_path(str(md))
    assert window.pages.currentIndex() == 5 and window.doc_page.input_path == str(md)
    window.load_path(str(wav))
    assert window.pages.currentIndex() == 2 and window.convert_page.input_path == str(wav)
    items = recent.recent_files()
    assert items[0] == str(wav.resolve()) and str(md.resolve()) in items

    # 拖入多个文件：进入批量页并全部加入
    class _FakeMime:
        def urls(self):
            return [QUrl.fromLocalFile(str(src)), QUrl.fromLocalFile(str(md))]

    class _FakeEvent:
        def __init__(self):
            self.accepted = False

        def mimeData(self):
            return _FakeMime()

        def acceptProposedAction(self):
            self.accepted = True

    ev = _FakeEvent()
    window.dropEvent(ev)
    assert ev.accepted is True
    assert window.pages.currentIndex() == 6 and window.batch_page.table.rowCount() == 2
    # 单独打开图片以写入最近文件，再验证最近菜单点击可跨页重新载入
    window.load_path(str(src))
    assert window.pages.currentIndex() == 0 and window.image_path == str(src)

    # 拖入文件夹（含子文件）递归加入批量页
    folder = tmp_path / "drop_dir"
    (folder / "nested").mkdir(parents=True)
    Image.new("RGB", (32, 32)).save(folder / "nested" / "x.png")
    ev2 = _FakeEvent()
    ev2.mimeData = lambda: type("M", (), {"urls": lambda self: [QUrl.fromLocalFile(str(folder))]})()
    window.dropEvent(ev2)
    assert window.batch_page.table.rowCount() == 3

    # 最近文件菜单：点击可重新载入；清除后为空
    menu = window._build_recent_menu()
    acts = [a for a in menu.actions() if a.isEnabled()]
    assert any(wav.name in a.text() for a in acts) and any(src.name in a.text() for a in acts)
    wav_act = next(a for a in acts if wav.name in a.text())
    wav_act.trigger()
    qtbot.wait(30)
    assert window.pages.currentIndex() == 2 and window.convert_page.input_path == str(wav)
    menu2 = window._build_recent_menu()
    src_act = next(a for a in menu2.actions() if a.isEnabled() and src.name in a.text())
    src_act.trigger()
    qtbot.wait(30)
    assert window.pages.currentIndex() == 0
    assert window.image_path == str(src)
    # 最近文件再次验证
    assert recent.recent_files()[0] == str(src.resolve())
    # 清空最近记录（直接调用菜单里的清除动作逻辑）
    last_act = menu2.actions()[-1]
    assert "清除最近记录" in last_act.text()
    last_act.trigger()
    qtbot.wait(10)
    assert recent.recent_files() == []

    # 主题样式包含新增表格/菜单控件
    qss = build_stylesheet("静夜黑")
    assert "QTableWidget" in qss and "QHeaderView::section" in qss and "QMenu::item" in qss and "#0e1624" in qss
    window.close()