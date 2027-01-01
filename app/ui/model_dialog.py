"""统一「模型选择与下载」弹窗。

安装包不包含任何模型权重，启动也不自动下载。用户点击去水印 / 视频生成 / 文生图 /
AI 换装 等功能且所选模型未就绪时，弹出本对话框：展示体积、许可、显存档位与磁盘剩余
空间，用户点击「下载并使用」后才开始下载；已有多个可用模型时可直接选择，不强制下载。
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from app.engines.common import CancelledError
from app.engines.model_manager import (
    can_download_model,
    disk_free_bytes,
    download_model,
    format_gb,
    model_download_need,
    model_path,
    model_status,
    selected_model_key,
    set_selected_model,
)
from app.engines.model_security import accept_license, audit_model, format_audit_report
from app.runtime.gpu_profile import active_profile
from app.ui.worker import Worker


def _tier_rank(tier: str) -> int:
    return {"low": 0, "mid": 1, "high": 2}.get(str(tier or "low"), 0)


class ModelPickerDialog(QDialog):
    """模态模型选择/下载窗口；exec() 返回 Accepted 时 selected_key() 为选用模型。"""

    def __init__(self, parent=None, feature: str = "watermark", keys: list[str] | None = None) -> None:
        super().__init__(parent)
        from scripts.download_models import FEATURE_TITLES, feature_models, model_info

        self.feature = feature
        self._model_info = model_info
        self._keys = list(keys) if keys else feature_models(feature)
        if not self._keys:
            raise ValueError(f"功能 {feature} 没有可选模型")
        self._profile = active_profile()
        self._worker: Worker | None = None
        self._cancel_event: threading.Event | None = None
        self._downloading_key: str | None = None
        self._accepted_key: str = ""
        self.setWindowTitle(f"选择模型 · {FEATURE_TITLES.get(feature, feature)}")
        self.setMinimumWidth(560)
        self.setModal(True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        title = QLabel(f"{FEATURE_TITLES.get(feature, feature)} · 模型选择与下载")
        title.setObjectName("pageTitle")
        desc = QLabel(
            "本应用不随安装包分发模型，也不会自动下载。请选择用于本次处理的模型："
            "已就绪的模型可直接使用；未下载的模型会在你点击「下载并使用」后才开始下载并校验。"
        )
        desc.setObjectName("pageDesc")
        desc.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(desc)

        self.list_widget = QListWidget()
        self.list_widget.setMinimumHeight(122)
        lay.addWidget(self.list_widget)

        self.detail_label = QLabel("")
        self.detail_label.setObjectName("infoLabel")
        self.detail_label.setWordWrap(True)
        self.detail_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.detail_label)

        self.disk_label = QLabel("")
        self.disk_label.setObjectName("hintLabel")
        self.disk_label.setWordWrap(True)
        lay.addWidget(self.disk_label)

        self.license_check = QCheckBox("我已阅读模型许可证与安全审查结果，并同意许可条款后再下载")
        self.license_check.setChecked(False)
        self.license_check.toggled.connect(lambda _checked: self._refresh_detail())
        lay.addWidget(self.license_check)
        self._license_key = ""

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        lay.addWidget(self.progress_bar)

        self.status_label = QLabel("")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)

        row = QHBoxLayout()
        self.cancel_download_btn = QPushButton("取消下载")
        self.cancel_download_btn.setObjectName("dangerBtn")
        self.cancel_download_btn.setVisible(False)
        self.cancel_download_btn.clicked.connect(self._on_cancel_download)
        row.addWidget(self.cancel_download_btn)
        row.addStretch(1)
        self.use_btn = QPushButton("使用此模型")
        self.use_btn.setObjectName("primaryBtn")
        self.use_btn.clicked.connect(self._on_primary)
        self.close_btn = QPushButton("取消")
        self.close_btn.setObjectName("secondaryBtn")
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.close_btn)
        row.addWidget(self.use_btn)
        lay.addLayout(row)

        saved = selected_model_key(feature)
        self._fill_list(select_key=saved if saved in self._keys else self._keys[0])
        self.list_widget.currentItemChanged.connect(lambda *_: self._refresh_detail())
        self._refresh_detail()

    # ---------------- 列表与详情 ----------------
    def _fill_list(self, select_key: str = "") -> None:
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        select_row = 0
        for i, key in enumerate(self._keys):
            st = model_status(key, deep=False)
            info = self._model_info(key)
            if st["ok"]:
                mark = "✓ 已就绪"
            elif st["state"] == "corrupt":
                mark = "⚠ 文件不完整"
            else:
                mark = "未下载"
            text = f"{info['name']}　·　{mark}　·　{format_gb(st['size'])}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(info.get("note", ""))
            self.list_widget.addItem(item)
            if key == select_key:
                select_row = i
        self.list_widget.setCurrentRow(select_row)
        self.list_widget.blockSignals(False)

    def selected_key(self) -> str:
        item = self.list_widget.currentItem()
        if item is None:
            return ""
        return str(item.data(Qt.ItemDataRole.UserRole) or "")

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _refresh_detail(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        key = self.selected_key()
        if not key:
            self.use_btn.setEnabled(False)
            return
        info = self._model_info(key)
        st = model_status(key, deep=False)
        tier = self._profile.get("tier", "low")
        tier_label = self._profile.get("tier_label", "低档")
        ok_space, need, free = can_download_model(key)
        sec = audit_model(key, deep=False)
        if self._license_key != key:
            self._license_key = key
            self.license_check.blockSignals(True)
            self.license_check.setChecked(False)
            self.license_check.blockSignals(False)
        self.license_check.setVisible(not st["ok"])
        self.license_check.setText(
            f"我已阅读并同意《{info.get('license', '见源仓库')}》许可证，并已知悉该模型的安全审查结果"
        )
        lines = [
            f"名称：{info['name']}",
            f"用途与说明：{info.get('note', '')}",
            f"体积：{format_gb(st['size'])}（{st['file_count']} 个文件）　许可证：{info.get('license', '见源仓库')}",
            f"状态：{'已就绪，可直接使用' if st['ok'] else st.get('detail', '未下载')}",
            format_audit_report(sec),
            f"保存位置：{model_path(key)}",
        ]
        if _tier_rank(info.get("min_tier", "low")) > _tier_rank(tier):
            lines.append(
                f"显存提示：该模型建议「{info.get('min_tier')}」档，当前设备为 {self._profile.get('name', '未知显卡')} · {tier_label}；"
                "仍可下载，但可能因显存不足变慢或失败。"
            )
        self.detail_label.setText("\n".join(lines))
        if st["ok"]:
            self.disk_label.setText(f"模型已就绪（磁盘剩余 {format_gb(free) if free >= 0 else '未知'}）。")
            self.use_btn.setText("使用此模型")
            self.use_btn.setEnabled(True)
        elif not sec.get("safe"):
            self.disk_label.setText(
                f"该模型未通过安全审查，已禁止下载：{sec.get('detail', '未知原因')}"
            )
            self.use_btn.setText("安全审查未通过")
            self.use_btn.setEnabled(False)
        elif ok_space:
            self.disk_label.setText(
                f"还需下载约 {format_gb(need)}，模型目录磁盘剩余 {format_gb(free) if free >= 0 else '未知'}。"
                "请勾选上方许可证确认后下载。"
            )
            if self.license_check.isChecked():
                self.use_btn.setText("下载并使用")
                self.use_btn.setEnabled(True)
            else:
                self.use_btn.setText("请先确认许可证")
                self.use_btn.setEnabled(False)
        else:
            self.disk_label.setText(
                f"磁盘空间不足：还需 {format_gb(need)}，当前仅剩 {format_gb(free)}。请清理磁盘或到「设置与模型」更换模型目录。"
            )
            self.use_btn.setText("磁盘空间不足")
            self.use_btn.setEnabled(False)

    # ---------------- 动作 ----------------
    def _set_controls_enabled(self, enabled: bool) -> None:
        self.list_widget.setEnabled(enabled)
        self.use_btn.setEnabled(enabled)
        self.close_btn.setEnabled(enabled)

    def _on_primary(self) -> None:
        key = self.selected_key()
        if not key:
            return
        st = model_status(key, deep=False)
        if st["ok"]:
            self._accept_with(key)
            return
        self._start_download(key)

    def _accept_with(self, key: str) -> None:
        try:
            set_selected_model(self.feature, key)
        except Exception:  # noqa: BLE001
            pass
        self._accepted_key = key
        self.accept()

    def _start_download(self, key: str) -> None:
        sec = audit_model(key, deep=False)
        if not sec.get("safe"):
            QMessageBox.warning(self, "安全审查未通过", str(sec.get("detail", "")))
            return
        if not self.license_check.isChecked():
            QMessageBox.warning(self, "需要确认许可证", "请先阅读并勾选同意模型许可证与安全审查结果后再下载。")
            return
        ok_space, need, free = can_download_model(key)
        if not ok_space:
            QMessageBox.warning(
                self,
                "磁盘空间不足",
                f"下载该模型还需约 {format_gb(need)}，当前磁盘仅剩 {format_gb(free)}。\n"
                "请清理磁盘，或到「设置与模型」把模型目录改到空间充足的磁盘。",
            )
            return
        name = self._model_info(key)["name"]
        accept_license(key)
        self._downloading_key = key
        self._cancel_event = threading.Event()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.cancel_download_btn.setVisible(True)
        self.cancel_download_btn.setEnabled(True)
        self._set_controls_enabled(False)
        self._set_status(f"准备下载「{name}」（约 {format_gb(need)}）…")
        ev = self._cancel_event

        def job(progress, _cancel):
            def on_prog(pct, total, msg):
                progress(int(pct), int(total), str(msg))

            download_model(key, force=False, progress_cb=on_prog, cancel_event=ev)
            return key

        worker = Worker(lambda progress: job(progress, ev), self)
        self._worker = worker
        worker.progress.connect(self._on_progress)
        worker.succeeded.connect(self._on_downloaded)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.start()

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        if total > 0 and total != 100:
            pct = int(done * 100 / max(1, total))
        else:
            pct = int(done)
        pct = max(0, min(100, pct))
        if isinstance(total, int) and total not in (0, 100):
            # 下载器回调为 (done_pct, 100, msg)
            pass
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(pct)
        if msg:
            self._set_status(msg)

    def _on_downloaded(self, key) -> None:
        self._finish_download_ui()
        self._fill_list(select_key=str(key or self._downloading_key or ""))
        self._refresh_detail()
        self._set_status("下载并校验完成，已就绪。")
        self._accept_with(str(key or self._downloading_key or ""))

    def _on_failed(self, message: str) -> None:
        self._finish_download_ui()
        self._refresh_detail()
        if message == "已取消":
            self._set_status("已取消下载；已下载的分片会保留以便续传。")
        else:
            self._set_status(f"下载失败：{message}")
            QMessageBox.warning(self, "模型下载失败", message)

    def _finish_download_ui(self) -> None:
        self.progress_bar.setVisible(False)
        self.cancel_download_btn.setVisible(False)
        self._set_controls_enabled(True)
        self._downloading_key = None
        self._cancel_event = None

    def _on_worker_finished(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()

    def _on_cancel_download(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self.cancel_download_btn.setEnabled(False)
            self._set_status("正在取消下载…")

    def reject(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            if self._cancel_event is not None:
                self._cancel_event.set()
            self._worker.wait(4000)
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._worker is not None and self._worker.isRunning():
            if self._cancel_event is not None:
                self._cancel_event.set()
            self._worker.wait(4000)
        super().closeEvent(event)


def ensure_model_ready(parent, feature: str, keys: list[str] | None = None, force_dialog: bool = False) -> str:
    """若已选模型已就绪且未要求强制弹窗，直接返回 key；否则弹出选择/下载窗口。

    返回选用的模型 key；用户取消或未下载时返回空字符串。
    """
    from scripts.download_models import feature_models

    candidates = list(keys) if keys else feature_models(feature)
    if not candidates:
        return ""
    saved = selected_model_key(feature)
    if not force_dialog and saved in candidates and model_status(saved, deep=False)["ok"]:
        return saved
    dlg = ModelPickerDialog(parent, feature=feature, keys=candidates)
    if dlg.exec() == QDialog.DialogCode.Accepted:
        return dlg.selected_key()
    return ""


def disk_hint_for_model(key: str) -> str:
    free = disk_free_bytes()
    need = model_download_need(key)
    if free < 0:
        return f"还需下载约 {format_gb(need)}。"
    return f"还需下载约 {format_gb(need)}，磁盘剩余 {format_gb(free)}。"


__all__ = ["ModelPickerDialog", "ensure_model_ready", "disk_hint_for_model", "CancelledError"]