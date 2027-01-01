"""小组联动页：局域网会话、小组分工、同网络文件上传与自动任务执行。"""

from __future__ import annotations

import json
import threading
import webbrowser
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.engines.group import (
    DEFAULT_SESSION_DIR,
    GROUP_FUNCTIONS,
    TASK_STATUS_LABELS,
    GroupServer,
    GroupStore,
    function_label,
    process_auto_tasks,
)
from app.ui.pages.shared import (
    MainCard,
    SideCard,
    header_block,
    open_in_explorer,
    section_label,
)


def _fmt_size(n: int) -> str:
    value = float(n or 0)
    if value < 1024:
        return f"{int(value)} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB"
    if value < 1024 * 1024 * 1024:
        return f"{value / 1024 / 1024:.1f} MB"
    return f"{value / 1024 / 1024 / 1024:.2f} GB"


class GroupWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(object)

    def __init__(self, store: GroupStore, cancel_event: threading.Event, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.cancel_event = cancel_event

    def run(self) -> None:  # noqa: D401
        try:
            summary = process_auto_tasks(
                self.store,
                progress_cb=lambda done, total, msg: self.progress.emit(int(done), int(total), str(msg)),
                cancel_event=self.cancel_event,
            )
        except Exception as exc:  # noqa: BLE001
            summary = {"error": str(exc)}
        self.done.emit(summary)


class GroupPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._store: GroupStore | None = None
        self._server: GroupServer | None = None
        self._snapshot: dict | None = None
        self._last_sig: str = ""
        self._worker: GroupWorker | None = None
        self._processing = False
        self._cancel_event: threading.Event | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._poll_state)
        self._build_ui()
        self._load_existing_session_name(self.dir_edit.text().strip())
        self._refresh_controls()

    # ---------- 界面 ----------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(12)
        outer.addWidget(
            header_block(
                "小组联动",
                "发起一个局域网小组：成员用手机或电脑浏览器打开地址，输入房间码加入并上传素材；发起端按成员分配不同功能，自动任务可一键处理，结果可回传给成员下载。",
            )[0]
        )

        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        left = MainCard()
        body.addWidget(left, 1)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.summary_label = QLabel("尚未启动联动服务")
        self.summary_label.setObjectName("sectionTitle")
        top_row.addWidget(self.summary_label)
        top_row.addStretch(1)
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setObjectName("toolBtn")
        self.refresh_btn.clicked.connect(self._manual_refresh)
        top_row.addWidget(self.refresh_btn)
        left.body.addLayout(top_row)

        self.upload_table = QTableWidget(0, 6)
        self.upload_table.setHorizontalHeaderLabels(["文件", "上传者", "负责成员", "功能", "状态", "输出 / 说明"])
        self.upload_table.verticalHeader().setVisible(False)
        self.upload_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.upload_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.upload_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.upload_table.setAlternatingRowColors(True)
        self.upload_table.setShowGrid(False)
        header = self.upload_table.horizontalHeader()
        for col in (0, 1, 2, 3, 4, 5):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch if col in (0, 5) else QHeaderView.ResizeMode.ResizeToContents)
        self.upload_table.itemSelectionChanged.connect(self._on_upload_selection_changed)
        left.body.addWidget(self.upload_table, 1)

        assign_row = QHBoxLayout()
        assign_row.setSpacing(8)
        assign_row.addWidget(QLabel("分配任务"))
        self.assign_member_combo = QComboBox()
        self.assign_member_combo.setMinimumWidth(120)
        self.assign_member_combo.setToolTip("选择负责成员（成员通过浏览器加入后出现在这里）")
        self.assign_func_combo = QComboBox()
        for fid, meta in GROUP_FUNCTIONS.items():
            self.assign_func_combo.addItem(meta["label"], fid)
            self.assign_func_combo.setItemData(
                self.assign_func_combo.count() - 1, meta.get("desc", ""), Qt.ItemDataRole.ToolTipRole
            )
        self.assign_btn = QPushButton("分配所选文件")
        self.assign_btn.setObjectName("secondaryBtn")
        self.assign_btn.clicked.connect(self._assign_selected)
        assign_row.addWidget(self.assign_member_combo, 1)
        assign_row.addWidget(self.assign_func_combo, 1)
        assign_row.addWidget(self.assign_btn)
        left.body.addLayout(assign_row)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.run_btn = QPushButton("处理待处理任务")
        self.run_btn.setObjectName("primaryBtn")
        self.run_btn.setToolTip("自动执行所有已分配的自动任务（快速高清 / 格式转换 / 文稿净化 / 分离音视频 / 预设），失败项可重试")
        self.run_btn.clicked.connect(self._run_pending)
        self.cancel_task_btn = QPushButton("取消处理")
        self.cancel_task_btn.setObjectName("dangerBtn")
        self.cancel_task_btn.setVisible(False)
        self.cancel_task_btn.clicked.connect(self._cancel_processing)
        self.mark_done_btn = QPushButton("手动标记完成")
        self.mark_done_btn.setToolTip("用于去水印 / AI 换装 / 质检等人工任务")
        self.mark_done_btn.clicked.connect(self._mark_selected_done)
        for btn in (self.run_btn, self.cancel_task_btn, self.mark_done_btn):
            action_row.addWidget(btn)
        action_row.addStretch(1)
        left.body.addLayout(action_row)

        action_row2 = QHBoxLayout()
        action_row2.setSpacing(8)
        self.open_page_btn = QPushButton("在功能页打开")
        self.open_page_btn.setToolTip("去水印 / AI 换装任务会载入对应功能页；其他任务在资源管理器中定位文件")
        self.open_page_btn.clicked.connect(self._open_selected_page)
        self.send_batch_btn = QPushButton("送入批量处理")
        self.send_batch_btn.setToolTip("把所选上传文件加入「批量处理」页，并切换到对应工作流")
        self.send_batch_btn.clicked.connect(self._send_to_batch)
        self.open_dir_btn = QPushButton("打开上传目录")
        self.open_dir_btn.clicked.connect(self._open_upload_dir)
        for btn in (self.open_page_btn, self.send_batch_btn, self.open_dir_btn):
            action_row2.addWidget(btn)
        action_row2.addStretch(1)
        left.body.addLayout(action_row2)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        left.body.addWidget(self.progress_bar)

        self.status_label = QLabel("在右侧设置并启动联动服务；同一 Wi-Fi 下的设备可用浏览器加入并上传文件。")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumHeight(36)
        left.body.addWidget(self.status_label)

        hint = QLabel(
            "分工说明：自动任务由发起端在本机 GPU/CPU 上处理，不改变原文件；「去水印」「AI 换装」等需人工判断的功能会打开对应功能页处理。"
            "支持上传的格式与批量处理一致（图片 / 音频 / 视频 / GIF / 文稿 DOCX·TXT·MD·HTML·RTF）。"
        )
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        left.body.addWidget(hint)

        side = SideCard(width=372)
        body.addWidget(side)

        side.body.addWidget(section_label("联动服务"))
        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.name_edit = QLineEdit("净影小组协作")
        self.name_edit.setMaxLength(40)
        self.name_edit.setToolTip("显示在成员浏览器页面顶部的小组名称")
        self.port_spin = QSpinBox()
        self.port_spin.setRange(0, 65535)
        self.port_spin.setValue(8765)
        self.port_spin.setSpecialValueText("自动分配")
        self.port_spin.setToolTip("联动服务监听端口；0 = 自动选择一个空闲端口，默认 8765")
        self.dir_edit = QLineEdit(str(DEFAULT_SESSION_DIR))
        self.dir_edit.setToolTip("会话记录、成员上传与处理结果都保存在此目录下（uploads / outputs / session.json）")
        dir_row = QWidget()
        dir_lay = QHBoxLayout(dir_row)
        dir_lay.setContentsMargins(0, 0, 0, 0)
        dir_lay.setSpacing(6)
        self.dir_btn = QPushButton("…")
        self.dir_btn.setObjectName("toolBtn")
        self.dir_btn.setFixedWidth(34)
        self.dir_btn.clicked.connect(self._pick_dir)
        dir_lay.addWidget(self.dir_edit, 1)
        dir_lay.addWidget(self.dir_btn)
        form.addRow("小组名称", self.name_edit)
        form.addRow("监听端口", self.port_spin)
        form.addRow("保存目录", dir_row)
        side.body.addLayout(form)

        run_row = QHBoxLayout()
        run_row.setSpacing(8)
        self.start_btn = QPushButton("启动联动")
        self.start_btn.setObjectName("primaryBtn")
        self.start_btn.clicked.connect(lambda: self.start_session())
        self.stop_btn = QPushButton("停止联动")
        self.stop_btn.setObjectName("dangerBtn")
        self.stop_btn.clicked.connect(self._on_stop_clicked)
        run_row.addWidget(self.start_btn)
        run_row.addWidget(self.stop_btn)
        side.body.addLayout(run_row)

        side.body.addWidget(section_label("局域网地址"))
        self.url_edit = QLineEdit()
        self.url_edit.setReadOnly(True)
        self.url_edit.setPlaceholderText("启动后显示成员访问地址")
        self.url_edit.setToolTip("同一局域网设备在浏览器打开此链接，输入房间码即可加入")
        side.body.addWidget(self.url_edit)
        url_btns = QHBoxLayout()
        url_btns.setSpacing(8)
        self.copy_url_btn = QPushButton("复制地址")
        self.copy_url_btn.setObjectName("toolBtn")
        self.copy_url_btn.clicked.connect(self._copy_url)
        self.open_web_btn = QPushButton("本机打开页面")
        self.open_web_btn.setObjectName("toolBtn")
        self.open_web_btn.clicked.connect(self._open_web_page)
        url_btns.addWidget(self.copy_url_btn)
        url_btns.addWidget(self.open_web_btn)
        side.body.addLayout(url_btns)
        self.room_label = QLabel("房间码：—")
        self.room_label.setObjectName("infoLabel")
        self.room_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.body.addWidget(self.room_label)
        net_hint = QLabel("其他设备需与本机处于同一 Wi-Fi / 局域网；若打不开，请在 Windows 防火墙弹窗中允许 Python 访问专用网络。")
        net_hint.setObjectName("hintLabel")
        net_hint.setWordWrap(True)
        side.body.addWidget(net_hint)

        side.body.addSpacing(4)
        side.body.addWidget(section_label("成员与分工"))
        self.member_table = QTableWidget(0, 2)
        self.member_table.setHorizontalHeaderLabels(["成员", "分工"])
        self.member_table.verticalHeader().setVisible(False)
        self.member_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.member_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.member_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.member_table.setShowGrid(False)
        self.member_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.member_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.member_table.setMaximumHeight(150)
        self.member_table.setMinimumHeight(96)
        self.member_table.itemSelectionChanged.connect(self._on_member_selection_changed)
        side.body.addWidget(self.member_table)

        role_row = QHBoxLayout()
        role_row.setSpacing(8)
        self.role_combo = QComboBox()
        for fid, meta in GROUP_FUNCTIONS.items():
            self.role_combo.addItem(meta["label"], fid)
        self.role_btn = QPushButton("调整所选成员分工")
        self.role_btn.setObjectName("toolBtn")
        self.role_btn.clicked.connect(self._update_member_role)
        role_row.addWidget(self.role_combo, 1)
        role_row.addWidget(self.role_btn)
        side.body.addLayout(role_row)
        side.body.addStretch(1)

    # ---------- 状态刷新 ----------
    def _selected_upload_id(self) -> str | None:
        items = self.upload_table.selectedItems()
        if not items:
            return None
        row = items[0].row()
        cell = self.upload_table.item(row, 0)
        return cell.data(Qt.ItemDataRole.UserRole) if cell else None

    def _selected_member_id(self) -> str | None:
        items = self.member_table.selectedItems()
        if not items:
            return None
        row = items[0].row()
        cell = self.member_table.item(row, 0)
        return cell.data(Qt.ItemDataRole.UserRole) if cell else None

    def _find_upload(self, upload_id: str | None) -> dict | None:
        if not upload_id or not self._snapshot:
            return None
        return next((u for u in self._snapshot.get("uploads", []) if u.get("id") == upload_id), None)

    def _find_member(self, member_id: str | None) -> dict | None:
        if not member_id or not self._snapshot:
            return None
        return next((m for m in self._snapshot.get("members", []) if m.get("id") == member_id), None)

    def _poll_state(self) -> None:
        if self._server is not None and self._server.is_running:
            self._refresh_state(force=False)

    def _manual_refresh(self) -> None:
        self._refresh_state(force=True)
        if self._store is not None:
            self.status_label.setText("已刷新会话状态。")

    def _refresh_state(self, force: bool = False) -> None:
        if self._store is None:
            return
        try:
            snap = self._store.snapshot()
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"读取会话状态失败：{exc}")
            return
        sig = json.dumps({"members": snap["members"], "uploads": snap["uploads"]}, ensure_ascii=False, sort_keys=True)
        if not force and sig == self._last_sig:
            return
        self._last_sig = sig
        self._snapshot = snap
        keep_upload = self._selected_upload_id()
        keep_member = self._selected_member_id()
        prev_assign_member = self.assign_member_combo.currentData()
        prev_role = self.role_combo.currentData()

        self.summary_label.setText(
            f"{snap.get('name', '小组联动')} · 成员 {snap['stats']['members']} · "
            f"素材 {snap['stats']['uploads']} · 完成 {snap['stats']['done']} · 待处理 {snap['stats']['pending']}"
        )
        self._rebuild_member_table(snap["members"], keep_member)
        self._rebuild_upload_table(snap["uploads"], keep_upload)

        self.assign_member_combo.blockSignals(True)
        self.assign_member_combo.clear()
        for m in snap["members"]:
            self.assign_member_combo.addItem(f"{m['name']} · {m.get('function_label', '')}", m["id"])
        target_member = prev_assign_member
        if target_member is None or self.assign_member_combo.findData(target_member) < 0:
            if snap["members"]:
                target_member = snap["members"][0]["id"]
            else:
                target_member = None
        if target_member is not None:
            idx = self.assign_member_combo.findData(target_member)
            if idx >= 0:
                self.assign_member_combo.setCurrentIndex(idx)
        self.assign_member_combo.blockSignals(False)

        if prev_role is not None:
            idx = self.role_combo.findData(prev_role)
            if idx >= 0:
                self.role_combo.setCurrentIndex(idx)
        self._refresh_controls()

    def _rebuild_member_table(self, members: list[dict], keep_id: str | None) -> None:
        self.member_table.blockSignals(True)
        self.member_table.setRowCount(len(members))
        select_row = -1
        for row, m in enumerate(members):
            name_item = QTableWidgetItem(str(m.get("name") or ""))
            name_item.setData(Qt.ItemDataRole.UserRole, m.get("id"))
            func_item = QTableWidgetItem(str(m.get("function_label") or function_label(str(m.get("function") or ""))))
            self.member_table.setItem(row, 0, name_item)
            self.member_table.setItem(row, 1, func_item)
            if keep_id and m.get("id") == keep_id:
                select_row = row
        if select_row >= 0:
            self.member_table.selectRow(select_row)
        else:
            self.member_table.clearSelection()
        self.member_table.blockSignals(False)

    def _rebuild_upload_table(self, uploads: list[dict], keep_id: str | None) -> None:
        self.upload_table.blockSignals(True)
        self.upload_table.setRowCount(len(uploads))
        select_row = -1
        for row, u in enumerate(uploads):
            task = u.get("task") or None
            name_item = QTableWidgetItem(str(u.get("name") or ""))
            name_item.setData(Qt.ItemDataRole.UserRole, u.get("id"))
            name_item.setToolTip(f"{u.get('name')}\n{_fmt_size(int(u.get('size') or 0))} · {u.get('uploaded_at', '')}")
            self.upload_table.setItem(row, 0, name_item)
            self.upload_table.setItem(row, 1, QTableWidgetItem(str(u.get("uploader_name") or "")))
            self.upload_table.setItem(row, 2, QTableWidgetItem(str(task.get("assignee_name")) if task else "—"))
            self.upload_table.setItem(row, 3, QTableWidgetItem(str(task.get("function_label")) if task else "未分配"))
            status_text = TASK_STATUS_LABELS.get(str(task.get("status")), "待处理") if task else "待分配"
            self.upload_table.setItem(row, 4, QTableWidgetItem(status_text))
            detail = ""
            if task:
                detail = str(task.get("output_name") or task.get("message") or "")
            detail_item = QTableWidgetItem(detail)
            detail_item.setToolTip(detail)
            self.upload_table.setItem(row, 5, detail_item)
            if keep_id and u.get("id") == keep_id:
                select_row = row
        if select_row >= 0:
            self.upload_table.selectRow(select_row)
        else:
            self.upload_table.clearSelection()
        self.upload_table.blockSignals(False)

    def _runnable_count(self) -> int:
        if not self._snapshot:
            return 0
        count = 0
        for u in self._snapshot.get("uploads", []):
            task = u.get("task") or {}
            meta = GROUP_FUNCTIONS.get(str(task.get("function") or "")) or {}
            if meta.get("auto") and task.get("status") in ("pending", "failed"):
                count += 1
        return count

    def _refresh_controls(self) -> None:
        active = bool(self._server is not None and self._server.is_running)
        busy = self._processing
        for w in (self.name_edit, self.port_spin, self.dir_edit, self.dir_btn):
            w.setEnabled(not active)
        self.start_btn.setEnabled(not active)
        self.stop_btn.setEnabled(active and not busy)
        self.url_edit.setEnabled(active)
        self.copy_url_btn.setEnabled(active)
        self.open_web_btn.setEnabled(active)
        self.upload_table.setEnabled(active and not busy)
        self.member_table.setEnabled(active and not busy)
        has_member = self.assign_member_combo.count() > 0
        has_upload = self._selected_upload_id() is not None
        has_member_sel = self._selected_member_id() is not None
        self.assign_member_combo.setEnabled(active and not busy and has_member)
        self.assign_func_combo.setEnabled(active and not busy and has_member)
        self.assign_btn.setEnabled(active and not busy and has_upload and has_member)
        self.role_combo.setEnabled(active and not busy and has_member_sel)
        self.role_btn.setEnabled(active and not busy and has_member_sel)
        self.run_btn.setEnabled(active and not busy and self._runnable_count() > 0)
        self.cancel_task_btn.setVisible(busy)
        self.cancel_task_btn.setEnabled(busy)
        task = (self._find_upload(self._selected_upload_id()) or {}).get("task") or {}
        self.mark_done_btn.setEnabled(active and not busy and bool(task) and task.get("status") != "done")
        self.open_page_btn.setEnabled(active and not busy and has_upload)
        self.send_batch_btn.setEnabled(active and not busy and has_upload)
        self.open_dir_btn.setEnabled(active)
        self.refresh_btn.setEnabled(active and not busy)
        self.progress_bar.setVisible(busy)

    def _on_upload_selection_changed(self) -> None:
        upload = self._find_upload(self._selected_upload_id())
        task = (upload or {}).get("task") or None
        if task:
            member_idx = self.assign_member_combo.findData(task.get("assignee_id"))
            if member_idx >= 0:
                self.assign_member_combo.setCurrentIndex(member_idx)
            func_idx = self.assign_func_combo.findData(task.get("function"))
            if func_idx >= 0:
                self.assign_func_combo.setCurrentIndex(func_idx)
        self._refresh_controls()

    def _on_member_selection_changed(self) -> None:
        member = self._find_member(self._selected_member_id())
        if member:
            idx = self.role_combo.findData(member.get("function"))
            if idx >= 0:
                self.role_combo.setCurrentIndex(idx)
        self._refresh_controls()

    # ---------- 启动 / 停止 ----------
    def _load_existing_session_name(self, directory: str) -> None:
        """默认/所选目录已有会话时，沿用上次的小组名称（避免启动时被默认名覆盖）。"""
        try:
            session_file = Path(directory) / "session.json"
            if not session_file.is_file():
                return
            data = json.loads(session_file.read_text(encoding="utf-8"))
            name = str(data.get("name") or "").strip()
            if name:
                self.name_edit.setText(name[:40])
        except Exception:  # noqa: BLE001
            pass

    def _pick_dir(self) -> None:
        start = self.dir_edit.text().strip() or str(DEFAULT_SESSION_DIR)
        folder = QFileDialog.getExistingDirectory(self, "选择小组联动保存目录", start)
        if folder:
            self.dir_edit.setText(folder)
            self._load_existing_session_name(folder)

    def start_session(self, port_override: int | None = None) -> bool:
        if self._server is not None and self._server.is_running:
            return True
        name = self.name_edit.text().strip() or "净影小组协作"
        directory = Path(self.dir_edit.text().strip() or str(DEFAULT_SESSION_DIR)).expanduser()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            store = GroupStore(directory, session_name=name)
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"启动联动失败：{exc}")
            QMessageBox.warning(self, "启动联动失败", str(exc))
            return False
        port = int(self.port_spin.value()) if port_override is None else int(port_override)
        server = GroupServer(store, port=port)
        try:
            server.start()
        except Exception as exc:  # noqa: BLE001
            server.stop()
            msg = f"无法监听端口 {port}（可能被占用或无权限）：{exc}"
            self.status_label.setText(msg)
            QMessageBox.warning(self, "启动联动失败", msg)
            return False
        self._store = store
        self._server = server
        self._last_sig = ""
        self._snapshot = None
        self.name_edit.setText(store.name)
        self.url_edit.setText(server.share_url)
        self.room_label.setText(f"房间码：{store.room_code}")
        self._timer.start()
        self._refresh_state(force=True)
        self._refresh_controls()
        self.status_label.setText(
            f"联动已启动：成员在同一局域网浏览器打开地址并输入房间码 {store.room_code} 即可加入上传。"
        )
        return True

    def _on_stop_clicked(self) -> None:
        if self._processing:
            return
        self.stop_session()

    def stop_session(self) -> None:
        self._timer.stop()
        if self._server is not None:
            self._server.stop()
            self._server = None
        self._refresh_state(force=True)
        self._refresh_controls()
        self.status_label.setText("联动已停止，会话记录与上传文件已保存在保存目录中。")

    def _copy_url(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            self.status_label.setText("请先启动联动。")
            return
        QApplication.clipboard().setText(url)
        self.status_label.setText("局域网地址已复制，发给同一网络的成员即可打开。")

    def _open_web_page(self) -> None:
        url = self.url_edit.text().strip()
        if url:
            try:
                webbrowser.open(url)
            except Exception as exc:  # noqa: BLE001
                self.status_label.setText(f"打开浏览器失败：{exc}")

    # ---------- 分工操作 ----------
    def _assign_selected(self) -> None:
        if self._store is None or self._processing:
            return
        upload_id = self._selected_upload_id()
        if not upload_id:
            self.status_label.setText("请先在素材列表中选择一个上传文件。")
            return
        member_id = self.assign_member_combo.currentData()
        function_id = self.assign_func_combo.currentData()
        if not member_id:
            self.status_label.setText("还没有成员加入：请让成员打开局域网地址加入小组后再分配。")
            return
        try:
            self._store.assign_task(str(upload_id), str(member_id), str(function_id))
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"分配失败：{exc}")
            return
        self._refresh_state(force=True)
        member = self._find_member(str(member_id)) or {}
        self.status_label.setText(
            f"已把所选文件分配给 {member.get('name', '成员')}，分工：{function_label(str(function_id))}。"
        )

    def _update_member_role(self) -> None:
        if self._store is None or self._processing:
            return
        member_id = self._selected_member_id()
        if not member_id:
            self.status_label.setText("请先在成员列表中选中一位成员。")
            return
        function_id = str(self.role_combo.currentData() or "upload")
        try:
            self._store.update_member_function(str(member_id), function_id)
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"调整分工失败：{exc}")
            return
        self._refresh_state(force=True)
        member = self._find_member(str(member_id)) or {}
        self.status_label.setText(f"已把 {member.get('name', '成员')} 的分工调整为：{function_label(function_id)}。")

    def _mark_selected_done(self) -> None:
        if self._store is None or self._processing:
            return
        upload_id = self._selected_upload_id()
        upload = self._find_upload(upload_id)
        if not upload or not upload.get("task"):
            self.status_label.setText("所选文件还没有分配任务。")
            return
        try:
            self._store.set_task_status(str(upload_id), "done", message="由发起端手动标记完成")
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"标记失败：{exc}")
            return
        self._refresh_state(force=True)
        self.status_label.setText("已手动标记为完成。")

    # ---------- 自动处理 ----------
    def _run_pending(self) -> None:
        if self._store is None or self._processing:
            return
        items = self._store.runnable_auto_items()
        if not items:
            self.status_label.setText("没有待处理的自动任务。请先给上传文件分配自动功能（快速高清 / 格式转换 / 文稿净化 / 分离音视频 / 预设）。")
            return
        self._processing = True
        self._cancel_event = threading.Event()
        self.progress_bar.setRange(0, max(1, len(items) * 100))
        self.progress_bar.setValue(0)
        self.status_label.setText(f"开始处理 {len(items)} 个自动任务…")
        worker = GroupWorker(self._store, self._cancel_event, self)
        self._worker = worker
        worker.progress.connect(self._on_group_progress)
        worker.done.connect(self._on_group_done)
        worker.finished.connect(self._on_group_worker_finished)
        self._refresh_controls()
        worker.start()

    def _cancel_processing(self) -> None:
        if not self._processing or self._cancel_event is None:
            return
        self._cancel_event.set()
        self.cancel_task_btn.setEnabled(False)
        self.status_label.setText("正在取消：当前文件完成后停止剩余任务。")

    def _on_group_progress(self, done: int, total: int, msg: str) -> None:
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(max(0, min(total, done)))
        if msg:
            self.status_label.setText(msg)

    def _on_group_done(self, summary: dict) -> None:
        self._processing = False
        self.progress_bar.setVisible(False)
        self._refresh_state(force=True)
        self._refresh_controls()
        if "error" in summary:
            self.status_label.setText(f"自动任务处理失败：{summary['error']}")
            return
        text = f"自动任务处理结束：成功 {summary.get('done', 0)}"
        if summary.get("failed"):
            text += f" · 失败 {summary['failed']}（可再次点击处理重试失败项）"
        if summary.get("cancelled"):
            text += f" · 已取消 {summary['cancelled']}"
        self.status_label.setText(text)

    def _on_group_worker_finished(self) -> None:
        worker = self.sender()
        if worker is not self._worker:
            return
        self._worker = None
        if worker is not None:
            worker.deleteLater()

    # ---------- 打开 / 送入批量 ----------
    def _open_selected_page(self) -> None:
        if self._store is None:
            return
        upload_id = self._selected_upload_id()
        upload = self._find_upload(upload_id)
        if not upload:
            self.status_label.setText("请先选择一个上传文件。")
            return
        try:
            path = self._store.upload_path(str(upload_id))
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"打开失败：{exc}")
            return
        task = upload.get("task") or {}
        meta = GROUP_FUNCTIONS.get(str(task.get("function") or "")) or {}
        page_index = meta.get("page")
        main = self.window()
        try:
            if page_index == 0 and hasattr(main, "load_path"):
                main.load_path(str(path))
                self.status_label.setText(f"已在去水印页打开：{path.name}")
                return
            if page_index == 4 and hasattr(main, "outfit_page"):
                main.outfit_page.load_path(str(path))
                main._switch_page(4)
                self.status_label.setText(f"已在 AI 换装页打开：{path.name}")
                return
            open_in_explorer(path)
            self.status_label.setText(f"已在资源管理器中定位：{path.name}")
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"在功能页打开失败：{exc}")

    def _send_to_batch(self) -> None:
        if self._store is None:
            return
        upload_id = self._selected_upload_id()
        upload = self._find_upload(upload_id)
        if not upload:
            self.status_label.setText("请先选择一个上传文件。")
            return
        try:
            path = self._store.upload_path(str(upload_id))
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"读取文件失败：{exc}")
            return
        main = self.window()
        if not hasattr(main, "batch_page"):
            return
        task = upload.get("task") or {}
        meta = GROUP_FUNCTIONS.get(str(task.get("function") or "")) or {}
        workflow = meta.get("workflow")
        bp = main.batch_page
        if workflow:
            idx = bp.workflow_combo.findData(workflow)
            if idx >= 0:
                bp.workflow_combo.setCurrentIndex(idx)
        added = bp.add_paths([str(path)])
        if hasattr(main, "_switch_page"):
            main._switch_page(6)
        self.status_label.setText(f"已把 {path.name} 送入批量处理（新增 {added} 个文件）。")

    def _open_upload_dir(self) -> None:
        if self._store is None:
            return
        try:
            open_in_explorer(self._store.uploads_dir)
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"打开上传目录失败：{exc}")

    # ---------- 清理 ----------
    def shutdown(self) -> None:
        self._timer.stop()
        worker = self._worker
        if worker is not None and worker.isRunning():
            if self._cancel_event is not None:
                self._cancel_event.set()
            if not worker.wait(8000):
                worker.terminate()
                worker.wait(1000)
        self._worker = None
        self._processing = False
        if self._server is not None:
            self._server.stop()
            self._server = None