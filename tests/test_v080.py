"""v0.8.0 测试：在线/离线双模式视频生成、文生图、统一模型选择下载与在线服务配置。"""

from __future__ import annotations

import base64
import io
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog

from app.engines import api_settings, model_manager, text2img, video_gen
from app.engines.common import CancelledError
from scripts import download_models as dm


class _FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, text: str = "", content: bytes = b""):
        self.status_code = status_code
        self._payload = payload
        self.text = text or json.dumps(payload or {}, ensure_ascii=False)
        self.content = content

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _FakeStream:
    def __init__(self, data: bytes, status_code: int = 200):
        self._data = data
        self.status_code = status_code
        self.headers = {"content-length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_bytes(self, size: int = 1024):
        for i in range(0, len(self._data), max(1, size)):
            yield self._data[i : i + size]


# ---------------- 模型注册表、磁盘保护与统一弹窗 ----------------

def test_registry_new_models_and_features() -> None:
    assert "sd15-base" in dm.ALL_MODEL_KEYS
    assert "wan21-t2v-1.3b" in dm.ALL_MODEL_KEYS
    assert dm.feature_models("text2img") == ["sd15-base"]
    assert dm.feature_models("video") == ["wan21-t2v-1.3b"]
    assert dm.feature_models("watermark") == ["lama"]
    assert dm.feature_models("accelerator") == ["lcm-lora-sdv1-5"]
    assert dm.recommend_model("text2img") == "sd15-base"
    assert dm.recommend_model("video") == "wan21-t2v-1.3b"
    assert len(dm.SD15_BASE_FILES) == 15
    assert dm.model_size("sd15-base") > 2_600_000_000
    assert len(dm.WAN21_T2V_FILES) == 19
    assert dm.model_size("wan21-t2v-1.3b") > 28_000_000_000
    info = dm.model_info("wan21-t2v-1.3b")
    assert info["license"] == "Apache-2.0" and info["category"] == "video"
    assert dm.urls_for_model("sd15-base", "model_index.json")[0].startswith("https://hf-mirror.com/stable-diffusion-v1-5/")
    assert dm.urls_for_model("wan21-t2v-1.3b", "model_index.json")[0].startswith("https://hf-mirror.com/Wan-AI/")


def test_disk_space_guard_and_model_selection(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("JINGYING_LAMA_PATH", raising=False)
    ok, need, free = model_manager.can_download_model("sd15-base")
    assert need > 2_000_000_000 and ok is (free >= need)
    monkeypatch.setattr(model_manager, "disk_free_bytes", lambda path=None: 10)
    ok2, need2, free2 = model_manager.can_download_model("sd15-base")
    assert ok2 is False and free2 == 10
    with pytest.raises(Exception) as exc:
        model_manager.download_model("sd15-base")
    assert "磁盘剩余空间不足" in str(exc.value)

    s = QSettings("JingYing", "JingYingWorkbench")
    key = "selectedModel/text2img"
    old = s.value(key)
    try:
        assert model_manager.selected_model_key("text2img") == "sd15-base"
        assert model_manager.set_selected_model("text2img", "sd15-base") == "sd15-base"
        with pytest.raises(ValueError):
            model_manager.set_selected_model("text2img", "lama")
    finally:
        if old is None:
            s.remove(key)
        else:
            s.setValue(key, old)
        s.sync()


def test_model_picker_dialog_states(qtbot, monkeypatch) -> None:
    from app.ui import model_dialog as md

    monkeypatch.setenv("JINGYING_MODEL_DIR", r"J:\dev\.cache\tmp\jy_v080_models_none")
    monkeypatch.delenv("JINGYING_LAMA_PATH", raising=False)
    monkeypatch.setattr(md, "can_download_model", lambda key: (True, 2_100_000_000, 80_000_000_000))
    monkeypatch.setattr(md, "disk_free_bytes", lambda: 80_000_000_000)
    dlg = md.ModelPickerDialog(None, feature="text2img")
    qtbot.addWidget(dlg)
    try:
        assert dlg.selected_key() == "sd15-base"
        assert dlg.use_btn.text() == "请先确认许可证"
        assert dlg.use_btn.isEnabled() is False
        assert "2.7 GB" in dlg.detail_label.text() or "GB" in dlg.detail_label.text()
        assert "CreativeML" in dlg.detail_label.text()
        assert "还需下载" in dlg.disk_label.text()
        dlg.license_check.setChecked(True)
        assert dlg.use_btn.text() == "下载并使用"
        assert dlg.use_btn.isEnabled()
    finally:
        dlg.close()

    # 空间不足禁用下载
    monkeypatch.setattr(md, "can_download_model", lambda key: (False, 2_100_000_000, 100_000_000))
    dlg2 = md.ModelPickerDialog(None, feature="text2img")
    qtbot.addWidget(dlg2)
    try:
        assert "空间不足" in dlg2.use_btn.text()
        assert dlg2.use_btn.isEnabled() is False
        assert "磁盘空间不足" in dlg2.disk_label.text()
    finally:
        dlg2.close()

    # 已就绪：显示「使用此模型」，确认后写入选择
    monkeypatch.setattr(
        md, "model_status",
        lambda key, deep=False: {"ok": True, "state": "ok", "size": 2_133_000_000, "detail": "校验通过", "file_count": 13},
    )
    s = QSettings("JingYing", "JingYingWorkbench")
    key = "selectedModel/text2img"
    old = s.value(key)
    try:
        dlg3 = md.ModelPickerDialog(None, feature="text2img")
        qtbot.addWidget(dlg3)
        assert dlg3.use_btn.text() == "使用此模型"
        dlg3._on_primary()
        assert dlg3.result() == QDialog.DialogCode.Accepted
        assert dlg3.selected_key() == "sd15-base"
        assert model_manager.selected_model_key("text2img") == "sd15-base"
    finally:
        if old is None:
            s.remove(key)
        else:
            s.setValue(key, old)
        s.sync()


# ---------------- 在线服务配置 ----------------

def test_service_config_roundtrip_and_provider_rules(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    assert api_settings.config_path() == tmp_path / "appdata" / "JingYing" / "api_config.json"

    # 旧的对话配置保存不能覆盖视频/文生图服务配置
    api_settings.save_api_config({"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"})
    saved = api_settings.save_service_config("video", {
        "provider": "volcengine_ark", "base_url": "https://ark.cn-beijing.volces.com/api/v3/", "model": "ep-123",
    })
    assert saved["base_url"] == "https://ark.cn-beijing.volces.com/api/v3" and saved["model"] == "ep-123"
    api_settings.save_api_config({"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"})
    assert api_settings.load_api_config()["model"] == "deepseek-chat"
    vcfg = api_settings.load_service_config("video")
    assert vcfg["provider"] == "volcengine_ark" and vcfg["model"] == "ep-123"

    # 默认项
    icfg = api_settings.load_service_config("image")
    assert icfg["provider"] == "volcengine_ark" and icfg["model"].startswith("doubao-seedream")

    # 预留 Provider：可保存，但校验为未就绪 / 测试连接明确拒绝
    api_settings.save_service_config("video", {"provider": "kling", "base_url": "", "model": ""})
    assert api_settings.load_service_config("video")["provider"] == "kling"
    ok, msg = video_gen.online_video_ready(api_key="k")
    assert ok is False and "预留" in msg
    with pytest.raises(ValueError, match="预留 Provider"):
        api_settings.test_service_connection("video", "kling", "", "k", "")
    with pytest.raises(ValueError, match="预留 Provider"):
        video_gen.generate_online_video("a cat", config={"provider": "kling", "base_url": "", "model": ""}, api_key="k")

    # Base URL 强制 HTTPS（本机除外）
    with pytest.raises(ValueError, match="https"):
        api_settings.save_service_config("image", {"provider": "openai", "base_url": "http://example.com/v1", "model": "gpt-image-1"})
    assert api_settings.save_service_config("image", {"provider": "openai", "base_url": "http://127.0.0.1:8000/v1", "model": "gpt-image-1"})["base_url"].endswith("/v1")

    # 未配置 Key 未就绪；配置 Key 后就绪
    monkeypatch.setenv("JINGYING_VIDEO_API_KEY", "")
    monkeypatch.setattr(api_settings, "get_service_api_key", lambda kind: "")
    ok2, msg2 = video_gen.online_video_ready(config={"provider": "volcengine_ark", "base_url": api_settings.ARK_BASE_URL, "model": "m"})
    assert ok2 is False and "API Key" in msg2
    ok3, _ = video_gen.online_video_ready(config={"provider": "volcengine_ark", "base_url": api_settings.ARK_BASE_URL, "model": "m"}, api_key="sk-test")
    assert ok3 is True


# ---------------- 在线视频生成 ----------------

def test_online_video_generation_success(tmp_path: Path, monkeypatch) -> None:
    posted: dict = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        posted.update({"url": url, "headers": headers, "json": json})
        return _FakeResponse(200, {"id": "task-abc"})

    polls = iter([
        _FakeResponse(200, {"id": "task-abc", "status": "running"}),
        _FakeResponse(200, {"id": "task-abc", "status": "succeeded", "content": {"video_url": "https://cdn.example/v.mp4"}}),
    ])
    monkeypatch.setattr(video_gen.httpx, "post", fake_post)
    monkeypatch.setattr(video_gen.httpx, "get", lambda *a, **k: next(polls))
    monkeypatch.setattr(video_gen.httpx, "stream", lambda *a, **k: _FakeStream(b"FAKE-MP4-DATA" * 50))
    prog: list[tuple[int, str]] = []
    cfg = {"provider": "volcengine_ark", "base_url": "https://ark.example/api/v3", "model": "doubao-seedance-1-0-pro-250528"}
    res = video_gen.generate_online_video(
        "海边日落的延时摄影",
        ratio="9:16", resolution="720p", duration=8, audio=True, seed=7,
        output_dir=tmp_path, config=cfg, api_key="sk-test", poll_interval=0,
        progress_cb=lambda p, m: prog.append((p, m)),
    )
    assert posted["url"] == "https://ark.example/api/v3/contents/generations/tasks"
    assert posted["headers"]["Authorization"] == "Bearer sk-test"
    body = posted["json"]
    assert body["model"] == "doubao-seedance-1-0-pro-250528"
    assert body["ratio"] == "9:16" and body["resolution"] == "720p" and body["duration"] == 8
    assert body["generate_audio"] is True and body["seed"] == 7 and body["watermark"] is False
    assert body["content"][0]["text"] == "海边日落的延时摄影"
    out = Path(res["path"])
    assert out.exists() and out.parent == tmp_path and out.suffix == ".mp4"
    assert out.read_bytes().startswith(b"FAKE-MP4")
    assert res["mode"] == "online" and res["task_id"] == "task-abc"
    assert prog[-1][0] == 100 and "完成" in prog[-1][1]


def test_online_video_failure_and_cancel(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(video_gen.httpx, "post", lambda *a, **k: _FakeResponse(200, {"id": "t1"}))
    monkeypatch.setattr(video_gen.httpx, "get", lambda *a, **k: _FakeResponse(200, {"status": "failed", "error": {"message": "内容审核未通过"}}))
    cfg = {"provider": "volcengine_ark", "base_url": "https://ark.example/api/v3", "model": "m"}
    with pytest.raises(ValueError, match="内容审核未通过"):
        video_gen.generate_online_video("x", output_dir=tmp_path, config=cfg, api_key="k", poll_interval=0)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(CancelledError):
        video_gen.generate_online_video("x", output_dir=tmp_path, config=cfg, api_key="k", poll_interval=0, cancel_event=cancel)


# ---------------- 在线文生图 ----------------

def test_online_image_generation_b64_and_payload(tmp_path: Path, monkeypatch) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (120, 30, 200)).save(buf, format="PNG")
    png = buf.getvalue()
    calls: list[dict] = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "json": json})
        return _FakeResponse(200, {"data": [{"b64_json": base64.b64encode(png).decode()}]})

    monkeypatch.setattr(text2img.httpx, "post", fake_post)
    cfg = {"provider": "volcengine_ark", "base_url": "https://ark.example/api/v3", "model": "doubao-seedream-4-0-250828"}
    prog: list[tuple[int, str]] = []
    res = text2img.generate_online_images(
        "窗台上的橘猫", size="1024x1024", count=2, seed=5, output_dir=tmp_path,
        config=cfg, api_key="sk-img", progress_cb=lambda p, m: prog.append((p, m)),
    )
    assert len(res["paths"]) == 2 and res["mode"] == "online"
    for p in res["paths"]:
        assert Path(p).exists() and Image.open(p).size == (32, 32)
    assert len(calls) == 2
    body = calls[0]["json"]
    assert calls[0]["url"] == "https://ark.example/api/v3/images/generations"
    assert body["model"] == "doubao-seedream-4-0-250828" and body["size"] == "1024x1024"
    assert body["response_format"] == "url" and body["watermark"] is False and body["seed"] == 5
    assert prog[-1][0] == 100

    # OpenAI 兼容适配器：payload 带 n，不含 Ark 专属字段；url 响应也能下载
    payload = text2img.online_image_payload("cat", model="gpt-image-1", size="1024x1024", count=3, adapter="openai_image")
    assert payload == {"model": "gpt-image-1", "prompt": "cat", "size": "1024x1024", "n": 3}
    monkeypatch.setattr(text2img.httpx, "post", lambda *a, **k: _FakeResponse(200, {"data": [{"url": "https://img.example/a.png"}]}))
    monkeypatch.setattr(text2img.httpx, "get", lambda *a, **k: _FakeResponse(200, payload=None, content=b"\x89PNG\r\n\x1a\n" + b"0" * 20))
    res2 = text2img.generate_online_images(
        "a cat", size="1024x1024", count=1, output_dir=tmp_path,
        config={"provider": "openai", "base_url": "https://api.openai.com/v1", "model": "gpt-image-1"}, api_key="k",
    )
    assert Path(res2["paths"][0]).exists()


def test_online_image_reserved_and_missing_key(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(ValueError, match="预留 Provider"):
        text2img.generate_online_images("x", output_dir=tmp_path, config={"provider": "jimeng", "base_url": "", "model": ""}, api_key="k")
    monkeypatch.setattr(api_settings, "get_service_api_key", lambda kind: "")
    with pytest.raises(ValueError, match="API Key"):
        text2img.generate_online_images("x", output_dir=tmp_path, config={"provider": "volcengine_ark", "base_url": "https://ark.example/v3", "model": "m"}, api_key="")


# ---------------- 离线引擎（注入假管线，不下载/加载真实权重） ----------------

def test_local_text2img_with_fake_pipeline(tmp_path: Path, monkeypatch) -> None:
    calls: list[dict] = []

    class FakePipe:
        def __call__(self, **kwargs):
            cb = kwargs.get("callback_on_step_end")
            if cb:
                cb(self, 0, 0, {})
            calls.append(kwargs)
            return SimpleNamespace(images=[Image.new("RGB", (64, 64), (200, 40, 60))])

    monkeypatch.setattr(text2img, "_PIPELINE_FACTORY", lambda mdir, ldir, dtype, use_lcm: FakePipe())
    monkeypatch.setattr(text2img, "lcm_available", lambda: False)
    monkeypatch.setattr(text2img, "unload_local_image", lambda: None)
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("JINGYING_SD15_DIR", raising=False)
    prog: list[tuple[int, str]] = []
    res = text2img.generate_local_images(
        "a red fox", negative_prompt="blurry", ratio="1:1（512×512）", count=2,
        steps=4, guidance=1.5, seed=42, use_lcm=False, output_dir=tmp_path / "out",
        progress_cb=lambda p, m: prog.append((p, m)),
    )
    assert len(res["paths"]) == 2 and res["mode"] == "offline" and res["seed"] == 42
    assert res["width"] == 512 and res["height"] == 512 and res["steps"] == 4
    assert all(Path(p).exists() for p in res["paths"])
    assert len(calls) == 2
    assert calls[0]["prompt"] == "a red fox" and calls[0]["negative_prompt"] == "blurry"
    assert calls[1]["generator"].initial_seed() == 43
    assert prog[-1][0] == 100


def test_local_video_with_fake_pipeline(tmp_path: Path, monkeypatch) -> None:
    calls: list[dict] = []

    class FakePipe:
        def __call__(self, **kwargs):
            cb = kwargs.get("callback_on_step_end")
            if cb:
                for i in range(2):
                    cb(self, i, 0, {})
            calls.append(kwargs)
            frames = [Image.new("RGB", (64, 64), (20, 90 + i, 160)) for i in range(2)]
            return SimpleNamespace(frames=[frames])

    monkeypatch.setattr(video_gen, "_PIPELINE_FACTORY", lambda mdir, dtype: FakePipe())
    monkeypatch.setattr(video_gen, "unload_local_video", lambda: None)
    monkeypatch.setenv("JINGYING_MODEL_DIR", str(tmp_path / "models"))
    prog: list[tuple[int, str]] = []
    res = video_gen.generate_local_video(
        "a slow pan over a lake", negative_prompt="blurry", ratio="16:9", resolution="480p",
        duration=5, fps=16, steps=2, guidance=5.0, seed=7, output_dir=tmp_path / "vout",
        progress_cb=lambda p, m: prog.append((p, m)),
    )
    out = Path(res["path"])
    assert out.exists() and out.stat().st_size > 100
    assert out.parent == tmp_path / "vout" and out.suffix == ".mp4"
    assert res["seed"] == 7 and res["fps"] == 16 and res["frames"] == 81
    assert calls[0]["height"] == 480 and calls[0]["width"] == 832 and calls[0]["num_frames"] == 81
    assert calls[0]["prompt"] == "a slow pan over a lake" and calls[0]["negative_prompt"] == "blurry"
    assert prog[-1][0] == 100


# ---------------- 页面与 API 配置 ----------------

def test_video_and_text2img_pages_modes_and_jobs(qtbot, tmp_path: Path, monkeypatch) -> None:
    from app.ui.pages.text2img_page import Text2ImgPage
    from app.ui.pages.video_page import VideoGenPage

    vp = VideoGenPage()
    qtbot.addWidget(vp)
    assert vp.mode == "offline"
    assert vp.ratio_combo.count() == len(video_gen.OFFLINE_RATIOS)
    assert vp.resolution_combo.currentText() == "480p"
    assert vp.duration_spin.isVisible() is False
    vp.online_btn.click()
    assert vp.mode == "online"
    assert "21:9" in [vp.ratio_combo.itemText(i) for i in range(vp.ratio_combo.count())]
    assert vp.duration_spin.isHidden() is False and vp.audio_check.isHidden() is False
    assert vp.steps_spin.isEnabled() is False
    vp.offline_btn.click()
    assert vp.mode == "offline" and vp.steps_spin.isEnabled() is True

    vp.prompt_edit.setPlainText("湖边日出")
    fake_mp4 = tmp_path / "fake.mp4"
    fake_mp4.write_bytes(b"0000")
    monkeypatch.setattr(
        video_gen, "generate_local_video",
        lambda *a, **k: {"path": str(fake_mp4), "seed": 1, "width": 832, "height": 480, "fps": 16, "frames": 81, "seconds": 1.2, "mode": "offline"},
    )
    vp._start_job(vp.current_params())
    qtbot.waitUntil(lambda: not vp._busy and vp._worker is None, timeout=10000)
    assert vp._latest_path == str(fake_mp4)
    assert "生成完成" in vp.preview_label.text()
    assert vp.history_list.count() == 1

    tp = Text2ImgPage()
    qtbot.addWidget(tp)
    assert tp.mode == "offline"
    monkeypatch.setattr(text2img, "lcm_available", lambda: False)
    tp._sync_lcm_state(reset_defaults=True)
    assert tp.lcm_check.isEnabled() is False
    tp.online_btn.click()
    assert tp.mode == "online" and tp.lcm_check.isHidden()
    tp.offline_btn.click()
    assert tp.mode == "offline" and tp.lcm_check.isHidden() is False

    tp.prompt_edit.setPlainText("一只橘猫")
    out_img = tmp_path / "cat.png"
    Image.new("RGB", (64, 64), (250, 120, 30)).save(out_img)
    monkeypatch.setattr(
        text2img, "generate_local_images",
        lambda *a, **k: {"paths": [str(out_img)], "seed": 3, "width": 512, "height": 512, "steps": 20, "guidance": 7.0, "lcm": False, "seconds": 0.5, "mode": "offline"},
    )
    tp._start_job(tp.current_params())
    qtbot.waitUntil(lambda: not tp._busy and tp._worker is None, timeout=10000)
    assert tp._latest_paths == [str(out_img)]
    assert tp.preview_label.pixmap() is not None and not tp.preview_label.pixmap().isNull()
    assert tp.history_list.count() == 1


def test_api_page_service_cards_reserved_and_save(qtbot, tmp_path: Path, monkeypatch) -> None:
    from app.ui.pages.api_page import ApiPage

    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    page = ApiPage()
    qtbot.addWidget(page)
    assert set(page._svc) == {"video", "image"}
    v = page._svc["video"]
    assert v["provider"].count() == 4
    assert v["provider"].findData("volcengine_ark") >= 0
    assert v["model"].isEditable() is True
    assert "Seedance" in v["provider"].currentText()
    # 切到预留 Provider：明确提示，配置仍可保存
    idx = v["provider"].findData("kling")
    v["provider"].setCurrentIndex(idx)
    assert "预留" in v["status"].text()
    v["save"].click()
    saved = api_settings.load_service_config("video")
    assert saved["provider"] == "kling" and saved["base_url"] == "" and saved["model"] == ""
    # 切回火山方舟后恢复默认模型与 Base URL
    v["provider"].setCurrentIndex(v["provider"].findData("volcengine_ark"))
    assert "ark.cn-beijing.volces.com" in v["base"].text()
    assert "seedance" in v["model"].currentText()
    img = page._svc["image"]
    assert img["provider"].findData("openai") >= 0
    assert "seedream" in img["model"].currentText().lower()