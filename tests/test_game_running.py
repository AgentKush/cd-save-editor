"""Whether the game is running, by what the systems say of its process."""
from types import SimpleNamespace

import pytest

from cdse.engine import game_running as G
from cdse.engine import save_editor as S

FOLDER = r"Z:\home\deck\.local\share\Steam\steamapps\common"
EXE = FOLDER + r"\Crimson Desert\bin64\CrimsonDesert.exe"


@pytest.fixture
def system(monkeypatch):
    def run(name: str, *line: str, linux: bool = True) -> None:
        monkeypatch.setattr(G, "IS_WINDOWS", False)
        monkeypatch.setattr(G, "IS_LINUX", linux)
        monkeypatch.setattr(G.psutil, "process_iter", lambda _what: [
            SimpleNamespace(info={"pid": 1, "name": "systemd",
                                  "cmdline": ["/sbin/init"]}),
            SimpleNamespace(info={"pid": 2, "name": "kworker",
                                  "cmdline": []}),
            SimpleNamespace(info={"pid": 7, "name": name,
                                  "cmdline": list(line)})])
    return run


@pytest.mark.parametrize("line", [
    [EXE], [EXE, "-windowed"],
    EXE.split(" "),                         # as psutil gives it on Linux
    [EXE.replace("Crimson Desert\\", "CD\\").upper()]])
def test_the_game_in_proton_is_seen(system, line):
    system("wine64-preloader", *line)
    assert G.find_game_process() == 7
    assert S.game_running()


def test_the_short_name_linux_gives_it_is_enough(system):
    system("CrimsonDesert.e")
    assert G.find_game_process() is None
    assert G.is_game_running() and S.game_running()


def test_the_games_of_a_mac_are_seen(system):
    system("CrimsonDesert_Steam", "/Users/me/Library/Application Support/"
           "Steam/steamapps/common/Crimson Desert/Crimson Desert.app/Contents/"
           "MacOS/CrimsonDesert_Steam", linux=False)
    assert G.find_game_process() == 7
    assert S.game_running()


@pytest.mark.parametrize(("name", "line"), [
    ("crimson-desert-", ["/home/deck/app/crimson-desert-save-editor"]),
    ("bash", ["bash", "/home/deck/Crimson Desert/run.sh"]),
    ("steam.exe", [r"c:\windows\system32\steam.exe", "other.exe"]),
    ("CrimsonDesertLa", [r"Z:\x\CrimsonDesertLauncher.exe"])])
def test_other_programs_are_not_the_game(system, name, line):
    system(name, *line)
    assert not S.game_running()
