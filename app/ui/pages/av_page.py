"""分离音视频页：无损提取无声视频 / 音频。"""

from __future__ import annotations

from pathlib import Path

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

from app.engines.av_split import split_av
from app.engines.common import CancelledError, probe_av
from app.engines.convert import VIDEO_SUFFIXES, describe_media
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


class AvSplitPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.input_path: str | None = None
        self.track_count = 0
        self._last_output: str | None = None
        self.last_dir = Path.home() / "Videos"
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(12)
        outer.addWidget(
            header_block(
                "分离音视频",
                "优先使用 FFmpeg 流复制：无声视频不重编码、音频保持原编码；不兼容时自动回退转码。",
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
        side.body.addWidget(section_label("源视频"))
        self.open_btn = QPushButton("打开视频")
        self.open_btn.setObjectName("primaryBtn")
        self.open_btn.clicked.connect(self._pick_file)
        side.body.addWidget(self.open_btn)

        side.body.addSpacing(4)
        side.body.addWidget(section_label("导出内容"))
        self.video_check = QCheckBox("导出无声视频（MP4）")
        self.video_check.setChecked(True)
        self.audio_check = QCheckBox("导出音频")
        self.audio_check.setChecked(True)
        side.body.addWidget(self.video_check)
        side.body.addWidget(self.audio_check)

        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.audio_format_combo = QComboBox()
        self.audio_format_combo.addItem("保持原音频（无损提取）", "copy")
        self.audio_format_combo.addItem("MP3 192k", "mp3")
        self.audio_format_combo.addItem("M4A / AAC 192k", "m4a")
        self.audio_format_combo.addItem("WAV 无损 PCM", "wav")
        self.audio_format_combo.addItem("FLAC 无损压缩", "flac")
        self.audio_format_combo.addItem("Opus 128k", "opus")
        self.track_spin = QSpinBox()
        self.track_spin.setRange(1, 16)
        self.track_spin.setValue(1)
        self.track_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.track_spin.setToolTip("有多条音轨时选择第几条（默认第 1 条）")
        form.addRow("音频格式", self.audio_format_combo)
        form.addRow("音轨序号", self.track_spin)
        side.body.addLayout(form)

        side.body.addWidget(section_label("输出位置"))
        dir_row = QHBoxLayout()
        dir_row.setSpacing(6)
        self.dir_edit = QLineEdit()
        self.dir_edit.setPlaceholderText("默认与原视频同目录")
        self.dir_btn = QPushButton("选择…")
        self.dir_btn.setObjectName("toolBtn")
        self.dir_btn.clicked.connect(self._pick_dir)
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(self.dir_btn)
        side.body.addLayout(dir_row)

        self.run_btn = QPushButton("开始分离")
        self.run_btn.setObjectName("primaryBtn")
        self.run_btn.setEnabled(False)
        self.run_btn.clicked.connect(self._on_run)
        side.body.addWidget(self.run_btn)
        self.open_out_btn = QPushButton("打开输出位置")
        self.open_out_btn.setObjectName("toolBtn")
        self.open_out_btn.setEnabled(False)
        self.open_out_btn.clicked.connect(self._open_output)
        side.body.addWidget(self.open_out_btn)
        self.progress_bar = self.make_progress_bar()
        side.body.addWidget(self.progress_bar)
        side.body.addLayout(self.make_status_area())
        side.body.addStretch(1)

        self.video_check.toggled.connect(self._on_options_changed)
        self.audio_check.toggled.connect(self._on_options_changed)

    def controls_for_busy(self) -> list:
        return [
            self.open_btn,
            self.video_check,
            self.audio_check,
            self.audio_format_combo,
            self.track_spin,
            self.dir_edit,
            self.dir_btn,
            self.run_btn,
            self.open_out_btn,
        ]

    def _open_output(self) -> None:
        if self._last_output:
            try:
                open_in_explorer(self._last_output)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"打开输出位置失败：{exc}")

    def _pick_file(self) -> None:
        pattern = " ".join(f"*{e}" for e in sorted(VIDEO_SUFFIXES))
        path, _ = QFileDialog.getOpenFileName(
            self, "选择视频文件", str(self.last_dir), f"视频文件 ({pattern});;所有文件 (*)"
        )
        if path:
            self.load_path(path)

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择输出目录", self.dir_edit.text() or str(self.last_dir))
        if d:
            self.dir_edit.setText(d)

    def load_path(self, path: str) -> None:
        if self._busy:
            return
        p = Path(path)
        if p.suffix.lower() not in VIDEO_SUFFIXES:
            QMessageBox.information(self, "不支持的格式", "分离音视频仅支持视频文件。")
            return
        try:
            info = probe_av(p)
            if not info["has_video"]:
                raise ValueError("文件没有视频流")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读取视频失败", str(exc))
            return
        self.input_path = str(p)
        self.last_dir = p.parent
        self._last_output = None
        self.open_out_btn.setEnabled(False)
        add_recent(str(p))
        self.track_count = len(info["audio_streams"])
        self.track_spin.setRange(1, max(1, self.track_count))
        self.track_spin.setValue(1)
        audio = info["audio_codec"] if info["has_audio"] else "无音频"
        tracks = f"（{self.track_count} 条音轨）" if self.track_count > 1 else ""
        self.info_label.setText(f"{p.name}\n{describe_media(p)}\n音频：{audio}{tracks}")
        if not info["has_audio"]:
            self.audio_check.setChecked(False)
            self.audio_check.setEnabled(False)
        else:
            self.audio_check.setEnabled(True)
            if not self.video_check.isChecked() and not self.audio_check.isChecked():
                self.audio_check.setChecked(True)
        self._on_options_changed()
        self._set_status("选择要导出的内容后点击「开始分离」。")
        self.refresh_actions()

    def _on_options_changed(self) -> None:
        has_audio = bool(self.input_path) and self.track_count > 0
        self.audio_format_combo.setEnabled(self.audio_check.isChecked() and has_audio and not self._busy)
        self.track_spin.setEnabled(self.audio_check.isChecked() and has_audio and not self._busy)
        self.refresh_actions()

    def refresh_actions(self) -> None:
        loaded = bool(self.input_path)
        any_choice = self.video_check.isChecked() or self.audio_check.isChecked()
        self.run_btn.setEnabled(loaded and any_choice and not self._busy)
        self.open_btn.setEnabled(not self._busy)
        if hasattr(self, "open_out_btn"):
            self.open_out_btn.setEnabled(bool(self._last_output) and not self._busy)

    def _on_run(self) -> None:
        if self._busy or not self.input_path:
            return
        export_video = self.video_check.isChecked()
        export_audio = self.audio_check.isChecked()
        if not export_video and not export_audio:
            QMessageBox.information(self, "请选择导出内容", "至少勾选导出无声视频或导出音频。")
            return
        out_dir = self.dir_edit.text().strip() or None
        audio_format = self.audio_format_combo.currentData()
        track = self.track_spin.value() - 1
        src = self.input_path

        def job(progress, cancel):
            if cancel.is_set():
                raise CancelledError("已取消")
            return split_av(
                src,
                export_video=export_video,
                export_audio=export_audio,
                audio_format=audio_format,
                audio_track=track,
                output_dir=out_dir,
                progress_cb=wrap_progress(progress),
                cancel_event=cancel,
            )

        def done(result: dict):
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            lines = [f"{Path(src).name} 已分离："]
            if result.get("video"):
                lines.append(f"无声视频：{result['video']}")
            if result.get("audio"):
                lines.append(f"音频：{result['audio']}")
            self._set_status("分离完成")
            self.info_label.setText("\n".join(lines))
            self._last_output = result.get("video") or result.get("audio")
            self.open_out_btn.setEnabled(bool(self._last_output))

        self.start_job(job, done)
        self._set_status("正在分离音视频…")