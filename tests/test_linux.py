"""Linux and SteamOS, where Proton runs the game: its folder, its saves."""
import os

import pytest

from cdse import platform
from cdse.engine import save_editor as S
from cdse.storage import game_finder as G

SAVES = ("steamapps/compatdata/3321460/pfx/drive_c/users/steamuser/AppData/"
         "Local/Pearl Abyss/CD/save")


@pytest.fixture
def steam(tmp_path, monkeypatch):
    """Steam with a second library, as on a Steam Deck with an SD card."""
    root, card = tmp_path / "Steam", tmp_path / "card"
    (root / "steamapps").mkdir(parents=True)
    path = str(card).replace("\\", "\\\\")
    (root / G.LIBRARY_FOLDERS_VDF).write_text(
        f'"libraryfolders"\n{{\n"1"\n{{\n"path"\t\t"{path}"\n}}\n}}\n',
        "utf-8")
    (card / "steamapps/common/Crimson Desert/bin64").mkdir(parents=True)
    monkeypatch.setattr(G, "STEAM_DEFAULT_PATHS_LINUX",
                        [root, tmp_path / "none"])
    monkeypatch.setattr(S, "IS_WINDOWS", False)
    monkeypatch.setattr(S, "IS_MACOS", False)
    return root, card


def test_the_game_on_the_card_is_found(steam):
    game = steam[1] / "steamapps/common/Crimson Desert"
    assert not G._find_linux_game_directories()
    (game / "bin64/CrimsonDesert.exe").write_bytes(b"")
    assert G._find_linux_game_directories() == [game]


def test_the_saves_in_protons_folder(steam):
    _root, card = steam
    assert S.default_save_folder() is None and S.find_slots() == []
    slot = card / SAVES / "1000/slot3"
    slot.mkdir(parents=True)
    assert S.default_save_folder() == card / SAVES
    assert [s.folder for s in S.find_slots()] == [slot]


def test_the_saves_last_played_with_count(steam):
    """A game that was moved to the card leaves its old folders behind."""
    for place, when in zip(steam, (1_000_000, 2_000_000), strict=True):
        slot = place / SAVES / "1000/slot0"
        slot.mkdir(parents=True)
        for p in (slot, slot.parent, slot.parent.parent):
            os.utime(p, (when, when))
    assert S.default_save_folder() == steam[1] / SAVES
    slot = steam[0] / SAVES / "1000/slot0"
    os.utime(slot, (3_000_000, 3_000_000))
    assert S.default_save_folder() == steam[0] / SAVES


def test_a_folder_opens_with_the_systems_libraries(monkeypatch, tmp_path):
    """The built app has its own, which the file manager can't use."""
    got = []
    monkeypatch.setattr(platform, "IS_WINDOWS", False)
    monkeypatch.setattr(platform, "IS_MACOS", False)
    monkeypatch.setattr(platform, "IS_LINUX", True)
    monkeypatch.setattr(platform.sys, "frozen", True, raising=False)
    monkeypatch.setattr(platform.shutil, "which", lambda _n: "xdg-open")
    monkeypatch.setattr(platform.subprocess, "Popen",
                        lambda _a, env: got.append(
                            (env.get("LD_LIBRARY_PATH"),
                             env.get("QT_PLUGIN_PATH"))))
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI1")
    monkeypatch.setenv("QT_PLUGIN_PATH", "/tmp/_MEI1/plugins")
    assert platform.open_path(tmp_path)
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/own")
    assert platform.open_path(tmp_path)
    assert got == [(None, None), ("/usr/own", None)]
