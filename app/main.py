"""净影桌面端入口（单实例 + 快速唤起已有窗口）。

第二个实例只做进程锁检查 + 本地套接字通知，不加载主窗口/模型等重型模块，
因此双击快捷方式可立刻唤起已打开的窗口并退出。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLockFile
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from app.ui.prefs import apply_saved_temp_dir

SERVER_NAME = "JingYingWorkbenchSingleInstance-v1"
LOCK_FILE = Path.home() / ".jingying_workbench.lock"


def _notify_running_instance() -> bool:
    """已有实例在运行则通知其显示窗口并返回 True。"""
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if not socket.waitForConnected(600):
        return False
    socket.write(b"show")
    socket.flush()
    socket.waitForBytesWritten(300)
    socket.disconnectFromServer()
    return True


def main() -> int:
    multi_ok = os.environ.get("JINGYING_MULTI_INSTANCE") == "1"
    lock: QLockFile | None = None
    if not multi_ok:
        # 进程级锁先于重型模块导入：保证重复启动尽早退出
        lock = QLockFile(str(LOCK_FILE))
        if not lock.tryLock(0):
            QCoreApplication(sys.argv)
            # 已持有锁的实例可能还在启动主窗口，最多等待约 15 秒直到本地套接字可用
            for _ in range(150):
                if _notify_running_instance():
                    return 0
                time.sleep(0.1)
            return 0

    from app.runtime.log_setup import setup_logging

    setup_logging()
    apply_saved_temp_dir()
    from PySide6.QtGui import QFont

    from app.ui.main_window import MainWindow
    from app.ui.theme import STYLESHEET

    app = QApplication(sys.argv)
    app.setApplicationName("净影")
    app.setOrganizationName("JingYing")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(STYLESHEET)

    server: QLocalServer | None = None
    holder: dict = {"window": None, "show": False}
    if not multi_ok:
        server = QLocalServer()
        QLocalServer.removeServer(SERVER_NAME)

        def present_window() -> None:
            holder["show"] = True
            w = holder["window"]
            if w is not None:
                w.showNormal()
                if w.isMinimized():
                    w.showNormal()
                w.raise_()
                w.activateWindow()

        def on_new_connection() -> None:
            while server is not None and server.hasPendingConnections():
                conn = server.nextPendingConnection()
                if conn is not None:
                    try:
                        conn.waitForReadyRead(150)
                        conn.readAll()
                        conn.disconnectFromServer()
                        conn.deleteLater()
                    except Exception:  # noqa: BLE001
                        pass
                present_window()

        if server.listen(SERVER_NAME):
            server.newConnection.connect(on_new_connection)

    window = MainWindow()
    holder["window"] = window
    window.show()
    if not multi_ok and holder["show"] and server is not None and server.isListening():
        present_window()

    try:
        return app.exec()
    finally:
        if server is not None:
            server.close()
        if lock is not None:
            lock.unlock()


if __name__ == "__main__":
    raise SystemExit(main())