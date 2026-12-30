"""格式转换页：图片 / 音频 / 视频互转。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from app.engines.common import CancelledError, unique_path
from app.engines.convert import (
    AUDIO_SUFFIXES,
    DOCUMENT_SUFFIXES,
    IMAGE_SUFFIXES,
    VIDEO_SUFFIXES,
    convert_file,
    describe_media,
    media_kind,
    target_formats_for_kind,
)
from app.engines.image_ops import default_output_path
from app.ui.pages.shared import (
    BaseTaskPage,
    MainCard,
    SideCard,
    header_block,
    open_in_explorer,
    path_label,
    section_label,
    wrap_progress,
)
from app.ui.recent import add_recent


class ConvertPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.input_path: str | None = None
        self._last_output: str | None = None
        self.last_dir = Path.home() / "Downloads"
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(12)
        outer.addWidget(
            header_block(
                "格式转换",
                "图片 / 音频 / 视频 / 文稿互转；音视频优先快速无损换容器，不兼容自动重编码；文稿支持 DOCX / TXT / MD / HTML / RTF。",
            )[0]
        )

        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        left = MainCard()
        self.info_label = path_label()
        left.body.addWidget(self.info_label)
        left.body.addStretch(1)
        body.addWidget(left, 1)

        side = SideCard()
        body.addWidget(side)
        side.body.addWidget(section_label("源文件"))
        self.open_btn = QPushButton("打开文件")
        self.open_btn.setObjectName("primaryBtn")
        self.open_btn.clicked.connect(self._pick_file)
        side.body.addWidget(self.open_btn)

        side.body.addSpacing(4)
        side.body.addWidget(section_label("输出设置"))
        form = QFormLayout()
        self.form = form
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.format_combo = QComboBox()
        self.format_combo.setEnabled(False)
        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(1, 100)
        self.quality_spin.setValue(92)
        self.quality_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.fast_check = QCheckBox("快速无损（不重编码）")
        self.fast_check.setChecked(True)
        self.fast_check.setToolTip("仅更换容器时可用；不兼容会自动退回重新编码")
        form.addRow("目标格式", self.format_combo)
        form.addRow("图片质量", self.quality_spin)
        side.body.addLayout(form)
        side.body.addWidget(self.fast_check)

        self.convert_btn = QPushButton("转换并导出")
        self.convert_btn.setObjectName("primaryBtn")
        self.convert_btn.setEnabled(False)
        self.convert_btn.clicked.connect(self._on_convert)
        side.body.addWidget(self.convert_btn)
        self.open_out_btn = QPushButton("打开输出位置")
        self.open_out_btn.setObjectName("toolBtn")
        self.open_out_btn.setEnabled(False)
        self.open_out_btn.clicked.connect(self._open_output)
        side.body.addWidget(self.open_out_btn)
        self.compare_btn = QPushButton("前后对比…")
        self.compare_btn.setObjectName("toolBtn")
        self.compare_btn.setToolTip("转换前后对比（图片 / 视频首帧）")
        self.compare_btn.setEnabled(False)
        self.compare_btn.clicked.connect(self._on_open_compare)
        side.body.addWidget(self.compare_btn)
        self.progress_bar = self.make_progress_bar()
        side.body.addWidget(self.progress_bar)
        side.body.addLayout(self.make_status_area())
        side.body.addStretch(1)

    def controls_for_busy(self) -> list:
        return [self.open_btn, self.format_combo, self.quality_spin, self.fast_check, self.convert_btn, self.open_out_btn,
            self.compare_btn,
        ]

    def _open_output(self) -> None:
        if self._last_output:
            try:
                open_in_explorer(self._last_output)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"打开输出位置失败：{exc}")

    def _pick_file(self) -> None:
        exts = sorted(IMAGE_SUFFIXES | AUDIO_SUFFIXES | VIDEO_SUFFIXES | DOCUMENT_SUFFIXES)
        pattern = " ".join(f"*{e}" for e in exts)
        path, _ = QFileDialog.getOpenFileName(
            self, "选择要转换的文件", str(self.last_dir), f"媒体与文稿文件 ({pattern});;所有文件 (*)"
        )
        if path:
            self.load_path(path)

    def load_path(self, path: str) -> None:
        if self._busy:
            return
        p = Path(path)
        kind = media_kind(p)
        if kind == "unknown":
            QMessageBox.information(self, "不支持的格式", "请选择图片、音频、视频或文稿文件（DOCX/TXT/MD/HTML/RTF）。")
            return
        self.input_path = str(p)
        self._last_output = None
        self.open_out_btn.setEnabled(False)
        self.last_dir = p.parent
        add_recent(str(p))
        self.info_label.setText(f"{p.name}\n{describe_media(p)}")
        self.format_combo.clear()
        formats = target_formats_for_kind(kind)
        for ext, label in formats:
            self.format_combo.addItem(f"{ext.upper().lstrip('.')} · {label}", ext)
        # 默认目标：优先选择与源格式不同的常用格式
        src_ext = p.suffix.lower()
        default_ext = {
            "image": ".png" if src_ext != ".png" else ".jpg",
            "audio": ".mp3" if src_ext != ".mp3" else ".m4a",
            "video": ".mp4" if src_ext != ".mp4" else ".mkv",
            "document": ".txt" if src_ext == ".docx" else ".docx",
        }[kind]
        idx = self.format_combo.findData(default_ext)
        if idx >= 0:
            self.format_combo.setCurrentIndex(idx)
        self.format_combo.setEnabled(True)
        self._sync_kind_options(kind)
        self._set_status("已载入文件，选择目标格式后点击「转换并导出」。")
        self.refresh_actions()

    def _sync_kind_options(self, kind: str | None = None) -> None:
        kind = kind or (media_kind(self.input_path) if self.input_path else "")
        self.quality_spin.setVisible(kind == "image")
        try:
            self.form.setRowVisible(self.quality_spin, kind == "image")
        except Exception:
            label = self.form.labelForField(self.quality_spin)
            if label is not None:
                label.setVisible(kind == "image")
        self.fast_check.setVisible(kind in ("audio", "video"))
        self.fast_check.setEnabled(kind in ("audio", "video"))

    def _can_compare(self) -> bool:
        if not self.input_path or not self._last_output:
            return False
        if media_kind(self.input_path) not in ("image", "video"):
            return False
        out = Path(str(self._last_output))
        return out.exists() and media_kind(out) in ("image", "video")

    def _on_open_compare(self) -> None:
        if not self.input_path or not self._last_output:
            self._set_status("还没有转换结果，请先完成一次转换。")
            return
        out = Path(str(self._last_output))
        if media_kind(self.input_path) not in ("image", "video"):
            self._set_status("当前类型暂不支持图像对比：文稿请用「文稿净化」差异高亮，音频可打开输出位置后试听。")
            return
        if not out.exists():
            self._set_status("输出文件已不存在，无法对比。")
            return
        try:
            import numpy as np
            from PIL import Image, ImageOps

            from app.runtime.ffmpeg import extract_frame, probe_video
            from app.ui.compare_view import show_compare_dialog

            if media_kind(self.input_path) == "image":
                with Image.open(self.input_path) as im:
                    before = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
                with Image.open(out) as im:
                    after = np.asarray(im.convert("RGB"))
            else:
                si = probe_video(self.input_path)
                di = probe_video(str(out))
                before = extract_frame(self.input_path, 0.0, si.width, si.height)
                after = extract_frame(str(out), 0.0, di.width, di.height)
            self._compare_dialog = show_compare_dialog(self, before, after, title="格式转换 · 前后对比")
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"打开前后对比失败：{exc}")

    def refresh_actions(self) -> None:
        self.convert_btn.setEnabled(bool(self.input_path) and not self._busy)
        self.open_btn.setEnabled(not self._busy)
        self.open_out_btn.setEnabled(bool(self._last_output) and not self._busy)
        if hasattr(self, "compare_btn"):
            self.compare_btn.setEnabled(self._can_compare() and not self._busy)

    def _on_convert(self) -> None:
        if self._busy or not self.input_path:
            return
        ext = self.format_combo.currentData()
        if not ext:
            return
        initial = default_output_path(self.input_path, "_converted", ext)
        suffix_label = f"{str(ext).upper().lstrip('.')} 文件 (*{ext})"
        path, _ = QFileDialog.getSaveFileName(self, "导出转换结果", str(initial), suffix_label)
        if not path:
            return
        out = Path(path)
        if out.suffix.lower() != ext:
            out = out.with_suffix(ext)
        try:
            if out.resolve() == Path(self.input_path).resolve():
                QMessageBox.warning(self, "不能覆盖原文件", "请另存为新文件，原文件不会被修改。")
                return
        except OSError:
            pass
        src = self.input_path
        dst = str(out)
        fast_copy = self.fast_check.isChecked()
        quality = self.quality_spin.value()

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            return convert_file(
                src,
                dst,
                fast_copy=fast_copy,
                quality=quality,
                progress_cb=wrap_progress(progress),
                cancel_event=cancel,
            )

        def done(saved):
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self._set_status(f"转换完成：{saved}")
            self.info_label.setText(f"{Path(src).name}\n{describe_media(src)}\n↓\n{Path(saved).name}\n{describe_media(saved)}")
            self._last_output = str(saved)
            self.open_out_btn.setEnabled(True)
            if hasattr(self, "compare_btn"):
                self.compare_btn.setEnabled(self._can_compare())

        self.start_job(job, done)
        self._set_status("正在转换…")