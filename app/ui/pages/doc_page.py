"""文稿净化页：格式修正 + 去 AI 格式与水印，合并为一个模块输出。"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.engines.doc_clean import (
    SUPPORTED_DOC_SUFFIXES,
    build_clean_docx,
    clean_text,
    extract_document,
)
from app.engines.doc_diff import diff_documents
from app.engines.image_ops import default_output_path
from app.ui.pages.shared import MainCard, SideCard, header_block, open_in_explorer, path_label, section_label
from app.ui.recent import add_recent


class DocCleanPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.input_path: str | None = None
        self.source_notes: list[str] = []
        self._original_display = ""
        self._structured_text = ""
        self.last_dir = Path.home() / "Documents"
        self._last_clean = None
        self._last_output: str | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(12)
        outer.addWidget(
            header_block(
                "文稿净化",
                "一个模块同时完成「文稿格式修正」与「去除 AI 格式和水印」，统一输出为干净的标准文稿（DOCX / TXT）。",
            )[0]
        )
        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        left = MainCard()
        self.tabs = QTabWidget()
        self.input_edit = QPlainTextEdit()
        self.input_edit.setPlaceholderText("打开 .docx / .txt / .md 文稿，或直接在这里粘贴文字…")
        self.input_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.output_edit = QPlainTextEdit()
        self.output_edit.setReadOnly(True)
        self.output_edit.setPlaceholderText("点击右侧「预览结果」或「净化并导出」后，这里显示净化后的文稿…")
        self.output_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.diff_view = QTextBrowser()
        self.diff_view.setOpenExternalLinks(False)
        self.diff_view.setPlaceholderText("点击右侧「预览结果」后，这里显示原文与净化稿的差异高亮（红删绿增）…")
        self.tabs.addTab(self.input_edit, "原文 / 粘贴")
        self.tabs.addTab(self.output_edit, "净化结果")
        self.tabs.addTab(self.diff_view, "差异高亮")
        self._diff_html = ""
        left.body.addWidget(self.tabs, 1)
        self.stats_label = QLabel("")
        self.stats_label.setObjectName("statusLabel")
        self.stats_label.setWordWrap(True)
        self.stats_label.setMinimumHeight(34)
        left.body.addWidget(self.stats_label)
        body.addWidget(left, 1)

        side = SideCard()
        body.addWidget(side)
        side.body.addWidget(section_label("源文稿"))
        self.info_label = path_label()
        self.info_label.setText("未选择文件（也可直接粘贴文字）")
        side.body.addWidget(self.info_label)
        self.open_btn = QPushButton("打开文稿")
        self.open_btn.setObjectName("primaryBtn")
        self.open_btn.clicked.connect(self._pick_file)
        side.body.addWidget(self.open_btn)

        side.body.addSpacing(4)
        side.body.addWidget(section_label("合并处理项"))
        self.fix_check = QCheckBox("格式修正")
        self.fix_check.setChecked(True)
        self.fix_check.setToolTip("规范中文标点、清理多余空格/空行/不可见字符，并重建标准中文排版")
        self.ai_check = QCheckBox("去除 AI 格式和水印")
        self.ai_check.setChecked(True)
        self.ai_check.setToolTip("去除 Markdown 标记、装饰 Emoji、AI 生成声明/标签、页眉页脚水印等")
        side.body.addWidget(self.fix_check)
        side.body.addWidget(self.ai_check)

        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.format_combo = QComboBox()
        self.format_combo.addItem("Word 文稿 (.docx)", "docx")
        self.format_combo.addItem("纯文本 (.txt)", "txt")
        form.addRow("输出格式", self.format_combo)
        side.body.addLayout(form)
        self.tip_label = QLabel("DOCX 输出为重建的干净文档：A4、宋体小四、1.5 倍行距、首行缩进 2 字符，不含原页眉页脚/水印/图片。")
        self.tip_label.setObjectName("hintLabel")
        self.tip_label.setWordWrap(True)
        side.body.addWidget(self.tip_label)

        self.preview_btn = QPushButton("预览结果")
        self.preview_btn.setObjectName("secondaryBtn")
        self.preview_btn.clicked.connect(self._on_preview)
        side.body.addWidget(self.preview_btn)
        self.diff_btn = QPushButton("导出差异报告…")
        self.diff_btn.setObjectName("toolBtn")
        self.diff_btn.setToolTip("把原文与净化稿的差异高亮导出为 HTML 报告")
        self.diff_btn.clicked.connect(self._on_export_diff)
        side.body.addWidget(self.diff_btn)
        self.export_btn = QPushButton("净化并导出")
        self.export_btn.setObjectName("primaryBtn")
        self.export_btn.clicked.connect(self._on_export)
        side.body.addWidget(self.export_btn)
        self.open_out_btn = QPushButton("打开输出位置")
        self.open_out_btn.setObjectName("toolBtn")
        self.open_out_btn.setEnabled(False)
        self.open_out_btn.clicked.connect(self._open_output)
        side.body.addWidget(self.open_out_btn)
        side.body.addStretch(1)

        self.fix_check.toggled.connect(self._refresh_actions)
        self.ai_check.toggled.connect(self._refresh_actions)
        self.input_edit.textChanged.connect(self._on_text_changed)

    def _pick_file(self) -> None:
        pattern = " ".join(f"*{e}" for e in sorted(SUPPORTED_DOC_SUFFIXES))
        path, _ = QFileDialog.getOpenFileName(
            self, "选择文稿", str(self.last_dir), f"文稿文件 ({pattern});;所有文件 (*)"
        )
        if path:
            self.load_path(path)

    def load_path(self, path: str) -> None:
        try:
            info = extract_document(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "打开文稿失败", str(exc))
            return
        self.input_path = str(Path(path))
        self.last_dir = Path(path).parent
        self._last_output = None
        self.open_out_btn.setEnabled(False)
        add_recent(str(path))
        self.source_notes = list(info.notes)
        self._original_display = info.raw_text
        self._structured_text = info.structured_text or info.raw_text
        self.input_edit.blockSignals(True)
        self.input_edit.setPlainText(info.raw_text)
        self.input_edit.blockSignals(False)
        self.output_edit.clear()
        self.diff_view.clear()
        self._diff_html = ""
        self._last_clean = None
        p = Path(path)
        default_fmt = "docx" if p.suffix.lower() == ".docx" else "txt"
        idx = self.format_combo.findData(default_fmt)
        if idx >= 0:
            self.format_combo.setCurrentIndex(idx)
        notes = "\n".join(info.notes) if info.notes else "未检测到页眉页脚水印/特别对象"
        self.info_label.setText(f"{p.name}\n{notes}")
        self.stats_label.setText("已载入文稿；点击「预览结果」或「净化并导出」。")
        self.tabs.setCurrentIndex(0)
        self._refresh_actions()

    def _on_text_changed(self) -> None:
        self._last_clean = None
        self._refresh_actions()

    def _refresh_actions(self) -> None:
        has_text = bool(self.input_edit.toPlainText().strip())
        any_option = self.fix_check.isChecked() or self.ai_check.isChecked()
        self.preview_btn.setEnabled(has_text and any_option)
        self.export_btn.setEnabled(has_text and any_option)
        if hasattr(self, "diff_btn"):
            self.diff_btn.setEnabled(has_text and any_option)

    def _compute_clean(self):
        raw = self.input_edit.toPlainText()
        if not raw.strip():
            raise ValueError("没有可净化的文稿内容。")
        if not self.fix_check.isChecked() and not self.ai_check.isChecked():
            raise ValueError("请至少勾选「格式修正」或「去除 AI 格式和水印」中的一项。")
        content = raw
        if self.input_path and raw == self._original_display and self._structured_text:
            content = self._structured_text
        result = clean_text(content, fix_format=self.fix_check.isChecked(), remove_ai=self.ai_check.isChecked())
        result.notes = list(self.source_notes) + result.notes
        self._last_clean = result
        return result

    def _on_preview(self) -> None:
        try:
            result = self._compute_clean()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "净化失败", str(exc))
            return
        self.output_edit.setPlainText(result.text)
        raw = self.input_edit.toPlainText()
        diff = diff_documents(raw, result.text)
        self._diff_html = diff.html
        self.diff_view.setHtml(diff.html)
        self.tabs.setCurrentIndex(1)
        summary = result.summary_lines()
        lines = [f"净化完成：{len(result.blocks)} 段 / {len(result.text)} 字"]
        if summary:
            lines.append("已处理：" + "；".join(summary))
        else:
            lines.append("未发现明显的 AI 格式或水印残留")
        if result.notes:
            lines.extend(result.notes)
        self.stats_label.setText("\n".join(lines))

    def _on_export_diff(self) -> None:
        try:
            result = self._compute_clean()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导出差异报告失败", str(exc))
            return
        raw = self.input_edit.toPlainText()
        diff = diff_documents(raw, result.text)
        self._diff_html = diff.html
        self.diff_view.setHtml(diff.html)
        if self.input_path:
            initial = Path(self.input_path).with_name(Path(self.input_path).stem + "_差异报告.html")
        else:
            initial = self.last_dir / "文稿_差异报告.html"
        path, _ = QFileDialog.getSaveFileName(self, "导出差异报告", str(initial), "HTML 报告 (*.html)")
        if not path:
            return
        out = Path(path)
        if out.suffix.lower() != ".html":
            out = out.with_suffix(".html")
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(f"{out.stem}.part{out.suffix}")
            tmp.write_text(diff.html, encoding="utf-8")
            os.replace(tmp, out)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导出差异报告失败", str(exc))
            return
        self._last_output = str(out)
        self.open_out_btn.setEnabled(True)
        self.stats_label.setText("\n".join(["差异报告已导出：" + str(out)] + diff.summary_lines()))

    def _on_export(self) -> None:
        try:
            result = self._compute_clean()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "净化失败", str(exc))
            return
        fmt = self.format_combo.currentData() or "docx"
        if self.input_path:
            initial = default_output_path(self.input_path, "_净化", f".{fmt}")
        else:
            initial = self.last_dir / f"文稿_净化.{fmt}"
        label = "Word 文稿 (*.docx)" if fmt == "docx" else "纯文本 (*.txt)"
        path, _ = QFileDialog.getSaveFileName(self, "导出净化文稿", str(initial), label)
        if not path:
            return
        out = Path(path)
        if out.suffix.lower() != f".{fmt}":
            out = out.with_suffix(f".{fmt}")
        if self.input_path:
            try:
                if out.resolve() == Path(self.input_path).resolve():
                    QMessageBox.warning(self, "不能覆盖原文件", "请另存为新文件，原文稿不会被修改。")
                    return
            except OSError:
                pass
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            if fmt == "docx":
                title = Path(self.input_path).stem if self.input_path else out.stem
                build_clean_docx(result.blocks, out, title=title)
            else:
                tmp = out.with_name(f"{out.stem}.part{out.suffix}")
                try:
                    tmp.write_text(result.text, encoding="utf-8-sig")
                    os.replace(tmp, out)
                finally:
                    if tmp.exists():
                        try:
                            tmp.unlink()
                        except OSError:
                            pass
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        self.output_edit.setPlainText(result.text)
        self.tabs.setCurrentIndex(1)
        summary = result.summary_lines()
        lines = [f"已导出：{out}"]
        if summary:
            lines.append("已处理：" + "；".join(summary))
        if result.notes:
            lines.extend(result.notes)
        self.stats_label.setText("\n".join(lines))
        self.last_dir = out.parent
        self._last_output = str(out)
        self.open_out_btn.setEnabled(True)

    def _open_output(self) -> None:
        if self._last_output:
            try:
                open_in_explorer(self._last_output)
            except Exception as exc:  # noqa: BLE001
                self.stats_label.setText(f"打开输出位置失败：{exc}")

    def shutdown(self) -> None:
        pass