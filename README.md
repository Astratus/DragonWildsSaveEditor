# Dragonwilds Save Editor

[![CI](https://github.com/Astratus/DragonWildsSaveEditor/actions/workflows/ci.yml/badge.svg)](https://github.com/Astratus/DragonWildsSaveEditor/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Network: none](https://img.shields.io/badge/network-none-brightgreen.svg)](#offline-and-private)

A free, unofficial Windows save editor for **RuneScape: Dragonwilds**, for your own characters and worlds. **100% offline:** it makes no network connections at all, and needs no account or online service.

Edit your inventory, skills and unlocks, or step the main questline back to an earlier checkpoint to replay a fight. The editor backs up your saves before every write and refuses to save while the game is running.

> **Unofficial.** Not affiliated with or endorsed by Jagex. For your own saves only, and no cheating in multiplayer or other shared play. Use at your own risk, and read the [disclaimer](DISCLAIMER.md) first.

<!-- TODO: add a real screenshot at docs/images/main-window.png, then uncomment:
![The editor's Inventory tab](docs/images/main-window.png)
-->

## Purpose and direction

**The goal: the best offline editor for RuneScape: Dragonwilds, built for the modding community.** Everything the game saves, in character profiles and in world saves, is in scope to read, and in time to edit, wherever an edit can be made safely. Privacy and security come first: the editor stays offline, open source and careful with your files.

It should work wherever modders work: the Windows app for players, and a **command line on Windows and Linux** for people who host their own worlds and want to automate them, for example scripted backups, checks or settings changes on a dedicated server's world files while the server is stopped. Today the command line covers character saves fully but world saves only read-only, and Linux runs the library and command line but is not yet a first-class platform. The [roadmap](docs/SCOPE.md#purpose-and-direction) lists what is still missing.

## Offline and private

- **No network connections at all:** no downloads, no update checks, no telemetry or analytics, no accounts or sign-in.
- **Works fully offline**, from the first start. Everything stays on your PC.
- **The item catalog is bundled**, and you can rebuild it from your own installed copy of the game (**Help > Update item catalog**), which is only read, never changed.
- **Your saves are only read and written locally**, with a backup before every write.

The editor's code imports no networking module, and a unit test checks that. The only links are the two buttons in **Help > About** ("Full credits", "Project page"): they open your web browser, and only when you click them. Details in [SECURITY.md](SECURITY.md).

## Features

| Tab | What it does |
|---|---|
| **Character** | A read-only summary of your character and run: playtime, skills, main-quest position, map progress, unlock counts and, for the focused world, defeated bosses and lodestones. **Copy summary as text** copies it. |
| **Skills** | Set the XP or level (1-99) of all 12 skills. |
| **Inventory** | View your hotbar, bag, rune, ammo and quest pouches, personal storage and equipped gear. Change stack sizes, repair gear and remove items. |
| **Add Items** | Search a catalog of 1,600+ items and add them. Items go into the right inventory section, and counts stay within the normal stack size. The catalog is included, generated from the game's own files (see [The item catalog](#the-item-catalog)). |
| **Unlocks** | Lock or unlock recipes, building pieces and spells. |
| **Main Quest** | Revert the main questline to an earlier, verified checkpoint, for example "ready to challenge Imaru". It only goes back, never forward. See [how it works](docs/SCOPE.md#the-main-questline-linear-revert-only). |
| **Side Quests** | Revert a few fully understood side quests (A Room with a Garou, A Melody Remembered) to an earlier, verified checkpoint, for example to replay them. Only that quest changes. See [which ones and why](docs/SCOPE.md#side-quests-independent-revert-only). |
| **World** *(experimental)* | Look inside the world picked in the toolbar's **World** row: defeated bosses, progress tags, cached guest characters, lodestones, ownership, chests and other containers, and an object search. A few small edits are possible: remove a defeated boss, change a progress tag, and activate or remove the four fixed lodestones. These are experimental too, but not behind the toggle below: each asks for its own confirmation. The sub-tabs below can be viewed at any time; editing in those marked *(experimental)*, and the Ownership local copy, needs **Options > Enable experimental world edits** (off at every start). **None of the world edits have been tested in game.** |
| **World > Settings** *(experimental)* | View the focused world's name, password (masked, with a reveal toggle), crossplay flag, time of day, difficulty mode and custom difficulty values. With **Options > Enable experimental world edits** turned on, you can edit them. Custom values can only be edited in a world that is already Custom ([no Standard/Custom switching](docs/SCOPE.md#no-difficulty-mode-switching)). **Not tested in game.** |
| **World > Ownership** | See who owns the world and which characters own its chests, personal chests and bed claims (read-only; this view is not experimental). The **local copy** is experimental: with **Options > Enable experimental world edits** turned on, you can make a new local copy of a world from a dedicated server or a friend's game, owned by your character. The original file is never changed, and the editor never connects to, hosts, joins or changes a live session or server ([no Standard/Custom switching](docs/SCOPE.md#no-difficulty-mode-switching)). **The local copy is not tested in game.** |
| **World > Containers** *(experimental)* | List every chest, crate, loot chest and station in the world with its location, and search them by name or item. View the contents of any of them; with **Options > Enable experimental world edits** turned on, change stack counts (capped at the stack size), repair gear, remove items and add items from the catalog in built storage and loot chests. Ownership and locks are never changed. Loot chests may be reset or refilled by the game when they respawn, and items added to them may be ignored or dropped. **Not tested in game.** |
| **World > Advanced browser, Stations / weather / events** *(experimental)* | Browse every object and property of the world with its type (filter, copy path), and see crafting-station, weather and world-event data decoded. With **Options > Enable experimental world edits** turned on, you can edit raw values in the Advanced browser and make validated JSON edits of weather and world-event data; quest-related state (world progress, switches, levers, triggers, seals, doors, gates, barriers, altars, quest statues, buried chests, world events), ownership fields and the lodestone registry warn and ask twice. Station data stays view-only. **Not tested in game.** |
| **Map** | Show or hide map regions (fog of war), and view or edit the Sanguine Urns and kebbit burrows you have found. The fog is cosmetic: travel is gated by quest progress, not the map. |
| **Backups** | Create, restore, delete and prune backups of the open character or the focused world. |
| **Characters** (dialog) | **Characters...** in the toolbar's Character row (or **File > Manage characters...**) lists all your characters with name, last modified, playtime and total level. You can **duplicate**, **rename**, **delete**, **export** and **import** them. Delete moves the save to the editor's backups folder instead of destroying it. See [Managing characters](#managing-characters). |

The toolbar has two rows: **Character** (open, save, revert the character save, and manage your characters) and **World** (pick the world save that the World tab and world backups use, and save or revert it). Character and world saves are saved separately.

## Safety first

- **Close the game completely** before you edit, including any launcher or background process. The game keeps your save in memory and will overwrite your changes. The editor refuses to save while it detects the game, but don't rely on that alone.
- **Keep your own backup.** Copy the whole `%LOCALAPPDATA%\RSDragonwilds\Saved` folder somewhere safe before your first edit (paste that path into the Explorer address bar).
- **The editor backs up too.** Every save writes a timestamped copy of the file next to it, and quest or world edits first snapshot *all* your character and world saves. See [Restoring a backup](#restoring-a-backup).
- **After a game update, files open read-only.** If a save's version, or your installed game, is newer or different than the editor was made for (game build 1.0.2.x, character save Version 86), the editor shows a red banner and turns Save off. You can override it for the session ("Allow saving anyway..."), but waiting for an editor update is safer. See [docs/SCOPE.md](docs/SCOPE.md#safety-model).
- **World saves and SpudCache.** The game keeps a working copy of a loaded world in `Saved\SpudCache`, and a stale copy may hide a world edit. When you save a world edit in the game's own save folder and that folder has files, the editor offers to clear it (default No; whether this helps is untested in game), and it offers the same after you restore a world backup. It moves the files into the editor's backups folder rather than deleting them, so this can be undone.
- **Steam Cloud can undo your edits.** If your changes disappear when you start the game, Steam restored an older cloud copy. In Steam, right-click the game, choose **Properties > General** and turn off **Steam Cloud**, then edit again. You can turn it back on afterwards.
- **In-game testing is still limited.** Treat quest reverts and all World edits as experimental. The current test status is in [docs/SCOPE.md](docs/SCOPE.md#tested-status).

## Help test the pre-release

This is a **pre-release**: the code is well tested, but the game itself has barely been tried with edited saves. If you play Dragonwilds, you can help:

1. Back up `%LOCALAPPDATA%\RSDragonwilds\Saved`, and pick a feature from the [testing guide](docs/TESTING.md).
2. Try it, then check the result in game.
3. File an [in-game test report](https://github.com/Astratus/DragonWildsSaveEditor/issues/new?template=test_report.yml), whether it worked or not.

Questions and ideas go in [Discussions](https://github.com/Astratus/DragonWildsSaveEditor/discussions). Please don't attach save files.

## Download and install

1. Download `DragonwildsSaveEditor-<version>-win64.zip` from the [latest release](https://github.com/Astratus/DragonWildsSaveEditor/releases/latest).
2. Extract the whole zip to a folder of your choice. Keep the `DragonwildsSaveEditor` folder together: the exe needs the `_internal` folder next to it.
3. Run `DragonwildsSaveEditor.exe`. Nothing is installed, and you don't need Python.

The exe is not code-signed, so Windows SmartScreen may say "Windows protected your PC". Choose **More info > Run anyway**, but only for a file you downloaded from this project's Releases page. To check the download, compare its hash with `SHA256SUMS.txt` on the release page:

```powershell
Get-FileHash .\DragonwildsSaveEditor-<version>-win64.zip
```

Prefer not to run an unsigned exe? You can [run it from source](#building-from-source) instead.

## Quick start

1. Close the game and back up your `Saved` folder (see [Safety first](#safety-first)).
2. Open the editor. It loads your most recent character and newest world automatically. Use **Open...** to pick another one. Everything it needs is included: there is no first-run download.
3. Make your changes. Nothing is written until you save.
4. Press **Save** (Ctrl+S). A backup is made first.
5. Start the game and check the result.

### The item catalog

The item catalog (item names, stack sizes, inventory tabs, unlock names) is included with the editor and works offline from the first start. It is our own compilation, generated from an installed copy of the game (version 1.0.2.2); **Help > About** shows which catalog is in use.

**Help > Update item catalog** is optional: it rebuilds the catalog **from your own installed game**, for example after a game patch that the included catalog doesn't cover yet. The editor finds the game automatically (Steam libraries, the game's own log, common folders) or lets you pick its folder. It only reads the game's files, works while the game is running, makes no network connection, and checks the result before using it: if the check fails, your current catalog is kept. The result is stored in `%LOCALAPPDATA%\DragonwildsSaveEditor\catalog`; **Help > Reset to bundled catalog** goes back to the included one. From the command line: `dwsave catalog build [--game-dir FOLDER]`.

### Where are my saves?

| What | Location |
|---|---|
| Characters | `%LOCALAPPDATA%\RSDragonwilds\Saved\SaveCharacters\<CharacterName>#<N>.json` |
| Worlds | `%LOCALAPPDATA%\RSDragonwilds\Saved\SaveGames\<WorldName>.sav` |
| Editor snapshots, logs and an updated item catalog (if you made one) | `%LOCALAPPDATA%\DragonwildsSaveEditor\` |

`%LOCALAPPDATA%` is usually `C:\Users\<you>\AppData\Local`.

### Managing characters

**Characters...** (Character row of the toolbar) works on whole character files in `SaveCharacters`:

- **Duplicate** makes a copy named `<Name>#<N>.json` (the next free number). The copy gets a **new character identity** (GUID), because two saves with one identity would claim to be the same character. Worlds therefore treat the copy as a new player: it may not own chests or buildings the original placed. Unsaved edits in the editor are not included. A **hardcore** character's copy stays tied to the same world, which doesn't know its new identity, so the editor warns first.
- **Rename** changes the name inside the save and the file name together, and keeps the character's identity. Names use letters, digits, spaces, hyphens and underscores, up to 12 characters. This is a deliberately cautious rule; the game's own limits are not documented.
- **Delete** asks first, then **moves** the save and its backup files to `%LOCALAPPDATA%\DragonwildsSaveEditor\backups\deleted-character_<date>\SaveCharacters\`. Copy it back into `SaveCharacters` to undo.
- **Export** copies a save to a file you pick, outside the game's folder. **Import** adds a save file as a character. Like saving, it refuses save versions the editor doesn't support (including the older Version 83) unless you choose **Allow saving anyway** for that problem (this session only). If the same character (same identity) already exists, it asks whether to replace it (backed up first) or import a separate copy with a new identity.

Every change refuses while the game is running and first snapshots all character and world saves (`pre-duplicate_<date>`, `pre-rename_<date>`, `pre-delete_<date>`, `pre-import_<date>`). From the command line: `dwsave chars list|duplicate|rename|delete|export|import` (see [docs/development.md](docs/development.md#character-files)).

### Restoring a backup

**In the app:** open the **Backups** tab, select a backup and click **Restore selected**. Your current file is backed up first, so a restore can be undone too.

**By hand**, with the game closed:

- **Character backups** sit next to your save, named like `MyCharacter.json.20260101-120000.pyedit.bak`. Copy one over `MyCharacter.json`, dropping the `.20260101-120000.pyedit.bak` part of the name.
- **Full snapshots**, made before every Main Quest, Side Quests or World save and every change in **Characters...**, are in `%LOCALAPPDATA%\DragonwildsSaveEditor\backups\`. Each `pre-quest_<date>`, `pre-world-edit_<date>` or `pre-<action>_<date>` folder holds a `SaveCharacters` and a `SaveGames` folder. Copy both back into `%LOCALAPPDATA%\RSDragonwilds\Saved\`, replacing the existing files. A `SpudCache` folder in a `pre-world-edit_<date>` snapshot holds the game cache files the editor moved aside; copy it back too if you want the cache as it was.
- Files ending in `.backup` or `.verbackup` are the game's own rotating copies. The editor never deletes them, but they are not a reliable backup.

## FAQ

**Is this cheating? Can I get banned?**
Jagex's [Community Modding Guidelines](https://legal.jagex.com/docs/policies/runescape-dragonwilds-community-modding-guidelines) say: *"While single-player cheats are fine, using mods to cheat in multiplayer or any shared gameplay is prohibited."* We don't know of any bans for single-player save editing, but we can't promise anything. Keep edited characters out of multiplayer and shared games. Steam lists no anti-cheat for the game, only an Epic Online Services account requirement. Rules can change, so check the guidelines yourself.

**Will my character be flagged as "modded"?**
We found no "modded" flag in the character save, and the editor doesn't add one. It writes the file in the game's exact format and leaves fields it doesn't understand (such as the trailing `Backup` value) untouched. Edited saves have loaded fine so far. See [Unknown save fields](DISCLAIMER.md#unknown-save-fields).

**Will I lose achievements?**
Player reports on the Steam Community forums say achievements are disabled by choosing Custom or Creative *world* settings in game, not by editing a character. We haven't seen a report of character edits disabling achievements, but this isn't officially documented.

**Can it corrupt my save?**
It's possible. The format isn't officially documented. The editor backs up, verifies every write and leaves unknown fields alone, but keep your own backup too.

**Can I jump ahead in a quest?**
No, by design. You can only revert to verified checkpoints, so the game plays every later step, reward and world event for real. [Here's why.](docs/SCOPE.md#the-main-questline-linear-revert-only)

**Does it connect to the internet?**
No. It makes no network connections at all, including **Help > Update item catalog**, which reads your installed game. See [Offline and private](#offline-and-private).

**Does it work in multiplayer or on other people's worlds?**
It has no online multiplayer features: it never connects to, hosts, joins or changes a live session or server. Don't use it to cheat in shared play. If you host a world yourself, you can edit its files while the server is stopped, as long as the people playing there agree. One experimental option works on files only: from a copy of a world you already have (from a dedicated server or a friend's game), it writes a new local world file owned by your character (see [docs/SCOPE.md](docs/SCOPE.md#what-it-edits)).

**My edits vanished when I started the game.**
That is almost always Steam Cloud. See [Safety first](#safety-first).

## Building from source

You need Windows and [Python](https://www.python.org/downloads/) 3.10 or newer, 3.12 recommended (tkinter is included in the Windows installer). The editor uses only the standard library. After cloning, you can also double-click `scripts\run-from-source.bat` to start it without a console window.

```powershell
git clone https://github.com/Astratus/DragonWildsSaveEditor.git
cd DragonWildsSaveEditor
python -m dragonwilds_save_editor            # start the GUI
python -m unittest discover tests            # run the tests
```

Setup, the command-line tool, the project layout and building the Windows zip are covered in [docs/development.md](docs/development.md). Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Documentation

- [docs/TESTING.md](docs/TESTING.md): how to help test the pre-release in game, and how to report
- [docs/SCOPE.md](docs/SCOPE.md): what the editor does and doesn't do, checkpoint confidence levels, the safety model, known unknowns and tested status
- [docs/save-format.md](docs/save-format.md): the character save format, plus the parts of world saves the editor edits (container inventories, property types and embedded JSON)
- [docs/development.md](docs/development.md): developer setup, tests and project layout
- [docs/RELEASING.md](docs/RELEASING.md): how releases are built and published
- [docs/LICENSING.md](docs/LICENSING.md): licensing review of the sources this project builds on
- [docs/research/](docs/research/README.md): the research notes behind the main-quest and side-quest checkpoints, the map, lodestones, the item catalog, the world-save reader, world settings, world ownership and containers
- [CHANGELOG.md](CHANGELOG.md)

## How this was made

This editor was built with an AI coding assistant (Claude). The AI wrote most of the code; the maintainer directed it, set the safety rules and reviewed the results. Every edit has automated tests and was tried on copies of the maintainer's own saves, but in-game testing is still limited; that is what the [pre-release testing](#help-test-the-pre-release) is for. The code and tests are all public, so you can check the work yourself.

The maintainer sees AI like powerful magic: it can cost people jobs or open security holes, but the harm comes from greed, not the tool. That is why this editor is free, offline and open source.

> **A note from Claude:** I wrote the code fast and got things wrong along the way; the maintainer caught it each time and made me prove anything uncertain before it shipped. The caution in this editor is theirs.

Found a bug? Please [open an issue](https://github.com/Astratus/DragonWildsSaveEditor/issues).

## Credits, licence and disclaimer

This editor builds on the work of the Dragonwilds community. See [CREDITS.md](CREDITS.md).

The code is released under the [MIT licence](LICENSE). The licence covers this project's own code only, not Jagex game data or third-party data; see [docs/LICENSING.md](docs/LICENSING.md).

RuneScape, RuneScape: Dragonwilds and Jagex are trademarks of Jagex Limited. Please read the [disclaimer](DISCLAIMER.md) before use.

*Created using intellectual property belonging to Jagex Limited under the terms of Jagex's Fan Content Policy. This content is not endorsed by or affiliated with Jagex.*
