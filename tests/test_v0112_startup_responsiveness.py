"""v0.11.2 切页响应与诊断日志回归测试。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from app.ui.main_window import MainWindow

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_gpu_profile_and_outfit_page_do_not_load_torch() -> None:
    """全新解释器中，显卡档位和换装页构造都不应同步导入 torch。"""
    code = r"""
import sys
from app.runtime.gpu_profile import active_profile

profile = active_profile()
assert "torch" not in sys.modules, "active_profile() 不应为了显存档位同步导入 torch"
assert profile["vram_tier"] in {"v4", "v6", "v8", "v12", "v16", "v24"}

from PySide6.QtWidgets import QApplication
app = QApplication([])
from app.ui.pages.outfit_page import OutfitPage

page = OutfitPage()
assert page is not None
assert "torch" not in sys.modules, "构造换装页不应同步加载 torch"
print("FAST_GPU_OUTFIT_OK")
"""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    assert "FAST_GPU_OUTFIT_OK" in result.stdout


def test_nav_switch_has_reentrancy_guard(qtbot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(50)

    # v0.19.0：启动默认进入「对话助手」豆包式对话首页（索引 10）
    assert window.pages.currentIndex() == 10
    window._page_switching = True
    try:
        # 重型页面构造期间排队的导航事件不应再次进入切页流程。
        window._switch_page(4)
        assert window.pages.currentIndex() == 10
    finally:
        window._page_switching = False


def test_file_logging_setup_writes_to_user_data_dir(tmp_path: Path) -> None:
    code = r"""
import logging
import os
from pathlib import Path
from app.runtime.log_setup import setup_logging

log_dir = setup_logging()
logging.getLogger("test.v0112").info("v0112-log-smoke")
for handler in logging.getLogger().handlers:
    handler.flush()
print(Path(log_dir) / "jingying.log")
"""
    env = {
        **os.environ,
        "JINGYING_DATA_DIR": str(tmp_path),
        "QT_QPA_PLATFORM": "offscreen",
        "PYTHONIOENCODING": "utf-8",
    }
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    log_file = Path(result.stdout.strip().splitlines()[-1])
    assert log_file.exists()
    assert "v0112-log-smoke" in log_file.read_text(encoding="utf-8")
