"""v0.4.0 测试：视频/文稿转换扩展、六套主题、API 设置、MCP 插件。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from app.engines import api_settings
from app.engines.common import probe_av
from app.engines.convert import convert_file, media_kind, target_formats_for_kind
from app.engines.doc_convert import (
    DOCUMENT_INPUT_SUFFIXES,
    DOCUMENT_OUTPUT_SUFFIXES,
    convert_document_file,
    describe_document,
    read_document_blocks,
)
from app.ui.theme import DEFAULT_THEME, THEME_NAMES, THEMES, apply_theme, build_stylesheet


def test_video_target_formats_expanded() -> None:
    suffixes = [s for s, _ in target_formats_for_kind("video")]
    for ext in (".mp4", ".mov", ".mkv", ".m4v", ".webm", ".avi", ".flv", ".wmv", ".mpg", ".ts", ".gif", ".mp3", ".m4a", ".wav"):
        assert ext in suffixes
    doc_suffixes = [s for s, _ in target_formats_for_kind("document")]
    assert doc_suffixes == [".docx", ".txt", ".md", ".html", ".rtf"]
    assert media_kind("a.docx") == "document"
    assert media_kind("a.html") == "document"
    assert media_kind("a.rtf") == "document"


def test_video_convert_common_formats(tmp_path: Path, sample_video) -> None:
    src, _ = sample_video
    expected = {
        ".m4v": ("h264", "aac"),
        ".ts": ("h264", "aac"),
        ".flv": ("h264", "aac"),
        ".wmv": ("wmv2", "wmav2"),
        ".mpg": ("mpeg2video", "mp2"),
    }
    for ext, (vcodec, acodec) in expected.items():
        out = tmp_path / f"out{ext}"
        saved = convert_file(src, out, fast_copy=True)
        assert saved == out and out.stat().st_size > 500
        info = probe_av(out)
        assert info["has_video"] and info["has_audio"]
        assert info["width"] == 256 and info["height"] == 144
        assert info["video_codec"] == vcodec, ext
        assert info["audio_codec"] == acodec, ext


def test_document_convert_all_formats(tmp_path: Path) -> None:
    md = tmp_path / "note.md"
    md.write_text(
        "# 第一章 总则\n\n这是正文，含 **加粗** 与 [链接](https://example.com)。\n\n"
        "- 第一项\n- 第二项\n\n1. 步骤一\n2. 步骤二\n\n> 引用内容\n\n| 列A | 列B |\n|---|---|\n| 1 | 2 |\n\n"
        "```\ncode line\n```\n",
        encoding="utf-8",
    )
    md_blocks = read_document_blocks(md)
    assert md_blocks[0].kind == "heading" and md_blocks[0].level == 1
    assert any(b.kind == "bullet" and b.text == "第一项" for b in md_blocks)
    assert any("列A | 列B" in b.text for b in md_blocks)
    assert any(b.text == "code line" for b in md_blocks)

    outputs: dict[str, Path] = {}
    for ext in sorted(DOCUMENT_OUTPUT_SUFFIXES):
        out = tmp_path / f"out{ext}"
        saved = convert_document_file(md, out)
        assert saved == out and out.exists() and out.stat().st_size > 50
        outputs[ext] = out
        assert "段" in describe_document(out)

    # HTML 结构可被重新解析
    html_blocks = read_document_blocks(outputs[".html"])
    assert html_blocks[0].kind == "heading" and html_blocks[0].text == "第一章 总则"
    assert any(b.kind == "bullet" and b.text == "第一项" for b in html_blocks)

    # RTF 重新解析为中文文本
    rtf_blocks = read_document_blocks(outputs[".rtf"])
    rtf_text = "\n".join(b.text for b in rtf_blocks)
    assert "第一章 总则" in rtf_text and "这是正文" in rtf_text

    # docx / html / rtf → md，且经过统一 convert_file 也能转
    for src_ext in (".docx", ".html", ".rtf"):
        out = tmp_path / f"back_{src_ext[1:]}.md"
        convert_file(outputs[src_ext], out)
        text = out.read_text(encoding="utf-8")
        assert "第一章 总则" in text and "第一项" in text
        if src_ext in (".docx", ".html"):
            assert read_document_blocks(out)[0].kind == "heading"

    # TXT 无结构，仍然可转回 DOCX
    txt_back = tmp_path / "txt_back.docx"
    convert_file(outputs[".txt"], txt_back)
    assert txt_back.exists() and txt_back.stat().st_size > 1000

    # 错误路径
    with pytest.raises(ValueError, match="源文件不存在"):
        convert_document_file(tmp_path / "nope.md", tmp_path / "x.docx")
    with pytest.raises(ValueError, match="输出路径不能与原文件相同"):
        convert_document_file(md, md)
    img = tmp_path / "a.png"
    Image.new("RGB", (20, 20), "white").save(img)
    with pytest.raises(ValueError, match="只有文稿文件"):
        convert_file(img, tmp_path / "x.docx")
    with pytest.raises(ValueError, match="文稿只能转换为文稿格式"):
        convert_file(md, tmp_path / "x.mp4")
    with pytest.raises(ValueError, match="不支持的文稿输出格式"):
        convert_document_file(md, tmp_path / "x.pdf")
    assert DOCUMENT_INPUT_SUFFIXES >= {".docx", ".txt", ".md", ".html", ".htm", ".rtf"}


def test_six_themes_generate_distinct_stylesheets() -> None:
    assert THEME_NAMES == ["极简白", "奶油杏", "雾霭蓝", "森屿绿", "暮霞紫", "静夜黑"]
    assert DEFAULT_THEME == "极简白"
    sheets = {name: build_stylesheet(name) for name in THEME_NAMES}
    assert len(set(sheets.values())) == 6
    for name in THEME_NAMES:
        qss = sheets[name]
        pal = THEMES[name]
        assert pal["bg"] in qss and pal["primary"] in qss
        assert "QPushButton#navBtn:checked" in qss and "QPlainTextEdit" in qss
        assert "{text}" not in qss
    # 深色主题背景明显更深
    assert THEMES["静夜黑"]["bg"] == "#0e1624"
    assert THEMES["奶油杏"]["primary"] == "#b5651d"
    assert THEMES["雾霭蓝"]["primary"] == "#5b7fa6"
    assert THEMES["森屿绿"]["primary"] == "#3f7d6b"
    assert THEMES["暮霞紫"]["primary"] == "#8b63b0"
    # 未知主题回退默认
    assert build_stylesheet("不存在") == sheets[DEFAULT_THEME]


def test_theme_applies_to_application(qtbot) -> None:
    app = QApplication.instance()
    assert app is not None
    old_theme = QSettings("JingYing", "JingYingWorkbench").value("theme", DEFAULT_THEME)
    try:
        assert apply_theme("静夜黑") == "静夜黑"
        assert THEMES["静夜黑"]["bg"] in app.styleSheet()
        assert apply_theme("不存在") == DEFAULT_THEME
        assert THEMES[DEFAULT_THEME]["bg"] in app.styleSheet()
    finally:
        apply_theme(str(old_theme or DEFAULT_THEME))


def test_api_settings_and_mock_http(tmp_path: Path, monkeypatch) -> None:
    cfg_path = tmp_path / "api.json"
    api_settings.save_api_config({"base_url": "https://example.com/v1/", "model": "demo-model"}, cfg_path)
    loaded = api_settings.load_api_config(cfg_path)
    assert loaded == {"base_url": "https://example.com/v1/", "model": "demo-model"}
    assert "key" not in cfg_path.read_text(encoding="utf-8")

    assert api_settings.normalize_base_url("https://example.com/v1/chat/completions") == "https://example.com/v1"
    assert api_settings._chat_url("https://example.com/v1/") == "https://example.com/v1/chat/completions"
    assert api_settings.mask_api_key("sk-1234567890abcdef") == "sk-****cdef"
    assert api_settings.mask_api_key("") == "（未设置）"

    # 假 keyring，避免测试污染真实凭据管理器
    store: dict[tuple[str, str], str] = {}

    class FakeKeyring:
        @staticmethod
        def get_password(service, user):
            return store.get((service, user))

        @staticmethod
        def set_password(service, user, value):
            store[(service, user)] = value

        @staticmethod
        def delete_password(service, user):
            store.pop((service, user), None)

    monkeypatch.setitem(sys.modules, "keyring", FakeKeyring)
    monkeypatch.delenv(api_settings.ENV_API_KEY, raising=False)
    assert api_settings.get_api_key("svc") == ""
    assert api_settings.save_api_key("sk-test-abcdef", "svc") is True
    assert api_settings.get_api_key("svc") == "sk-test-abcdef"
    monkeypatch.setenv(api_settings.ENV_API_KEY, "sk-env-override")
    assert api_settings.get_api_key("svc") == "sk-env-override"
    monkeypatch.delenv(api_settings.ENV_API_KEY)
    assert api_settings.clear_api_key("svc") is True
    assert api_settings.get_api_key("svc") == ""

    # mock httpx.post 验证请求与解析
    calls: list[dict] = []

    class FakeResp:
        def __init__(self, status=200, payload=None, text=""):
            self.status_code = status
            self._payload = payload
            self.text = text or json.dumps(payload or {})

        def json(self):
            return self._payload

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return FakeResp(200, {"choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setattr(api_settings.httpx, "post", fake_post)
    res = api_settings.test_connection("https://example.com/v1", "sk-x", "demo")
    assert res["ok"] is True and res["reply"] == "OK" and res["latency_ms"] >= 0
    assert calls[0]["url"] == "https://example.com/v1/chat/completions"
    assert calls[0]["headers"]["Authorization"] == "Bearer sk-x"
    assert calls[0]["json"]["model"] == "demo"

    def fake_post_401(url, headers=None, json=None, timeout=None):
        return FakeResp(401, {"error": {"message": "bad key"}})

    monkeypatch.setattr(api_settings.httpx, "post", fake_post_401)
    with pytest.raises(ValueError, match="HTTP 401"):
        api_settings.chat_completion("https://example.com/v1", "sk-x", "demo", "hi")
    with pytest.raises(ValueError, match="尚未设置 API Key"):
        api_settings.chat_completion("https://example.com/v1", "", "demo", "hi")

    mc = api_settings.mcp_server_config(tmp_path)
    srv = mc["mcpServers"]["jingying-studio"]
    assert srv["args"] == ["-m", "app.mcp_server"] and srv["cwd"] == str(tmp_path)


def test_mcp_protocol_and_tools(tmp_path: Path) -> None:
    from app.mcp_server import TOOLS, handle_message

    names = [t["name"] for t in TOOLS]
    assert names == [
        "watermark_image",
        "watermark_video",
        "quick_hd",
        "convert_media",
        "split_av",
        "clean_document",
        "api_chat",
        "list_capabilities",
    ]
    init = handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
    assert init["result"]["serverInfo"]["name"] == "jingying-studio"
    assert init["result"]["capabilities"]["tools"] == {"listChanged": False}
    assert handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"] == {}
    tools = handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert len(tools["result"]["tools"]) == 8
    bad = handle_message({"jsonrpc": "2.0", "id": 4, "method": "foo/bar"})
    assert bad["error"]["code"] == -32601

    cap = handle_message({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "list_capabilities", "arguments": {}}})
    assert cap["result"]["isError"] is False
    data = json.loads(cap["result"]["content"][0]["text"])
    assert data["ok"] is True and len(data["result"]["themes"]) == 6
    assert ".rtf" in data["result"]["formats"]["document"]

    unknown = handle_message({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "nope", "arguments": {}}})
    assert unknown["result"]["isError"] is True

    # MCP 工具实际执行：图片快速高清 + 文稿转换
    img = tmp_path / "tiny.png"
    Image.new("RGB", (100, 80), (120, 160, 200)).save(img)
    hd_out = tmp_path / "tiny_hd.png"
    r = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "quick_hd", "arguments": {"input_path": str(img), "output_path": str(hd_out), "short_side": 120}},
        }
    )
    assert r["result"]["isError"] is False and hd_out.exists()
    with Image.open(hd_out) as im:
        assert im.size == (150, 120)

    md = tmp_path / "m.md"
    md.write_text("# 标题\n\n正文内容。\n", encoding="utf-8")
    html_out = tmp_path / "m.html"
    r = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "convert_media", "arguments": {"input_path": str(md), "output_path": str(html_out), "target_format": "html"}},
        }
    )
    assert r["result"]["isError"] is False and html_out.exists()

    # 工具错误通过 isError 返回，而不是崩溃
    r = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "convert_media", "arguments": {"input_path": str(tmp_path / "missing.md"), "target_format": ".html"}},
        }
    )
    assert r["result"]["isError"] is True and "不存在" in r["result"]["content"][0]["text"]


def test_mcp_stdio_subprocess() -> None:
    project = Path(__file__).resolve().parents[1]
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    payload = "\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "app.mcp_server"],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(project),
        timeout=90,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 2
    assert lines[0]["result"]["serverInfo"]["name"] == "jingying-studio"
    assert len(lines[1]["result"]["tools"]) == 8