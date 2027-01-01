# Crimson Desert Save Editor

Changes your own Crimson Desert saves: items and their numbers, the bag and
storage, horses and other mounts, skills, quests, the map, the journal, people,
the camp, your looks and more. You can put gear on Kliff, Damiane and Oongka and
take it off, see what it adds to their stats, load builds from guides, open
sockets and change the abyss gear in them, dye it, give your mounts levels and
gear, add new ones, and delete items, also ones that a mod left behind.

The Camp page is about your comrades and what they work on, your pets, farm
animals, fish and insects, and the houses you can build with the DLC. Its plan
shows your camp in 3D, with the game's own models, to put buildings in it. You
can also move the time of day on, find Memory Fragments on the map, and set your
biggest catches. It is all meant to help you finish the game to 100 %.

It is free, made by players, and not connected with Pearl Abyss.

## Download

Get it for Windows, Mac, Linux and SteamOS from
[Releases](https://github.com/AgentKush/cd-save-editor/releases/latest).

- **Windows** may warn about an unknown app: *More info > Run anyway*.
- **A virus scanner** may warn too. The app is written in Python and packed with
  [PyInstaller](https://pyinstaller.org), and some scanners distrust everything
  made with that. All of the code is here, and GitHub
  [builds the downloads](https://github.com/AgentKush/cd-save-editor/actions)
  from it in the open.
- **A Mac** blocks it the first time. Open it once, then go to *System Settings >
  Privacy & Security > Open Anyway*.
- **Linux, SteamOS**: see below.

It is experimental. Start with a save you don't mind losing.

## What it needs

- Crimson Desert 2.07.03, on Windows, on Linux or SteamOS (the Steam Deck) with
  Proton, or on a Mac with an Apple chip. The app reads names and pictures
  from your own game and never changes the game.
- To build it yourself: Python 3.12 or later.

## How to use it

1. Close the game.
2. Start the app. It finds your saves by itself. If it doesn't, click
   **Choose folder**.
3. Open a save, change what you like, and click **Save**. **Backups** next to
   each save brings an older one back.
4. Start the game and load that save.

If Steam keeps your saves in its cloud and asks which ones to use, choose the
ones on this computer.

### Updates

When there is a new version, the app says so. **Update now** gets it from the
releases here, puts it where the app is on your computer, and starts it again.
Your settings and backups stay. *Settings > Updates* looks for one right away.

The download on Nexus Mods doesn't update itself, because that is a rule there.
It says when a new version is out and opens its page. It is built with that
page's address in `CDSE_NEXUS_PAGE`.

### On Linux and SteamOS

Unpack the archive and start `crimson-desert-save-editor`. On a Steam Deck,
switch to desktop mode first. The app finds the game and its saves in Steam's
own folders, also those of the Flatpak and on an SD card. The saves are in
`steamapps/compatdata/3321460/pfx/drive_c/users/steamuser/AppData/Local/Pearl Abyss/CD/save`,
in case you have to choose the folder yourself.

## Your saves are safe

- **Before every change to a file the app makes a backup.** *About > Backups >
  Open folder* shows them all.
- It warns you before anything that can't be undone in the game, and before a
  reward would be lost.
- Your saves stay on your computer. The app sends nothing about you or them. It
  only asks GitHub for a new version when it starts, and *Settings > Updates*
  turns that off.

Backups that the save editor in the mod manager CDUMM made are still in CDUMM's
folder: `%LOCALAPPDATA%\cdumm\save_backups`.

## What it doesn't do

- It gives no preorder, store or promotion items.
- Things of a DLC are only for those who own it. For everyone else they are
  locked, and the app says why.
- "Add an item" has the gear that quests, the story and contribution give,
  but no other quest items and no money.
- It installs no mods. The game gives a bag 240 slots at most. For 1,000 it
  needs a mod: the app saves that as a file, and you add it to CDUMM. While it
  is on, the app uses all of its slots. On a Mac there is no way to use it yet.
- Story spoilers stay hidden until you turn them on.

## Where it keeps its files

| | |
|---|---|
| Windows | `%LOCALAPPDATA%\Crimson Desert Save Editor` |
| Linux, SteamOS | `~/.local/share/Crimson Desert Save Editor` |
| Mac | `~/Library/Application Support/Crimson Desert Save Editor` |

The settings, the backups and a log are in there.

## Run it from the source

```
python -m venv .venv
.venv\Scripts\activate            (Mac, Linux: source .venv/bin/activate)
pip install -e ".[dev]"
python -m cdse
```

Build the program for Windows or Linux into `dist`, on that system:

```
python -m PyInstaller save-editor.spec --noconfirm
```

With `CDSE_GAME_DIR` set to the game's folder, the program's file gets the
game's icon. Otherwise only its window has it.

Build the Mac app, on a Mac: `./scripts/build-macos.sh`.

`.github/workflows/build.yml` builds all three on GitHub.

Tests: `python -m pytest`, and `ruff check`. Those that need the game or saves
are left out unless these are set:

- `CDSE_GAME_DIR`: a folder with the game, which is only read
- `CDSE_TEST_SAVES`: a folder with copies of saves (`slot0`, `slot1`, ...)

## Credits and licence

**The save editor is my own work.** I (AgentKush) wrote it: everything that
reads and changes a save, all its pages, the look, and the reading of the game's
tables. I first built it for the
[Crimson Desert Ultimate Mods Manager](https://github.com/faisalkindi/CrimsonDesert-UltimateModsManager)
(CDUMM) and took my code out of it to make this app. By the commit history,
about 95 % of the lines here are mine.

The other 5 % is code of CDUMM by faisalkindi and its contributors, used under
the MIT licence: opening the game's archives (`src/cdse/archive`), finding the
game (`storage/game_finder.py`), loading the languages, and the types of the
game's tables (`semantic/pabgb_types.py`, in part). Thank you for those.

MIT licence, see `LICENSE`. The libraries inside are listed in `THIRD-PARTY.md`.
How a save is built up was learned from the notes in
[crimson-desert-save-editor](https://github.com/geonuz/crimson-desert-save-editor)
by geonuz (MIT); the code here is the app's own.
