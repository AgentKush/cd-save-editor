# Crimson Desert Save Editor

Changes your own Crimson Desert saves: items and their numbers, the bag and
storage, skills, quests, the map, the journal, people, the camp, your looks and
more. It is meant to help you finish the game to 100 %.

It is free, made by players, and not connected with Pearl Abyss.

## What it needs

- Crimson Desert 2.07.03, for Windows or for a Mac with an Apple chip. The app
  reads names and pictures from your own game and never changes the game.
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

## Your saves are safe

- **Before every change to a file the app makes a backup.** *About > Backups >
  Open folder* shows them all.
- It warns you before anything that can't be undone in the game, and before a
  reward would be lost.
- Your saves stay on your computer. The app sends nothing anywhere.

Backups that the save editor in the mod manager CDUMM made are still in CDUMM's
folder: `%LOCALAPPDATA%\cdumm\save_backups`.

## What it doesn't do

- It gives no preorder, store or promotion items.
- Things of a DLC are only for those who own it. For everyone else they are
  locked, and the app says why.
- "Add an item" has no quest items and no money.
- It installs no mods. A bag of more than 240 slots needs one, because the game
  allows no more by itself. The app saves that mod as a file, and you add it to
  CDUMM. On a Mac there is no way to use it yet.
- Story spoilers stay hidden until you turn them on.

## Where it keeps its files

| | |
|---|---|
| Windows | `%LOCALAPPDATA%\Crimson Desert Save Editor` |
| Mac | `~/Library/Application Support/Crimson Desert Save Editor` |

The settings, the backups and a log are in there.

## Run it from the source

```
python -m venv .venv
.venv\Scripts\activate            (on a Mac: source .venv/bin/activate)
pip install -e ".[dev]"
python -m cdse
```

Build the Windows program into `dist`:

```
python -m PyInstaller save-editor.spec --noconfirm
```

Build the Mac app, on a Mac: `./scripts/build-macos.sh`. This hasn't been tried
yet.

Tests: `python -m pytest`, and `ruff check`. Those that need the game or saves
are left out unless these are set:

- `CDSE_GAME_DIR`: a folder with the game, which is only read
- `CDSE_TEST_SAVES`: a folder with copies of saves (`slot0`, `slot1`, ...)

## Credits and licence

MIT licence, see `LICENSE`. The app grew from the save editor that was built for
the [Crimson Desert Ultimate Mods Manager](https://github.com/faisalkindi/CrimsonDesert-UltimateModsManager)
(CDUMM) by faisalkindi, and uses its code to read the game's files. Everything
else inside is listed in `THIRD-PARTY.md`.
How a save is built up was learned from the notes in
[crimson-desert-save-editor](https://github.com/geonuz/crimson-desert-save-editor)
by geonuz (MIT); the code here is the app's own.
