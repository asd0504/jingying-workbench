"""对话助手页：本地 Ollama 与在线 OpenAI 兼容 API 双模式，带快捷指令、会话历史、模型下拉联动与非阻塞错误提示条。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from app.engines import chat, deploy
from app.engines.common import CancelledError
from app.ui.pages.shared import BaseTaskPage, MainCard, header_block, section_label


class ChatPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.provider = "local"
        self.history: list[dict] = []
        self._ollama_state: dict = {}
        self._last_action = "send"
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
        self.model_combo.setToolTip("本地模式从已安装 Ollama 模型中选择，也可手动填写（如 qwen3:4b）；在线模式填服务商模型名")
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
        self._set_status("本地模式：安装并启动 Ollama 后可直接对话；在线模式请在「API 与 MCP」配置 Key。")

    # ---------------- 提示条 ----------------
    def _set_banner(self, message: str, *, show_retry: bool = False) -> None:
        self.error_label.setText(message or "")
        self.retry_btn.setVisible(bool(show_retry))
        self.error_banner.setVisible(bool(message))

    def _hide_banner(self) -> None:
        self._set_banner("")

    # ---------------- 辅助 ----------------
    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.input_edit and event.type() == event.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self._on_send()
                return True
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
        self._hide_banner()
        self._set_status("对话已清空。")

    def _on_refresh_models(self) -> None:
        if self._busy:
            return
        provider = self.provider
        base = self.base_edit.text().strip()
        model = self.model_combo.currentText().strip()
        self._last_action = "models"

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
                # 刷新下拉为已安装模型，避免继续用不存在的模型
                self.model_combo.blockSignals(True)
                self.model_combo.clear()
                for m in models:
                    self.model_combo.addItem(m)
                self.model_combo.setEditText(models[0])
                self.model_combo.blockSignals(False)
                return

        self._hide_banner()
        self._save_current()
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
        # 覆盖基类：不弹阻塞 QMessageBox，改用页面内提示条
        self._set_busy(False)
        self._pending_success = None
        if self._last_action == "send" and self.history and self.history[-1].get("role") == "user":
            # 保留用户消息在输入区上方，移除“正在思考”占位显示
            self._render()
        msg = str(message or "")
        if "取消" in msg:
            self._set_banner("请求已取消。", show_retry=True)
            self._set_status("已取消。")
            return
        if self.provider == "local":
            low = msg.lower()
            if any(k in low for k in ("10061", "connection", "connect", "refused", "无法连接", "timed out", "超时")):
                hint = (
                    "无法连接本地 Ollama 服务（服务可能未启动或被拒绝连接）。"
                    "请到「模型部署」页检查 Ollama 状态并点击「启动服务」，或改用在线 API。"
                )
            elif any(k in low for k in ("404", "not found", "model", "模型")) and ("not found" in low or "未找到" in low or "does not exist" in low or "try pulling" in low):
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
        # 若上次发送已把用户消息放进历史且输入框为空，取回再发一次
        if not self.input_edit.toPlainText().strip() and self.history and self.history[-1].get("role") == "user":
            text = str(self.history.pop().get("content", ""))
            self._render()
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


__all__ = ["ChatPage"]
