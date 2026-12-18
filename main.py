import argparse
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="群伴 · QQ 群聊 AI 助手")
    parser.add_argument("--data-dir", type=Path, help="自定义数据目录")
    parser.add_argument("--cloud-root", type=Path, help="云端一体版根目录")
    parser.add_argument("--smoke-test", action="store_true", help="离线启动检查，随后退出")
    args = parser.parse_args()
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication
    from qqbot.store import Store
    from qqbot.gui import Window
    cloud_root = args.cloud_root.resolve() if args.cloud_root else None
    if cloud_root is None and getattr(sys, 'frozen', False):
        candidate = Path(sys.executable).resolve().parent.parent
        if (candidate / 'cloud-package.json').is_file():
            cloud_root = candidate
    data_dir = args.data_dir or (cloud_root / 'data' if cloud_root else Path(os.environ.get("LOCALAPPDATA", str(Path.cwd()))) / "QunBan")
    data_dir = data_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    # A second instance would duplicate replies. Use a held OS file lock.
    import msvcrt
    app = QApplication(sys.argv[:1])
    # Qt's offscreen plugin has no system font discovery on Windows.
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc"
        if font.exists():
            QFontDatabase.addApplicationFont(str(font))
    try:
        lock = open(data_dir / "instance.lock", "a+b")
        lock.seek(0)
        if lock.read(1) == b"":
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(None, "无法打开数据目录", "可能已有群伴在运行，请从托盘打开；也请确认压缩包已完整解压，且当前目录可写。")
        return 1
    app.setApplicationName("群伴")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    from qqbot.theme import STYLE
    app.setStyleSheet(STYLE)
    fresh = not (data_dir / 'qunban.db').exists()
    store = Store(data_dir / "qunban.db")
    if cloud_root and fresh:
        from qqbot.cloud import import_preset
        import_preset(store, cloud_root / 'settings/preset.json')
    window = Window(store, data_dir, cloud_root, quiet=args.smoke_test)
    app.aboutToQuit.connect(window.quit_app)
    window.show()
    if args.smoke_test:
        import time
        smoke_deadline = time.monotonic() + (90 if cloud_root else 30)
        def finish_smoke():
            if window.runtime.booted.is_set() and window.cloud and getattr(window.cloud, 'needs_setup', False):
                smoke_timer.stop()
                (data_dir / "smoke-preflight-ok.txt").write_text(
                    "UI and engine initialized; LLBot awaits official QQ installation/Auth Token. QQ login is not verified.",
                    encoding="utf-8")
                window.quit_app()
            elif window.runtime.booted.is_set() and (not window.cloud or window.cloud.smoke_ready):
                smoke_timer.stop()
                (data_dir / "smoke-ok.txt").write_text("UI and runtime initialized", encoding="utf-8")
                window.quit_app()
            elif window.runtime.startup_error or (window.cloud and window.cloud.failed) or time.monotonic() > smoke_deadline:
                smoke_timer.stop()
                window.runtime.diagnostics()
                app.exit(1)
        smoke_timer = QTimer()
        smoke_timer.timeout.connect(finish_smoke)
        smoke_timer.start(100)
    result = app.exec()
    lock.close()
    return result


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        import traceback
        error_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.cwd()))) / "QunBan"
        if "--data-dir" in sys.argv:
            error_dir = Path(sys.argv[sys.argv.index("--data-dir") + 1])
        elif "--cloud-root" in sys.argv:
            error_dir = Path(sys.argv[sys.argv.index("--cloud-root") + 1]) / 'data'
        error_dir.mkdir(parents=True, exist_ok=True)
        (error_dir / "startup-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        if "--smoke-test" not in sys.argv:
            from PySide6.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance() or QApplication([])
            QMessageBox.critical(None, "启动失败", f"请检查启动日志：\n{error_dir / 'startup-error.txt'}")
        raise SystemExit(1)
