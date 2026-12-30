from __future__ import annotations

import http.client
import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

import pytest
from PIL import Image
from PySide6.QtCore import Qt

from app.engines.group import (
    GroupServer,
    GroupStore,
    client_html,
    process_auto_tasks,
)
from app.ui.main_window import MainWindow


def _request(url: str, *, data: bytes | None = None, headers: dict | None = None, method: str | None = None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def _post_json(url: str, payload: dict):
    return _request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )


def _png_bytes(w: int = 96, h: int = 64) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (40, 120, 200)).save(buf, format="PNG")
    return buf.getvalue()


def test_group_store_join_assign_persist(tmp_path: Path) -> None:
    store = GroupStore(tmp_path / "sess", session_name="测试小组")
    assert len(store.room_code) == 6 and store.name == "测试小组"

    m1 = store.join_member("小王", "hd")
    m1_again = store.join_member("小王", "convert")
    assert m1_again["id"] == m1["id"] and m1_again["function"] == "hd"
    with pytest.raises(ValueError):
        store.join_member("", "hd")
    with pytest.raises(ValueError):
        store.join_member("小李", "not-a-function")
    m2 = store.join_member("小李", "upload")

    safe, stored = store.allocate_stored_name("..\\..\\报告 1.jpg")
    assert safe == "报告 1.jpg" and stored.endswith("_报告 1.jpg") and "/" not in stored
    with pytest.raises(ValueError):
        store.allocate_stored_name("bad.exe")
    with pytest.raises(ValueError):
        store.add_upload("m-not-exist", safe, stored, 1)

    (store.uploads_dir / stored).write_bytes(b"demo-bytes")
    rec = store.add_upload(m1["id"], safe, stored, 10)
    assert store.upload_path(rec["id"]).read_bytes() == b"demo-bytes"

    task_hd = store.assign_task(rec["id"], m1["id"], "hd")
    assert task_hd["status"] == "pending"
    with pytest.raises(ValueError):
        store.set_task_status(rec["id"], "done", actor_id=m1["id"])  # 自动任务不允许成员手动完成
    task_manual = store.assign_task(rec["id"], m2["id"], "watermark")
    with pytest.raises(PermissionError):
        store.set_task_status(rec["id"], "done", actor_id=m1["id"])
    done = store.set_task_status(rec["id"], "done", actor_id=m2["id"])
    assert done["status"] == "done"

    snap = store.snapshot()
    upload = snap["uploads"][0]
    assert upload["task"]["assignee_name"] == "小李"
    assert upload["task"]["function_label"] == "去水印（人工框选）"
    assert upload["task"]["status"] == "done"
    assert snap["stats"]["done"] == 1 and snap["stats"]["members"] == 2

    store.update_member_function(m2["id"], "convert")
    reloaded = GroupStore(tmp_path / "sess", session_name="新名字")
    assert reloaded.room_code == store.room_code and reloaded.name == "新名字"
    snap2 = reloaded.snapshot()
    assert any(m["id"] == m2["id"] and m["function"] == "convert" for m in snap2["members"])
    assert snap2["uploads"][0]["name"] == "报告 1.jpg" and snap2["uploads"][0]["uploader_name"] == "小王"


def test_group_http_join_upload_task_download(tmp_path: Path) -> None:
    store = GroupStore(tmp_path / "session", session_name="局域网测试")
    server = GroupServer(store, host="127.0.0.1", port=0)
    server.start()
    base = f"http://127.0.0.1:{server.port}"
    room = store.room_code
    try:
        status, _headers, body = _request(f"{base}/")
        html = body.decode("utf-8")
        assert status == 200 and "小组联动" in html and "__FUNCTIONS_JSON__" not in html
        assert "api/upload" in html

        assert _request(f"{base}/api/state")[0] == 403
        assert _post_json(f"{base}/api/join", {"room": "WRONG1", "name": "x", "function": "upload"})[0] == 403

        status, _headers, body = _post_json(
            f"{base}/api/join", {"room": room, "name": "小王", "function": "convert"}
        )
        assert status == 200
        member = json.loads(body)["member"]
        mid = member["id"]

        png = _png_bytes()
        upload_url = (
            f"{base}/api/upload?room={room}&member_id={mid}&filename=" + quote("测试 图片.png")
        )
        status, _headers, body = _request(upload_url, data=png, method="POST")
        assert status == 200, body
        upload = json.loads(body)["upload"]
        uid = upload["id"]
        assert upload["name"] == "测试 图片.png"
        stored_file = store.uploads_dir / Path(upload["stored"]).name
        assert stored_file.read_bytes() == png
        assert store.upload_path(uid) == stored_file

        # 路径穿越文件名被安全化，文件仍落在 uploads 目录内
        traversal_url = (
            f"{base}/api/upload?room={room}&member_id={mid}&filename=" + quote("../../逃逸.png")
        )
        status, _headers, body = _request(traversal_url, data=png, method="POST")
        assert status == 200, body
        escaped = json.loads(body)["upload"]
        assert escaped["name"] == "逃逸.png"
        escaped_path = store.upload_path(escaped["id"])
        assert escaped_path.parent == store.uploads_dir.resolve()
        assert not (tmp_path / "逃逸.png").exists()

        # 不支持的格式 / 空文件被拒绝
        bad_url = f"{base}/api/upload?room={room}&member_id={mid}&filename=bad.exe"
        status, _headers, body = _request(bad_url, data=b"MZ", method="POST")
        assert status == 400 and "不支持" in json.loads(body)["error"]
        empty_url = f"{base}/api/upload?room={room}&member_id={mid}&filename=empty.png"
        status, _headers, body = _request(empty_url, data=b"", method="POST")
        assert status == 400
        assert len(store.snapshot()["uploads"]) == 2

        # 下载原文件
        src_url = f"{base}/api/download?room={room}&upload_id={uid}&kind=source"
        status, headers, body = _request(src_url)
        assert status == 200 and body == png
        assert "attachment" in headers.get("Content-Disposition", "")

        # 人工任务：只允许被分配成员标记完成
        store.assign_task(uid, mid, "watermark")
        status, _headers, body = _post_json(
            f"{base}/api/join", {"room": room, "name": "小李", "function": "review"}
        )
        member2 = json.loads(body)["member"]
        store.assign_task(uid, member2["id"], "watermark")
        status, _headers, _body = _post_json(
            f"{base}/api/task/status",
            {"room": room, "upload_id": uid, "member_id": mid, "status": "done"},
        )
        assert status == 403
        status, _headers, body = _post_json(
            f"{base}/api/task/status",
            {"room": room, "upload_id": uid, "member_id": member2["id"], "status": "done"},
        )
        assert status == 200 and json.loads(body)["task"]["status"] == "done"

        # 自动任务：格式转换（PNG → JPG），输出可从浏览器下载
        store.assign_task(uid, mid, "convert")
        summary = process_auto_tasks(store)
        assert summary == {"total": 1, "done": 1, "failed": 0, "cancelled": 0}
        out_path = store.output_path(uid)
        assert out_path.read_bytes()[:2] == b"\xff\xd8"

        status, _headers, body = _request(f"{base}/api/state?room={room}")
        state = json.loads(body)["state"]
        task = next(u for u in state["uploads"] if u["id"] == uid)["task"]
        assert task["status"] == "done" and task["has_output"] is True
        out_url = f"{base}/api/download?room={room}&upload_id={uid}&kind=output"
        status, _headers, body = _request(out_url)
        assert status == 200 and body[:2] == b"\xff\xd8"
        assert _request(f"{base}/api/download?room={room}&upload_id=missing&kind=source")[0] == 404
    finally:
        server.stop()
    assert server.is_running is False


def test_group_http_upload_size_limit(tmp_path: Path) -> None:
    store = GroupStore(tmp_path / "session", session_name="限流测试")
    server = GroupServer(store, host="127.0.0.1", port=0, max_upload_bytes=64)
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        status, _headers, body = _post_json(
            f"{base}/api/join", {"room": store.room_code, "name": "小王", "function": "upload"}
        )
        mid = json.loads(body)["member"]["id"]
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
        try:
            conn.putrequest(
                "POST",
                f"/api/upload?room={store.room_code}&member_id={mid}&filename=big.png",
            )
            conn.putheader("Content-Length", "100000")
            conn.endheaders()
            resp = conn.getresponse()
            data = json.loads(resp.read())
            assert resp.status == 413 and "超过大小上限" in data["error"]
        finally:
            conn.close()
        assert store.snapshot()["uploads"] == []
        assert list(store.uploads_dir.iterdir()) == []
    finally:
        server.stop()


def test_group_auto_tasks_failure_isolation(tmp_path: Path, sample_image) -> None:
    store = GroupStore(tmp_path / "session")
    m = store.join_member("小王", "hd")
    # 不合法类型：文稿分配给仅图片的预设 → 失败
    txt = store.uploads_dir / "note.txt"
    txt.write_text("hello", encoding="utf-8")
    bad = store.add_upload(m["id"], "note.txt", "note.txt", 5)
    store.assign_task(bad["id"], m["id"], "hd_webp")
    # 合法图片：格式转换 → 完成
    src, _ = sample_image
    img_name = "sample.jpg"
    (store.uploads_dir / img_name).write_bytes(src.read_bytes())
    good = store.add_upload(m["id"], img_name, img_name, src.stat().st_size)
    store.assign_task(good["id"], m["id"], "convert")

    summary = process_auto_tasks(store)
    assert summary["total"] == 2 and summary["done"] == 1 and summary["failed"] == 1
    snap = store.snapshot()
    by_id = {u["id"]: u for u in snap["uploads"]}
    assert by_id[bad["id"]]["task"]["status"] == "failed"
    assert "仅支持图片" in by_id[bad["id"]]["task"]["message"]
    assert by_id[good["id"]]["task"]["status"] == "done"
    assert store.output_path(good["id"]).is_file()

    # 再次执行只重试之前失败的自动任务
    summary2 = process_auto_tasks(store)
    assert summary2["total"] == 1 and summary2["failed"] == 1 and summary2["done"] == 0


def test_gui_group_page_lan_flow(qtbot, tmp_path: Path, sample_image) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(100)
    assert window.pages.count() == 15
    gp = window.group_page
    assert gp is window.pages.widget(7)

    gp.dir_edit.setText(str(tmp_path / "group_session"))
    gp.name_edit.setText("测试联动")
    gp.port_spin.setValue(0)  # 自动分配端口
    qtbot.mouseClick(gp.start_btn, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: gp._server is not None and gp._server.is_running, timeout=5000)
    assert gp.url_edit.text().startswith("http://")
    assert gp._store is not None
    room = gp._store.room_code
    assert room in gp.room_label.text()
    base = f"http://127.0.0.1:{gp._server.port}"

    try:
        status, _headers, body = _post_json(
            f"{base}/api/join", {"room": room, "name": "小王", "function": "upload"}
        )
        assert status == 200
        mid = json.loads(body)["member"]["id"]
        src, _ = sample_image
        upload_url = f"{base}/api/upload?room={room}&member_id={mid}&filename=" + quote("sample.jpg")
        status, _headers, body = _request(upload_url, data=src.read_bytes(), method="POST")
        assert status == 200
        qtbot.waitUntil(lambda: gp.upload_table.rowCount() == 1, timeout=5000)
        qtbot.waitUntil(lambda: gp.member_table.rowCount() == 1, timeout=5000)

        # 调整成员分工
        gp.member_table.selectRow(0)
        qtbot.wait(20)
        gp.role_combo.setCurrentIndex(gp.role_combo.findData("convert"))
        qtbot.mouseClick(gp.role_btn, Qt.MouseButton.LeftButton)
        qtbot.wait(30)
        assert gp._store.get_member(mid)["function"] == "convert"

        # 分配自动任务
        gp.upload_table.selectRow(0)
        qtbot.wait(20)
        gp.assign_member_combo.setCurrentIndex(gp.assign_member_combo.findData(mid))
        gp.assign_func_combo.setCurrentIndex(gp.assign_func_combo.findData("convert"))
        qtbot.mouseClick(gp.assign_btn, Qt.MouseButton.LeftButton)
        qtbot.wait(30)
        assert gp._snapshot["uploads"][0]["task"]["status"] == "pending"
        assert gp.upload_table.item(0, 4).text() == "待处理"
        assert gp.run_btn.isEnabled()

        # 发起端一键处理，结果写回任务
        qtbot.mouseClick(gp.run_btn, Qt.MouseButton.LeftButton)
        qtbot.waitUntil(lambda: not gp._processing and gp._worker is None, timeout=60000)
        task = gp._snapshot["uploads"][0]["task"]
        assert task["status"] == "done"
        assert gp._store.output_path(gp._snapshot["uploads"][0]["id"]).is_file()
        assert gp.upload_table.item(0, 4).text() == "已完成"
        assert "成功 1" in gp.status_label.text()

        # 送入批量处理页
        gp.upload_table.selectRow(0)
        qtbot.wait(20)
        qtbot.mouseClick(gp.send_batch_btn, Qt.MouseButton.LeftButton)
        qtbot.wait(30)
        assert window.pages.currentIndex() == 6
        assert window.batch_page.table.rowCount() == 1
        assert window.batch_page.workflow_combo.currentData() == "convert"
    finally:
        window.close()
    assert gp._server is None