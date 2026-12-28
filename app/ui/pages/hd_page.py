"""快速高清页：Lanczos 重采样放大（当前不包含 AI 超分）。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from app.engines.common import CancelledError
from app.engines.convert import IMAGE_SUFFIXES, VIDEO_SUFFIXES, media_kind
from app.engines.image_ops import default_output_path
from app.engines.quick_hd import compute_target, quick_hd
from app.runtime.ffmpeg import probe_video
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


class QuickHdPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.input_path: str | None = None
        self.kind: str | None = None
        self._last_output: str | None = None
        self.src_size: tuple[int, int] | None = None
        self.last_dir = Path.home() / "Videos"
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(12)
        outer.addWidget(
            header_block(
                "快速高清",
                "使用 FFmpeg / Pillow 的 Lanczos 重采样放大分辨率，速度快、零模型下载；不包含 AI 超分。",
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
        self.open_btn = QPushButton("打开图片或视频")
        self.open_btn.setObjectName("primaryBtn")
        self.open_btn.clicked.connect(self._pick_file)
        side.body.addWidget(self.open_btn)

        side.body.addSpacing(4)
        side.body.addWidget(section_label("放大设置"))
        form = QFormLayout()
        self.form = form
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.target_combo = QComboBox()
        self.target_combo.addItem("短边 1080（如 720p → 1080p）", "s1080")
        self.target_combo.addItem("短边 1440", "s1440")
        self.target_combo.addItem("短边 2160（4K）", "s2160")
        self.target_combo.addItem("自定义倍率", "scale")
        self.target_combo.currentIndexChanged.connect(self._on_option_changed)
        self.scale_spin = QDoubleSpinBox()
        self.scale_spin.setRange(1.1, 4.0)
        self.scale_spin.setSingleStep(0.1)
        self.scale_spin.setValue(1.5)
        self.scale_spin.setSuffix(" ×")
        self.scale_spin.setEnabled(False)
        self.scale_spin.valueChanged.connect(self._update_prediction)
        self.crf_spin = QSpinBox()
        self.crf_spin.setRange(12, 30)
        self.crf_spin.setValue(18)
        self.crf_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        form.addRow("目标", self.target_combo)
        form.addRow("倍率", self.scale_spin)
        form.addRow("视频 CRF", self.crf_spin)
        side.body.addLayout(form)
        self._sync_rows()
        self.sharpen_check = QCheckBox("轻度锐化（unsharp）")
        self.sharpen_check.setChecked(True)
        side.body.addWidget(self.sharpen_check)
        self.predict_label = QLabel("")
        self.predict_label.setObjectName("statusLabel")
        self.predict_label.setWordWrap(True)
        side.body.addWidget(self.predict_label)

        self.hd_btn = QPushButton("快速高清并导出")
        self.hd_btn.setObjectName("primaryBtn")
        self.hd_btn.setEnabled(False)
        self.hd_btn.clicked.connect(self._on_run)
        side.body.addWidget(self.hd_btn)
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
        return [self.open_btn, self.target_combo, self.scale_spin, self.crf_spin, self.sharpen_check, self.hd_btn, self.open_out_btn]

    def _open_output(self) -> None:
        if self._last_output:
            try:
                open_in_explorer(self._last_output)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"打开输出位置失败：{exc}")

    def _pick_file(self) -> None:
        exts = sorted(IMAGE_SUFFIXES | VIDEO_SUFFIXES | {".gif"})
        pattern = " ".join(f"*{e}" for e in exts)
        path, _ = QFileDialog.getOpenFileName(
            self, "选择图片或视频", str(self.last_dir), f"图片/视频 ({pattern});;所有文件 (*)"
        )
        if path:
            self.load_path(path)

    def load_path(self, path: str) -> None:
        if self._busy:
            return
        p = Path(path)
        kind = media_kind(p)
        if kind not in ("image", "video"):
            QMessageBox.information(self, "不支持的格式", "快速高清支持图片或视频文件。")
            return
        if kind == "image" and p.suffix.lower() == ".gif":
            QMessageBox.information(self, "不支持的格式", "图片快速高清暂不支持 GIF，请选择 PNG/JPG/WebP 等。")
            return
        try:
            if kind == "image":
                with Image.open(p) as im:
                    w, h = ImageOps.exif_transpose(im).size
                extra = "静态图片"
            else:
                info = probe_video(p)
                w, h = info.width, info.height
                extra = f"视频 · {info.duration:.1f}s · {info.fps:.1f}fps · {info.audio_codec or '无音频'}"
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读取文件失败", str(exc))
            return
        self.input_path = str(p)
        self.kind = kind
        self._last_output = None
        self.open_out_btn.setEnabled(False)
        self.src_size = (w, h)
        self.last_dir = p.parent
        add_recent(str(p))
        self.info_label.setText(f"{p.name}\n{w} × {h} · {extra}")
        self.crf_spin.setVisible(kind == "video")
        self._sync_rows()
        self._update_prediction()
        self._set_status("选择目标大小后点击「快速高清并导出」。")
        self.refresh_actions()

    def _sync_rows(self) -> None:
        """按当前目标类型显示/隐藏设置行（同时隐藏标签，避免留空行）。"""
        is_scale = self.target_combo.currentData() == "scale"
        self.scale_spin.setVisible(is_scale)
        try:
            self.form.setRowVisible(self.scale_spin, is_scale)
        except Exception:
            self.scale_spin.setVisible(is_scale)
        is_video = self.kind == "video"
        self.crf_spin.setVisible(is_video)
        try:
            self.form.setRowVisible(self.crf_spin, is_video)
        except Exception:
            self.crf_spin.setVisible(is_video)

    def _on_option_changed(self) -> None:
        self.scale_spin.setEnabled(self.target_combo.currentData() == "scale" and not self._busy)
        self._sync_rows()
        self._update_prediction()

    def _current_target(self) -> tuple[str, int | float]:
        data = self.target_combo.currentData()
        if data == "scale":
            return "scale", float(self.scale_spin.value())
        return "short_side", int(str(data)[1:])

    def _update_prediction(self) -> None:
        if not self.src_size:
            self.predict_label.setText("")
            return
        w, h = self.src_size
        mode, value = self._current_target()
        try:
            if mode == "scale":
                tw, th = compute_target(w, h, scale=value)
            else:
                tw, th = compute_target(w, h, short_side=int(value))
            self.predict_label.setText(f"预计输出：{tw} × {th}（放大 {tw / w:.2f}×）")
        except Exception as exc:  # noqa: BLE001
            self.predict_label.setText(f"提示：{exc}")

    def refresh_actions(self) -> None:
        self.hd_btn.setEnabled(bool(self.input_path) and not self._busy)
        self.open_btn.setEnabled(not self._busy)
        self.scale_spin.setEnabled(self.target_combo.currentData() == "scale" and not self._busy)
        if hasattr(self, "crf_spin"):
            self.crf_spin.setEnabled(not self._busy)
        if hasattr(self, "open_out_btn"):
            self.open_out_btn.setEnabled(bool(self._last_output) and not self._busy)

    def _on_run(self) -> None:
        if self._busy or not self.input_path or not self.kind:
            return
        mode, value = self._current_target()
        try:
            if self.src_size is None:
                raise ValueError("缺少源分辨率")
            if mode == "scale":
                compute_target(self.src_size[0], self.src_size[1], scale=value)
            else:
                compute_target(self.src_size[0], self.src_size[1], short_side=int(value))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.information(self, "无法放大", str(exc))
            return
        ext = Path(self.input_path).suffix.lower() if self.kind == "image" else ".mp4"
        if self.kind == "image" and ext not in (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".avif"):
            ext = ".png"
        initial = default_output_path(self.input_path, "_fast_hd", ext)
        label = "图片文件" if self.kind == "image" else "MP4 视频"
        path, _ = QFileDialog.getSaveFileName(self, "导出快速高清结果", str(initial), f"{label} (*{ext})")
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
        kwargs = {
            "sharpen": self.sharpen_check.isChecked(),
            "crf": self.crf_spin.value(),
        }
        if mode == "scale":
            kwargs["scale"] = float(value)
        else:
            kwargs["short_side"] = int(value)

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            return quick_hd(
                src,
                dst,
                progress_cb=wrap_progress(progress),
                cancel_event=cancel,
                **kwargs,
            )

        def done(saved):
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self._set_status(f"快速高清完成：{saved}")
            self._last_output = str(saved)
            self.open_out_btn.setEnabled(True)
            if self.kind == "video":
                try:
                    info = probe_video(saved)
                    self.info_label.setText(
                        f"{Path(src).name}\n{self.src_size[0]} × {self.src_size[1]}  →  {info.width} × {info.height}\n已导出：{Path(saved).name}"
                    )
                except Exception:
                    pass
            else:
                self.info_label.setText(f"已导出：{Path(saved).name}")

        self.start_job(job, done)
        self._set_status("正在放大…")