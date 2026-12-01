# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

Every 0.x release is published as a GitHub **pre-release**. In-game testing is limited, so always back up your saves before you use the editor.

## [Unreleased]

### Added

- `DWSAVE_SAVED_DIR` and the command-line `--saved-dir FOLDER` option select a custom game save root, including for server saves on Linux. `chars --dir` still takes precedence for the character folder; editor data and backup destinations keep their usual locations.

## [0.2.0] - 2026-11-30

**Pre-release: please help test it.** Very little in this release has been tested in the actual game yet. Back up your whole `%LOCALAPPDATA%\RSDragonwilds\Saved` folder before you save any edit, and treat every world edit as experimental.

To help, pick a feature from the [testing guide](https://github.com/Astratus/DragonWildsSaveEditor/blob/main/docs/TESTING.md), try it on a backed-up save, and tell us how it went: one line in the testing thread in Discussions, or an [in-game test report](https://github.com/Astratus/DragonWildsSaveEditor/issues/new?template=test_report.yml). "It worked" reports are just as useful as failures, and testers who confirm a result are credited in CREDITS.md and the next release notes. Questions and ideas are welcome in [Discussions](https://github.com/Astratus/DragonWildsSaveEditor/discussions). Please don't attach save files.

### Added

- **Run summary** (Character tab, and `dwsave summary` on the command line): a read-only overview of the open character and, if one is focused, its world. It never changes a file, keeps local paths out of its output and fails soft on damaged data.
- **Side Quests** tab, after Main Quest: revert A Room with a Garou and A Melody Remembered to an earlier, verified checkpoint, for example to replay them. Revert-only, like the main questline; only that quest's records change, and saving first snapshots all character and world saves.
- **SpudCache move-on-save:** when you save a world edit to a live world in the game's own `SaveGames` folder and `Saved\SpudCache` has files, the editor asks whether to clear it (default No). Clearing *moves* the files into that save's snapshot folder, never deletes them, and does nothing while the game is running. Copies outside the game folder never touch the cache.
- **Read-only mode for unsupported versions:** a character save whose `Version` is not 86, a world with level data from a newer game engine, or an installed game newer than 1.0.2.x opens read-only behind a red banner. **Allow saving anyway...** acknowledges exactly the problems shown, for this session only. On the command line, `dwsave` refuses to write in these cases unless you pass `--force-unsupported`.
- **Character management** (**Characters...** in the Character toolbar row, **File > Manage characters...**, and `dwsave chars`): list, duplicate, rename, delete, export and import character files. Delete moves the save to the editor's backups folder; duplicates and "import as a copy" get a fresh character GUID. Every change first snapshots all character and world saves.
- **World > Settings** (experimental): view the focused world's name, password (masked), crossplay flag, time of day, difficulty mode and custom difficulty values, and edit them with the experimental toggle on. Custom values can only be edited in a world that is already Custom.
- **World > Ownership** (read-only view): see who owns the world and which characters own its chests, personal chests and bed claims, with a warning if the difficulty fields look damaged.
- **Experimental local copy** (World > Ownership): from a copy of a dedicated-server or friend's world you already have, write a **new** local world file owned by your character. The original is never changed, the copy is refused while the world is open read-only, and the editor never connects to, hosts, joins or changes a live session or server. Switching a world between Standard and Custom difficulty is deliberately not offered ([why](docs/SCOPE.md#no-difficulty-mode-switching)).
- **World > Containers** (experimental): list every chest, crate, loot chest and station with its location, search by name or item, and view its contents. With the experimental toggle on, change stack counts, repair gear, remove items and add catalog items in built storage and loot chests. Ownership and locks are never changed; station inventories are view-only. `python -m dragonwilds_save_editor.spud "MyWorld.sav" containers` lists them from the command line (read-only).
- **World > Advanced browser** and **World > Stations / weather / events** (experimental): browse every object and property of the world with its type, and see crafting-station, weather and world-event data decoded. With the experimental toggle on, edit raw values and make validated JSON edits of weather and world-event data; quest-related state, ownership fields and the lodestone registry warn and ask twice. Station data stays view-only.
- **Testing guide** ([docs/TESTING.md](docs/TESTING.md)) and an **in-game test report** issue form, so testers can report what works in game as well as what breaks.
- README: a 60-second quick start, a short feature list (the full tab table is folded away), a section for server hosts and scripting, and FAQ entries on antivirus warnings, game updates and Linux.
- Release builds carry a signed **build provenance attestation**, and the release notes include the zip's SHA256 (see [Download and install](README.md#download-and-install)).
- A **Purpose and direction** statement (README and SCOPE): all saved data is in scope, the editor stays offline and privacy-first, and the command line should eventually cover every edit and run on Linux, for people who host and automate their own worlds.
- **Options > Enable experimental world edits:** one app-wide toggle, off at every start, that warns (default No) when you turn it on. It gates the world Settings edits, the Ownership local copy, the Containers edits and the Advanced browser / Stations / weather / events edits. The older boss, progress-tag and lodestone edits are not gated by it; they still confirm each change on their own.

### Changed

- Version 83 character saves (and any other `Version` than 86) now open read-only instead of being editable; use **Allow saving anyway...** or `--force-unsupported` to write them anyway.
- Character saves are now read back and checked once more after they are written into place.
- Restoring a world backup now offers (default No) to move `Saved\SpudCache` aside, instead of telling you to delete it by hand.
- The World tab's sub-tabs are reordered (Settings, Ownership, Containers first; the diagnostic views last), and those whose edits need the experimental toggle are marked "(experimental)".

## [0.1.0] - 2026-11-26

**Pre-release.** First public build. In-game testing has been limited, so back up your whole `%LOCALAPPDATA%\RSDragonwilds\Saved` folder before you save any edit.

**100% offline:** the editor makes no network connections at all (no downloads, update checks, telemetry, accounts or sign-in). The About box's two link buttons open your web browser only when you click them.

### Added

- Windows GUI editor (`DragonwildsSaveEditor.exe`) for RuneScape: Dragonwilds character saves (save Version 86, patch 1.0.1 and later), with Character, Skills, Inventory, Add Items, Unlocks, Main Quest, World, Map and Backups tabs.
- **Main Quest** tab: revert the main questline to an earlier, verified checkpoint (24 checkpoints from Dragon Slayer to Regicide; linear and revert-only). Reverting also clears the one-time intro cutscenes of regions that come later in the story (Fellhollow, Dowdun Reach, Umbral Sands, Scorned Wilderness) so they play again. Afterwards the tab can offer (default No) to hide map areas whose gating quest is now not started.
- **Map** tab: show or hide revealed map regions (fog of war), and view or edit found Sanguine Urns and kebbit burrows.
- **World toolbar and focused world:** a second toolbar row picks one world save (by default the newest), which the World and Backups tabs use, with its own Open, Save, Revert and Open folder actions. World saves first snapshot all character and world saves and back up the `.sav`.
- **World backups:** the Backups tab switches between the character save and the focused world, listing the world's editor and game backups and its copies in the full snapshots; restoring backs up the current file first.
- **Lodestones (experimental):** list a world's fast-travel lodestones, and activate or remove the four fixed world lodestones. Player-built lodestones are read-only.
- **World-save reader** (`dragonwilds_save_editor/spud.py`): an independent clean-room implementation of the SPUD world-save container, with a read-only command line, `python -m dragonwilds_save_editor.spud`.
- **Bundled item catalog:** 1,605 items and the unlock names (including 197 AI entries), our own compilation generated from an installed copy of the game (version 1.0.2.2) by the editor's own read-only reader for the game's IoStore containers (`dragonwilds_save_editor/gamedata/`, standard library only). Every entry's `source` is the game package path. There is no first-run download.
- **Help > Update item catalog** (optional): rebuilds the catalog from the player's own installed game, found automatically (Steam libraries, the game's log, common folders) or picked with a folder dialog. The game's files are only read; the build checks itself (share of fully decoded assets, plausible counts, valid IDs) and is only used if the check passes. **Help > Reset to bundled catalog** goes back to the included one. `dwsave catalog build [--game-dir] | detect | status | reset | verify | compare` do the same from the command line.
- Map and lodestone data verified against the installed game's world level (`python -m dragonwilds_save_editor.gamedata.world`): all 31 fog-bit regions, 21 Sanguine Urns, 19 kebbit burrows and the 4 fixed lodestones agree; the Umbral Sands lodestone location now uses the game's exact values (it was rounded by up to 0.008 units).
- Unlock names come from the same catalog, including skill-perk names for perk entries in the spells "new" list.
- An installable Python package (`dragonwilds_save_editor`): `python -m dragonwilds_save_editor` starts the GUI, and the `dwsave` command (`python -m dragonwilds_save_editor.save`) edits character saves from the command line (standard library only).
- Skill, XP, quest, map and lodestone data in `dragonwilds_save_editor/data/`.
- An automatic backup before every write, a check for the running game, and formatting that matches the game's own output.
- Documentation: a user-focused README, `docs/save-format.md`, `docs/development.md`, the research notes in `docs/research/`, a licensing review, and contributing, security and code-of-conduct guides with issue and pull request templates.
- **Help > About Dragonwilds Save Editor:** version, MIT licence, the Jagex Fan Content Policy notice, a short credits summary with links, and which item catalog is in use (bundled, or updated on a given date).
- Release build: a portable zip (`DragonwildsSaveEditor-<version>-win64.zip`) with SHA256 checksums.

### Known limitations

- The exe is not code-signed, so Windows SmartScreen and some antivirus products may warn about it. See the release notes for how to verify the download.
- Steam Cloud can overwrite local edits. Don't save while the game is running.

[Unreleased]: https://github.com/Astratus/DragonWildsSaveEditor/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/Astratus/DragonWildsSaveEditor/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Astratus/DragonWildsSaveEditor/releases/tag/v0.1.0
