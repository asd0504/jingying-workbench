"""设置与模型页：模型权重状态 / 按需下载 / 临时目录 / 运行诊断导出。"""

from __future__ import annotations

import os
import platform
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.engines.model_manager import (
    download_model,
    format_gb,
    lama_path,
    model_status_all,
    models_dir,
    sd15_dir,
)
from app.ui.pages.shared import (
    BaseTaskPage,
    MainCard,
    SideCard,
    header_block,
    open_in_explorer,
    section_label,
)
from app.ui.prefs import APP, ORG, SETTINGS_KEY_TEMP, apply_saved_temp_dir
from app.ui.recent import recent_files

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class SettingsPage(BaseTaskPage):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._download_key: str | None = None
        self._status_labels: dict[str, QLabel] = {}
        self._path_labels: dict[str, QLabel] = {}
        self._action_buttons: list[QPushButton] = []
        self._build_ui()
        self.refresh_model_status(deep=False)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(12)
        outer.addWidget(
            header_block(
                "设置与模型",
                "管理本地模型权重（按需下载 / SHA256 校验）、临时目录与运行诊断；全部离线完成，不上传任何文件。",
            )[0]
        )

        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)

        left = MainCard()
        body.addWidget(left, 1)
        left.body.addWidget(section_label("模型权重"))
        self.model_hint = QLabel(
            "「校验 / 修复」会校验已有文件的 SHA256，缺失或损坏的自动从镜像下载补齐；"
            "已通过校验的文件不会重复下载。模型权重存于本机，仅首次使用对应功能时需要。"
        )
        self.model_hint.setObjectName("hintLabel")
        self.model_hint.setWordWrap(True)
        left.body.addWidget(self.model_hint)

        self._add_model_block(
            left,
            key="lama",
            title="LaMa 去水印模型",
            desc="图片 / 视频去水印（局部补全），约 197 MB。",
            required_by="去水印",
        )
        self._add_model_block(
            left,
            key="sd15-inpaint",
            title="SD1.5 Inpainting（AI 换装）",
            desc="仅用于 AI 生成图的服装局部重绘，FP16 共 13 个文件，约 2.0 GB。",
            required_by="AI 换装",
        )
        left.body.addStretch(1)

        side = SideCard(width=390)
        body.addWidget(side)

        side.body.addWidget(section_label("运行环境"))
        self.env_label = QLabel("")
        self.env_label.setObjectName("infoLabel")
        self.env_label.setWordWrap(True)
        self.env_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.body.addWidget(self.env_label)
        self._refresh_env_label()

        side.body.addSpacing(4)
        side.body.addWidget(section_label("临时目录"))
        self.temp_edit = QLineEdit(self.current_temp_dir())
        self.temp_edit.setToolTip("批量和中间文件使用此目录；建议放在空间充足的磁盘（如 J 盘）")
        temp_row = QHBoxLayout()
        temp_row.setSpacing(8)
        self.temp_pick_btn = QPushButton("选择…")
        self.temp_pick_btn.clicked.connect(self._pick_temp_dir)
        self.temp_save_btn = QPushButton("保存")
        self.temp_save_btn.clicked.connect(self._on_save_temp_dir)
        temp_row.addWidget(self.temp_edit, 1)
        temp_row.addWidget(self.temp_pick_btn)
        temp_row.addWidget(self.temp_save_btn)
        side.body.addLayout(temp_row)
        temp_hint = QLabel("保存后当前会话立即生效，并在下次启动时自动应用。")
        temp_hint.setObjectName("hintLabel")
        temp_hint.setWordWrap(True)
        side.body.addWidget(temp_hint)

        side.body.addSpacing(4)
        side.body.addWidget(section_label("诊断与日志"))
        diag_row = QHBoxLayout()
        diag_row.setSpacing(8)
        self.diag_btn = QPushButton("导出诊断信息")
        self.diag_btn.setObjectName("secondaryBtn")
        self.diag_btn.clicked.connect(self._on_export_diagnostics)
        self.open_diag_dir_btn = QPushButton("打开诊断目录")
        self.open_diag_dir_btn.clicked.connect(self._open_diag_dir)
        diag_row.addWidget(self.diag_btn)
        diag_row.addWidget(self.open_diag_dir_btn)
        side.body.addLayout(diag_row)
        self.diag_label = QLabel("导出的文本包含版本、系统、GPU、FFmpeg、模型状态、磁盘空间与最近文件，便于排查问题。")
        self.diag_label.setObjectName("hintLabel")
        self.diag_label.setWordWrap(True)
        self.diag_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        side.body.addWidget(self.diag_label)

        side.body.addSpacing(4)
        self.progress_bar = self.make_progress_bar()
        side.body.addWidget(self.progress_bar)
        side.body.addLayout(self.make_status_area())
        self._set_status("可随时校验或补齐本地模型，不会修改你的素材文件。")
        side.body.addStretch(1)

        self._action_buttons.extend(
            [self.diag_btn, self.open_diag_dir_btn, self.temp_pick_btn, self.temp_save_btn]
        )

    def _add_model_block(self, parent_layout, *, key: str, title: str, desc: str, required_by: str) -> None:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(4)
        title_lbl = QLabel(title)
        title_lbl.setObjectName("sectionTitle")
        desc_lbl = QLabel(desc)
        desc_lbl.setObjectName("hintLabel")
        desc_lbl.setWordWrap(True)
        status = QLabel("检查中…")
        status.setObjectName("infoLabel")
        status.setWordWrap(True)
        status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path_lbl = QLabel("")
        path_lbl.setObjectName("statusLabel")
        path_lbl.setWordWrap(True)
        path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        check_btn = QPushButton("校验 / 修复")
        check_btn.setObjectName("primaryBtn")
        check_btn.setToolTip(f"校验 SHA256，缺失或损坏时自动下载（{required_by}需要）")
        check_btn.clicked.connect(lambda checked=False, k=key: self._run_model_job(k, force=False))
        redownload_btn = QPushButton("删除后重新下载")
        redownload_btn.setToolTip("忽略本地已有文件，重新下载并覆盖该模型")
        redownload_btn.clicked.connect(lambda checked=False, k=key: self._run_model_job(k, force=True))
        open_btn = QPushButton("打开位置")
        open_btn.clicked.connect(lambda checked=False, k=key: self._open_model_location(k))
        btn_row.addWidget(check_btn)
        btn_row.addWidget(redownload_btn)
        btn_row.addWidget(open_btn)
        btn_row.addStretch(1)
        lay.addWidget(title_lbl)
        lay.addWidget(desc_lbl)
        lay.addWidget(status)
        lay.addWidget(path_lbl)
        lay.addLayout(btn_row)
        parent_layout.body.addWidget(box)
        parent_layout.body.addWidget(self._divider())
        self._status_labels[key] = status
        self._path_labels[key] = path_lbl
        self._action_buttons.extend([check_btn, redownload_btn, open_btn])

    def _divider(self) -> QWidget:
        line = QWidget()
        line.setFixedHeight(1)
        line.setObjectName("divider")
        line.setStyleSheet("background: transparent;")
        return line

    def controls_for_busy(self) -> list:
        return list(self._action_buttons)

    def current_temp_dir(self) -> str:
        return os.environ.get("TMP") or tempfile.gettempdir()

    def _refresh_env_label(self) -> None:
        from app import __version__

        try:
            from app.runtime.device import device_summary
            from app.runtime.ffmpeg import find_ffmpeg

            device = device_summary()
            ffmpeg_path = find_ffmpeg()
        except Exception as exc:  # noqa: BLE001
            device = f"探测失败：{exc}"
            ffmpeg_path = "未找到"
        self.env_label.setText(
            f"净影工作台 v{__version__}\n"
            f"Python {sys.version.split()[0]} · {platform.system()} {platform.release()}\n"
            f"{device}\n"
            f"FFmpeg：{ffmpeg_path}\n"
            f"模型目录：{models_dir()}"
        )

    def refresh_model_status(self, deep: bool = False) -> list[dict]:
        statuses = model_status_all(deep=deep)
        by_key = {s["key"]: s for s in statuses}
        for key, status in by_key.items():
            lbl = self._status_labels.get(key)
            path_lbl = self._path_labels.get(key)
            if lbl is not None:
                if status["ok"]:
                    mark = "✓ 已就绪"
                else:
                    mark = "✗ 需要处理"
                lbl.setText(f"{mark} · {status['detail']}")
            if path_lbl is not None:
                size_text = f"完整大小约 {format_gb(status['size'])}"
                path_lbl.setText(f"{size_text} · 路径：{status['path']}")
        self._refresh_env_label()
        return statuses

    def _open_model_location(self, key: str) -> None:
        p = lama_path() if key == "lama" else sd15_dir()
        # LaMa 是具体文件；文件不存在时定位其所在 models 目录，避免误建名为 lama.pt 的文件夹。
        target = p.parent if key == "lama" else p
        try:
            target.mkdir(parents=True, exist_ok=True)
            open_in_explorer(target)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"打开位置失败：{exc}")

    def _run_model_job(self, key: str, force: bool = False) -> None:
        if self._busy:
            return
        self._download_key = key
        name = "LaMa 去水印模型" if key == "lama" else "SD1.5 换装模型"

        def job(progress, cancel):
            download_model(
                key,
                force=force,
                progress_cb=lambda pct, total, msg: progress(int(pct), int(total), str(msg)),
                cancel_event=cancel,
            )
            return key

        def done(_result):
            self.refresh_model_status(deep=False)
            self._set_status(f"{name}校验/下载完成，已可离线使用。")

        self.start_job(job, done)

    def _pick_temp_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择临时目录", self.temp_edit.text().strip() or str(Path.home()))
        if folder:
            self.temp_edit.setText(folder)

    def _on_save_temp_dir(self) -> None:
        path = self.temp_edit.text().strip()
        if not path:
            self._set_status("临时目录不能为空。")
            return
        try:
            self.set_temp_dir(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "临时目录不可用", str(exc))
            return
        self._set_status(f"临时目录已保存：{path}")

    def set_temp_dir(self, path: str | os.PathLike[str]) -> str:
        p = Path(path).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        resolved = str(p.resolve())
        os.environ["TMP"] = resolved
        os.environ["TEMP"] = resolved
        tempfile.tempdir = resolved
        QSettings(ORG, APP).setValue(SETTINGS_KEY_TEMP, resolved)
        self.temp_edit.setText(resolved)
        return resolved

    def export_diagnostics(self, path: str | os.PathLike[str] | None = None) -> str:
        from app import __version__
        from app.runtime.device import device_summary
        from app.runtime.ffmpeg import find_ffmpeg

        if path is None:
            out_dir = PROJECT_ROOT / "outputs" / "diagnostics"
            out_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            p = out_dir / f"jingying_diagnostic_{stamp}.txt"
        else:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
        try:
            ffmpeg_text = find_ffmpeg()
        except Exception as exc:  # noqa: BLE001
            ffmpeg_text = f"未找到（{exc}）"
        lines = [
            "净影工作台诊断信息",
            f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"版本：{__version__}",
            f"系统：{platform.system()} {platform.release()} ({platform.version()})",
            f"Python：{sys.version.split()[0]}（{sys.executable}）",
            f"设备：{device_summary()}",
            f"FFmpeg：{ffmpeg_text}",
            f"临时目录：{self.current_temp_dir()}",
            f"模型目录：{models_dir()}",
        ]
        for status in model_status_all(deep=False):
            lines.append(f"模型 [{status['name']}]：{'就绪' if status['ok'] else '未就绪'} · {status['detail']} · {status['path']}")
        for label, target in (("临时目录磁盘", Path(self.current_temp_dir())), ("项目磁盘", PROJECT_ROOT)):
            try:
                usage = shutil.disk_usage(target if target.exists() else target.parent)
                lines.append(f"{label}可用空间：{format_gb(usage.free)} / 总 {format_gb(usage.total)}")
            except Exception as exc:  # noqa: BLE001
                lines.append(f"{label}空间查询失败：{exc}")
        recent = recent_files()
        lines.append("最近文件：" + ("无" if not recent else ""))
        lines.extend(f"  - {item}" for item in recent)
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.diag_label.setText(f"诊断信息已导出：{p}")
        return str(p)

    def _on_export_diagnostics(self) -> None:
        try:
            saved = self.export_diagnostics()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        self._set_status(f"诊断信息已导出：{saved}")

    def _open_diag_dir(self) -> None:
        out_dir = PROJECT_ROOT / "outputs" / "diagnostics"
        try:
            open_in_explorer(out_dir if out_dir.exists() else out_dir.parent)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"打开诊断目录失败：{exc}")