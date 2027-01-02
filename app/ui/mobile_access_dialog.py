"""「手机访问」对话框：启动/停止局域网手机网页版语言助手。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.engines.mobile_server import MobileChatServer


class MobileAccessDialog(QDialog):
    """管理手机网页版服务的地址、端口、访问口令与启停。"""

    def __init__(self, server: MobileChatServer, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.server = server
        self.setWindowTitle("手机访问语言助手")
        self.setModal(False)
        self.setMinimumWidth(540)
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        title = QLabel("手机网页版语言助手")
        title.setObjectName("sectionTitle")
        lay.addWidget(title)

        intro = QLabel(
            "在手机浏览器打开下面的地址即可使用同一个对话助手：会话记录、长期记忆、模型与内容审查设置"
            "都和桌面端一致。手机与电脑需要连接同一个 Wi-Fi 或电脑热点。"
        )
        intro.setObjectName("hintLabel")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.status_label = QLabel("")
        self.status_label.setObjectName("hintLabel")
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)

        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)

        self.url_label = QLabel("")
        self.url_label.setWordWrap(True)
        self.url_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.url_label.setObjectName("mobileUrlLabel")
        form.addRow("访问地址", self.url_label)

        self.local_label = QLabel("")
        self.local_label.setObjectName("hintLabel")
        self.local_label.setWordWrap(True)
        form.addRow("本机测试", self.local_label)

        port_row = QHBoxLayout()
        port_row.setSpacing(8)
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(int(self.server.configured_port))
        self.port_spin.setToolTip("默认 8765；若提示端口被占用，可换成 8766–65535 的其他端口")
        port_row.addWidget(self.port_spin)
        self.copy_url_btn = QPushButton("复制访问地址")
        self.copy_url_btn.setObjectName("toolBtn")
        self.copy_url_btn.clicked.connect(self._copy_url)
        port_row.addWidget(self.copy_url_btn)
        port_row.addStretch(1)
        form.addRow("端口", port_row)

        token_row = QHBoxLayout()
        token_row.setSpacing(8)
        self.token_edit = QLineEdit()
        self.token_edit.setReadOnly(True)
        self.token_edit.setMaxLength(32)
        self.token_edit.setToolTip("手机首次打开页面时需要输入这串口令；可复制或重新生成")
        token_row.addWidget(self.token_edit, 1)
        self.copy_token_btn = QPushButton("复制口令")
        self.copy_token_btn.setObjectName("toolBtn")
        self.copy_token_btn.clicked.connect(self._copy_token)
        token_row.addWidget(self.copy_token_btn)
        self.regen_token_btn = QPushButton("重新生成")
        self.regen_token_btn.setObjectName("toolBtn")
        self.regen_token_btn.setToolTip("重新生成后，已登录的手机会被要求重新输入新口令")
        self.regen_token_btn.clicked.connect(self._regenerate_token)
        token_row.addWidget(self.regen_token_btn)
        form.addRow("访问口令", token_row)

        lay.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.start_stop_btn = QPushButton("启动服务")
        self.start_stop_btn.setObjectName("primaryBtn")
        self.start_stop_btn.clicked.connect(self._toggle_service)
        btn_row.addWidget(self.start_stop_btn)
        self.refresh_btn = QPushButton("刷新状态")
        self.refresh_btn.setObjectName("toolBtn")
        self.refresh_btn.clicked.connect(self.refresh)
        btn_row.addWidget(self.refresh_btn)
        btn_row.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("toolBtn")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        self.note_label = QLabel(
            "提示：首次启动时 Windows 防火墙可能弹窗，请选择「允许访问」（专用网络即可）。"
            "校园网若开启了设备隔离，手机可能无法访问电脑，可改用电脑热点或 Tailscale 组网。"
            "关闭工作台或点击「停止服务」后，手机将无法继续访问。"
        )
        self.note_label.setObjectName("hintLabel")
        self.note_label.setWordWrap(True)
        lay.addWidget(self.note_label)

    def refresh(self) -> None:
        info = self.server.info()
        running = bool(info.get("running"))
        urls = list(info.get("urls") or [])
        if running:
            self.status_label.setText(f"● 运行中 · 端口 {info.get('port')}")
            self.start_stop_btn.setText("停止服务")
            self.start_stop_btn.setObjectName("toolBtn")
            self.port_spin.setEnabled(False)
            if urls:
                self.url_label.setText("\n".join(urls))
                self.url_label.setStyleSheet("")
            else:
                self.url_label.setText("未检测到局域网地址：请确认电脑已连接 Wi-Fi 或开启热点。")
                self.url_label.setStyleSheet("color: #ffb3b3;")
            self.local_label.setText(str(info.get("local_url") or "—"))
            self.copy_url_btn.setEnabled(bool(urls))
        else:
            self.status_label.setText("○ 未启动")
            self.start_stop_btn.setText("启动服务")
            self.start_stop_btn.setObjectName("primaryBtn")
            self.port_spin.setEnabled(True)
            if not self.port_spin.hasFocus():
                self.port_spin.setValue(int(self.server.configured_port))
            self.url_label.setText("启动后在这里显示手机访问地址（例如 http://192.168.1.5:8765）")
            self.url_label.setStyleSheet("color: #8e9bb0;")
            self.local_label.setText("—")
            self.copy_url_btn.setEnabled(False)
        self.token_edit.setText(str(info.get("token") or self.server.token))
        self.start_stop_btn.style().unpolish(self.start_stop_btn)
        self.start_stop_btn.style().polish(self.start_stop_btn)
        self._restart_note(urls if running else [])

    def _restart_note(self, urls: list[str]) -> None:
        # 有多个网卡时提示用哪个地址；保持说明简洁
        if len(urls) > 1:
            self.status_label.setText(self.status_label.text() + f" · 检测到 {len(urls)} 个局域网地址，优先用第一个")

    def _toggle_service(self) -> None:
        if self.server.is_running:
            self.server.stop()
            self.refresh()
            return
        port = int(self.port_spin.value())
        try:
            info = self.server.start(port)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "手机访问启动失败", str(exc))
            self.refresh()
            return
        self.refresh()
        if not info.get("urls"):
            QMessageBox.information(
                self,
                "未检测到局域网地址",
                "服务已启动，但没有检测到局域网 IPv4 地址。\n"
                "请确认电脑已连接 Wi-Fi 或已开启 Windows 移动热点，然后点击「刷新状态」。\n"
                f"本机测试地址：{info.get('local_url', '')}",
            )

    def _copy_url(self) -> None:
        info = self.server.info()
        urls = list(info.get("urls") or [])
        if not urls:
            QMessageBox.information(self, "没有可复制地址", "请先启动服务并确认已连接局域网。")
            return
        QGuiApplication.clipboard().setText(urls[0])
        self.status_label.setText(self.status_label.text().split(" · 已复制")[0] + " · 已复制访问地址")

    def _copy_token(self) -> None:
        QGuiApplication.clipboard().setText(self.token_edit.text().strip())
        self.status_label.setText(self.status_label.text().split(" · 已复制")[0] + " · 已复制访问口令")

    def _regenerate_token(self) -> None:
        ans = QMessageBox.question(
            self,
            "重新生成访问口令",
            "重新生成后，已经登录的手机会被要求重新输入新口令。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            self.server.regenerate_token()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "重新生成失败", str(exc))
        self.refresh()
