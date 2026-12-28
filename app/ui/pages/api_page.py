"""API 与 MCP 页：配置 OpenAI 兼容接口、测试连接/对话，生成并自检 MCP 插件配置。"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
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

from app.engines.api_settings import (
    PROVIDER_PRESETS,
    chat_completion,
    clear_api_key,
    get_api_key,
    load_api_config,
    mask_api_key,
    mcp_server_config,
    save_api_config,
    save_api_key,
    test_connection,
)
from app.ui.pages.shared import BaseTaskPage, MainCard, header_block, section_label


class ApiPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._build_ui()
        self._refresh_config_state()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 12)
        outer.setSpacing(10)

        outer.addWidget(
            header_block(
                "API 与 MCP",
                "接入 OpenAI 兼容在线接口（Base URL / 模型 / API Key）；把工作台离线能力作为 MCP 插件提供给外部 AI 客户端。",
            )[0]
        )

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        wrap = QWidget()
        wrap.setObjectName("scrollBody")
        col = QVBoxLayout(wrap)
        col.setContentsMargins(0, 0, 6, 6)
        col.setSpacing(12)
        scroll.setWidget(wrap)
        outer.addWidget(scroll, 1)

        # ---------- API 接入 ----------
        api_card = MainCard()
        api_card.body.addWidget(section_label("接入 API · OpenAI 兼容接口"))
        self.provider_combo = QComboBox()
        self.provider_combo.addItem("自定义 / 手动填写")
        for name, _base, _model in PROVIDER_PRESETS:
            self.provider_combo.addItem(name)
        self.provider_combo.currentIndexChanged.connect(self._on_preset_changed)
        api_card.body.addWidget(self.provider_combo)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self.base_edit = QLineEdit()
        self.base_edit.setPlaceholderText("https://api.openai.com/v1（或火山方舟 / 通义 / DeepSeek / 本地 Ollama）")
        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("模型名或推理接入点 ID，例如 gpt-4o-mini / doubao-seed-1-6")
        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("粘贴 API Key（不写入配置文件，保存到 Windows 凭据管理器）")
        self.show_key_check = QCheckBox("显示")
        self.show_key_check.toggled.connect(self._toggle_key_visible)
        key_row.addWidget(self.key_edit, 1)
        key_row.addWidget(self.show_key_check)
        form.addRow("服务商预设", self.provider_combo)
        form.addRow("Base URL", self.base_edit)
        form.addRow("模型", self.model_edit)
        form.addRow("API Key", key_row)
        api_card.body.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.api_save_btn = QPushButton("保存配置")
        self.api_save_btn.setObjectName("primaryBtn")
        self.api_save_btn.clicked.connect(self._on_save_config)
        self.api_test_btn = QPushButton("测试连接")
        self.api_test_btn.setObjectName("secondaryBtn")
        self.api_test_btn.clicked.connect(self._on_test_connection)
        self.api_clear_btn = QPushButton("清除 Key")
        self.api_clear_btn.setObjectName("dangerBtn")
        self.api_clear_btn.clicked.connect(self._on_clear_key)
        btn_row.addWidget(self.api_save_btn)
        btn_row.addWidget(self.api_test_btn)
        btn_row.addWidget(self.api_clear_btn)
        btn_row.addStretch(1)
        api_card.body.addLayout(btn_row)

        self.api_status_label = QLabel("")
        self.api_status_label.setObjectName("infoLabel")
        self.api_status_label.setWordWrap(True)
        self.api_status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        api_card.body.addWidget(self.api_status_label)
        hint = QLabel("提示：API Key 只存在 Windows 凭据管理器（keyring），配置文件 %APPDATA%\\JingYing\\api_config.json 只保存 Base URL 与模型名；也可用环境变量 JINGYING_API_KEY 临时覆盖。")
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        api_card.body.addWidget(hint)
        col.addWidget(api_card)

        # ---------- API 对话测试 ----------
        chat_card = MainCard()
        chat_card.body.addWidget(section_label("API 对话测试"))
        self.chat_input = QPlainTextEdit()
        self.chat_input.setPlaceholderText("输入一段话，用已保存的 API 配置测试对话，例如：用一句话介绍净影工作台。")
        self.chat_input.setFixedHeight(74)
        chat_card.body.addWidget(self.chat_input)
        chat_row = QHBoxLayout()
        self.chat_btn = QPushButton("发送测试")
        self.chat_btn.setObjectName("secondaryBtn")
        self.chat_btn.clicked.connect(self._on_chat)
        chat_row.addWidget(self.chat_btn)
        chat_row.addStretch(1)
        chat_card.body.addLayout(chat_row)
        self.chat_output = QPlainTextEdit()
        self.chat_output.setReadOnly(True)
        self.chat_output.setPlaceholderText("模型回复会显示在这里")
        self.chat_output.setMinimumHeight(96)
        chat_card.body.addWidget(self.chat_output)
        col.addWidget(chat_card)

        # ---------- MCP 插件 ----------
        mcp_card = MainCard()
        mcp_card.body.addWidget(section_label("MCP 插件 · 把工作台暴露给外部 AI 客户端"))
        mcp_text = QLabel(
            "启动方式：python -m app.mcp_server（stdio 行分隔 JSON-RPC 2.0，无需网络）。\n"
            "已提供 8 个工具：watermark_image、watermark_video、quick_hd、convert_media、split_av、clean_document、api_chat、list_capabilities。\n"
            "把下面配置合并进 Claude Desktop / Cursor / Cherry Studio 等客户端的 mcpServers 即可使用。"
        )
        mcp_text.setObjectName("infoLabel")
        mcp_text.setWordWrap(True)
        mcp_card.body.addWidget(mcp_text)
        self.mcp_config_edit = QPlainTextEdit()
        self.mcp_config_edit.setReadOnly(True)
        self.mcp_config_edit.setMinimumHeight(148)
        self.mcp_config_edit.setMaximumHeight(190)
        self.mcp_config_edit.setPlainText(json.dumps(mcp_server_config(), ensure_ascii=False, indent=2))
        mcp_card.body.addWidget(self.mcp_config_edit)
        mcp_row = QHBoxLayout()
        mcp_row.setSpacing(8)
        self.mcp_copy_btn = QPushButton("复制配置")
        self.mcp_copy_btn.setObjectName("secondaryBtn")
        self.mcp_copy_btn.clicked.connect(self._on_copy_mcp)
        self.mcp_save_btn = QPushButton("另存 mcp.json")
        self.mcp_save_btn.setObjectName("secondaryBtn")
        self.mcp_save_btn.clicked.connect(self._on_save_mcp)
        self.mcp_selfcheck_btn = QPushButton("MCP 自检")
        self.mcp_selfcheck_btn.clicked.connect(self._on_mcp_selfcheck)
        mcp_row.addWidget(self.mcp_copy_btn)
        mcp_row.addWidget(self.mcp_save_btn)
        mcp_row.addWidget(self.mcp_selfcheck_btn)
        mcp_row.addStretch(1)
        mcp_card.body.addLayout(mcp_row)
        self.mcp_status_label = QLabel("")
        self.mcp_status_label.setObjectName("statusLabel")
        self.mcp_status_label.setWordWrap(True)
        mcp_card.body.addWidget(self.mcp_status_label)
        col.addWidget(mcp_card)
        col.addStretch(1)

        # ---------- 底部状态区（后台任务进度） ----------
        self.progress_bar = self.make_progress_bar()
        outer.addWidget(self.progress_bar)
        outer.addLayout(self.make_status_area())

    # ---------- 配置状态 ----------
    def _refresh_config_state(self) -> None:
        cfg = load_api_config()
        key = get_api_key()
        self.base_edit.setText(cfg["base_url"])
        self.model_edit.setText(cfg["model"])
        self.key_edit.clear()
        self.key_edit.setPlaceholderText("已保存：" + mask_api_key(key) if key else "粘贴 API Key（保存到 Windows 凭据管理器）")
        self.api_status_label.setText(f"当前 API Key：{mask_api_key(key)}")

    def _on_preset_changed(self, index: int) -> None:
        if index <= 0 or index > len(PROVIDER_PRESETS):
            return
        _name, base, model = PROVIDER_PRESETS[index - 1]
        self.base_edit.setText(base)
        self.model_edit.setText(model)

    def _toggle_key_visible(self, checked: bool) -> None:
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)

    def _current_key(self) -> str:
        return self.key_edit.text().strip() or get_api_key()

    def _on_save_config(self) -> None:
        cfg = {
            "base_url": self.base_edit.text().strip(),
            "model": self.model_edit.text().strip(),
        }
        if not cfg["base_url"] or not cfg["model"]:
            QMessageBox.information(self, "配置不完整", "请填写 Base URL 与模型名称。")
            return
        try:
            save_api_config(cfg)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        new_key = self.key_edit.text().strip()
        if new_key and not save_api_key(new_key):
            QMessageBox.warning(self, "Key 保存失败", "无法写入系统凭据管理器；可改用环境变量 JINGYING_API_KEY。")
        self._refresh_config_state()
        self.api_status_label.setText(f"配置已保存 · 当前 API Key：{mask_api_key(get_api_key())}")
        self._set_status("API 配置已保存。")

    def _on_clear_key(self) -> None:
        clear_api_key()
        self.show_key_check.setChecked(False)
        self._refresh_config_state()
        self.api_status_label.setText("API Key 已清除。")
        self._set_status("API Key 已清除。")

    def _on_test_connection(self) -> None:
        base = self.base_edit.text().strip()
        model = self.model_edit.text().strip()
        key = self._current_key()
        if not base or not model:
            QMessageBox.information(self, "配置不完整", "请先填写 Base URL 与模型名称。")
            return
        if not key:
            QMessageBox.information(self, "缺少 API Key", "请先粘贴 API Key 并点击「保存配置」。")
            return
        self.api_status_label.setText(f"正在测试连接 {base} · {model} …")

        def job(progress, cancel):
            return test_connection(base, key, model, timeout=30.0)

        def done(res: dict) -> None:
            msg = f"连接成功 · 模型回复：{res.get('reply') or '（空）'} · 延迟 {res.get('latency_ms', 0)} ms"
            self.api_status_label.setText(msg)
            self._set_status(msg)

        self.start_job(job, done)

    def _on_chat(self) -> None:
        prompt = self.chat_input.toPlainText().strip()
        if not prompt:
            QMessageBox.information(self, "请输入内容", "请先输入要发送的测试文本。")
            return
        base = self.base_edit.text().strip()
        model = self.model_edit.text().strip()
        key = self._current_key()
        if not base or not model or not key:
            QMessageBox.information(self, "配置不完整", "请先填写 Base URL、模型和 API Key 并保存配置。")
            return
        self.chat_btn.setEnabled(False)

        def job(progress, cancel):
            return chat_completion(base, key, model, prompt, timeout=90.0, max_tokens=512)

        def done(reply: str) -> None:
            self.chat_output.setPlainText(reply or "（模型返回空内容）")
            self.api_status_label.setText("API 对话成功。")
            self._set_status("API 对话成功。")

        self.start_job(job, done)

    def _set_busy(self, busy: bool) -> None:
        super()._set_busy(busy)
        for btn in (self.api_save_btn, self.api_test_btn, self.api_clear_btn, self.chat_btn):
            btn.setEnabled(not busy)

    def controls_for_busy(self) -> list:
        return []

    # ---------- MCP ----------
    def _on_copy_mcp(self) -> None:
        QApplication.clipboard().setText(self.mcp_config_edit.toPlainText())
        self.mcp_status_label.setText("MCP 配置已复制到剪贴板。")

    def _on_save_mcp(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "保存 MCP 配置", str(Path.home() / "mcp.json"), "JSON 文件 (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(self.mcp_config_edit.toPlainText(), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self.mcp_status_label.setText(f"已保存：{path}")

    def _on_mcp_selfcheck(self) -> None:
        try:
            from app.mcp_server import handle_message

            init = handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
            tools = handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            names = [t["name"] for t in tools["result"]["tools"]]
            server = init["result"]["serverInfo"]
            msg = f"MCP 自检通过：{server['name']} v{server['version']} · {len(names)} 个工具（{', '.join(names)}）"
        except Exception as exc:  # noqa: BLE001
            msg = f"MCP 自检失败：{exc}"
        self.mcp_status_label.setText(msg)
        self._set_status(msg)
        self.mcp_config_edit.setPlainText(json.dumps(mcp_server_config(), ensure_ascii=False, indent=2))