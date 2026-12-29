# What this app is made of

The app's own code is under the MIT licence (`LICENSE`) and was written by
AgentKush. About 5 % of it is from the Crimson Desert Ultimate Mods Manager
(CDUMM), copyright (c) 2026 faisalkindi, also MIT: see the end of `README.md`.
These parts have licences of their own; their texts are
in the folder `licenses`.

| Part | Licence | Text |
|---|---|---|
| `src/cdse/semantic/pabgb_types.py`, in part from CRIMSON-DESERT-SAVE-EDITOR-AND-GAME-MODS, copyright (c) 2026 RicePaddySoftware, and from crimson-rs by Potter420 (MIT) | MPL 2.0 | `MPL-2.0.txt` |
| Oxanium, the font of the headings | SIL OFL 1.1 | `OFL-1.1.txt` |
| PySide6 and Qt 6 | LGPL 3 | `LGPL-3.0.txt`, `GPL-3.0.txt` |
| PySide6-Fluent-Widgets by zhiyiYo | GPL 3 (free for non-commercial use) | `GPL-3.0.txt` |
| PySideSix-Frameless-Window by zhiyiYo | LGPL 3 | `LGPL-3.0.txt` |
| darkdetect | BSD | `darkdetect.txt` |
| pywin32, on Windows | BSD | `pywin32.txt` |
| cffi, with cryptography | MIT | `cffi.txt` |
| PyInstaller's start program, in the built app | GPL 2 with an exception for the apps it makes | https://pyinstaller.org/en/stable/license.html |
| cryptography | Apache 2.0 or BSD | `cryptography.txt` |
| lz4 | BSD | `lz4.txt` |
| Pillow | MIT-CMU | `Pillow.txt` |
| psutil | BSD | `psutil.txt` |
| certifi, the list of certificates for downloads | MPL 2.0 | `MPL-2.0.txt` |
| ICU, for Windows under Wine and Proton | Unicode | `ICU.txt` |
| Python, in the built app | PSF | https://docs.python.org/3/license.html |

Because PySide6-Fluent-Widgets is under the GPL 3, a **built** app, which has it
inside, may only be passed on under the terms of the GPL 3: free, and with the
source code. The app's own source stays MIT.

Crimson Desert and its pictures belong to Pearl Abyss. None of the game's files
are in here: the app reads what it shows from the player's own game. Only a
program built with `CDSE_GAME_DIR` set has the game's icon inside.
