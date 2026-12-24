import os
import signal
import sys


def main():
    if sys.platform.startswith("linux") and not os.environ.get("QT_QPA_PLATFORM"):
        # Wayland lets no app place itself or stay on top, so go through XWayland when it is there.
        os.environ["QT_QPA_PLATFORM"] = "xcb;wayland" if os.environ.get("DISPLAY") else "wayland"

    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication

    from . import config, ui

    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = QApplication(sys.argv)
    app.setApplicationName("pixel-waifu")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    app.setStyleSheet(ui.STYLE)
    config.DIR.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(config.DIR / "lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        sys.exit("She is already on your desktop!")
    keep = ui.App(config.Config())  # noqa: F841
    sys.exit(app.exec())


main()
