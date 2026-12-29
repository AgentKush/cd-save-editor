"""Folder and file pickers that work on Linux and under Wine/Proton.

GitHub #386 (NonDScript, Bazzite): Wine's native folder dialog hides
dot-folders and cannot be told to show them, so a Linux user browsing
for the game under ``Z:/home/<user>/.local/share/Steam`` literally
cannot enter ``.local``. Under Wine, and in the Linux app too, we use
Qt's own (non-native) dialog with hidden entries visible; on Windows and
a Mac the native dialog is kept — it's the one users expect.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDir, QStandardPaths
from PySide6.QtWidgets import QFileDialog, QWidget

from cdse.platform import IS_LINUX, is_wine


def _own() -> bool:
    return IS_LINUX or is_wine()


def pick_directory(parent: QWidget | None, title: str,
                   start_dir: str = "") -> str:
    """Folder picker; returns the chosen path or "" on cancel."""
    if not _own():
        return QFileDialog.getExistingDirectory(parent, title, start_dir)

    dlg = QFileDialog(parent, title, start_dir)
    dlg.setFileMode(QFileDialog.FileMode.Directory)
    dlg.setOption(QFileDialog.Option.ShowDirsOnly, True)
    dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    dlg.setFilter(dlg.filter() | QDir.Filter.Hidden)
    if dlg.exec():
        files = dlg.selectedFiles()
        if files:
            return files[0]
    return ""


def pick_new_file(parent: QWidget | None, title: str, name: str,
                  filters: str) -> str:
    """Where to save a file, with ``name`` as a proposal; "" on cancel. The
    dialog asks before a file that is there is replaced."""
    start = str(Path(QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.DocumentsLocation)) / name)
    if not _own():
        return QFileDialog.getSaveFileName(parent, title, start, filters)[0]

    dlg = QFileDialog(parent, title, start, filters)
    dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    dlg.setFilter(dlg.filter() | QDir.Filter.Hidden)
    dlg.setDefaultSuffix(name.partition(".")[2])
    dlg.selectFile(name)
    return (dlg.selectedFiles() or [""])[0] if dlg.exec() else ""
