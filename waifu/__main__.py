import os
import signal
import subprocess
import sys
from pathlib import Path


def catch_up():
    """run.sh and run.bat install everything once. When an update needs more packages than that, get them here."""
    root = Path(__file__).resolve().parent.parent
    ready, wanted = root / ".venv" / "ready", root / "requirements.txt"
    try:
        if Path(sys.prefix).resolve() != ready.parent.resolve() or ready.read_bytes() == wanted.read_bytes():
            return
    except OSError:
        return
    print("Installing new packages, this happens only once...", flush=True)
    python, kw = Path(sys.executable), {}
    if sys.platform == "win32":                     # pythonw has no window of its own to show the progress in
        python, kw = python.with_name("python.exe"), {"creationflags": subprocess.CREATE_NEW_CONSOLE}
    if subprocess.call([str(python), "-m", "pip", "install", "-r", str(wanted)], **kw) == 0:
        ready.write_bytes(wanted.read_bytes())


def main():
    catch_up()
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
