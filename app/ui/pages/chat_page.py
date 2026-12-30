"""对话助手页：本地 Ollama 与在线 OpenAI 兼容 API 双模式，带快捷指令与会话历史。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.engines import chat, deploy
from app.engines.common import CancelledError
from app.ui.pages.shared import BaseTaskPage, MainCard, header_block, section_label


class ChatPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.provider = "local"
        self.history: list[dict] = []
        self._build_ui()
        self._apply_provider("local")

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 14, 22, 12)
        outer.setSpacing(10)
        outer.addWidget(
            header_block(
                "对话助手",
                "本地 Ollama（离线、无需 Key）与在线 OpenAI 兼容 API 双模式；快捷指令可用来推荐模型、解释工作流或写提示词。",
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
        self.model_combo.setToolTip("本地模式填 Ollama 模型名（如 qwen3:4b）；在线模式填服务商模型名")
        self.refresh_models_btn = QPushButton("刷新模型列表")
        self.refresh_models_btn.setObjectName("toolBtn")
        self.refresh_models_btn.clicked.connect(self._on_refresh_models)
        top.addWidget(QLabel("模型"))
        top.addWidget(self.model_combo)
        top.addWidget(self.refresh_models_btn)
        cfg_card.body.addLayout(top)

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
        self._set_status("本地模式：安装并启动 Ollama 后可直接对话；在线模式请在「API 与 MCP」配置 Key。")

    # ---------------- 辅助 ----------------
    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.input_edit and event.type() == event.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self._on_send()
                return True
        return super().eventFilter(obj, event)

    def _apply_provider(self, provider: str) -> None:
        self.provider = chat.normalize_provider(provider)
        self.local_btn.blockSignals(True)
        self.online_btn.blockSignals(True)
        self.local_btn.setChecked(self.provider == "local")
        self.online_btn.setChecked(self.provider == "online")
        self.local_btn.blockSignals(False)
        self.online_btn.blockSignals(False)
        cfg = chat.load_chat_settings(self.provider)
        self.base_edit.setText(cfg["base_url"])
        self.model_combo.clear()
        self.model_combo.setEditText(cfg["model"])
        if self.provider == "local":
            st = chat.ollama_status(timeout=0.25)
            if st.get("running"):
                self.provider_status_label.setText(
                    f"本地 Ollama 运行中 · {len(st.get('models', []))} 个已安装模型；模型不会自动下载，请先在 Ollama 中拉取。"
                )
            elif st.get("installed"):
                self.provider_status_label.setText("已找到 Ollama 程序但服务未启动：请打开 Ollama 或运行 `ollama serve`。")
            else:
                self.provider_status_label.setText(
                    "未检测到 Ollama。可到「模型部署」页查看安装引导；也可直接在「在线 API」模式使用。"
                )
        else:
            from app.engines.api_settings import get_api_key, mask_api_key

            self.provider_status_label.setText(
                f"在线模式复用「API 与 MCP」的 Key：{mask_api_key(get_api_key())}；修改 Base URL / 模型只影响本页对话。"
            )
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

    def _render(self) -> None:
        lines: list[str] = []
        for item in self.history:
            who = "你" if item.get("role") == "user" else "助手"
            lines.append(f"{who}：\n{item.get('content', '')}")
        self.display.setPlainText("\n\n".join(lines))

    def _on_clear(self) -> None:
        if self._busy:
            return
        self.history.clear()
        self.display.clear()
        self._set_status("对话已清空。")

    def _on_refresh_models(self) -> None:
        if self._busy:
            return
        provider = self.provider
        base = self.base_edit.text().strip()
        model = self.model_combo.currentText().strip()

        def job(progress, cancel):
            progress(0, 0, "正在读取模型列表…")
            return chat.list_models(provider, base_url=base)

        def done(models):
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
        self._save_current()
        provider = self.provider
        base = self.base_edit.text().strip()
        model = self.model_combo.currentText().strip() or chat.load_chat_settings(provider)["model"]
        messages = chat.build_messages(self.history, text)
        self.history.append({"role": "user", "content": text})
        self._render()
        self.display.appendPlainText("\n\n助手：\n正在思考…")
        self.input_edit.clear()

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
            self.history.append({"role": "assistant", "content": reply or "（模型返回空内容）"})
            self._render()
            self._set_status("回复完成。")

        self.start_job(job, done)

    def _on_worker_failed(self, message: str) -> None:
        super()._on_worker_failed(message)
        if self.history and self.history[-1].get("role") == "user":
            # 保留用户消息，移除占位显示
            self._render()
        self._set_status(f"对话失败：{message}")

    def on_page_shown(self) -> None:
        if self.provider == "local":
            st = chat.ollama_status(timeout=0.25)
            if st.get("running"):
                self.provider_status_label.setText(
                    f"本地 Ollama 运行中 · {len(st.get('models', []))} 个已安装模型。"
                )


__all__ = ["ChatPage"]