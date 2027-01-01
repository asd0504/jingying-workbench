"""隐私打码页：自动识别人脸 / 敏感文字，支持马赛克、高斯模糊、纯色遮挡与手动框。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from app.engines.common import CancelledError
from app.engines.convert import media_kind
from app.engines.image_ops import SUPPORTED_IMAGE_SUFFIXES, SUPPORTED_VIDEO_SUFFIXES, default_output_path, load_image
from app.engines.privacy import (
    MASK_STYLES,
    apply_privacy_mask,
    detect_privacy_targets,
    mask_image_file,
    mask_video_file,
    merge_privacy_regions,
    parse_manual_regions,
)
from app.ui.compare_view import show_compare_dialog
from app.ui.model_dialog import ensure_model_ready
from app.ui.pages.shared import (
    BaseTaskPage,
    MainCard,
    SideCard,
    header_block,
    open_in_explorer,
    path_label,
    section_label,
)
from app.ui.recent import add_recent


def _pixmap_from_rgb(rgb: np.ndarray, max_w: int = 720, max_h: int = 520) -> QPixmap:
    arr = np.ascontiguousarray(rgb[:, :, :3])
    h, w = arr.shape[:2]
    qimg = QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
    pix = QPixmap.fromImage(qimg)
    if pix.width() > max_w or pix.height() > max_h:
        pix = pix.scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return pix


class PrivacyPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.input_path: str | None = None
        self.kind: str = ""
        self.original_frame: np.ndarray | None = None
        self.preview_result: np.ndarray | None = None
        self._last_output: str | None = None
        self.last_dir = Path.home() / "Pictures"
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(12)
        outer.addWidget(
            header_block(
                "隐私打码",
                "自动检测人脸与手机号/身份证号/银行卡号/邮箱/车牌号等敏感文字，也支持手动填写区域；提供马赛克、高斯模糊、纯色遮挡三种样式，图片与视频均保留原文件。",
            )[0]
        )
        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        left = MainCard()
        self.preview_label = QLabel("打开图片或视频后可在此预览；点击「预览效果」查看打码后的画面。")
        self.preview_label.setObjectName("infoLabel")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumSize(560, 420)
        self.preview_label.setWordWrap(True)
        left.body.addWidget(self.preview_label, 1)
        self.info_label = path_label()
        left.body.addWidget(self.info_label)
        body.addWidget(left, 1)

        side = SideCard(width=350)
        body.addWidget(side)

        side.body.addWidget(section_label("源文件"))
        self.open_btn = QPushButton("打开图片 / 视频")
        self.open_btn.setObjectName("primaryBtn")
        self.open_btn.clicked.connect(self._pick_file)
        side.body.addWidget(self.open_btn)

        side.body.addWidget(section_label("自动检测"))
        self.face_check = QCheckBox("自动人脸打码（YuNet，约 227 KB）")
        self.face_check.setChecked(True)
        self.text_check = QCheckBox("OCR 敏感文字（手机号 / 证件 / 银行卡 / 邮箱 / 车牌）")
        self.text_check.setChecked(True)
        self.text_check.setToolTip("首次使用会按需下载 RapidOCR 模型（约 16.2 MB），仅 CPU 运行")
        side.body.addWidget(self.face_check)
        side.body.addWidget(self.text_check)

        side.body.addWidget(section_label("手动区域（可选）"))
        self.manual_edit = QLineEdit()
        self.manual_edit.setPlaceholderText("x,y,w,h；多个用分号分隔，例如 20,30,180,60")
        self.manual_edit.setToolTip("手动指定需要遮挡的像素坐标区域，可与自动检测叠加")
        side.body.addWidget(self.manual_edit)

        side.body.addWidget(section_label("打码样式"))
        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.style_combo = QComboBox()
        for key, label in MASK_STYLES.items():
            self.style_combo.addItem(label, key)
        self.style_combo.currentIndexChanged.connect(self._sync_style_controls)
        self.block_spin = QSpinBox()
        self.block_spin.setRange(4, 96)
        self.block_spin.setValue(16)
        self.block_spin.setSuffix(" px")
        self.block_spin.setToolTip("马赛克块越大遮挡越彻底，但越影响观感")
        self.radius_spin = QSpinBox()
        self.radius_spin.setRange(2, 120)
        self.radius_spin.setValue(18)
        self.radius_spin.setSuffix(" px")
        self.radius_spin.setToolTip("高斯模糊半径，越大越看不清细节")
        self.padding_spin = QSpinBox()
        self.padding_spin.setRange(0, 40)
        self.padding_spin.setValue(4)
        self.padding_spin.setSuffix(" px")
        self.padding_spin.setToolTip("区域向外扩张少量像素，避免边缘漏出")
        for sp in (self.block_spin, self.radius_spin, self.padding_spin):
            sp.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            sp.setAlignment(Qt.AlignmentFlag.AlignRight)
        form.addRow("块大小", self.block_spin)
        form.addRow("模糊半径", self.radius_spin)
        form.addRow("边缘外扩", self.padding_spin)
        side.body.addLayout(form)
        self.video_hint = QLabel("视频会按间隔抽帧检测人脸/敏感文字并复用检测框，保留原音频。")
        self.video_hint.setObjectName("statusLabel")
        self.video_hint.setWordWrap(True)
        self.video_hint.setVisible(False)
        side.body.addWidget(self.video_hint)
        self._sync_style_controls()

        self.preview_btn = QPushButton("预览效果")
        self.preview_btn.setObjectName("secondaryBtn")
        self.preview_btn.setEnabled(False)
        self.preview_btn.clicked.connect(self._on_preview)
        side.body.addWidget(self.preview_btn)

        self.export_btn = QPushButton("打码并导出")
        self.export_btn.setObjectName("primaryBtn")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._on_export)
        side.body.addWidget(self.export_btn)

        self.compare_btn = QPushButton("前后对比…")
        self.compare_btn.setObjectName("toolBtn")
        self.compare_btn.setEnabled(False)
        self.compare_btn.clicked.connect(self._on_compare)
        side.body.addWidget(self.compare_btn)

        self.open_out_btn = QPushButton("打开输出位置")
        self.open_out_btn.setObjectName("toolBtn")
        self.open_out_btn.setEnabled(False)
        self.open_out_btn.clicked.connect(self._open_output)
        side.body.addWidget(self.open_out_btn)

        self.progress_bar = self.make_progress_bar()
        side.body.addWidget(self.progress_bar)
        side.body.addLayout(self.make_status_area())
        side.body.addStretch(1)

    def controls_for_busy(self) -> list:
        return [
            self.open_btn,
            self.face_check,
            self.text_check,
            self.manual_edit,
            self.style_combo,
            self.block_spin,
            self.radius_spin,
            self.padding_spin,
            self.preview_btn,
            self.export_btn,
            self.compare_btn,
            self.open_out_btn,
        ]

    def _sync_style_controls(self) -> None:
        style = self.style_combo.currentData()
        self.block_spin.setEnabled(style == "mosaic")
        self.radius_spin.setEnabled(style == "blur")

    def refresh_actions(self) -> None:
        loaded = bool(self.input_path)
        self.open_btn.setEnabled(not self._busy)
        self.preview_btn.setEnabled(loaded and not self._busy)
        self.export_btn.setEnabled(loaded and not self._busy)
        self.open_out_btn.setEnabled(bool(self._last_output) and not self._busy)
        self.compare_btn.setEnabled(self.preview_result is not None and not self._busy)

    def _open_output(self) -> None:
        if self._last_output:
            try:
                open_in_explorer(self._last_output)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"打开输出位置失败：{exc}")

    def _pick_file(self) -> None:
        patterns = " ".join(f"*{e}" for e in sorted(SUPPORTED_IMAGE_SUFFIXES | SUPPORTED_VIDEO_SUFFIXES))
        path, _ = QFileDialog.getOpenFileName(
            self, "选择要打码的图片或视频", str(self.last_dir), f"图片 / 视频 ({patterns});;所有文件 (*)"
        )
        if path:
            self.load_path(path)

    def load_path(self, path: str) -> None:
        if self._busy:
            return
        p = Path(path)
        kind = media_kind(p)
        if kind not in ("image", "video"):
            QMessageBox.information(self, "不支持的格式", "隐私打码支持图片（PNG/JPG/WebP/BMP/TIFF）与视频（MP4/MOV/MKV/AVI 等）。")
            return
        self.input_path = str(p)
        self.kind = kind
        self._last_output = None
        self.preview_result = None
        self.last_dir = p.parent
        add_recent(str(p))
        self.open_out_btn.setEnabled(False)
        self.compare_btn.setEnabled(False)
        self.video_hint.setVisible(kind == "video")
        try:
            if kind == "image":
                rgb, _alpha, _fmt = load_image(p)
                self.info_label.setText(f"{p.name}\n图片 {rgb.shape[1]}×{rgb.shape[0]}")
            else:
                from app.runtime.ffmpeg import extract_frame, probe_video

                info = probe_video(p)
                rgb = extract_frame(p, 0.0, info.width, info.height)
                self.info_label.setText(
                    f"{p.name}\n视频 {info.width}×{info.height} · {info.fps:.3f} fps · {info.nb_frames} 帧"
                )
            self.original_frame = rgb
            self.preview_label.setPixmap(_pixmap_from_rgb(rgb))
            self._set_status("已载入素材，点击「预览效果」检查打码结果。")
        except Exception as exc:  # noqa: BLE001
            self.original_frame = None
            self._set_status(f"读取素材失败：{exc}")
            QMessageBox.warning(self, "读取失败", str(exc))
        self.refresh_actions()

    def _ensure_models(self) -> bool:
        if self.face_check.isChecked():
            if not ensure_model_ready(self, "face"):
                self._set_status("已取消：人脸检测模型尚未下载。")
                return False
        if self.text_check.isChecked():
            if not ensure_model_ready(self, "ocr"):
                self._set_status("已取消：OCR 模型尚未下载。")
                return False
        return True

    def _manual_regions(self):
        try:
            return parse_manual_regions(self.manual_edit.text())
        except ValueError as exc:
            QMessageBox.warning(self, "手动区域格式有误", str(exc))
            return None

    def _on_preview(self) -> None:
        if self._busy or not self.input_path or self.original_frame is None:
            return
        manual = self._manual_regions()
        if manual is None:
            return
        if not self._ensure_models():
            return
        frame = self.original_frame.copy()
        detect_faces = self.face_check.isChecked()
        detect_text = self.text_check.isChecked()
        style = self.style_combo.currentData()
        block = self.block_spin.value()
        radius = self.radius_spin.value()
        padding = self.padding_spin.value()

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            progress(0, 0, "正在检测并打码当前画面…")
            found = detect_privacy_targets(frame, detect_faces=detect_faces, detect_text=detect_text)
            h, w = frame.shape[:2]
            regions = merge_privacy_regions(list(manual) + list(found["regions"]), w, h, pad=0)
            if not regions:
                raise ValueError("未检测到人脸/敏感文字，也未填写手动区域；请在手动区域中填写 x,y,w,h。")
            result = apply_privacy_mask(
                frame, regions, style=style, block=block, radius=radius, padding=padding
            )
            found["regions"] = regions
            return {"result": result, "found": found}

        def done(payload):
            self.preview_result = payload["result"]
            self.preview_label.setPixmap(_pixmap_from_rgb(self.preview_result))
            found = payload["found"]
            self.compare_btn.setEnabled(True)
            self._set_status(
                f"预览完成：人脸 {len(found.get('faces', []))} 处，敏感文字 {len(found.get('text_matches', []))} 处，"
                f"共 {len(found.get('regions', []))} 个遮挡区域；确认后点击「打码并导出」。"
            )

        self.start_job(job, done)

    def _on_compare(self) -> None:
        if self.original_frame is None or self.preview_result is None:
            self._set_status("请先点击「预览效果」。")
            return
        self._compare_dialog = show_compare_dialog(
            self, self.original_frame, self.preview_result, title="隐私打码 · 前后对比"
        )

    def _on_export(self) -> None:
        if self._busy or not self.input_path:
            return
        manual = self._manual_regions()
        if manual is None:
            return
        if not self._ensure_models():
            return
        src = self.input_path
        ext = ".png" if self.kind == "image" else ".mp4"
        initial = default_output_path(src, "_privacy", ext)
        filt = "PNG 图片 (*.png);;JPEG 图片 (*.jpg)" if self.kind == "image" else "MP4 视频 (*.mp4)"
        path, _ = QFileDialog.getSaveFileName(self, "导出打码结果", str(initial), filt)
        if not path:
            return
        p = Path(path)
        if self.kind == "image":
            if p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
                p = p.with_suffix(".png")
        else:
            if p.suffix.lower() != ".mp4":
                p = p.with_suffix(".mp4")
        try:
            if p.resolve() == Path(src).resolve():
                QMessageBox.warning(self, "不能覆盖原文件", "请另存为新文件，原文件不会被修改。")
                return
        except OSError:
            pass
        dst = str(p)
        style = self.style_combo.currentData()
        block = self.block_spin.value()
        radius = self.radius_spin.value()
        padding = self.padding_spin.value()
        detect_faces = self.face_check.isChecked()
        detect_text = self.text_check.isChecked()
        kind = self.kind

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            if kind == "image":
                progress(0, 1, "正在检测并打码图片…")
                info = mask_image_file(
                    src,
                    dst,
                    manual,
                    detect_faces=detect_faces,
                    detect_text=detect_text,
                    style=style,
                    block=block,
                    radius=radius,
                    padding=padding,
                )
                progress(1, 1, "图片打码导出完成")
                return {"kind": "image", "output": dst, "info": info}
            progress(0, 0, "正在逐帧检测并打码视频…")

            def cb(done_n, total_n):
                progress(done_n, total_n, "")

            info = mask_video_file(
                src,
                dst,
                manual,
                detect_faces=detect_faces,
                detect_text=detect_text,
                style=style,
                block=block,
                radius=radius,
                padding=padding,
                progress_cb=cb,
                cancel_event=cancel,
            )
            return {"kind": "video", "output": dst, "info": info}

        def done(payload):
            self._last_output = payload["output"]
            self.open_out_btn.setEnabled(True)
            if payload["kind"] == "image":
                try:
                    rgb, _alpha, _fmt = load_image(payload["output"])
                    self.preview_result = rgb
                    self.preview_label.setPixmap(_pixmap_from_rgb(rgb))
                    self.compare_btn.setEnabled(True)
                except Exception:  # noqa: BLE001
                    pass
            info = payload["info"]
            if payload["kind"] == "image":
                self._set_status(
                    f"图片已导出：{payload['output']}（{len(info.get('regions', []))} 个遮挡区域）"
                )
            else:
                self._set_status(
                    f"视频已导出：{payload['output']}（{info.get('frames', 0)} 帧，人脸 {info.get('faces', 0)} 处，"
                    f"敏感文字 {info.get('text_matches', 0)} 处）"
                )

        self.start_job(job, done)


def mask_video_frame_for_test(rgb, regions, **kwargs):
    """测试辅助：对单帧应用同样样式。"""
    return apply_privacy_mask(rgb, regions, **kwargs)