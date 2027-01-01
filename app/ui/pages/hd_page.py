"""快速高清 / AI 超分页：Lanczos 重采样放大 + Real-ESRGAN 分块超分（图片与视频）。"""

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
                "快速高清 / 人脸增强",
                "快速高清使用 Lanczos 重采样；AI 超分使用 Real-ESRGAN；授权人脸增强使用 CodeFormer 修复低清人脸。模型均按需下载，CodeFormer 仅限非商用授权素材。",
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
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("快速高清（Lanczos，速度快）", "fast")
        self.mode_combo.addItem("AI 超分（Real-ESRGAN，细节更好）", "ai")
        self.mode_combo.addItem("授权人脸增强（CodeFormer，实验）", "face")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.ai_model_combo = QComboBox()
        self.ai_model_combo.addItem("Real-ESRGAN x4plus（写实向，约 64 MB）", "real-esrgan-x4plus")
        self.ai_model_combo.addItem("Real-ESRGAN x4v3（轻量快速，约 5 MB）", "real-esrgan-x4v3")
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
        self.fidelity_spin = QDoubleSpinBox()
        self.fidelity_spin.setRange(0.0, 1.0)
        self.fidelity_spin.setSingleStep(0.05)
        self.fidelity_spin.setValue(0.5)
        self.fidelity_spin.setDecimals(2)
        self.fidelity_spin.setToolTip("数值越高越保留原图身份与轮廓，越低通常修复力度越强但可能改变长相。")
        form.addRow("增强方式", self.mode_combo)
        form.addRow("AI 模型", self.ai_model_combo)
        form.addRow("人脸保真度", self.fidelity_spin)
        form.addRow("目标", self.target_combo)
        form.addRow("倍率", self.scale_spin)
        form.addRow("视频 CRF", self.crf_spin)
        side.body.addLayout(form)
        self._sync_rows()
        self.sharpen_check = QCheckBox("轻度锐化（unsharp / 超分后再锐化）")
        self.sharpen_check.setChecked(True)
        side.body.addWidget(self.sharpen_check)
        self.face_consent_check = QCheckBox("我确认拥有素材或已取得人物授权，仅用于合法人脸修复。")
        self.face_consent_check.setToolTip(
            "不得用于绕过隐私遮挡、处理未授权私密影像或伪造身份。CodeFormer 输出为 AI 生成的增强结果。"
        )
        self.face_consent_check.toggled.connect(self.refresh_actions)
        self.face_consent_check.setVisible(False)
        side.body.addWidget(self.face_consent_check)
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
        self.compare_btn = QPushButton("前后对比…")
        self.compare_btn.setObjectName("toolBtn")
        self.compare_btn.setToolTip("分屏对比原文件与放大结果，支持缩放和按住看原图")
        self.compare_btn.setEnabled(False)
        self.compare_btn.clicked.connect(self._on_open_compare)
        side.body.addWidget(self.compare_btn)
        self.progress_bar = self.make_progress_bar()
        side.body.addWidget(self.progress_bar)
        side.body.addLayout(self.make_status_area())
        side.body.addStretch(1)

    def controls_for_busy(self) -> list:
        return [
            self.open_btn, self.mode_combo, self.ai_model_combo, self.fidelity_spin,
            self.target_combo, self.scale_spin, self.crf_spin, self.sharpen_check,
            self.face_consent_check, self.hd_btn, self.open_out_btn, self.compare_btn,
        ]

    def _is_ai_mode(self) -> bool:
        return self.mode_combo.currentData() == "ai"

    def _is_face_mode(self) -> bool:
        return self.mode_combo.currentData() == "face"

    def _on_mode_changed(self) -> None:
        if self._is_face_mode():
            self.hd_btn.setText("增强人脸并导出")
        elif self._is_ai_mode():
            self.hd_btn.setText("AI 超分并导出")
        else:
            self.hd_btn.setText("快速高清并导出")
        self._sync_rows()
        self._update_prediction()
        if self._is_face_mode():
            if self.kind == "video":
                self._set_status("CodeFormer 首版仅支持图片；视频逐帧增强暂未开放。")
            else:
                self._set_status("授权人脸增强：首次使用需下载 CodeFormer 与 YuNet，并确认非商用许可和素材授权。")
        elif self._is_ai_mode():
            self._set_status("AI 超分：模型未下载时会先弹出选择与下载窗口；4GB 显存自动使用更小分块。")
        else:
            self._set_status("快速高清：选择目标大小后点击「快速高清并导出」。")
        self.refresh_actions()

    def _open_output(self) -> None:
        if self._last_output:
            try:
                open_in_explorer(self._last_output)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"打开输出位置失败：{exc}")

    def _on_open_compare(self) -> None:
        """打开前后对比窗口：源文件 vs 刚导出的高清 / 超分结果。"""
        if not self.input_path or not self._last_output:
            self._set_status("还没有输出结果，请先完成一次高清或 AI 超分导出。")
            return
        out = Path(str(self._last_output))
        if not out.exists():
            self._set_status("输出文件已不存在，无法对比。")
            return
        try:
            import numpy as np

            from app.runtime.ffmpeg import extract_frame
            from app.ui.compare_view import show_compare_dialog

            if self.kind == "image":
                with Image.open(self.input_path) as im:
                    before = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
                with Image.open(out) as im:
                    after = np.asarray(im.convert("RGB"))
            else:
                si = probe_video(self.input_path)
                di = probe_video(out)
                before = extract_frame(self.input_path, 0.0, si.width, si.height)
                after = extract_frame(str(out), 0.0, di.width, di.height)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"打开前后对比失败：{exc}")
            return
        if "face_restore" in out.stem:
            title = "CodeFormer 人脸增强 · 前后对比（AI 生成结果）"
        elif "ai_hd" in out.stem:
            title = "AI 超分 · 前后对比"
        else:
            title = "快速高清 · 前后对比"
        self._compare_dialog = show_compare_dialog(self, before, after, title=title)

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
        if self._is_face_mode():
            self._set_status(
                "CodeFormer 首版仅支持图片。" if kind == "video"
                else "确认素材授权后点击「增强人脸并导出」。"
            )
        else:
            self._set_status("选择目标大小后点击「快速高清并导出」。")
        self.refresh_actions()

    def _sync_rows(self) -> None:
        """按当前模式显示/隐藏设置行（同时隐藏标签，避免留空行）。"""
        is_face = self._is_face_mode() if hasattr(self, "mode_combo") else False
        is_ai = self._is_ai_mode() if hasattr(self, "mode_combo") else False
        is_scale = self.target_combo.currentData() == "scale" and not is_face
        is_video = self.kind == "video" and not is_face

        rows = [
            (self.ai_model_combo, is_ai),
            (self.fidelity_spin, is_face),
            (self.target_combo, not is_face),
            (self.scale_spin, is_scale),
            (self.crf_spin, is_video),
        ]
        for widget, visible in rows:
            widget.setVisible(visible)
            try:
                self.form.setRowVisible(widget, visible)
            except Exception:  # noqa: BLE001
                widget.setVisible(visible)

        sharpen_check = getattr(self, "sharpen_check", None)
        if sharpen_check is not None:
            sharpen_check.setVisible(not is_face)
        consent_check = getattr(self, "face_consent_check", None)
        if consent_check is not None:
            consent_check.setVisible(is_face)

    def _update_prediction(self) -> None:
        if self._is_face_mode():
            if self.src_size:
                self.predict_label.setText(
                    f"输出尺寸保持 {self.src_size[0]} × {self.src_size[1]}；仅融合增强检测到的人脸区域。"
                )
            else:
                self.predict_label.setText("")
            return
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

    def _on_option_changed(self) -> None:
        self.scale_spin.setEnabled(self.target_combo.currentData() == "scale" and not self._busy)
        self._sync_rows()
        self._update_prediction()

    def _current_target(self) -> tuple[str, int | float]:
        data = self.target_combo.currentData()
        if data == "scale":
            return "scale", float(self.scale_spin.value())
        return "short_side", int(str(data)[1:])

    def refresh_actions(self) -> None:
        face_mode = self._is_face_mode() if hasattr(self, "mode_combo") else False
        face_ready = (
            not face_mode
            or (self.kind == "image" and self.face_consent_check.isChecked())
        )
        self.hd_btn.setEnabled(
            bool(self.input_path) and not self._busy and face_ready
            and not (face_mode and self.kind == "video")
        )
        self.open_btn.setEnabled(not self._busy)
        self.scale_spin.setEnabled(
            self.target_combo.currentData() == "scale" and not self._busy and not face_mode
        )
        if hasattr(self, "crf_spin"):
            self.crf_spin.setEnabled(not self._busy and not face_mode)
        if hasattr(self, "fidelity_spin"):
            self.fidelity_spin.setEnabled(not self._busy)
        if hasattr(self, "open_out_btn"):
            self.open_out_btn.setEnabled(bool(self._last_output) and not self._busy)
        if hasattr(self, "compare_btn"):
            self.compare_btn.setEnabled(
                bool(self._last_output) and Path(str(self._last_output)).exists() and not self._busy
            )

    def _run_face(self) -> None:
        if self._busy or not self.input_path or self.kind != "image":
            return
        if not self.face_consent_check.isChecked():
            QMessageBox.warning(
                self,
                "需要素材授权确认",
                "请先确认你拥有该图片或已取得人物授权，并且仅用于合法的人脸画质修复。",
            )
            return

        from app.ui.model_dialog import ensure_model_ready

        model_key = ensure_model_ready(
            self, "face_restore", keys=["codeformer-v010"]
        )
        if not model_key:
            self._set_status("已取消：CodeFormer 模型尚未下载。下载并确认非商用许可后可再次点击。")
            return
        landmark_key = ensure_model_ready(self, "face", keys=["yunet-face"])
        if not landmark_key:
            self._set_status("已取消：YuNet 人脸关键点模型尚未下载。")
            return

        ext = Path(self.input_path).suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"):
            ext = ".png"
        initial = default_output_path(self.input_path, "_face_restore", ext)
        path, _ = QFileDialog.getSaveFileName(
            self, "导出人脸增强结果", str(initial), f"图片文件 (*{ext})"
        )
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
        fidelity = float(self.fidelity_spin.value())

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            from app.engines.face_restore import restore_image_file
            from app.engines.model_manager import model_path

            def face_progress(index: int, total: int, message: str) -> None:
                pct = int(index * 100 / max(1, total))
                progress(pct, 100, message)

            result = restore_image_file(
                src,
                dst,
                model_path(model_key),
                fidelity=fidelity,
                progress_cb=face_progress,
                cancel_event=cancel,
            )
            return result["output"]

        def done(saved):
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self._last_output = str(saved)
            self.open_out_btn.setEnabled(True)
            self.compare_btn.setEnabled(True)
            self.info_label.setText(f"已导出：{Path(saved).name}\nAI 增强结果，非原始影像还原。")
            self._set_status(f"人脸增强完成：{saved}")

        self.start_job(job, done)
        self._set_status("正在进行 CodeFormer 人脸增强…")

    def _on_run(self) -> None:
        if self._busy or not self.input_path or not self.kind:
            return
        if self._is_face_mode():
            self._run_face()
            return
        mode, value = self._current_target()
        try:
            if self.src_size is None:
                raise ValueError("缺少源分辨率")
            if mode == "scale":
                tw, th = compute_target(self.src_size[0], self.src_size[1], scale=value)
            else:
                tw, th = compute_target(self.src_size[0], self.src_size[1], short_side=int(value))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.information(self, "无法放大", str(exc))
            return
        ai_mode = self._is_ai_mode()
        model_key = ""
        if ai_mode:
            from app.ui.model_dialog import ensure_model_ready

            model_key = ensure_model_ready(self, "superres", keys=[str(self.ai_model_combo.currentData())])
            if not model_key:
                self._set_status("已取消：AI 超分模型尚未下载。下载后可再次点击。")
                return
        ext = Path(self.input_path).suffix.lower() if self.kind == "image" else ".mp4"
        if self.kind == "image" and ext not in (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".avif"):
            ext = ".png"
        suffix_tag = "_ai_hd" if ai_mode else "_fast_hd"
        initial = default_output_path(self.input_path, suffix_tag, ext)
        label = "图片文件" if self.kind == "image" else "MP4 视频"
        title = "导出 AI 超分结果" if ai_mode else "导出快速高清结果"
        path, _ = QFileDialog.getSaveFileName(self, title, str(initial), f"{label} (*{ext})")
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
            if ai_mode:
                from app.engines.model_manager import model_path
                from app.engines.superres import upscale_image_file, upscale_video_file

                arch = "x4plus" if model_key == "real-esrgan-x4plus" else "x4v3"
                weights = str(model_path(model_key))
                if self.kind == "image":
                    return upscale_image_file(
                        src,
                        dst,
                        weights_path=weights,
                        arch=arch,
                        out_scale=tw / float(self.src_size[0]),
                        sharp=bool(kwargs["sharpen"]),
                        progress_cb=wrap_progress(progress),
                        cancel_event=cancel,
                    )
                return upscale_video_file(
                    src,
                    dst,
                    weights_path=weights,
                    arch=arch,
                    crf=int(kwargs["crf"]),
                    progress_cb=wrap_progress(progress),
                    cancel_event=cancel,
                    **({"scale": kwargs["scale"]} if "scale" in kwargs else {"short_side": kwargs["short_side"]}),
                )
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
            self._set_status(f"{'AI 超分' if ai_mode else '快速高清'}完成：{saved}")
            self._last_output = str(saved)
            self.open_out_btn.setEnabled(True)
            if hasattr(self, "compare_btn"):
                self.compare_btn.setEnabled(True)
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
