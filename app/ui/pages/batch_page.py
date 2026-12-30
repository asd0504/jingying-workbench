"""批量处理页：多文件 / 文件夹队列、暂停取消重试、预设与 `.jingying.json` 工程。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.engines.batch import (
    ALL_INPUT_SUFFIXES,
    WORKFLOWS,
    BatchTask,
    collect_input_files,
    run_batch,
)
from app.ui.pages.shared import (
    MainCard,
    SideCard,
    header_block,
    open_in_explorer,
    section_label,
)

APP_PROJECT_TAG = "JingYing"
PROJECT_VERSION = 1

STATUS_LABELS = {
    "pending": "待处理",
    "running": "处理中",
    "done": "完成",
    "failed": "失败",
    "cancelled": "已取消",
}


class BatchWorker(QThread):
    task_changed = Signal(int, str, str)
    overall = Signal(int, int, str)
    done = Signal(object)

    def __init__(
        self,
        tasks: list[BatchTask],
        output_dir: str | None,
        pause_event: threading.Event,
        cancel_event: threading.Event,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.tasks = tasks
        self.output_dir = output_dir
        self.pause_event = pause_event
        self.cancel_event = cancel_event

    def run(self) -> None:  # noqa: D401
        try:
            summary = run_batch(
                self.tasks,
                output_dir=self.output_dir or None,
                work_dir=Path(tempfile.gettempdir()) / "jingying_batch_tmp",
                progress_cb=lambda done, total, msg: self.overall.emit(int(done), int(total), str(msg)),
                task_cb=lambda uid, status, msg: self.task_changed.emit(int(uid), str(status), str(msg)),
                cancel_event=self.cancel_event,
                pause_event=self.pause_event,
            )
        except Exception as exc:  # noqa: BLE001
            summary = {"error": str(exc)}
        self.done.emit(summary)


class BatchPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._files: list[str] = []
        self._tasks: dict[int, BatchTask] = {}
        self._worker: BatchWorker | None = None
        self._running = False
        self._pause_event: threading.Event | None = None
        self._cancel_event: threading.Event | None = None
        self._last_output_dir: str = ""
        self._last_project_path: str = ""
        self.last_dir = Path.home() / "Downloads"
        self._param_pages: dict[str, int] = {}
        self._build_ui()
        self._sync_workflow_ui()

    # ---------- 界面 ----------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(12)
        outer.addWidget(
            header_block(
                "批量处理",
                "把同类文件或整个文件夹一次排队处理：支持暂停 / 取消 / 失败重试、逐条错误原因与一键打开输出目录；只写新文件，不覆盖源文件。",
            )[0]
        )

        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        left = MainCard()
        body.addWidget(left, 1)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.add_files_btn = QPushButton("添加文件")
        self.add_files_btn.setObjectName("primaryBtn")
        self.add_files_btn.clicked.connect(self._pick_files)
        self.add_folder_btn = QPushButton("添加文件夹")
        self.add_folder_btn.clicked.connect(self._pick_folder)
        self.remove_btn = QPushButton("移除所选")
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_btn = QPushButton("清空列表")
        self.clear_btn.clicked.connect(self._clear_files)
        bar.addWidget(self.add_files_btn)
        bar.addWidget(self.add_folder_btn)
        bar.addWidget(self.remove_btn)
        bar.addWidget(self.clear_btn)
        bar.addStretch(1)
        self.count_label = QLabel("共 0 个文件")
        self.count_label.setObjectName("statusLabel")
        bar.addWidget(self.count_label)
        left.body.addLayout(bar)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["文件", "状态", "说明 / 输出"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 76)
        left.body.addWidget(self.table, 1)
        self.hint_label = QLabel("提示：也可以直接把多个文件或文件夹拖进主窗口，会自动进入批量队列。")
        self.hint_label.setObjectName("hintLabel")
        self.hint_label.setWordWrap(True)
        left.body.addWidget(self.hint_label)

        out_row = QHBoxLayout()
        out_row.setSpacing(8)
        out_lbl = QLabel("输出目录")
        out_lbl.setObjectName("sectionTitle")
        self.outdir_edit = QLineEdit()
        self.outdir_edit.setPlaceholderText("留空 = 输出到每个源文件所在目录")
        self.outdir_edit.setToolTip("批量输出统一放到此文件夹；不会覆盖已有文件，重名自动追加序号")
        self.outdir_btn = QPushButton("选择…")
        self.outdir_btn.clicked.connect(self._pick_outdir)
        self.open_output_btn = QPushButton("打开输出目录")
        self.open_output_btn.clicked.connect(self._open_output_dir)
        out_row.addWidget(out_lbl)
        out_row.addWidget(self.outdir_edit, 1)
        out_row.addWidget(self.outdir_btn)
        out_row.addWidget(self.open_output_btn)
        left.body.addLayout(out_row)

        side = SideCard(width=360)
        body.addWidget(side)

        side.body.addWidget(section_label("处理工作流"))
        self.workflow_combo = QComboBox()
        for wid, wf in WORKFLOWS.items():
            self.workflow_combo.addItem(wf["label"], wid)
        self.workflow_combo.currentIndexChanged.connect(self._on_workflow_changed)
        side.body.addWidget(self.workflow_combo)
        self.workflow_note = QLabel("")
        self.workflow_note.setObjectName("hintLabel")
        self.workflow_note.setWordWrap(True)
        side.body.addWidget(self.workflow_note)
        self.param_stack = QStackedWidget()
        self._build_param_pages()
        side.body.addWidget(self.param_stack)

        side.body.addSpacing(4)
        side.body.addWidget(section_label("工程与预设"))
        proj_row = QHBoxLayout()
        proj_row.setSpacing(8)
        self.save_project_btn = QPushButton("保存工程…")
        self.save_project_btn.clicked.connect(self._on_save_project)
        self.load_project_btn = QPushButton("打开工程…")
        self.load_project_btn.clicked.connect(self._on_load_project)
        proj_row.addWidget(self.save_project_btn)
        proj_row.addWidget(self.load_project_btn)
        side.body.addLayout(proj_row)
        proj_hint = QLabel("工程文件 .jingying.json 会保存文件清单、工作流、参数与输出目录。")
        proj_hint.setObjectName("hintLabel")
        proj_hint.setWordWrap(True)
        side.body.addWidget(proj_hint)

        self.start_btn = QPushButton("开始批量处理")
        self.start_btn.setObjectName("primaryBtn")
        self.start_btn.clicked.connect(self._start_batch)
        side.body.addWidget(self.start_btn)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        side.body.addWidget(self.progress_bar)

        run_row = QHBoxLayout()
        run_row.setSpacing(8)
        self.pause_btn = QPushButton("暂停")
        self.pause_btn.setEnabled(False)
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("dangerBtn")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_batch)
        self.retry_btn = QPushButton("重试失败项")
        self.retry_btn.setEnabled(False)
        self.retry_btn.clicked.connect(self._retry_failed)
        run_row.addWidget(self.pause_btn)
        run_row.addWidget(self.cancel_btn)
        run_row.addWidget(self.retry_btn)
        side.body.addLayout(run_row)

        self.status_label = QLabel("加入文件或文件夹后开始批量处理。")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumHeight(48)
        side.body.addWidget(self.status_label)
        side.body.addStretch(1)

    def _new_form_page(self) -> tuple[QWidget, QFormLayout]:
        w = QWidget()
        form = QFormLayout(w)
        form.setContentsMargins(0, 4, 0, 4)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        return w, form

    def _add_param_page(self, kind: str, widget: QWidget) -> None:
        self._param_pages[kind] = self.param_stack.count()
        self.param_stack.addWidget(widget)

    def _build_param_pages(self) -> None:
        # 快速高清
        w, form = self._new_form_page()
        self.b_hd_target = QComboBox()
        self.b_hd_target.addItem("短边 1080", "s1080")
        self.b_hd_target.addItem("短边 1440", "s1440")
        self.b_hd_target.addItem("短边 2160（4K）", "s2160")
        self.b_hd_target.addItem("自定义倍率", "scale")
        self.b_hd_scale = QDoubleSpinBox()
        self.b_hd_scale.setRange(1.1, 4.0)
        self.b_hd_scale.setSingleStep(0.1)
        self.b_hd_scale.setValue(1.5)
        self.b_hd_scale.setSuffix(" ×")
        self.b_hd_scale.setEnabled(False)
        self.b_hd_target.currentIndexChanged.connect(self._sync_batch_hd_rows)
        self.b_hd_scale_label = QLabel("倍率")
        self.b_hd_crf = QSpinBox()
        self.b_hd_crf.setRange(12, 30)
        self.b_hd_crf.setValue(18)
        self.b_hd_sharpen = QCheckBox("轻度锐化（unsharp）")
        self.b_hd_sharpen.setChecked(True)
        form.addRow("目标尺寸", self.b_hd_target)
        form.addRow(self.b_hd_scale_label, self.b_hd_scale)
        form.addRow("视频 CRF", self.b_hd_crf)
        form.addRow("", self.b_hd_sharpen)
        self._add_param_page("hd", w)

        # 格式转换
        w, form = self._new_form_page()
        self.b_convert_format = QComboBox()
        groups = [
            ("自动（按文件类型默认）", "auto"),
            ("图片 · PNG", ".png"),
            ("图片 · JPEG", ".jpg"),
            ("图片 · WebP", ".webp"),
            ("音频 · MP3", ".mp3"),
            ("音频 · M4A", ".m4a"),
            ("音频 · WAV", ".wav"),
            ("音频 · FLAC", ".flac"),
            ("视频 · MP4", ".mp4"),
            ("视频 · MKV", ".mkv"),
            ("视频 · MOV", ".mov"),
            ("视频 · WebM", ".webm"),
            ("视频 · GIF", ".gif"),
            ("文稿 · DOCX", ".docx"),
            ("文稿 · TXT", ".txt"),
            ("文稿 · Markdown", ".md"),
            ("文稿 · HTML", ".html"),
        ]
        for label, data in groups:
            self.b_convert_format.addItem(label, data)
        self.b_convert_fast = QCheckBox("快速无损（音视频不重编码）")
        self.b_convert_fast.setChecked(True)
        self.b_convert_quality = QSpinBox()
        self.b_convert_quality.setRange(1, 100)
        self.b_convert_quality.setValue(92)
        form.addRow("目标格式", self.b_convert_format)
        form.addRow("图片质量", self.b_convert_quality)
        form.addRow("", self.b_convert_fast)
        self._add_param_page("convert", w)

        # 文稿净化
        w, form = self._new_form_page()
        self.b_doc_fix = QCheckBox("格式修正")
        self.b_doc_fix.setChecked(True)
        self.b_doc_ai = QCheckBox("去除 AI 格式和水印")
        self.b_doc_ai.setChecked(True)
        self.b_doc_format = QComboBox()
        self.b_doc_format.addItem("Word 文稿 (.docx)", "docx")
        self.b_doc_format.addItem("纯文本 (.txt)", "txt")
        form.addRow("", self.b_doc_fix)
        form.addRow("", self.b_doc_ai)
        form.addRow("输出格式", self.b_doc_format)
        self._add_param_page("doc_clean", w)

        # 分离音视频
        w, form = self._new_form_page()
        self.b_av_video = QCheckBox("导出无声视频（.mp4）")
        self.b_av_video.setChecked(True)
        self.b_av_audio = QCheckBox("导出音频")
        self.b_av_audio.setChecked(True)
        self.b_av_format = QComboBox()
        for label, data in [
            ("无损复制（沿用原编码）", "copy"),
            ("MP3", "mp3"),
            ("M4A", "m4a"),
            ("WAV", "wav"),
            ("FLAC", "flac"),
            ("Opus", "opus"),
        ]:
            self.b_av_format.addItem(label, data)
        form.addRow("", self.b_av_video)
        form.addRow("", self.b_av_audio)
        form.addRow("音频格式", self.b_av_format)
        self._add_param_page("av_split", w)

        # 固定预设说明
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 6, 0, 6)
        self.preset_note = QLabel("")
        self.preset_note.setObjectName("hintLabel")
        self.preset_note.setWordWrap(True)
        lay.addWidget(self.preset_note)
        self._add_param_page("none", w)

    def _sync_batch_hd_rows(self) -> None:
        is_scale = self.b_hd_target.currentData() == "scale"
        self.b_hd_scale.setEnabled(is_scale)
        self.b_hd_scale_label.setVisible(is_scale)
        self.b_hd_scale.setVisible(is_scale)

    def _on_workflow_changed(self) -> None:
        if self._running:
            return
        self._sync_workflow_ui()
        if self._files:
            self._reset_task_state()

    def _sync_workflow_ui(self) -> None:
        wid = self.workflow_combo.currentData() or "hd"
        wf = WORKFLOWS[wid]
        self.param_stack.setCurrentIndex(self._param_pages.get(wf.get("param_kind", "none"), 0))
        if wid == "hd":
            self.workflow_note.setText("按短边或倍率用 Lanczos 放大；图片输出原格式，视频输出 MP4（不包含 AI 超分）。")
        elif wid == "ai_superres":
            self.workflow_note.setText("AI 超分（Real-ESRGAN x4plus）：按上方目标尺寸推理放大，模型需先在设置页或快速高清页下载；输出后缀 _ai_hd。")
        elif wid == "privacy_mask":
            self.workflow_note.setText("隐私打码（自动人脸 + 敏感文字）：固定使用马赛克遮挡（块 16px、外扩 4px），模型需先按需下载 YuNet 与 RapidOCR；输出后缀 _privacy。")
        elif wid == "convert":
            self.workflow_note.setText("自动模式：图片→PNG、音频→MP3、视频→MP4、文稿→DOCX；源文件已是对应格式时自动换一个常用格式。")
        elif wid == "doc_clean":
            self.workflow_note.setText("仅支持 .docx / .txt / .md，格式修正与去 AI 格式/水印合并处理，输出标准文稿。")
        elif wid == "av_split":
            self.workflow_note.setText("把视频拆成无声视频和独立音轨；无损复制默认自动伪装扩展名。")
        else:
            self.preset_note.setText(wf.get("note", ""))
            self.workflow_note.setText("固定串联工作流：自动执行多步并输出到最终格式。")
        self._sync_batch_hd_rows()

    def current_params(self) -> dict:
        wid = self.workflow_combo.currentData() or "hd"
        if wid in ("hd", "ai_superres"):
            target = self.b_hd_target.currentData()
            if target == "scale":
                data = {
                    "short_side": None,
                    "scale": float(self.b_hd_scale.value()),
                    "sharpen": self.b_hd_sharpen.isChecked(),
                    "crf": int(self.b_hd_crf.value()),
                }
            else:
                data = {
                    "short_side": int(str(target).lstrip("s")),
                    "scale": None,
                    "sharpen": self.b_hd_sharpen.isChecked(),
                    "crf": int(self.b_hd_crf.value()),
                }
            if wid == "ai_superres":
                data["model_key"] = "real-esrgan-x4plus"
            return data
        if wid == "convert":
            return {
                "target_format": self.b_convert_format.currentData(),
                "fast_copy": self.b_convert_fast.isChecked(),
                "quality": int(self.b_convert_quality.value()),
            }
        if wid == "doc_clean":
            return {
                "fix_format": self.b_doc_fix.isChecked(),
                "remove_ai": self.b_doc_ai.isChecked(),
                "output_format": self.b_doc_format.currentData(),
            }
        if wid == "av_split":
            return {
                "export_video": self.b_av_video.isChecked(),
                "export_audio": self.b_av_audio.isChecked(),
                "audio_format": self.b_av_format.currentData(),
                "audio_track": 0,
            }
        return {}

    # ---------- 文件列表 ----------
    def _pick_files(self) -> None:
        if self._running:
            return
        exts = sorted(ALL_INPUT_SUFFIXES)
        pattern = " ".join(f"*{e}" for e in exts)
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择要批量处理的文件", str(self.last_dir), f"支持的文件 ({pattern});;所有文件 (*)"
        )
        if paths:
            self.last_dir = Path(paths[0]).parent
            self.add_paths(paths)

    def _pick_folder(self) -> None:
        if self._running:
            return
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹（含子文件夹）", str(self.last_dir))
        if folder:
            self.last_dir = Path(folder)
            self.add_paths([folder])

    def add_paths(self, paths: list[str]) -> int:
        """加入文件/文件夹（文件夹递归），返回新增数量。"""
        if self._running:
            return 0
        found = collect_input_files(paths)
        existing = {str(Path(p).resolve()) for p in self._files}
        added = 0
        for f in found:
            key = str(Path(f).resolve())
            if key in existing:
                continue
            existing.add(key)
            self._files.append(f)
            added += 1
        if added:
            self._reset_task_state()
            self._rebuild_table()
            self.status_label.setText(f"已加入 {added} 个文件，共 {len(self._files)} 个。")
        elif not found:
            self.status_label.setText("没有找到支持的文件（图片 / 音频 / 视频 / 文稿）。")
        return added

    def _remove_selected(self) -> None:
        if self._running:
            return
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            self.status_label.setText("请先在列表中选中要移除的文件。")
            return
        for r in rows:
            if 0 <= r < len(self._files):
                self._files.pop(r)
        self._reset_task_state()
        self._rebuild_table()
        self.status_label.setText(f"已移除 {len(rows)} 个文件，剩余 {len(self._files)} 个。")

    def _clear_files(self) -> None:
        if self._running:
            return
        self._files.clear()
        self._reset_task_state()
        self._rebuild_table()
        self.status_label.setText("列表已清空。")

    def _reset_task_state(self) -> None:
        self._tasks = {}
        self.retry_btn.setEnabled(False)

    def _rebuild_table(self) -> None:
        self.table.setRowCount(len(self._files))
        for i, path in enumerate(self._files):
            item = QTableWidgetItem(Path(path).name)
            item.setToolTip(path)
            self.table.setItem(i, 0, item)
            self.table.setItem(i, 1, QTableWidgetItem(self._row_status(i, "pending")))
            self.table.setItem(i, 2, QTableWidgetItem(""))
        self.count_label.setText(f"共 {len(self._files)} 个文件")

    def _row_status(self, row: int, status: str) -> str:
        task = self._tasks.get(row)
        return STATUS_LABELS.get(task.status if task else status, status)

    def _update_row(self, uid: int, status: str, message: str) -> None:
        if uid < 0 or uid >= self.table.rowCount():
            return
        st_item = self.table.item(uid, 1)
        if st_item is None:
            st_item = QTableWidgetItem()
            self.table.setItem(uid, 1, st_item)
        st_item.setText(STATUS_LABELS.get(status, status))
        msg_item = self.table.item(uid, 2)
        if msg_item is None:
            msg_item = QTableWidgetItem()
            self.table.setItem(uid, 2, msg_item)
        msg_item.setText(message)
        msg_item.setToolTip(message)
        self.table.viewport().update()

    def _pick_outdir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择输出目录", self.outdir_edit.text().strip() or str(self.last_dir))
        if folder:
            self.outdir_edit.setText(folder)

    def _open_output_dir(self) -> None:
        candidate = self._last_output_dir if self._running else (self.outdir_edit.text().strip() or self._last_output_dir)
        if candidate:
            try:
                open_in_explorer(candidate)
                return
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "打开失败", str(exc))
                return
        # 没有统一输出目录时，尝试定位最后一个已完成文件的输出
        for task in self._tasks.values():
            if task.outputs:
                open_in_explorer(task.outputs[0])
                return
        self.status_label.setText("还没有可打开的输出目录。")

    # ---------- 工程 ----------
    def export_project(self, path: str | os.PathLike[str]) -> str:
        p = Path(path)
        if not str(p).lower().endswith(".jingying.json"):
            p = p.with_suffix(".jingying.json") if p.suffix.lower() == ".json" else Path(str(p) + ".jingying.json")
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "app": APP_PROJECT_TAG,
            "version": PROJECT_VERSION,
            "workflow": self.workflow_combo.currentData() or "hd",
            "params": self.current_params(),
            "output_dir": self.outdir_edit.text().strip(),
            "files": list(self._files),
        }
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self._last_project_path = str(p)
        return str(p)

    def import_project(self, path: str | os.PathLike[str]) -> dict:
        p = Path(path)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"无法读取工程文件：{exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("工程文件格式不正确（顶层应为对象）。")
        wid = str(data.get("workflow") or "")
        if wid not in WORKFLOWS:
            raise ValueError(f"工程里的工作流不存在：{wid or '空'}")
        params = data.get("params") or {}
        if not isinstance(params, dict):
            raise ValueError("工程里的参数格式不正确。")
        raw_files = data.get("files") or []
        if not isinstance(raw_files, list):
            raise ValueError("工程里的文件列表格式不正确。")
        files: list[str] = []
        seen: set[str] = set()
        skipped = 0
        for raw in raw_files:
            f = Path(str(raw))
            if not f.is_file() or f.suffix.lower() not in ALL_INPUT_SUFFIXES:
                skipped += 1
                continue
            key = str(f.resolve())
            if key not in seen:
                seen.add(key)
                files.append(str(f))
        self._apply_ui_params(wid, params)
        self.outdir_edit.setText(str(data.get("output_dir") or ""))
        self._files = files
        self._reset_task_state()
        self._rebuild_table()
        self._last_project_path = str(p)
        self.last_dir = p.parent
        msg = f"已载入工程：{len(files)} 个文件"
        if skipped:
            msg += f"（{skipped} 个不存在或格式不支持的文件已跳过）"
        self.status_label.setText(msg + "。")
        return {"files": len(files), "skipped": skipped, "workflow": wid}

    def _apply_ui_params(self, workflow_id: str, params: dict) -> None:
        idx = self.workflow_combo.findData(workflow_id)
        if idx >= 0:
            self.workflow_combo.blockSignals(True)
            self.workflow_combo.setCurrentIndex(idx)
            self.workflow_combo.blockSignals(False)
        self._sync_workflow_ui()
        if workflow_id in ("hd", "ai_superres"):
            scale = params.get("scale")
            if scale not in (None, ""):
                self.b_hd_target.setCurrentIndex(self.b_hd_target.findData("scale"))
                try:
                    self.b_hd_scale.setValue(float(scale))
                except (TypeError, ValueError):
                    pass
            else:
                short = params.get("short_side") or 1080
                i = self.b_hd_target.findData(f"s{int(short)}")
                self.b_hd_target.setCurrentIndex(i if i >= 0 else 0)
            self.b_hd_crf.setValue(int(params.get("crf", 18)))
            self.b_hd_sharpen.setChecked(bool(params.get("sharpen", True)))
            self._sync_batch_hd_rows()
        elif workflow_id == "convert":
            i = self.b_convert_format.findData(params.get("target_format", "auto"))
            self.b_convert_format.setCurrentIndex(i if i >= 0 else 0)
            self.b_convert_fast.setChecked(bool(params.get("fast_copy", True)))
            self.b_convert_quality.setValue(int(params.get("quality", 92)))
        elif workflow_id == "doc_clean":
            self.b_doc_fix.setChecked(bool(params.get("fix_format", True)))
            self.b_doc_ai.setChecked(bool(params.get("remove_ai", True)))
            i = self.b_doc_format.findData(params.get("output_format", "docx"))
            self.b_doc_format.setCurrentIndex(i if i >= 0 else 0)
        elif workflow_id == "av_split":
            self.b_av_video.setChecked(bool(params.get("export_video", True)))
            self.b_av_audio.setChecked(bool(params.get("export_audio", True)))
            i = self.b_av_format.findData(params.get("audio_format", "copy"))
            self.b_av_format.setCurrentIndex(i if i >= 0 else 0)

    def _on_save_project(self) -> None:
        if self._running:
            return
        default = self._last_project_path or str(self.last_dir / "净影工程.jingying.json")
        path, _ = QFileDialog.getSaveFileName(
            self, "保存净影工程", default, "净影工程 (*.jingying.json);;JSON 文件 (*.json)"
        )
        if not path:
            return
        try:
            saved = self.export_project(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self.status_label.setText(f"工程已保存：{saved}")

    def _on_load_project(self) -> None:
        if self._running:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "打开净影工程", str(self.last_dir), "净影工程 (*.jingying.json);;JSON 文件 (*.json)"
        )
        if not path:
            return
        try:
            self.import_project(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "打开工程失败", str(exc))
            self.status_label.setText(f"打开工程失败：{exc}")

    # ---------- 执行 ----------
    def _set_controls_enabled(self, enabled: bool) -> None:
        for w in (
            self.add_files_btn,
            self.add_folder_btn,
            self.remove_btn,
            self.clear_btn,
            self.workflow_combo,
            self.save_project_btn,
            self.load_project_btn,
            self.outdir_edit,
            self.outdir_btn,
            self.start_btn,
            self.param_stack,
        ):
            w.setEnabled(enabled)
        self.table.setEnabled(enabled)

    def _start_batch(self) -> None:
        if self._running:
            return
        if not self._files:
            self.status_label.setText("请先添加文件或文件夹。")
            return
        wid = self.workflow_combo.currentData() or "hd"
        params = self.current_params()
        if wid == "doc_clean" and not params.get("fix_format") and not params.get("remove_ai"):
            self.status_label.setText("文稿净化请至少勾选「格式修正」或「去除 AI 格式和水印」。")
            return
        if wid == "av_split" and not params.get("export_video") and not params.get("export_audio"):
            self.status_label.setText("分离音视频请至少选择导出视频或音频。")
            return
        out_text = self.outdir_edit.text().strip()
        out_dir: str | None = None
        if out_text:
            p = Path(out_text)
            try:
                p.mkdir(parents=True, exist_ok=True)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "输出目录不可用", str(exc))
                return
            out_dir = str(p)

        self._tasks = {
            i: BatchTask(uid=i, input_path=path, workflow=wid, params=dict(params))
            for i, path in enumerate(self._files)
        }
        for i in range(len(self._files)):
            self._update_row(i, "pending", "")
        self._start_worker(list(self._tasks.values()), out_dir)

    def _start_worker(self, tasks: list[BatchTask], output_dir: str | None) -> None:
        self._running = True
        self._pause_event = threading.Event()
        self._cancel_event = threading.Event()
        self._last_output_dir = output_dir or ""
        self._set_controls_enabled(False)
        self.pause_btn.setEnabled(True)
        self.pause_btn.setText("暂停")
        self.cancel_btn.setEnabled(True)
        self.retry_btn.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, max(1, len(tasks) * 100))
        self.progress_bar.setValue(0)
        self.status_label.setText(f"开始处理 {len(tasks)} 个文件…")
        worker = BatchWorker(tasks, output_dir, self._pause_event, self._cancel_event, self)
        self._worker = worker
        worker.task_changed.connect(self._on_task_changed)
        worker.overall.connect(self._on_overall_progress)
        worker.done.connect(self._on_batch_done)
        worker.finished.connect(self._on_worker_finished)
        worker.start()

    def _on_overall_progress(self, done: int, total: int, msg: str) -> None:
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(max(0, min(total, done)))
        if msg:
            self.status_label.setText(msg)

    def _on_task_changed(self, uid: int, status: str, msg: str) -> None:
        task = self._tasks.get(uid)
        if task is not None:
            task.status = status
            task.message = msg
        self._update_row(uid, status, msg)

    def _on_batch_done(self, summary: dict) -> None:
        self._running = False
        self._set_controls_enabled(True)
        self.pause_btn.setEnabled(False)
        self.pause_btn.setText("暂停")
        self.cancel_btn.setEnabled(False)
        if "error" in summary:
            self.progress_bar.setVisible(False)
            self.status_label.setText(f"批量处理失败：{summary['error']}")
            self.retry_btn.setEnabled(any(t.status == "failed" for t in self._tasks.values()))
            return
        done = sum(1 for t in self._tasks.values() if t.status == "done")
        failed = sum(1 for t in self._tasks.values() if t.status == "failed")
        cancelled = sum(1 for t in self._tasks.values() if t.status == "cancelled")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if failed == 0 and cancelled == 0 else self.progress_bar.value())
        text = f"批量处理结束：成功 {done}"
        if failed:
            text += f" · 失败 {failed}"
        if cancelled:
            text += f" · 已取消 {cancelled}"
        if failed:
            text += "；可点「重试失败项」重新处理失败文件。"
        self.status_label.setText(text)
        self.retry_btn.setEnabled(failed > 0)
        self._set_last_progress_marker()

    def _set_last_progress_marker(self) -> None:
        # 完成后把进度条归一化为百分比（原本 total = 文件数 × 100，避免停留在中间刻度）
        self.progress_bar.setRange(0, 100)
        done = sum(1 for t in self._tasks.values() if t.status in ("done", "failed", "cancelled"))
        total = max(1, len(self._tasks))
        self.progress_bar.setValue(int(done * 100 / total))

    def _on_worker_finished(self) -> None:
        worker = self.sender()
        if worker is not self._worker:
            return
        self._worker = None
        if worker is not None:
            worker.deleteLater()

    def _toggle_pause(self) -> None:
        if not self._running or self._pause_event is None:
            return
        if self._pause_event.is_set():
            self._pause_event.clear()
            self.pause_btn.setText("暂停")
            self.status_label.setText("已继续处理…")
        else:
            self._pause_event.set()
            self.pause_btn.setText("继续")
            self.status_label.setText("已请求暂停：当前文件完成后暂停（点「继续」恢复）。")

    def _cancel_batch(self) -> None:
        if not self._running or self._cancel_event is None:
            return
        self._cancel_event.set()
        if self._pause_event is not None:
            self._pause_event.clear()
        self.pause_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.status_label.setText("正在取消…")

    def _retry_failed(self) -> None:
        if self._running or (self._worker is not None and self._worker.isRunning()):
            return
        failed = [t for t in self._tasks.values() if t.status == "failed"]
        if not failed:
            self.status_label.setText("没有需要重试的失败项。")
            return
        for t in failed:
            t.status = "pending"
            t.message = ""
            t.outputs = []
            self._update_row(t.uid, "pending", "")
        out_dir = self.outdir_edit.text().strip() or self._last_output_dir
        if out_dir and not Path(out_dir).exists():
            try:
                Path(out_dir).mkdir(parents=True, exist_ok=True)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "输出目录不可用", str(exc))
                return
        self._start_worker(failed, out_dir or None)

    def shutdown(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            if self._cancel_event is not None:
                self._cancel_event.set()
            if self._pause_event is not None:
                self._pause_event.clear()
            if not self._worker.wait(8000):
                self._worker.terminate()
                self._worker.wait(1000)