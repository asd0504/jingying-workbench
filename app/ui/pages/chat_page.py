"""对话助手页：本地 Ollama 与在线 OpenAI 兼容 API 双模式；会话持久化、长对话剧情摘要、长期记忆库与长剧情上下文拼装。

v0.17.0：聊天区参考豆包——消息气泡、助手 Markdown、复制按钮、空状态快捷卡片、
底部圆角输入区（Enter 发送 / Shift+Enter 换行，Ctrl+Enter 可改键快捷键保留），
以及右上角「设置/记忆」折叠面板。
"""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.engines import chat, chat_memory, content_safety, deploy, file_reader
from app.engines.common import CancelledError
from app.ui.pages.shared import BaseTaskPage, MainCard
from app.ui.theme import current_palette


class _TitleSignals(QObject):
    """后台会话标题生成完成信号（避免占用对话 Worker 的 busy 状态）。"""

    done = Signal(str, object)


class MessageText(QTextBrowser):
    """消息正文控件：助手消息支持 Markdown，用户消息按纯文本自动贴合宽度；高度随内容自适应。"""

    def __init__(self, *, markdown: bool, parent=None) -> None:
        super().__init__(parent)
        self._markdown = markdown
        self._user_mode = not markdown
        self._max_width = 640
        self._syncing = False
        self.setObjectName("chatMessageText")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setReadOnly(True)
        self.setOpenExternalLinks(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QTextBrowser#chatMessageText { background: transparent; border: none; }")
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(self._sync_height)
        self.apply_theme_palette()

    def set_content(self, text: str, *, max_width: int | None = None) -> None:
        if max_width is not None:
            self._max_width = max(160, int(max_width))
        if self._markdown:
            self.setMarkdown(self._prepare_markdown(text))
        else:
            self.setPlainText(text)
        self._sync_height()

    @staticmethod
    def _prepare_markdown(text: str) -> str:
        """保留单换行：CommonMark 会把普通换行折叠成空格，这里为普通行补两个空格强制换行。"""
        lines = str(text or "").split("\n")
        out: list[str] = []
        in_code = False
        for line in lines:
            if line.lstrip().startswith("```"):
                in_code = not in_code
                out.append(line)
                continue
            if in_code or not line.strip() or "|" in line:
                out.append(line)
                continue
            out.append(line + "  ")
        return "\n".join(out)

    def set_max_width(self, width: int) -> None:
        self._max_width = max(160, int(width))
        if self._user_mode:
            self._sync_height()

    def apply_theme_palette(self, pal: dict | None = None) -> None:
        colors = pal or current_palette()
        p = self.palette()
        text = QColor(colors.get("text", "#1f2937"))
        p.setColor(QPalette.ColorRole.Text, text)
        p.setColor(QPalette.ColorRole.WindowText, text)
        p.setColor(QPalette.ColorRole.Link, QColor(colors.get("primary", "#2563eb")))
        p.setColor(QPalette.ColorRole.Base, QColor(0, 0, 0, 0))
        p.setColor(QPalette.ColorRole.Window, QColor(0, 0, 0, 0))
        self.setPalette(p)
        self.viewport().setPalette(p)

    def _sync_height(self) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            doc = self.document()
            if self._user_mode:
                doc.setTextWidth(-1)
                ideal = float(doc.idealWidth())
                target = max(36.0, min(float(self._max_width), ideal + 2.0))
                self.setFixedWidth(int(target))
                doc.setTextWidth(target)
                self.setFixedHeight(max(18, int(doc.size().height()) + 2))
            else:
                width = self.viewport().width()
                if width <= 0:
                    width = self.width()
                if width <= 0:
                    width = min(self._max_width, 560)
                doc.setTextWidth(width)
                self.setFixedHeight(max(18, int(doc.size().height()) + 2))
        finally:
            self._syncing = False

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not self._user_mode:
            self._sync_height()


class ChatBubble(QWidget):
    """单条聊天气泡：用户右对齐、助手左对齐带头像；支持复制、编辑、重新生成、删除。"""

    def __init__(self, role: str, content: str, *, thinking: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.role = "user" if role == "user" else "assistant"
        self.content = str(content or "")
        self.thinking = bool(thinking) and self.role == "assistant"
        self.streaming = False
        self.message_index = -1
        self._max_width = 700
        self._text_max_width = 640
        self._on_edit = None
        self._on_regenerate = None
        self._on_delete = None
        self.text: MessageText | None = None
        self.copy_btn: QPushButton | None = None
        self.edit_btn: QPushButton | None = None
        self.regenerate_btn: QPushButton | None = None
        self.delete_btn: QPushButton | None = None
        self.action_bar: QWidget | None = None

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        if self.role == "user":
            wrap = QWidget(self)
            wrap.setObjectName("chatUserWrap")
            wl = QVBoxLayout(wrap)
            wl.setContentsMargins(0, 0, 0, 0)
            wl.setSpacing(3)
            frame = QFrame(wrap)
            frame.setObjectName("chatUserBubble")
            frame.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            lay = QVBoxLayout(frame)
            lay.setContentsMargins(12, 9, 12, 9)
            lay.setSpacing(0)
            self.text = MessageText(markdown=False, parent=frame)
            self.text.set_content(self.content, max_width=max(120, self._max_width - 26))
            lay.addWidget(self.text)
            wl.addWidget(frame, 0, Qt.AlignmentFlag.AlignRight)
            self.action_bar = QWidget(wrap)
            ab = QHBoxLayout(self.action_bar)
            ab.setContentsMargins(0, 0, 0, 0)
            ab.setSpacing(2)
            ab.addStretch(1)
            self.copy_btn = self._action_button("复制", self._copy_content, ab)
            self.edit_btn = self._action_button("编辑", self._emit_edit, ab)
            self.delete_btn = self._action_button("删除", self._emit_delete, ab)
            wl.addWidget(self.action_bar, 0, Qt.AlignmentFlag.AlignRight)
            self._frame = frame
            self._wrap = wrap
            outer.addStretch(1)
            outer.addWidget(wrap, 0)
            return

        avatar = QLabel("净", self)
        avatar.setObjectName("chatAvatar")
        avatar.setFixedSize(28, 28)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        outer.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)

        wrap = QWidget(self)
        wrap.setObjectName("chatAssistantWrap")
        wrap.setMaximumWidth(self._max_width)
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(3)
        sender = QLabel("净影助手", wrap)
        sender.setObjectName("chatSender")
        wl.addWidget(sender)
        frame = QFrame(wrap)
        frame.setObjectName("chatAssistantBubble")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(0)
        self.text = MessageText(markdown=True, parent=frame)
        self.text.set_content("正在思考…" if self.thinking else self.content, max_width=self._max_width)
        fl.addWidget(self.text)
        wl.addWidget(frame)
        self._frame = frame
        self.action_bar = QWidget(wrap)
        ab = QHBoxLayout(self.action_bar)
        ab.setContentsMargins(0, 0, 0, 0)
        ab.setSpacing(2)
        self.copy_btn = self._action_button("复制", self._copy_content, ab)
        self.regenerate_btn = self._action_button("重新生成", self._emit_regenerate, ab)
        self.delete_btn = self._action_button("删除", self._emit_delete, ab)
        ab.addStretch(1)
        wl.addWidget(self.action_bar)
        self._wrap = wrap
        outer.addWidget(wrap, 1)
        self._update_action_visibility()

    def _action_button(self, text: str, slot, layout: QHBoxLayout) -> QPushButton:
        btn = QPushButton(text, self.action_bar)
        btn.setObjectName("chatActionBtn")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(slot)
        layout.addWidget(btn)
        return btn

    def set_action_callbacks(self, on_edit=None, on_regenerate=None, on_delete=None) -> None:
        self._on_edit = on_edit
        self._on_regenerate = on_regenerate
        self._on_delete = on_delete

    def _emit_edit(self) -> None:
        if callable(self._on_edit):
            self._on_edit(self.message_index)

    def _emit_regenerate(self) -> None:
        if callable(self._on_regenerate):
            self._on_regenerate(self.message_index)

    def _emit_delete(self) -> None:
        if callable(self._on_delete):
            self._on_delete(self.message_index)

    def _update_action_visibility(self) -> None:
        if self.action_bar is not None:
            self.action_bar.setVisible(not self.thinking and not self.streaming)

    def set_content(self, content: str, *, thinking: bool | None = None, streaming: bool | None = None) -> None:
        if thinking is not None:
            self.thinking = bool(thinking) and self.role == "assistant"
        if streaming is not None:
            self.streaming = bool(streaming)
        self.content = str(content or "")
        if self.text is not None:
            if self.role == "assistant" and self.thinking:
                shown = self.content or "正在思考…"
            else:
                shown = self.content
            self.text.set_content(shown, max_width=self._text_max_width)
        self._update_action_visibility()

    def set_max_width(self, width: int) -> None:
        outer_max = max(320, int(width))
        if self.role == "user":
            # 用户气泡右对齐，最宽约占内容区的 72%，短消息贴合文字宽度
            self._max_width = max(260, int(outer_max * 0.72))
            self._wrap.setMaximumWidth(self._max_width)
            self._frame.setMaximumWidth(self._max_width)
            self._text_max_width = max(120, self._max_width - 26)
            if self.text is not None:
                self.text.set_max_width(self._text_max_width)
        else:
            # 助手正文左对齐，铺满内容区（头像右侧全部可用宽度）
            self._max_width = outer_max
            self._wrap.setMaximumWidth(outer_max)
            self._text_max_width = outer_max
            if self.text is not None:
                self.text.set_max_width(self._text_max_width)

    def _copy_content(self) -> None:
        QApplication.clipboard().setText(self.content)
        if self.copy_btn is not None:
            try:
                self.copy_btn.setText("已复制")
                QTimer.singleShot(1500, self._restore_copy_label)
            except RuntimeError:
                pass

    def _restore_copy_label(self) -> None:
        if self.copy_btn is not None:
            try:
                self.copy_btn.setText("复制")
            except RuntimeError:
                pass

    def refresh_theme(self) -> None:
        if self.text is not None:
            self.text.apply_theme_palette()


class ChatMessageList(QScrollArea):
    """可滚动消息列表：增量追加气泡、流式更新最后一条；兼容旧版 toPlainText()/clear() 访问方式。"""

    editRequested = Signal(int)
    regenerateRequested = Signal(int)
    deleteRequested = Signal(int)

    def __init__(self, quick_prompts, on_quick, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("chatMessageList")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setObjectName("chatMessageViewport")
        self._raw_messages: list[dict] = []
        self._thinking = False
        self._streaming = False
        self._streaming_text = ""
        self.message_widgets: list[ChatBubble] = []
        self._container = QWidget()
        self._container.setObjectName("chatMessageContainer")
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(16, 14, 16, 14)
        self._layout.setSpacing(12)
        self._empty, self.quick_buttons = self._build_empty(quick_prompts, on_quick)
        self._layout.addWidget(self._empty, 1)
        self._layout.addStretch(1)
        self.setWidget(self._container)

    def _build_empty(self, quick_prompts, on_quick) -> tuple[QWidget, list[QPushButton]]:
        box = QWidget()
        box.setObjectName("chatEmpty")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)
        lay.addStretch(1)
        title = QLabel("有什么可以帮你？", box)
        title.setObjectName("chatEmptyTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = QLabel("本地 Ollama / 在线 API · 支持长对话记忆与剧情摘要", box)
        sub.setObjectName("chatEmptySub")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(title, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(sub, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(10)
        card_wrap = QWidget(box)
        card_wrap.setMaximumWidth(600)
        grid = QGridLayout(card_wrap)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        quick_buttons: list[QPushButton] = []
        for i, (label, prompt) in enumerate(quick_prompts):
            btn = QPushButton(label, card_wrap)
            btn.setObjectName("chatQuickCard")
            btn.setToolTip(prompt)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumHeight(46)
            btn.clicked.connect(lambda checked=False, p=prompt: on_quick(p))
            grid.addWidget(btn, i // 2, i % 2)
            quick_buttons.append(btn)
        lay.addWidget(card_wrap, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)
        return box, quick_buttons

    def _max_bubble_width(self) -> int:
        vw = self.viewport().width()
        if vw <= 0:
            vw = 800
        # 扣掉消息列表左右 16px 内边距，作为整行内容区可用宽度
        return max(300, vw - 32)

    def _make_bubble(self, role: str, content: str, *, thinking: bool = False, index: int = -1) -> ChatBubble:
        bubble = ChatBubble(role, content, thinking=thinking, parent=self._container)
        bubble.set_action_callbacks(
            lambda i: self.editRequested.emit(int(i)),
            lambda i: self.regenerateRequested.emit(int(i)),
            lambda i: self.deleteRequested.emit(int(i)),
        )
        bubble.message_index = int(index)
        bubble.set_max_width(self._max_bubble_width())
        return bubble

    def _show_message_area(self, has_content: bool) -> None:
        if has_content:
            self._empty.setVisible(False)
            self._layout.setStretch(0, 0)
        else:
            self._empty.setVisible(True)
            self._layout.setStretch(0, 1)
        self._layout.setStretch(self._layout.count() - 1, 1 if has_content else 0)

    def _insert_bubble(self, bubble: ChatBubble) -> None:
        pos = self._layout.count() - 1
        self._layout.insertWidget(pos, bubble)
        self.message_widgets.append(bubble)

    def render_messages(self, history: list[dict], *, thinking: bool = False) -> None:
        for w in self.message_widgets:
            self._layout.removeWidget(w)
            w.deleteLater()
        self.message_widgets = []
        self._raw_messages = [
            {"role": "user" if m.get("role") == "user" else "assistant", "content": str(m.get("content", "") or "")}
            for m in (history or [])
        ]
        self._thinking = bool(thinking)
        self._streaming = False
        self._streaming_text = ""
        has_content = bool(self._raw_messages) or self._thinking
        self._show_message_area(has_content)
        if has_content:
            for i, item in enumerate(self._raw_messages):
                self._insert_bubble(self._make_bubble(item["role"], item["content"], index=i))
            if self._thinking:
                self._insert_bubble(
                    self._make_bubble("assistant", "正在思考…", thinking=True, index=len(self._raw_messages))
                )
        QTimer.singleShot(0, self.scroll_to_bottom)

    def append_message(self, role: str, content: str) -> ChatBubble:
        """增量追加一条已确定消息，不重建已有气泡。"""
        self._thinking = False
        self._streaming = False
        self._streaming_text = ""
        self._show_message_area(True)
        idx = len(self._raw_messages)
        self._raw_messages.append({"role": "user" if role == "user" else "assistant", "content": str(content or "")})
        bubble = self._make_bubble(role, str(content or ""), index=idx)
        self._insert_bubble(bubble)
        QTimer.singleShot(0, self.scroll_to_bottom)
        return bubble

    def begin_assistant_stream(self) -> ChatBubble:
        """新增一个流式助手占位气泡（尚未写入历史消息）。"""
        self._thinking = True
        self._streaming = True
        self._streaming_text = ""
        self._show_message_area(True)
        bubble = self._make_bubble("assistant", "正在思考…", thinking=True, index=len(self._raw_messages))
        bubble.streaming = True
        bubble._update_action_visibility()
        self._insert_bubble(bubble)
        QTimer.singleShot(0, self.scroll_to_bottom)
        return bubble

    def update_assistant_stream(self, text: str) -> None:
        if not self.message_widgets:
            return
        self._streaming_text = str(text or "")
        self._thinking = False
        bubble = self.message_widgets[-1]
        bubble.set_content(self._streaming_text, thinking=False, streaming=True)

    def finish_assistant_stream(self, content: str) -> ChatBubble:
        text = str(content or "")
        if self._streaming and self.message_widgets:
            bubble = self.message_widgets[-1]
            bubble.message_index = len(self._raw_messages)
            bubble.set_content(text, thinking=False, streaming=False)
        else:
            bubble = self._make_bubble("assistant", text, index=len(self._raw_messages))
            self._show_message_area(True)
            self._insert_bubble(bubble)
        self._raw_messages.append({"role": "assistant", "content": text})
        self._thinking = False
        self._streaming = False
        self._streaming_text = ""
        QTimer.singleShot(0, self.scroll_to_bottom)
        return bubble

    def remove_active_assistant(self) -> None:
        """移除尚未写入历史的流式占位/半成品气泡（失败或空取消时）。"""
        if not self._streaming:
            return
        if self.message_widgets:
            w = self.message_widgets.pop()
            self._layout.removeWidget(w)
            w.deleteLater()
        self._streaming = False
        self._thinking = False
        self._streaming_text = ""
        self._show_message_area(bool(self._raw_messages))

    def refresh_theme(self) -> None:
        for b in self.message_widgets:
            b.refresh_theme()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        mw = self._max_bubble_width()
        for b in self.message_widgets:
            b.set_max_width(mw)

    def scroll_to_bottom(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def toPlainText(self) -> str:
        parts: list[str] = []
        for item in self._raw_messages:
            who = "你" if item.get("role") == "user" else "助手"
            parts.append(f"{who}：\n{item.get('content', '')}")
        if self._streaming:
            parts.append(f"助手：\n{self._streaming_text or '正在思考…'}")
        elif self._thinking:
            parts.append("助手：\n正在思考…")
        return "\n\n".join(parts)

    def clear(self) -> None:
        self.render_messages([])


class ChatPage(BaseTaskPage):
    sessionsChanged = Signal()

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
        self._editing_index: int | None = None
        self._streaming_active = False
        self._streaming_parts: list[str] = []
        self._stream_timer = QTimer(self)
        self._stream_timer.setSingleShot(True)
        self._stream_timer.timeout.connect(self._flush_stream_ui)
        self._title_signals = _TitleSignals(self)
        self._title_signals.done.connect(self._on_title_generated)
        self._title_workers: set[str] = set()
        self._attachments: list[dict] = []
        self._build_ui()
        self._load_initial_session()
        self._sync_memory_controls()
        self._apply_provider("local")

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 14, 22, 12)
        outer.setSpacing(8)

        # 顶部精简栏：会话切换 / 新建对话 / 当前模型胶囊 / 记忆开关 / 设置折叠入口
        topbar = QFrame()
        topbar.setObjectName("chatTopBar")
        top = QHBoxLayout(topbar)
        top.setContentsMargins(4, 2, 4, 2)
        top.setSpacing(8)
        self.session_combo = QComboBox()
        self.session_combo.setMinimumWidth(150)
        self.session_combo.setMaximumWidth(300)
        self.session_combo.setToolTip("切换已保存的会话；关闭或重启后仍可继续上次对话")
        self.session_combo.activated.connect(self._on_session_activated)
        self.new_session_btn = QPushButton("新建对话")
        self.new_session_btn.setObjectName("toolBtn")
        self.new_session_btn.setToolTip("新建一个对话会话")
        self.new_session_btn.clicked.connect(self._on_new_session)
        top.addWidget(self.session_combo)
        top.addWidget(self.new_session_btn)
        top.addStretch(1)
        self.model_pill = QLabel("本地 · 未选择模型")
        self.model_pill.setObjectName("chatModelPill")
        self.model_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.model_pill)
        self.memory_toggle = QCheckBox("长期记忆")
        self.memory_toggle.setToolTip("启用后：把长期记忆库与当前会话的剧情摘要注入对话上下文")
        self.memory_toggle.toggled.connect(self._on_toggle_memory)
        top.addWidget(self.memory_toggle)
        self.mobile_access_btn = QPushButton("手机访问")
        self.mobile_access_btn.setObjectName("toolBtn")
        self.mobile_access_btn.setToolTip("启动局域网手机网页版语言助手，手机浏览器访问同一对话助手")
        self.mobile_access_btn.clicked.connect(self._open_mobile_access)
        top.addWidget(self.mobile_access_btn)
        self.settings_toggle_btn = QPushButton("设置/记忆")
        self.settings_toggle_btn.setObjectName("toolBtn")
        self.settings_toggle_btn.setCheckable(True)
        self.settings_toggle_btn.setToolTip("展开/收起模型、Base URL、会话管理与记忆设置")
        self.settings_toggle_btn.toggled.connect(self._on_toggle_settings_panel)
        top.addWidget(self.settings_toggle_btn)
        outer.addWidget(topbar)

        # 右上角「设置/记忆」折叠面板：保留原有全部配置与记忆控件
        self.settings_panel = QFrame()
        self.settings_panel.setObjectName("chatSettingsPanel")
        sp = QVBoxLayout(self.settings_panel)
        sp.setContentsMargins(12, 10, 12, 10)
        sp.setSpacing(8)

        provider_row = QHBoxLayout()
        provider_row.setSpacing(8)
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
        provider_row.addWidget(self.local_btn)
        provider_row.addWidget(self.online_btn)
        provider_row.addSpacing(8)
        provider_row.addWidget(QLabel("模型"))
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(220)
        self.model_combo.setToolTip("本地模式从已安装 Ollama 模型中选择，也可手动填写（如 qwen3:4b）；在线模式填服务商模型名")
        self.refresh_models_btn = QPushButton("刷新模型列表")
        self.refresh_models_btn.setObjectName("toolBtn")
        self.refresh_models_btn.clicked.connect(self._on_refresh_models)
        provider_row.addWidget(self.model_combo, 1)
        provider_row.addWidget(self.refresh_models_btn)
        sp.addLayout(provider_row)

        sess_row = QHBoxLayout()
        sess_row.setSpacing(6)
        sess_row.addWidget(QLabel("会话操作"))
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
        for w in (self.rename_session_btn, self.delete_session_btn, self.export_session_btn, self.memory_btn):
            sess_row.addWidget(w)
        sess_row.addStretch(1)
        sp.addLayout(sess_row)

        mem_row = QHBoxLayout()
        mem_row.setSpacing(8)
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
        mem_row.addWidget(self.summary_toggle)
        mem_row.addWidget(self.remember_btn)
        mem_row.addWidget(self.extract_btn)
        mem_row.addStretch(1)
        sp.addLayout(mem_row)

        self.memory_status_label = QLabel("")
        self.memory_status_label.setObjectName("hintLabel")
        self.memory_status_label.setWordWrap(True)
        sp.addWidget(self.memory_status_label)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        self.base_edit = QLineEdit()
        self.base_edit.setPlaceholderText("本地默认 http://127.0.0.1:11434/v1；在线填 https://…/v1")
        form.addRow("Base URL", self.base_edit)
        sp.addLayout(form)

        self.provider_status_label = QLabel("")
        self.provider_status_label.setObjectName("hintLabel")
        self.provider_status_label.setWordWrap(True)
        sp.addWidget(self.provider_status_label)

        # v0.18.0：生成参数（温度 / 最大回复长度 / 自定义系统提示词）与对话内容审查开关
        gen = chat.load_generation_settings()
        gen_form = QFormLayout()
        gen_form.setContentsMargins(0, 0, 0, 0)
        gen_form.setHorizontalSpacing(10)
        gen_form.setVerticalSpacing(6)
        self.temperature_spin = QDoubleSpinBox()
        self.temperature_spin.setRange(0.0, 2.0)
        self.temperature_spin.setSingleStep(0.1)
        self.temperature_spin.setDecimals(2)
        self.temperature_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.temperature_spin.setValue(float(gen.get("temperature", chat.DEFAULT_TEMPERATURE)))
        self.temperature_spin.setToolTip("越低越稳定保守，越高越发散；本地小模型推荐 0.2–0.7。")
        self.max_tokens_spin = QSpinBox()
        self.max_tokens_spin.setRange(128, 32768)
        self.max_tokens_spin.setSingleStep(256)
        self.max_tokens_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.max_tokens_spin.setValue(int(gen.get("max_tokens", chat.DEFAULT_MAX_TOKENS)))
        self.max_tokens_spin.setToolTip("单次回复的最大 token 数；设大一些可避免长回复被截断（会占用更多显存/上下文）。")
        self.system_prompt_edit = QPlainTextEdit()
        self.system_prompt_edit.setFixedHeight(72)
        self.system_prompt_edit.setPlaceholderText("留空则使用默认系统提示词（净影工作台助手）。")
        self.system_prompt_edit.setPlainText(str(gen.get("system_prompt") or chat.SYSTEM_PROMPT))
        gen_form.addRow("温度", self.temperature_spin)
        gen_form.addRow("最大回复", self.max_tokens_spin)
        gen_form.addRow("系统提示词", self.system_prompt_edit)
        sp.addLayout(gen_form)
        self.review_toggle = QCheckBox("启用对话内容审查（输入/输出关键词过滤）")
        self.review_toggle.setToolTip("开启后发送前检查输入、保存前检查助手回复；个人离线使用可关闭。")
        self.review_toggle.setChecked(bool(gen.get("review_enabled", True)))
        self.review_toggle.toggled.connect(lambda _: self._save_generation_settings())
        sp.addWidget(self.review_toggle)
        self.temperature_spin.editingFinished.connect(self._save_generation_settings)
        self.max_tokens_spin.editingFinished.connect(self._save_generation_settings)
        self.settings_panel.setVisible(False)
        outer.addWidget(self.settings_panel)

        # 对话区
        chat_card = MainCard()
        chat_card.body.setContentsMargins(10, 10, 10, 10)
        chat_card.body.setSpacing(8)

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

        self.display = ChatMessageList(chat.QUICK_PROMPTS, self._apply_quick, chat_card)
        self.display.editRequested.connect(self._on_edit_message)
        self.display.regenerateRequested.connect(self._on_regenerate_message)
        self.display.deleteRequested.connect(self._on_delete_message)
        self.quick_buttons = self.display.quick_buttons
        self.display.setMinimumHeight(220)
        chat_card.body.addWidget(self.display, 1)

        # 底部圆角输入区：多行输入 + 左下清空 + 右下发送
        composer = QFrame()
        composer.setObjectName("chatComposer")
        cl = QVBoxLayout(composer)
        cl.setContentsMargins(10, 8, 10, 8)
        cl.setSpacing(4)
        self.input_edit = QPlainTextEdit()
        self.input_edit.setObjectName("chatInput")
        self.input_edit.setPlaceholderText("输入消息，Enter 发送，Shift+Enter 换行…")
        self.input_edit.setFixedHeight(66)
        self.input_edit.installEventFilter(self)
        cl.addWidget(self.input_edit)
        # v0.19.0：本地文件附件（＋ 附件），把用户主动选择的文本/文档作为只读上下文随消息发送
        attach_row = QHBoxLayout()
        attach_row.setSpacing(8)
        self.attach_btn = QPushButton("＋ 附件")
        self.attach_btn.setObjectName("toolBtn")
        self.attach_btn.setToolTip("选择本地文件附加到本次消息（支持 txt/md/csv/json/代码/.docx/.xlsx）")
        self.attach_btn.clicked.connect(self._on_attach_files)
        self.attachment_label = QLabel("未附加文件")
        self.attachment_label.setObjectName("hintLabel")
        self.attachment_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.clear_attach_btn = QPushButton("清除附件")
        self.clear_attach_btn.setObjectName("toolBtn")
        self.clear_attach_btn.setToolTip("移除已附加的全部文件")
        self.clear_attach_btn.clicked.connect(self._on_clear_attachments)
        self.clear_attach_btn.setVisible(False)
        attach_row.addWidget(self.attach_btn)
        attach_row.addWidget(self.attachment_label, 1)
        attach_row.addWidget(self.clear_attach_btn)
        cl.addLayout(attach_row)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.clear_btn = QPushButton("清空对话")
        self.clear_btn.setObjectName("toolBtn")
        self.clear_btn.setToolTip("清空当前会话的全部消息（不影响长期记忆）")
        self.clear_btn.clicked.connect(self._on_clear)
        self.send_btn = QPushButton("发送")
        self.send_btn.setObjectName("chatSendBtn")
        self.send_btn.setFixedHeight(32)
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.setToolTip("发送输入框中的消息")
        self.send_btn.clicked.connect(self._on_send)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.send_btn)
        cl.addLayout(btn_row)
        chat_card.body.addWidget(composer)
        outer.addWidget(chat_card, 1)

        self.progress_bar = self.make_progress_bar()
        outer.addWidget(self.progress_bar)
        outer.addLayout(self.make_status_area())
        self.model_combo.editTextChanged.connect(self._update_model_pill)
        self._update_model_pill()
        self._set_status("本地模式：安装并启动 Ollama 后可直接对话；会话与长期记忆均保存在本机。")

    def _on_toggle_settings_panel(self, checked: bool) -> None:
        self.settings_panel.setVisible(bool(checked))
        self.settings_toggle_btn.setText("收起设置" if checked else "设置/记忆")

    def _update_model_pill(self, *_args) -> None:
        if not hasattr(self, "model_pill"):
            return
        model = self.model_combo.currentText().strip() or "未选择模型"
        mode = "本地" if self.provider == "local" else "在线"
        shown = model if len(model) <= 20 else model[:19] + "…"
        self.model_pill.setText(f"{mode} · {shown}")
        self.model_pill.setToolTip(f"{'本地 Ollama' if self.provider == 'local' else '在线 API'} 模型：{model}")

    def refresh_theme(self) -> None:
        self.display.refresh_theme()
        self._update_model_pill()

    # ---------------- 会话管理 ----------------
    def _load_initial_session(self) -> None:
        self._session = chat_memory.ensure_active_session()
        self._load_history_from_session()

    def start_home_session(self) -> None:
        """启动时回到豆包式对话首页：若上次会话已有消息则开一个空白新对话，旧会话保留下拉可切回。"""
        if self._busy:
            return
        try:
            if self._session and (self._session.get("messages") or []):
                self._on_new_session()
            else:
                self._refresh_sessions_combo(self._session.get("id") if self._session else None)
        except Exception:  # noqa: BLE001
            pass

    def _load_history_from_session(self) -> None:
        self._editing_index = None
        self._streaming_active = False
        self._streaming_parts = []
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
        try:
            self.sessionsChanged.emit()
        except Exception:  # noqa: BLE001
            pass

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
        # v0.17.0：输入框内 Enter 发送、Shift+Enter 换行；Ctrl/Alt/Meta 组合键
        # 继续交给主窗口 ShortcutManager（默认 Ctrl+Enter 发送可改键/可关闭）。
        if obj is self.input_edit and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            mods = event.modifiers()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if mods == Qt.KeyboardModifier.NoModifier:
                    self._on_send()
                    return True
                if mods == Qt.KeyboardModifier.ShiftModifier:
                    return False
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
            request_url = (self.base_edit.text().strip() or "未填写").rstrip("/") + "/chat/completions"
            self.provider_status_label.setText(
                f"在线模式与「API 与 MCP」共用同一配置：API Key {mask_api_key(get_api_key())}；"
                f"实际请求地址：{request_url}（Base URL 需以 /v1 结尾，缺省自动补全）。"
                "在本页修改 Base URL / 模型并发送后会同步保存到两处。"
            )
            self._hide_banner()
        self._update_model_pill()
        self._update_memory_status()
        self._set_status(f"已切换到 {chat.provider_info(self.provider)['name']}。")

    def _save_generation_settings(self, *args) -> None:
        if not hasattr(self, "temperature_spin"):
            return
        try:
            chat.save_generation_settings(
                temperature=float(self.temperature_spin.value()),
                max_tokens=int(self.max_tokens_spin.value()),
                system_prompt=self.system_prompt_edit.toPlainText().strip(),
                review_enabled=bool(self.review_toggle.isChecked()),
            )
        except Exception:  # noqa: BLE001
            pass

    def _save_current(self) -> None:
        try:
            chat.save_chat_settings(self.provider, self.base_edit.text().strip(), self.model_combo.currentText().strip())
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"配置未保存：{exc}")
        self._save_generation_settings()

    def _refresh_attachment_bar(self) -> None:
        ok = [a for a in self._attachments if a.get("ok")]
        if not self._attachments:
            self.attachment_label.setText("未附加文件")
            self.attachment_label.setToolTip("可点击左侧「＋ 附件」选择本地文件；文件内容只随下一条发送的消息提供给模型")
            self.attach_btn.setText("＋ 附件")
            self.clear_attach_btn.setVisible(False)
            return
        summary = file_reader.format_attachment_summary(self._attachments)
        self.attachment_label.setText("已附加：" + summary)
        self.attachment_label.setToolTip("已附加：" + summary + "\n文件内容会随下一条消息发送给模型；发送后自动清空附件列表。")
        self.attach_btn.setText(f"＋ 附件（{len(ok)}）")
        self.clear_attach_btn.setVisible(True)

    def _on_attach_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择要附加到对话的本地文件",
            "",
            "支持的文本与文档 (*.txt *.md *.csv *.tsv *.json *.log *.yaml *.yml *.xml *.html *.py *.js *.ts *.css *.java *.c *.cpp *.cs *.go *.rs *.sql *.ini *.toml *.docx *.xlsx);;所有文件 (*)",
        )
        if not paths:
            return
        failed: list[str] = []
        for p in paths:
            item = file_reader.read_attachment(p)
            if item.get("ok"):
                self._attachments.append(item)
            else:
                failed.append(f"{item.get('name', Path(p).name)}：{item.get('error', '读取失败')}")
        self._refresh_attachment_bar()
        if failed:
            self._set_status("部分文件未附加：" + "；".join(failed))
        elif self.provider == "online":
            self._set_status("已附加本地文件：在线模式下发送时会把文件文本发送给当前 API 服务商。")
        else:
            self._set_status("已附加本地文件：发送时会连同文件内容一并发给模型（仅本机 Ollama）。")

    def _on_clear_attachments(self) -> None:
        self._attachments.clear()
        self._refresh_attachment_bar()
        self._set_status("已清除附加文件。")

    def _apply_quick(self, prompt: str) -> None:
        self.input_edit.setPlainText(prompt)
        self.input_edit.setFocus()
        cur = self.input_edit.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.input_edit.setTextCursor(cur)

    def _scroll_display_to_bottom(self) -> None:
        self.display.scroll_to_bottom()

    def _render(self, thinking: bool = False) -> None:
        self.display.render_messages(self.history, thinking=thinking)
        # 布局完成后再次定位到最新消息，避免气泡高度计算后滚动条范围变化。
        QTimer.singleShot(0, self._scroll_display_to_bottom)
        # 给气泡高度重算留出余量，同时避免与界面测试的 50ms 轮询窗口撞车
        QTimer.singleShot(20, self._scroll_display_to_bottom)

    def _on_clear(self) -> None:
        if self._busy:
            return
        self._editing_index = None
        self._streaming_active = False
        self._streaming_parts = []
        self.history.clear()
        self.display.clear()
        self._attachments.clear()
        self._refresh_attachment_bar()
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
                self._update_model_pill()
                self._set_status(f"已获取 {len(models)} 个模型。")
            else:
                self._set_status("未获取到模型列表：请检查服务是否启动，或手动填写模型名。")

        self.start_job(job, done)

    # ---------------- 发送与流式生成 ----------------
    def _review_enabled(self) -> bool:
        try:
            return bool(self.review_toggle.isChecked())
        except Exception:  # noqa: BLE001
            return True

    def _review_text(self, text: str, phase: str) -> str | None:
        """返回拦截原因；通过或无审查时返回 None。"""
        if not self._review_enabled():
            return None
        try:
            res = content_safety.review_prompt(text)
        except Exception:  # noqa: BLE001
            return None
        if res.get("allowed", True):
            return None
        label = "消息" if phase == "input" else "回复"
        reason = str(res.get("reason") or "命中内容审查规则").replace("提示词命中内容审查规则：", "")
        return f"{label}未通过对话内容审查：{reason}"

    def _truncate_history(self, keep: int) -> None:
        keep = max(0, int(keep))
        self.history = self.history[:keep]
        if self._session:
            try:
                self._session = chat_memory.truncate_messages(self._session["id"], keep)
                self._refresh_sessions_combo(self._session.get("id"))
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"保存会话失败：{exc}")
        self._render()

    def _on_edit_message(self, index: int) -> None:
        if self._busy:
            return
        idx = int(index)
        if idx < 0 or idx >= len(self.history):
            return
        if self.history[idx].get("role") != "user":
            return
        self._editing_index = idx
        self.input_edit.setPlainText(str(self.history[idx].get("content") or ""))
        self.input_edit.setFocus()
        cur = self.input_edit.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.input_edit.setTextCursor(cur)
        self._hide_banner()
        self._set_status("正在编辑消息：发送后将替换该消息及之后的对话。")

    def _on_delete_message(self, index: int) -> None:
        if self._busy:
            return
        idx = int(index)
        if idx < 0 or idx >= len(self.history):
            return
        ans = QMessageBox.question(
            self, "删除消息",
            "确定删除这条消息吗？此操作不可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.history.pop(idx)
        if self._session:
            try:
                self._session = chat_memory.delete_message(self._session["id"], idx)
                self._refresh_sessions_combo(self._session.get("id"))
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"保存会话失败：{exc}")
        if self._editing_index is not None:
            if self._editing_index == idx:
                self._editing_index = None
            elif self._editing_index > idx:
                self._editing_index -= 1
        self._render()
        self._update_memory_status()
        self._set_status("已删除该消息。")

    def _on_regenerate_message(self, index: int) -> None:
        if self._busy:
            return
        idx = int(index)
        if idx < 0 or idx >= len(self.history) or self.history[idx].get("role") != "assistant":
            return
        u_idx = idx - 1
        while u_idx >= 0 and self.history[u_idx].get("role") != "user":
            u_idx -= 1
        if u_idx < 0:
            self._set_status("找不到对应的用户消息，无法重新生成。")
            return
        later = len(self.history) - 1 - idx
        if later > 0:
            ans = QMessageBox.question(
                self, "重新生成",
                f"重新生成将丢弃当前回复及之后的 {later} 条消息，是否继续？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        user_text = str(self.history[u_idx].get("content") or "")
        self._editing_index = None
        self._hide_banner()
        self._truncate_history(u_idx)
        self._start_send(user_text, clear_input=False)

    def _on_send(self) -> None:
        if self._busy:
            return
        text = self.input_edit.toPlainText().strip()
        has_attachments = any(a.get("ok") for a in self._attachments)
        if not text and not has_attachments:
            return
        if not text:
            text = "请阅读我附加的本地文件，并总结要点。"
        self._start_send(text, clear_input=True)

    def _start_send(self, text: str, *, clear_input: bool) -> None:
        text = str(text or "").strip()
        if not text or self._busy:
            return
        self._last_action = "send"
        self._job_kind = "send"
        provider = self.provider
        base = self.base_edit.text().strip()
        model = self.model_combo.currentText().strip() or chat.load_chat_settings(provider)["model"]

        if self._review_enabled():
            blocked = self._review_text(text, "input")
            if blocked:
                self._set_banner(blocked + "（可在右上角「设置/记忆」中关闭对话内容审查）", show_retry=False)
                self._set_status("对话未发送：消息未通过内容审查。")
                return
        review_on = self._review_enabled()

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

        # 编辑重发：输入审查与本地预检通过后才真正截断旧消息
        if self._editing_index is not None:
            idx = int(self._editing_index)
            self._editing_index = None
            if 0 <= idx <= len(self.history):
                self._truncate_history(idx)

        self._hide_banner()
        self._save_current()
        temperature = float(self.temperature_spin.value()) if hasattr(self, "temperature_spin") else chat.DEFAULT_TEMPERATURE
        max_tokens = int(self.max_tokens_spin.value()) if hasattr(self, "max_tokens_spin") else chat.DEFAULT_MAX_TOKENS
        system_prompt = (
            self.system_prompt_edit.toPlainText().strip()
            if hasattr(self, "system_prompt_edit") else ""
        ) or chat.SYSTEM_PROMPT
        # v0.19.0：附件内容作为只读资料拼入系统上下文；只随本条消息发送，不改写用户输入/历史文本
        pending_attachments = [a for a in self._attachments if a.get("ok")]
        if pending_attachments and provider == "online":
            ans = QMessageBox.question(
                self,
                "在线发送附件",
                "当前为在线 API 模式，附件文本会发送给你配置的 API 服务商。\n是否继续发送？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                self._set_status("已取消发送：未将附件内容发送到在线服务商。")
                return
        if pending_attachments:
            system_prompt = system_prompt + "\n\n" + file_reader.build_attachment_block(pending_attachments)
        # 关键：拼装上下文时使用「发送前的历史」+ 长期记忆 + 当前会话剧情摘要 + 最近 N 轮原文
        base_history = [dict(m) for m in self.history]
        self._memory_settings = chat_memory.load_memory_settings()
        messages = chat_memory.build_context_messages(
            base_history, text, session=self._session, settings=self._memory_settings, system_prompt=system_prompt
        )
        if pending_attachments:
            self._attachments.clear()
            self._refresh_attachment_bar()

        self.history.append({"role": "user", "content": text})
        try:
            self._session = chat_memory.append_message(self._session["id"], "user", text)
            self._refresh_sessions_combo(self._session["id"])
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"保存会话失败：{exc}")
        # 增量追加用户气泡与流式助手占位，不再重建全部历史气泡
        self.display.append_message("user", text)
        self._streaming_active = True
        self._streaming_parts = []
        self.display.begin_assistant_stream()
        if clear_input:
            self.input_edit.clear()
        sid = self._session["id"]

        def job(progress, cancel, emit):
            if provider == "local":
                progress(0, 0, "正在生成回复（本地模型首次加载可能需要 1–2 分钟，请稍候）…")
            else:
                progress(0, 0, "正在生成回复…")

            def on_delta(chunk: str) -> None:
                if chunk:
                    emit(chunk)

            reply = chat.send_chat_stream(
                provider,
                messages,
                base_url=base,
                model=model,
                api_key=getattr(self, "_inline_key", ""),
                timeout=300.0 if provider == "local" else 120.0,
                temperature=temperature,
                max_tokens=max_tokens,
                cancel_event=cancel,
                on_delta=on_delta,
            )
            return {"content": reply if isinstance(reply, str) else str(reply or ""), "stopped": bool(cancel.is_set())}

        def done(result) -> None:
            if isinstance(result, dict):
                content = str(result.get("content") or "")
                stopped = bool(result.get("stopped"))
            else:
                content = str(result or "")
                stopped = False
            self._stream_timer.stop()
            self._streaming_active = False
            self._streaming_parts = []
            if stopped and not content:
                self.display.remove_active_assistant()
                self._set_status("已停止生成。")
                return
            if not content:
                content = "（模型返回空内容）"
            blocked_note = self._review_text(content, "output") if review_on else None
            if blocked_note:
                content = "该回复未通过对话内容审查，已拦截。"
                self._set_banner(blocked_note + "（可在右上角「设置/记忆」中关闭对话内容审查）", show_retry=False)
            self.display.finish_assistant_stream(content)
            self.history.append({"role": "assistant", "content": content})
            try:
                self._session = chat_memory.append_message(sid, "assistant", content)
                self._refresh_sessions_combo(sid)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"保存会话失败：{exc}")
            self._update_memory_status()
            if blocked_note:
                self._set_status("回复被内容审查拦截。")
            elif stopped:
                self._set_status("已停止生成，已保留已生成的内容。")
            else:
                self._set_status("回复完成。")
            if not blocked_note:
                # 等当前 Worker 的 finished 信号处理完，再串行启动自动摘要/记忆提取
                QTimer.singleShot(0, self._after_reply)

        self.start_stream_job(job, done, self._on_stream_chunk)

    def _on_stream_chunk(self, delta: str) -> None:
        if not self._streaming_active:
            return
        if delta:
            self._streaming_parts.append(str(delta))
        if not self._stream_timer.isActive():
            self._stream_timer.start(33)

    def _flush_stream_ui(self) -> None:
        if not self._streaming_active:
            return
        text = "".join(self._streaming_parts)
        if not text:
            return
        self.display.update_assistant_stream(text)
        QTimer.singleShot(0, self._scroll_display_to_bottom)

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
        if self._needs_auto_title():
            self._start_title_job()
        self._continue_after_reply()

    def _needs_auto_title(self) -> bool:
        """首轮对话完成后，用当前模型生成标题（不截取第一条消息）；手动命名后不再覆盖。"""
        if not self._session:
            return False
        if self._session.get("title_locked"):
            return False
        if not chat_memory.is_auto_title(self._session.get("title", "")):
            return False
        msgs = self._session.get("messages") or []
        return any(m.get("role") == "assistant" for m in msgs)

    def _start_title_job(self) -> None:
        if not self._session:
            return
        sid = self._session["id"]
        if sid in self._title_workers:
            return
        provider = self.provider
        base = self.base_edit.text().strip()
        model = self.model_combo.currentText().strip()
        api_key = getattr(self, "_inline_key", "")
        self._title_workers.add(sid)
        signals = self._title_signals

        def worker() -> None:
            # 只捕获信号对象，不捕获 ChatPage，避免窗口销毁后线程仍持有已删除控件
            try:
                res = chat_memory.generate_session_title(
                    sid, provider, base_url=base, model=model, api_key=api_key, timeout=20.0,
                )
            except Exception:  # noqa: BLE001
                res = None
            try:
                signals.done.emit(sid, res)
            except RuntimeError:
                pass  # 窗口已销毁

        threading.Thread(target=worker, name=f"chat-title-{sid}", daemon=True).start()

    def _on_title_generated(self, sid: str, res) -> None:
        self._title_workers.discard(sid)
        if isinstance(res, dict) and self._session and self._session.get("id") == sid:
            self._session = res
            self._refresh_sessions_combo(sid)

    def _continue_after_reply(self) -> None:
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
        if kind == "title":
            # 标题生成失败不影响正文；保留默认占位标题并继续摘要/提取流程
            self._job_kind = "send"
            QTimer.singleShot(0, self._continue_after_reply)
            return
        if kind in ("summary", "extract"):
            label = "摘要整理" if kind == "summary" else "记忆提取"
            self._set_status(f"{label}失败：{msg}（不影响继续对话）")
            self._job_kind = "send"
            if kind == "summary":
                QTimer.singleShot(0, self._maybe_auto_extract)
            return
        self._job_kind = "send"
        had_stream = bool(self._streaming_active)
        if had_stream:
            self._stream_timer.stop()
            self._streaming_active = False
            self._streaming_parts = []
            self.display.remove_active_assistant()
        if not had_stream and self._last_action == "send" and self.history and self.history[-1].get("role") == "user":
            # 非流式遗留场景：保留用户消息，移除“正在思考”占位显示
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
            if "超时" in low or "timed out" in low or "timeout" in low:
                hint = (
                    "本地模型响应超时：首次加载大模型（如 qwen3:4b）可能超过 300 秒。"
                    "建议改用更小的 qwen2.5:3b，并在模型加载完成后重试。"
                )
            elif any(k in low for k in ("10061", "connection", "connect", "refused", "无法连接")):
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

    def _open_mobile_access(self) -> None:
        """打开「手机访问」面板（v0.20.0）：复用主窗口内常驻的手机网页版服务。"""
        parent = self.window()
        server = None
        getter = getattr(parent, "get_mobile_server", None)
        if callable(getter):
            try:
                server = getter()
            except Exception:  # noqa: BLE001
                server = None
        if server is None:
            from app.engines.mobile_server import MobileChatServer

            server = MobileChatServer()
            self._fallback_mobile_server = server
        try:
            from app.ui.mobile_access_dialog import MobileAccessDialog

            if getattr(self, "_mobile_dialog", None) is None:
                self._mobile_dialog = MobileAccessDialog(server, self)
            else:
                self._mobile_dialog.server = server
            self._mobile_dialog.refresh()
            self._mobile_dialog.show()
            self._mobile_dialog.raise_()
            self._mobile_dialog.activateWindow()
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"打开手机访问面板失败：{exc}")

    def on_external_sessions_changed(self, session_id: str = "") -> None:
        """手机端新增/修改/删除会话后的桌面端刷新（由主窗口在主线程调用）。"""
        if self._busy:
            return
        try:
            current_id = str((self._session or {}).get("id") or "")
            sessions = chat_memory.list_sessions()
            ids = {str(s.get("id") or "") for s in sessions}
            if session_id and session_id == current_id and session_id in ids:
                self._session = chat_memory.get_session(current_id)
                self._load_history_from_session()
                self._set_status("手机端已更新当前会话。")
                return
            if current_id and current_id not in ids:
                active = chat_memory.get_active_session_id()
                if active and self.switch_to_session(active):
                    return
            self._refresh_sessions_combo(current_id or None)
        except Exception:  # noqa: BLE001
            pass

    def on_page_shown(self) -> None:
        self.refresh_theme()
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
