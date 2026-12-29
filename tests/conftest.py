"""What every test gets."""
import pytest


@pytest.fixture(autouse=True)
def _own_folder(tmp_path_factory, monkeypatch):
    """No test reads or writes the settings and backups of who runs them."""
    home = str(tmp_path_factory.mktemp("home"))
    for name in ("LOCALAPPDATA", "XDG_DATA_HOME", "HOME"):  # HOME: a Mac
        monkeypatch.setenv(name, home)


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])
