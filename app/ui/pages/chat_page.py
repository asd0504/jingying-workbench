"""对话助手页：本地 Ollama 与在线 OpenAI 兼容 API 双模式；会话持久化、长对话剧情摘要、长期记忆库与长剧情上下文拼装。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from app.engines import chat, chat_memory, deploy
from app.engines.common import CancelledError
from app.ui.pages.shared import BaseTaskPage, MainCard, header_block, section_label


class ChatPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.provider = "local"
        self.history: list[dict] = []
        self._ollama_state: dict = {}
        self._last_action = "send"
        self._job_kind = "send"
        self._last_extract_len = 0
        self._session: dict = {}
        self._memory_settings: dict = chat_memory.load_memory_settings()
        self._build_ui()
        self._load_initial_session()
        self._sync_memory_controls()
        self._apply_provider("local")

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 14, 22, 12)
        outer.setSpacing(10)
        outer.addWidget(
            header_block(
                "对话助手",
                "本地 Ollama（离线、无需 Key）与在线 OpenAI 兼容 API 双模式；支持多会话保存、长对话剧情摘要与长期记忆，适合连续剧情与长任务。",
            )[0]
        )

        # 顶部配置卡
        cfg_card = MainCard()
        top = QHBoxLayout()
        top.setSpacing(8)
        self.local_btn = QPushButton("本地 Ollama")
        self.local_btn.setObjectName("modeBtn")
        self.local_btn.setCheckable(True)
        self.online_btn = QPushButton("在线 API")
        self.online_btn.setObjectName("modeBtn")
        self.online_btn.setCheckable(True)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(self.local_btn)
        self._mode_group.addButton(self.online_btn)
        self.local_btn.clicked.connect(lambda: self._apply_provider("local"))
        self.online_btn.clicked.connect(lambda: self._apply_provider("online"))
        top.addWidget(self.local_btn)
        top.addWidget(self.online_btn)
        top.addStretch(1)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(240)
        self.model_combo.setToolTip("本地模式从已安装 Ollama 模型中选择，也可手动填写（如 qwen3:4b）；在线模式填服务商模型名")
        self.refresh_models_btn = QPushButton("刷新模型列表")
        self.refresh_models_btn.setObjectName("toolBtn")
        self.refresh_models_btn.clicked.connect(self._on_refresh_models)
        top.addWidget(QLabel("模型"))
        top.addWidget(self.model_combo)
        top.addWidget(self.refresh_models_btn)
        cfg_card.body.addLayout(top)

        # 会话管理行
        sess_row = QHBoxLayout()
        sess_row.setSpacing(6)
        sess_row.addWidget(QLabel("会话"))
        self.session_combo = QComboBox()
        self.session_combo.setMinimumWidth(190)
        self.session_combo.setToolTip("切换已保存的会话；关闭或重启后仍可继续上次对话")
        self.session_combo.activated.connect(self._on_session_activated)
        self.new_session_btn = QPushButton("新建")
        self.new_session_btn.setObjectName("toolBtn")
        self.new_session_btn.clicked.connect(self._on_new_session)
        self.rename_session_btn = QPushButton("重命名")
        self.rename_session_btn.setObjectName("toolBtn")
        self.rename_session_btn.clicked.connect(self._on_rename_session)
        self.delete_session_btn = QPushButton("删除")
        self.delete_session_btn.setObjectName("toolBtn")
        self.delete_session_btn.clicked.connect(self._on_delete_session)
        self.export_session_btn = QPushButton("导出")
        self.export_session_btn.setObjectName("toolBtn")
        self.export_session_btn.setToolTip("导出当前会话为 Markdown（含剧情摘要与完整对话）")
        self.export_session_btn.clicked.connect(self._on_export_session)
        self.memory_btn = QPushButton("记忆管理")
        self.memory_btn.setObjectName("toolBtn")
        self.memory_btn.clicked.connect(self._open_memory_dialog)
        for w in (self.session_combo, self.new_session_btn, self.rename_session_btn, self.delete_session_btn, self.export_session_btn, self.memory_btn):
            sess_row.addWidget(w)
        sess_row.addStretch(1)
        cfg_card.body.addLayout(sess_row)

        # 记忆开关行
        mem_row = QHBoxLayout()
        mem_row.setSpacing(8)
        self.memory_toggle = QCheckBox("启用长期记忆")
        self.memory_toggle.setToolTip("启用后：把长期记忆库与当前会话的剧情摘要注入对话上下文")
        self.memory_toggle.toggled.connect(self._on_toggle_memory)
        self.summary_toggle = QCheckBox("长对话自动摘要")
        self.summary_toggle.setToolTip("对话超过保留轮数后，自动把较早内容压缩为「人物/关系/时间线/当前场景/伏笔」摘要")
        self.summary_toggle.toggled.connect(self._on_toggle_summary)
        self.remember_btn = QPushButton("记住此设定")
        self.remember_btn.setObjectName("toolBtn")
        self.remember_btn.setToolTip("把输入框选中文字、或最近一条消息写入长期记忆")
        self.remember_btn.clicked.connect(self._on_remember_current)
        self.extract_btn = QPushButton("从对话提取记忆")
        self.extract_btn.setObjectName("toolBtn")
        self.extract_btn.clicked.connect(self._on_extract_memories)
        mem_row.addWidget(self.memory_toggle)
        mem_row.addWidget(self.summary_toggle)
        mem_row.addWidget(self.remember_btn)
        mem_row.addWidget(self.extract_btn)
        mem_row.addStretch(1)
        cfg_card.body.addLayout(mem_row)

        self.memory_status_label = QLabel("")
        self.memory_status_label.setObjectName("hintLabel")
        self.memory_status_label.setWordWrap(True)
        cfg_card.body.addWidget(self.memory_status_label)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        self.base_edit = QLineEdit()
        self.base_edit.setPlaceholderText("本地默认 http://127.0.0.1:11434/v1；在线填 https://…/v1")
        form.addRow("Base URL", self.base_edit)
        cfg_card.body.addLayout(form)

        self.provider_status_label = QLabel("")
        self.provider_status_label.setObjectName("hintLabel")
        self.provider_status_label.setWordWrap(True)
        cfg_card.body.addWidget(self.provider_status_label)
        outer.addWidget(cfg_card)

        # 对话区
        chat_card = MainCard()
        chat_card.body.addWidget(section_label("对话"))

        # 非阻塞错误 / 状态提示条（取代弹窗）
        self.error_banner = QFrame()
        self.error_banner.setObjectName("errorBanner")
        self.error_banner.setStyleSheet(
            "QFrame#errorBanner { border: 1px solid #8a4a3a; border-radius: 8px; background-color: rgba(170, 70, 45, 0.16); }"
            "QLabel#errorBannerLabel { color: #f2c9b0; }"
        )
        banner_lay = QHBoxLayout(self.error_banner)
        banner_lay.setContentsMargins(10, 8, 10, 8)
        banner_lay.setSpacing(8)
        self.error_label = QLabel("")
        self.error_label.setObjectName("errorBannerLabel")
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.go_deploy_btn = QPushButton("去模型部署处理")
        self.go_deploy_btn.setObjectName("toolBtn")
        self.go_deploy_btn.clicked.connect(self._on_go_deploy)
        self.use_online_btn = QPushButton("改用在线 API")
        self.use_online_btn.setObjectName("toolBtn")
        self.use_online_btn.clicked.connect(lambda: self._apply_provider("online"))
        self.retry_btn = QPushButton("重试")
        self.retry_btn.setObjectName("toolBtn")
        self.retry_btn.clicked.connect(self._on_retry)
        banner_lay.addWidget(self.error_label, 1)
        banner_lay.addWidget(self.go_deploy_btn, 0, Qt.AlignmentFlag.AlignTop)
        banner_lay.addWidget(self.use_online_btn, 0, Qt.AlignmentFlag.AlignTop)
        banner_lay.addWidget(self.retry_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.error_banner.setVisible(False)
        chat_card.body.addWidget(self.error_banner)

        self.display = QPlainTextEdit()
        self.display.setReadOnly(True)
        self.display.setPlaceholderText("还没有对话。可以点击下方快捷指令，或输入你的问题。")
        self.display.setMinimumHeight(220)
        chat_card.body.addWidget(self.display, 1)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        self.quick_buttons: list[QPushButton] = []
        for label, prompt in chat.QUICK_PROMPTS:
            btn = QPushButton(label)
            btn.setObjectName("toolBtn")
            btn.setToolTip(prompt)
            btn.clicked.connect(lambda checked=False, p=prompt: self._apply_quick(p))
            quick_row.addWidget(btn)
            self.quick_buttons.append(btn)
        quick_row.addStretch(1)
        chat_card.body.addLayout(quick_row)

        self.input_edit = QPlainTextEdit()
        self.input_edit.setPlaceholderText("输入消息，Ctrl+Enter 发送…")
        self.input_edit.setFixedHeight(88)
        self.input_edit.installEventFilter(self)
        chat_card.body.addWidget(self.input_edit)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.send_btn = QPushButton("发送")
        self.send_btn.setObjectName("primaryBtn")
        self.send_btn.clicked.connect(self._on_send)
        self.clear_btn = QPushButton("清空对话")
        self.clear_btn.setObjectName("secondaryBtn")
        self.clear_btn.clicked.connect(self._on_clear)
        btn_row.addWidget(self.send_btn)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch(1)
        chat_card.body.addLayout(btn_row)
        outer.addWidget(chat_card, 1)

        self.progress_bar = self.make_progress_bar()
        outer.addWidget(self.progress_bar)
        outer.addLayout(self.make_status_area())
        self._set_status("本地模式：安装并启动 Ollama 后可直接对话；会话与长期记忆均保存在本机。")

    # ---------------- 会话管理 ----------------
    def _load_initial_session(self) -> None:
        self._session = chat_memory.ensure_active_session()
        self._load_history_from_session()

    def _load_history_from_session(self) -> None:
        self.history = [{"role": m["role"], "content": m["content"]} for m in (self._session.get("messages") or [])]
        self._refresh_sessions_combo(self._session.get("id"))
        self._render()
        self._update_memory_status()

    def _refresh_sessions_combo(self, select_id: str | None = None) -> None:
        sessions = chat_memory.list_sessions()
        target = select_id or self._session.get("id", "")
        self.session_combo.blockSignals(True)
        self.session_combo.clear()
        for s in sessions:
            self.session_combo.addItem(s.get("title") or "新对话", s["id"])
            idx = self.session_combo.count() - 1
            self.session_combo.setItemData(
                idx, f"{s['message_count']} 条消息 · 更新于 {s.get('updated_at', '')}", Qt.ItemDataRole.ToolTipRole
            )
        idx = self.session_combo.findData(target)
        if idx < 0 and self.session_combo.count() > 0:
            idx = 0
        if idx >= 0:
            self.session_combo.setCurrentIndex(idx)
        self.session_combo.blockSignals(False)

    def _on_session_activated(self, index: int) -> None:
        sid = self.session_combo.itemData(index)
        if not sid or sid == self._session.get("id"):
            return
        if self._busy:
            self._refresh_sessions_combo(self._session.get("id"))
            self._set_status("当前有任务进行中，完成或取消后再切换会话。")
            return
        try:
            chat_memory.set_active_session(sid)
            self._session = chat_memory.get_session(sid)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"切换会话失败：{exc}")
            return
        self._hide_banner()
        self._load_history_from_session()
        self._set_status(f"已切换到会话：{self._session.get('title', '新对话')}")

    def switch_to_session(self, session_id: str) -> bool:
        """按会话 id 切换（供测试/程序调用）；成功返回 True。"""
        if self._busy:
            return False
        if not chat_memory.set_active_session(session_id):
            return False
        self._session = chat_memory.get_session(session_id)
        self._hide_banner()
        self._load_history_from_session()
        return True

    def _on_new_session(self) -> None:
        if self._busy:
            return
        self._session = chat_memory.create_session("新对话")
        self._hide_banner()
        self._load_history_from_session()
        self._set_status("已新建会话。")

    def rename_current_session(self, title: str) -> bool:
        if self._busy or not self._session:
            return False
        try:
            self._session = chat_memory.rename_session(self._session["id"], title)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"重命名失败：{exc}")
            return False
        self._refresh_sessions_combo(self._session["id"])
        self._set_status(f"会话已重命名为：{self._session['title']}")
        return True

    def _on_rename_session(self) -> None:
        if self._busy:
            return
        title, ok = QInputDialog.getText(self, "重命名会话", "新的会话标题：", text=self._session.get("title", ""))
        if ok and title.strip():
            self.rename_current_session(title)

    def delete_current_session(self, confirm: bool = True) -> bool:
        if self._busy or not self._session:
            return False
        if confirm:
            ans = QMessageBox.question(
                self, "删除会话", f"确定删除会话「{self._session.get('title', '新对话')}」吗？该会话的完整对话与摘要将被删除。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False
        self._session = chat_memory.delete_session(self._session["id"])
        self._hide_banner()
        self._load_history_from_session()
        self._set_status("会话已删除。")
        return True

    def _on_delete_session(self) -> None:
        self.delete_current_session(confirm=True)

    def export_current_session(self, path: str) -> bool:
        if not self._session:
            return False
        try:
            text = chat_memory.export_session_markdown(self._session["id"])
            Path(path).write_text(text, encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"导出失败：{exc}")
            return False
        self._set_status(f"已导出会话到：{path}")
        return True

    def _on_export_session(self) -> None:
        if not self._session:
            return
        default_name = "".join(ch for ch in (self._session.get("title") or "对话") if ch not in '\\/:*?"<>|')[:30] or "对话"
        path, _ = QFileDialog.getSaveFileName(self, "导出会话", default_name + ".md", "Markdown (*.md);;文本 (*.txt)")
        if path:
            self.export_current_session(path)

    # ---------------- 记忆开关与管理 ----------------
    def _sync_memory_controls(self) -> None:
        self._memory_settings = chat_memory.load_memory_settings()
        self.memory_toggle.blockSignals(True)
        self.summary_toggle.blockSignals(True)
        self.memory_toggle.setChecked(bool(self._memory_settings.get("memory_enabled", True)))
        self.summary_toggle.setChecked(bool(self._memory_settings.get("auto_summarize", True)))
        self.memory_toggle.blockSignals(False)
        self.summary_toggle.blockSignals(False)
        self._update_memory_status()

    def _update_memory_status(self) -> None:
        st = self._memory_settings or chat_memory.load_memory_settings()
        mems = chat_memory.list_memories()
        enabled = sum(1 for m in mems if m.get("enabled", True))
        msgs = len(self.history or [])
        summary = chat_memory.normalize_summary((self._session or {}).get("summary"))
        cursor = int(summary.get("cursor") or 0)
        self.memory_status_label.setText(
            f"长期记忆：{len(mems)} 条（启用 {enabled} 条） · 当前会话：{msgs} 条消息 · "
            f"摘要已覆盖 {cursor} 条较早消息（保留最近 {int(st.get('recent_rounds', 10))} 轮原文；原文完整保存在本机）"
        )

    def _on_toggle_memory(self, checked: bool) -> None:
        self._memory_settings = chat_memory.save_memory_settings(memory_enabled=bool(checked))
        self._update_memory_status()
        self._set_status("已启用长期记忆：后续对话会带上长期记忆与剧情摘要。" if checked else "已停用长期记忆：后续对话不再注入长期记忆与摘要。")

    def _on_toggle_summary(self, checked: bool) -> None:
        self._memory_settings = chat_memory.save_memory_settings(auto_summarize=bool(checked))
        self._update_memory_status()
        self._set_status("已开启长对话自动摘要。" if checked else "已关闭长对话自动摘要（已有摘要仍会保留，原文不删）。")

    def _open_memory_dialog(self) -> None:
        from app.ui.chat_memory_dialog import MemoryDialog

        dlg = MemoryDialog(self)
        dlg.exec()
        self._update_memory_status()

    def _on_remember_current(self) -> None:
        text = ""
        # 优先取输入框中选中的文字
        try:
            text = self.input_edit.textCursor().selectedText().replace("\u2029", "\n").strip()
        except Exception:  # noqa: BLE001
            text = ""
        if not text and self.history:
            text = str(self.history[-1].get("content") or "").strip()
        if not text:
            text = self.input_edit.toPlainText().strip()
        if not text:
            self._set_status("暂无可记住的内容：请先选中文字或发送一条消息。")
            return
        try:
            item = chat_memory.add_memory(
                text[:500], "plot",
                source_session_id=(self._session or {}).get("id", ""),
                source_message_index=max(0, len(self.history) - 1) if self.history else None,
            )
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"写入长期记忆失败：{exc}")
            return
        self._update_memory_status()
        self._set_status(f"已写入长期记忆（剧情）：{item['content'][:40]}{'…' if len(item['content']) > 40 else ''}")

    def _handle_memory_candidates(self, candidates: list[dict], *, confirm: bool = True) -> int:
        if not candidates:
            self._set_status("没有提取到新的长期记忆。")
            return 0
        if confirm:
            lines = "\n".join(
                f"· [{chat_memory.MEMORY_CATEGORIES.get(c.get('category', 'fact'), '事实')}] {c.get('content', '')}"
                for c in candidates[:8]
            )
            ans = QMessageBox.question(
                self, "写入长期记忆",
                f"从对话中提取到 {len(candidates)} 条候选记忆：\n\n{lines}\n\n是否写入长期记忆？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if ans != QMessageBox.StandardButton.Yes:
                self._set_status(f"已忽略 {len(candidates)} 条候选记忆（未写入）。")
                return 0
        before = {m["id"] for m in chat_memory.list_memories()}
        added_items = chat_memory.add_memories(candidates)
        new_count = len({m["id"] for m in added_items} - before)
        self._update_memory_status()
        if new_count <= 0:
            self._set_status("没有提取到新的长期记忆（候选均已存在）。")
            return 0
        self._set_status(f"已写入 {new_count} 条长期记忆。")
        return new_count

    def extract_memories_async(self, *, confirm: bool = True) -> bool:
        if self._busy:
            return False
        if self.provider == "local":
            st = chat.ollama_status(timeout=0.25)
            if not st.get("running") or not st.get("models"):
                self._set_status("提取记忆需要可用的本地模型：请先安装/启动 Ollama 并拉取模型，或切换到在线 API。")
                return False
        if not self.history:
            self._set_status("当前会话还没有对话内容可提取。")
            return False
        history = [dict(m) for m in self.history]
        provider = self.provider
        base = self.base_edit.text().strip()
        model = self.model_combo.currentText().strip()
        self._job_kind = "extract"

        def job(progress, cancel):
            progress(0, 0, "正在从对话中提取候选长期记忆…")
            return chat_memory.extract_memory_candidates(
                provider, history, base_url=base, model=model, api_key=getattr(self, "_inline_key", "")
            )

        def done(candidates):
            self._handle_memory_candidates(candidates, confirm=confirm)

        self.start_job(job, done)
        return True

    def _on_extract_memories(self) -> None:
        self.extract_memories_async(confirm=True)

    # ---------------- 提示条 ----------------
    def _set_banner(self, message: str, *, show_retry: bool = False) -> None:
        self.error_label.setText(message or "")
        self.retry_btn.setVisible(bool(show_retry))
        self.error_banner.setVisible(bool(message))

    def _hide_banner(self) -> None:
        self._set_banner("")

    # ---------------- 辅助 ----------------
    def eventFilter(self, obj, event):  # noqa: N802
        # v0.16.0：发送快捷键改由主窗口 ShortcutManager 统一处理（可自定义、可关闭）
        return super().eventFilter(obj, event)

    def _apply_provider(self, provider: str, preserve: bool = False) -> None:
        prev_base = self.base_edit.text().strip() if preserve else ""
        prev_model = self.model_combo.currentText().strip() if preserve else ""
        self.provider = chat.normalize_provider(provider)
        self.local_btn.blockSignals(True)
        self.online_btn.blockSignals(True)
        self.local_btn.setChecked(self.provider == "local")
        self.online_btn.setChecked(self.provider == "online")
        self.local_btn.blockSignals(False)
        self.online_btn.blockSignals(False)
        cfg = chat.load_chat_settings(self.provider)
        self.base_edit.setText(prev_base if (preserve and prev_base) else cfg["base_url"])
        model = prev_model if (preserve and prev_model) else cfg["model"]
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.setEditText(model)
        self.model_combo.blockSignals(False)

        if self.provider == "local":
            st = chat.ollama_status(timeout=0.25)
            self._ollama_state = st or {}
            models = [str(m) for m in (st.get("models") or []) if str(m).strip()]
            running = bool(st.get("running"))
            installed = bool(st.get("installed"))
            if running and models:
                # 模型下拉联动：只列出本机已安装的 Ollama 模型
                chosen = model if deploy.is_model_installed(model, models) else models[0]
                self.model_combo.blockSignals(True)
                self.model_combo.clear()
                for m in models:
                    self.model_combo.addItem(m)
                self.model_combo.setEditText(chosen)
                self.model_combo.blockSignals(False)
                state_label = st.get("state_label") or deploy.OLLAMA_STATE_LABELS.get("ready", "就绪")
                self.provider_status_label.setText(
                    f"本地 Ollama {state_label} · {len(models)} 个已安装模型：{'、'.join(models[:6])}。"
                )
                self._hide_banner()
            elif running:
                self.provider_status_label.setText(
                    "本地 Ollama 运行中（暂无模型）：请到「模型部署」拉取推荐模型（如 qwen3:4b），或改用在线 API。"
                )
                self._set_banner(
                    "Ollama 服务正在运行，但尚未拉取任何模型。请到「模型部署」页在「Ollama 本地模型」中选择并确认拉取，或改用在线 API。",
                    show_retry=False,
                )
            elif installed:
                self.provider_status_label.setText(
                    "已找到 Ollama 程序但服务未启动：请到「模型部署」点「启动服务」，或打开 Ollama 应用后点击「重试」。"
                )
                self._set_banner(
                    "已安装 Ollama，但本地服务没有运行（连接 127.0.0.1:11434 会被拒绝）。请到「模型部署」页点击「启动服务」，或手动打开 Ollama 应用。",
                    show_retry=True,
                )
            else:
                self.provider_status_label.setText(
                    "未检测到 Ollama。可到「模型部署」页查看安装步骤并拉取模型；也可直接在「在线 API」模式使用。"
                )
                self._set_banner(
                    "未检测到 Ollama。本地对话需要先在本机安装并启动 Ollama、再拉取对话模型；可到「模型部署」页按步骤处理，或改用在线 API。",
                    show_retry=True,
                )
        else:
            from app.engines.api_settings import get_api_key, mask_api_key

            self._ollama_state = {}
            self.provider_status_label.setText(
                f"在线模式复用「API 与 MCP」的 Key：{mask_api_key(get_api_key())}；修改 Base URL / 模型只影响本页对话。"
            )
            self._hide_banner()
        self._update_memory_status()
        self._set_status(f"已切换到 {chat.provider_info(self.provider)['name']}。")

    def _save_current(self) -> None:
        try:
            chat.save_chat_settings(self.provider, self.base_edit.text().strip(), self.model_combo.currentText().strip())
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"配置未保存：{exc}")

    def _apply_quick(self, prompt: str) -> None:
        self.input_edit.setPlainText(prompt)
        self.input_edit.setFocus()
        cur = self.input_edit.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.input_edit.setTextCursor(cur)

    def _scroll_display_to_bottom(self) -> None:
        bar = self.display.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _render(self) -> None:
        lines: list[str] = []
        for item in self.history:
            who = "你" if item.get("role") == "user" else "助手"
            lines.append(f"{who}：\n{item.get('content', '')}")
        self.display.setPlainText("\n\n".join(lines))
        # setPlainText 会把光标与滚动条重置到开头；渲染后统一定位到最新消息。
        cur = self.display.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.display.setTextCursor(cur)
        self._scroll_display_to_bottom()
        QTimer.singleShot(0, self._scroll_display_to_bottom)

    def _on_clear(self) -> None:
        if self._busy:
            return
        self.history.clear()
        self.display.clear()
        if self._session:
            try:
                self._session = chat_memory.clear_session_messages(self._session["id"])
            except Exception:  # noqa: BLE001
                pass
            self._refresh_sessions_combo(self._session.get("id"))
        self._hide_banner()
        self._update_memory_status()
        self._set_status("对话已清空。")

    def _on_refresh_models(self) -> None:
        if self._busy:
            return
        provider = self.provider
        base = self.base_edit.text().strip()
        model = self.model_combo.currentText().strip()
        self._last_action = "models"
        self._job_kind = "models"

        def job(progress, cancel):
            progress(0, 0, "正在读取模型列表…")
            return chat.list_models(provider, base_url=base)

        def done(models):
            self._hide_banner()
            if models:
                self.model_combo.blockSignals(True)
                self.model_combo.clear()
                for m in models:
                    self.model_combo.addItem(m)
                self.model_combo.setEditText(model if model else models[0])
                self.model_combo.blockSignals(False)
                self._set_status(f"已获取 {len(models)} 个模型。")
            else:
                self._set_status("未获取到模型列表：请检查服务是否启动，或手动填写模型名。")

        self.start_job(job, done)

    # ---------------- 发送 ----------------
    def _on_send(self) -> None:
        if self._busy:
            return
        text = self.input_edit.toPlainText().strip()
        if not text:
            return
        self._last_action = "send"
        self._job_kind = "send"
        provider = self.provider
        base = self.base_edit.text().strip()
        model = self.model_combo.currentText().strip() or chat.load_chat_settings(provider)["model"]

        if provider == "local":
            # 发送前快速探测：未安装/未启动/无模型时给出页面内指引，不弹阻塞对话框
            st = chat.ollama_status(timeout=0.25)
            self._ollama_state = st or {}
            models = [str(m) for m in (st.get("models") or []) if str(m).strip()]
            if not st.get("running"):
                what = "Ollama 服务未启动" if st.get("installed") else "未检测到 Ollama"
                msg = f"{what}：无法发送本地对话。请到「模型部署」页安装/启动 Ollama，或改用在线 API。"
                self._set_banner(msg, show_retry=True)
                self._set_status(f"对话未发送：{what}。")
                self.provider_status_label.setText(msg)
                return
            if not models:
                msg = "Ollama 运行中但尚未拉取任何模型：请到「模型部署」页拉取推荐模型（如 qwen3:4b），或改用在线 API。"
                self._set_banner(msg, show_retry=True)
                self._set_status("对话未发送：暂无已安装模型。")
                self.provider_status_label.setText(msg)
                return
            if model and not deploy.is_model_installed(model, models):
                msg = f"模型 {model} 尚未在本地安装：请到「模型部署」页拉取，或从右上角模型下拉框选择已安装模型（{'、'.join(models[:4])}）。"
                self._set_banner(msg, show_retry=False)
                self._set_status(f"对话未发送：模型 {model} 未安装。")
                self.model_combo.blockSignals(True)
                self.model_combo.clear()
                for m in models:
                    self.model_combo.addItem(m)
                self.model_combo.setEditText(models[0])
                self.model_combo.blockSignals(False)
                return

        self._hide_banner()
        self._save_current()
        # 关键：拼装上下文时使用「发送前的历史」+ 长期记忆 + 当前会话剧情摘要 + 最近 N 轮原文
        base_history = [dict(m) for m in self.history]
        self._memory_settings = chat_memory.load_memory_settings()
        messages = chat_memory.build_context_messages(
            base_history, text, session=self._session, settings=self._memory_settings
        )

        self.history.append({"role": "user", "content": text})
        try:
            self._session = chat_memory.append_message(self._session["id"], "user", text)
            self._refresh_sessions_combo(self._session["id"])
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"保存会话失败：{exc}")
        self._render()
        self.display.appendPlainText("\n\n助手：\n正在思考…")
        self._scroll_display_to_bottom()
        QTimer.singleShot(0, self._scroll_display_to_bottom)
        self.input_edit.clear()
        sid = self._session["id"]

        def job(progress, cancel):
            progress(0, 0, "正在请求模型…")
            reply = chat.send_chat(
                provider,
                messages,
                base_url=base,
                model=model,
                api_key=getattr(self, "_inline_key", ""),
            )
            if cancel.is_set():
                raise CancelledError("已取消")
            return reply

        def done(reply: str) -> None:
            content = reply or "（模型返回空内容）"
            self.history.append({"role": "assistant", "content": content})
            try:
                self._session = chat_memory.append_message(sid, "assistant", content)
                self._refresh_sessions_combo(sid)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"保存会话失败：{exc}")
            self._render()
            self._update_memory_status()
            self._set_status("回复完成。")
            # 等当前 Worker 的 finished 信号处理完，再串行启动自动摘要/记忆提取
            QTimer.singleShot(0, self._after_reply)

        self.start_job(job, done)

    def _after_reply(self) -> None:
        if not self._session:
            return
        try:
            self._session = chat_memory.get_session(self._session["id"])
        except Exception:  # noqa: BLE001
            return
        self._memory_settings = chat_memory.load_memory_settings()
        self._update_memory_status()
        if self._busy:
            return
        if chat_memory.needs_summary(self._session, self._memory_settings):
            self._run_auto_summary()
            return
        QTimer.singleShot(0, self._maybe_auto_extract)

    def _run_auto_summary(self) -> None:
        if self._busy or not self._session:
            return
        sid = self._session["id"]
        provider = self.provider
        base = self.base_edit.text().strip()
        model = self.model_combo.currentText().strip()
        self._job_kind = "summary"

        def job(progress, cancel):
            progress(0, 0, "长对话较长，正在整理剧情摘要（人物/关系/时间线/场景/伏笔）…")
            return chat_memory.summarize_session(
                sid, provider, base_url=base, model=model, api_key=getattr(self, "_inline_key", "")
            )

        def done(res):
            if isinstance(res, dict) and isinstance(res.get("session"), dict):
                self._session = res["session"]
            self._update_memory_status()
            if isinstance(res, dict) and not res.get("skipped"):
                self._set_status("已自动压缩较早对话为剧情摘要（原文仍完整保留在本地）。")
            QTimer.singleShot(0, self._maybe_auto_extract)

        self.start_job(job, done)

    def _maybe_auto_extract(self) -> None:
        if self._busy:
            return
        self._memory_settings = chat_memory.load_memory_settings()
        st = self._memory_settings
        if not (st.get("memory_enabled", True) and st.get("auto_extract", True)):
            return
        n = len(self.history)
        if n < 6 or n % 6 != 0:
            return
        if self._last_extract_len == n:
            return
        self._last_extract_len = n
        self.extract_memories_async(confirm=bool(st.get("auto_extract_confirm", True)))

    def _on_worker_failed(self, message: str) -> None:
        # 覆盖基类：不弹阻塞 QMessageBox，改用页面内提示条/状态栏
        kind = self._job_kind
        self._set_busy(False)
        self._pending_success = None
        msg = str(message or "")
        if kind in ("summary", "extract"):
            label = "摘要整理" if kind == "summary" else "记忆提取"
            self._set_status(f"{label}失败：{msg}（不影响继续对话）")
            self._job_kind = "send"
            if kind == "summary":
                QTimer.singleShot(0, self._maybe_auto_extract)
            return
        self._job_kind = "send"
        if self._last_action == "send" and self.history and self.history[-1].get("role") == "user":
            # 保留用户消息，移除“正在思考”占位显示
            self._render()
        if "取消" in msg:
            self._set_banner("请求已取消。", show_retry=True)
            self._set_status("已取消。")
            return
        if kind == "models":
            self._set_banner(f"刷新模型列表失败：{msg}。请检查服务状态后重试。", show_retry=True)
            self._set_status(f"刷新失败：{msg}")
            return
        if self.provider == "local":
            low = msg.lower()
            if any(k in low for k in ("10061", "connection", "connect", "refused", "无法连接", "timed out", "超时")):
                hint = (
                    "无法连接本地 Ollama 服务（服务可能未启动或被拒绝连接）。"
                    "请到「模型部署」页检查 Ollama 状态并点击「启动服务」，或改用在线 API。"
                )
            elif any(k in low for k in ("404", "not found", "model", "模型")) and (
                "not found" in low or "未找到" in low or "does not exist" in low or "try pulling" in low
            ):
                hint = f"本地 Ollama 没有找到所选模型：请到「模型部署」页拉取模型，或从模型下拉框选择已安装模型。（{msg}）"
            else:
                hint = f"本地对话失败：{msg}。可到「模型部署」页检查 Ollama 状态与模型列表，或改用在线 API。"
        else:
            hint = f"在线对话失败：{msg}。请到「API 与 MCP」检查 Key、Base URL 与模型名后重试。"
        self._set_banner(hint, show_retry=True)
        self._set_status(f"对话失败：{msg}")

    def _on_retry(self) -> None:
        if self._busy:
            return
        self._hide_banner()
        if self._last_action == "models":
            self._on_refresh_models()
            return
        # 若上次发送已把用户消息放进历史且输入框为空，取回再发一次（同时撤回已持久化的该条用户消息，避免重复）
        if not self.input_edit.toPlainText().strip() and self.history and self.history[-1].get("role") == "user":
            text = str(self.history.pop().get("content", ""))
            self._render()
            if self._session and (self._session.get("messages") or [])[-1:]:
                if self._session["messages"][-1].get("role") == "user":
                    try:
                        self._session = chat_memory.remove_last_message(self._session["id"], "user")
                        self._refresh_sessions_combo(self._session["id"])
                    except Exception:  # noqa: BLE001
                        pass
            self.input_edit.setPlainText(text)
        self._on_send()

    def _on_go_deploy(self) -> None:
        win = self.window()
        go = getattr(win, "go_to_page", None)
        if callable(go):
            try:
                ok = go("模型部署")
                if ok:
                    self._set_status("已切换到「模型部署」页。")
                    return
            except Exception:  # noqa: BLE001
                pass
        self._set_status("请点击左侧「模型部署」页完成 Ollama 安装、启动或模型拉取。")

    def on_page_shown(self) -> None:
        self._apply_provider(self.provider, preserve=True)
        # 重新载入会话列表与最近状态，确保其他入口修改长期记忆后界面同步
        if self._session:
            try:
                self._session = chat_memory.get_session(self._session["id"])
            except Exception:  # noqa: BLE001
                pass
            self._refresh_sessions_combo(self._session.get("id"))
            self._update_memory_status()
        self._scroll_display_to_bottom()
        QTimer.singleShot(0, self._scroll_display_to_bottom)


__all__ = ["ChatPage"]
