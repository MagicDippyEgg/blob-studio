"""Crash reports: errors go to a log file and show a window with the details,
a Copy button and a link to report the problem on GitHub. Hard crashes (the
whole app dying) are written by faulthandler and shown on the next start."""
import faulthandler
import logging
import logging.handlers
import os
import platform
import sys
import threading
import traceback
import urllib.parse

from PySide6.QtCore import QObject, QStandardPaths, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QGuiApplication
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QLabel,
                               QPlainTextEdit, QVBoxLayout)

from . import __version__

REPO = "MagicDippyEgg/blob-studio"
log = logging.getLogger("blobstudio")
_native = None      # file faulthandler writes to
_showing = False    # one report window at a time


def _dir():
    d = QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation)
    os.makedirs(d, exist_ok=True)
    return d


def log_path():
    return os.path.join(_dir(), "blob-studio.log")


def _native_path():
    return os.path.join(_dir(), "last-crash.txt")


def system_info():
    from PySide6 import __version__ as pyside
    import numpy
    return (f"Blob Studio {__version__} · {platform.system()} {platform.release()} "
            f"({platform.machine()}) · Python {platform.python_version()} · "
            f"PySide6 {pyside} · NumPy {numpy.__version__} · "
            f"{'installed' if getattr(sys, 'frozen', False) else 'from source'}")


def _tidy(text):
    """Hide the home folder (it holds the user's name) from reports."""
    home = os.path.expanduser("~")
    return text.replace(home, "~") if home and home != "~" else text


class _Bridge(QObject):
    error = Signal(str, str)  # title, details  (lets other threads ask for a report)


_bridge = None


def install():
    """Call once, after QApplication exists."""
    global _native, _bridge
    handler = logging.handlers.RotatingFileHandler(log_path(), maxBytes=512_000,
                                                   backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.info("start: %s", system_info())

    _bridge = _Bridge()
    _bridge.error.connect(show_report)

    # a crash last time? (faulthandler wrote it, then the app died)
    prev = _native_path()
    try:
        old = open(prev, encoding="utf-8", errors="replace").read().strip()
    except OSError:
        old = ""
    try:
        _native = open(prev, "w", encoding="utf-8")
        faulthandler.enable(_native, all_threads=True)
    except OSError:
        _native = None
    if old:
        log.error("previous run crashed:\n%s", old)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1500, lambda: show_report(
            "Blob Studio closed unexpectedly last time", old, crashed_before=True))

    sys.excepthook = _excepthook
    threading.excepthook = lambda a: _excepthook(a.exc_type, a.exc_value, a.exc_traceback)


def _excepthook(etype, value, tb):
    if issubclass(etype, KeyboardInterrupt):
        sys.__excepthook__(etype, value, tb)
        return
    details = "".join(traceback.format_exception(etype, value, tb))
    log.error("unhandled error:\n%s", details)
    title = f"Something went wrong: {etype.__name__}"
    if threading.current_thread() is threading.main_thread():
        show_report(title, details)
    elif _bridge is not None:
        _bridge.error.emit(title, details)


def show_report(title, details, crashed_before=False):
    global _showing
    if _showing or QApplication.instance() is None:
        return
    _showing = True
    try:
        text = _tidy(f"{system_info()}\n\n{details.strip()}")
        d = QDialog(QApplication.activeWindow())
        d.setWindowTitle("Blob Studio problem")
        lay = QVBoxLayout(d)
        msg = (f"<b>{title}</b><br>" +
               ("The details below were saved when it happened. " if crashed_before else
                "Your work is still open; you can keep going or save your settings and "
                "restart. ") +
               "Reporting it on GitHub (with these details) helps get it fixed.")
        lbl = QLabel(msg)
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        box = QPlainTextEdit(text)
        box.setReadOnly(True)
        box.setFont(QFont("monospace"))
        box.setMinimumSize(640, 260)
        lay.addWidget(box)
        btns = QDialogButtonBox()
        copy = btns.addButton("Copy details", QDialogButtonBox.ActionRole)
        copy.clicked.connect(lambda: (QGuiApplication.clipboard().setText(text),
                                      copy.setText("Copied ✓")))
        report = btns.addButton("Report on GitHub", QDialogButtonBox.ActionRole)
        report.clicked.connect(lambda: QDesktopServices.openUrl(issue_url(title, text)))
        if crashed_before:
            btns.addButton("Close", QDialogButtonBox.AcceptRole).clicked.connect(d.accept)
        else:
            btns.addButton("Keep going", QDialogButtonBox.AcceptRole).clicked.connect(d.accept)
            btns.addButton("Quit", QDialogButtonBox.RejectRole).clicked.connect(
                lambda: (d.reject(), QApplication.quit()))
        lay.addWidget(btns)
        d.exec()
    finally:
        _showing = False


def issue_url(title, text):
    """A new-issue page on GitHub, filled in (the user reviews it before posting)."""
    body = ("**What were you doing when it happened?**\n\n\n\n"
            "**Details**\n```\n" + text[-5500:] + "\n```\n")
    q = urllib.parse.urlencode({"title": title, "body": body})
    return QUrl(f"https://github.com/{REPO}/issues/new?{q}")
