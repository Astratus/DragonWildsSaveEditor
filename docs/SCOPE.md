# Scope, design and safety model

This page explains what the editor changes, what it deliberately leaves alone, and how it tries to keep your saves safe.
For the legal and risk notes, see [DISCLAIMER.md](../DISCLAIMER.md).

Target: RuneScape: Dragonwilds build 1.0.2.x, character save `Version` 86.

## Purpose and direction

**Goal:** be the best offline editor for RuneScape: Dragonwilds, in support of the modding community.

- **All saved data is in scope.** Everything the game writes to character profiles and world saves should be readable, and editable wherever an edit can be made safely. An edit ships once its effect is understood well enough to make it safely; until then it stays read-only, experimental or left out, with the reason written down here. The deliberate limits below (for example no forward quest jumps) are limits of what is safe today, not of what the project cares about.
- **Offline, private and secure.** No network connections, no accounts, no telemetry. Backups before every write, a version guard after game updates, byte-exact round trips, and clean-room code that only reads the game's files. These do not get traded away for features.
- **Command line and Linux.** Every edit the GUI can make should also be possible from the command line, so people who host their own worlds can automate them: scripted backups, checks, settings changes or migrations, run against world files while the server is stopped. The command line should run on Linux as well as Windows.
- **Your own files.** Editing worlds you host is in scope; connecting to, joining or changing a live session or server is not, and neither is changing the game's own installed files. Jagex's rules on shared play still apply (see the [disclaimer](../DISCLAIMER.md)).

**Where it stands:**

| Area | Today | Missing |
|---|---|---|
| Character saves, command line | `dwsave` covers inventory, items, skills, summary (`--json`), character management and the catalog, with `--dry-run` | Quest reverts, unlocks and map edits |
| World saves, command line | `python -m dragonwilds_save_editor.spud` is read-only (info, bosses, tags, objects, containers) | Every world edit (settings, containers, lodestones, bosses, tags, local copy, raw values), with JSON output and clear exit codes for scripts |
| Linux | The library and command line run, and CI tests them on Ubuntu | Game/server running check (Windows only today, so on Linux it never blocks a save), a way to point at any save folder, finding a dedicated server's save location, and a Linux release |
| GUI | Windows app | Linux GUI is untested |
| Later | | Moving buildings between worlds, once world editing is better understood |

## What it edits

**Character save** (`SaveCharacters\<Character>.json`):

| Area | What you can do |
|---|---|
| Inventory | View and edit the bag, hotbar, rune/ammo/quest pouches, personal storage and equipped gear: change stack counts, repair durability, remove items (removing equipped gear also unequips it). |
| Add Items | Search the item catalog and add items, placed in the right inventory section. Counts are capped at the item's stack size. |
| Skills | Set skill XP or level (levels 1-99) for the 12 released skills. |
| Unlocks | Lock or unlock recipes, building pieces and spells. The equipped spell wheel is shown read-only; locking a spell can blank it from the wheel. |
| Main Quest | Revert the main questline to an earlier **checkpoint** (see below). |
| Side Quests | Revert one of a few fully understood side quests to an earlier checkpoint, for example to replay it (see [Side quests](#side-quests-independent-revert-only)). |
| Map | Show or hide map regions (fog of war, cosmetic), and add or remove found Sanguine Urns and kebbit burrows. Only IDs from the bundled map catalog, or IDs the game already wrote, can be added. Removing a Sanguine Urn probably lowers max health by 10 (inferred, untested); the tab warns. |
| Backups | List, create, restore, delete and prune backups of the character save or of the focused world save (the world list also shows the copies in the full snapshots). |
| Characters | Manage whole character files (toolbar **Characters...**, or `dwsave chars`): list them, duplicate, rename, delete (moved to the editor's backups folder, never destroyed), export to a file and import from one. See [Character files](#character-files). |

**World save** (`SaveGames\<World>.sav`), **experimental**. The toolbar's **World** row picks one focused world (by default the newest), which the World and Backups tabs use; it is saved separately from the character:

- View defeated bosses, triggered world hooks, progress tags and cached guest characters (read-only), and search objects by class.
- Remove a defeated boss from the world's progress list.
- Change or remove a world progress tag value.
- **Lodestones (experimental, not behind the toggle):** list the world's fast-travel lodestones, and activate or remove the four fixed world lodestones. Player-built lodestones are read-only: build or demolish them in game.
- **World settings (experimental, World > Settings):** view the world's name, password, crossplay flag, in-game time of day, difficulty mode and custom difficulty values. Editing requires **Options > Enable experimental world edits**, which is off at every start.
  - Settings stored twice (in the world's header table and in its `WorldSaveSettings`) are edited in both copies, so the copies stay consistent.
  - The world name is changed, but not the file name or the internal slot name.
  - The password is shown masked and is never logged.
  - The time of day can only be moved forward, within the current in-game day.
  - The type of the custom values (float or integer) is inferred once per world. If every value is 0, the type can't be told and the values are read-only.
  - The game's own `.sav.backup` copy isn't updated, so it keeps the old name and password.
  - The difficulty mode is read-only. Custom difficulty values can only be edited in a world that is already Custom; for a Standard world they are shown read-only (see [no difficulty-mode switching](#no-difficulty-mode-switching)). The mode is shown as "Custom (code 3, inferred)" because the code for Custom is inferred.
  - Only the type of a value is checked, because the valid ranges are unknown. Details: [research/world_settings.md](research/world_settings.md).
- **Ownership (World > Ownership, read-only view):** see who owns the world (the player ID), which characters own its chests, personal chests and bed claims, and the world's difficulty fields, with a warning if they are inconsistent. The view itself is not experimental and changes nothing; only the local copy below is.
- **Local copy (experimental, needs Options > Enable experimental world edits):** bring a world home from a dedicated server or a friend's game by writing a **new** world file owned by your player ID and the open character. The original file is never changed. Optionally, the chests, personal chest and bed claim of one other character move to the open character. See [research/world_ownership.md](research/world_ownership.md).
- **Containers (experimental):** list every chest, crate, loot chest and crafting-station inventory with its location, and view its contents. With **Options > Enable experimental world edits** on, edit built storage and loot chests: change stack counts (capped at the item's stack size), repair gear, remove items and add catalog items into free slots within the slot count known from real saves. Only the container's inventory JSON is rewritten, in the game's exact format; ownership, lock, name and loot-state fields are never touched. Station inventories are read-only because the game keeps several copies of them, and so is the Dowdun Reach buried lever (a quest mechanism that also has an inventory). Loot chests: the game may reset or refill them when they respawn and may ignore or drop added items (`AllowAdds` is false; its meaning is unknown); the first loot-chest edit of a session asks for confirmation. Details: [research/containers.md](research/containers.md).
- **Advanced browser (experimental):** a read-only tree of every object in the world (global objects, each level's placed and spawned records) with every decoded property and its type, a filter by class, name or property, and **Copy path**. With **Options > Enable experimental world edits** turned on, scalar, string, name, GUID, vector and array values can be edited, with type-checked input. Everything else stays read-only and is shown as its size in bytes, and so does any value holding NaN or infinity. Editing quest-related world state (switches, levers, seals, doors, gates, barriers, altars, triggers, quest statues, buried and quest chests, world events, the world progress record), an ownership field (`Owning*`, `Owner*`, `Claiming*`) or the lodestone registry shows a specific warning and needs a second confirmation.
- **Stations, weather and world events (experimental):** the JSON the game keeps for regional weather (type, day count, time left), world events (trigger states and times) and crafting stations (fuel, recipe timers, station inventories) is shown decoded, read-only. With the experimental toggle on, weather and world-event JSON can be edited as text: it must parse and keep the same keys, list lengths and value types (numbers may change between whole and fractional, within +-1e15), enum names such as `EWeatherType::Sunny` and trigger timespans must keep their form, and it is re-written in the game's own format (an unedited document is reproduced byte for byte). World-event edits show the quest-desync warning and need a second confirmation. **Station data stays view-only:** a station keeps the same inventory in up to three places, and counts typed by hand would bypass stack-size caps.

**Options > Enable experimental world edits** is the one switch for the newer experimental world edits. It is off at every start and warns (default No) when you turn it on. It gates exactly these: the world settings edits (World > Settings), the local copy (World > Ownership), the container edits (World > Containers: count, repair, remove, add) and the edits in the advanced views (World > Advanced browser and Stations / weather / events). Viewing never needs it. In the World tab, the sub-tabs whose edits it gates are marked "(experimental)"; Ownership is not marked because its view is read-only, and only its local-copy button needs the toggle. It does **not** gate the older defeated-boss, progress-tag and lodestone edits: they are experimental too (untested in game, and their buttons say so), but each change asks for its own confirmation, so their sub-tabs carry no marker.

None of the world edits have been tested in game (see [Tested status](#tested-status)).

### Character files

- **File names.** New files are named `<Name>#<N>.json` with the smallest free `N`, which tells apart characters with the same name. This follows the game's own naming scheme; the game's rule for choosing `N` is not known. The game's `.backup` and `.verbackup` copies and the editor's `.pyedit.bak` files move with their save on rename and delete, so the game never finds a stray copy of a character that was moved.
- **Identity.** Rename keeps `meta_data.char_guid`, so worlds should keep recognising the character. Duplicate (and "import as a copy") gives the new file a fresh random GUID (32 hex digits, made the same way as the test fixtures'). This is an **inference**, untested in game. The evidence:
  - world saves cache other characters by their GUID (`CachedCharacterStates`, see [research/world_save_survey.md](research/world_save_survey.md));
  - world objects are claimed by character GUID (`Beds` carry a `ClaimingCharacterGuid`, see [research/lodestones.md](research/lodestones.md));
  - another world editor reports that changing ownership-related world data breaks the ownership of locked chests and protection totems (its BUGS.md #001, cited in the world save survey).

  So two files sharing one GUID would probably be treated as one character. A copy is therefore a new player to every world and may not own what the original built. The copy's item-instance GUIDs are also regenerated. This too is an inference: the format notes say a new item instance needs a fresh GUID and an existing one must never be reused. Everything else is copied unchanged, including `worlds_playtime`, `SaveCount`, `Backup` and, for a hardcore character, `Hardcore.AssociatedWorld`. That world doesn't know the copy's new GUID, so how the game treats a hardcore copy there is unknown; the editor warns before copying one. The original file's GUID is never changed.
- **Names** are checked conservatively: 1-12 letters, digits, spaces, hyphens or underscores, starting and ending with a letter or digit. The game's real limits are not documented. Names such as `CON` are allowed, because the file is always `CON#1.json`, which Windows accepts. A duplicate may keep its original's name even if that name doesn't follow the rule.
- **Supported versions only.** Duplicate, rename and import write a character file, so they follow the same version guard as Save. A save whose `Version` is not 86 is refused, for example the older Version 83, and so is any save while the installed game is newer than the editor was made for. The app's "Allow saving anyway" overrides this. It acknowledges exactly the problems shown, for this session only, and a problem already acknowledged in the red banner is not asked again. For `dwsave`, `--force-unsupported` overrides it. Delete and export only move or copy bytes and are not version-checked.
- **Import** only accepts character saves with a valid GUID. A plain import is a byte-for-byte copy. With a new name or a new GUID, the file is rewritten only if it first round-trips byte for byte through the editor. It never overwrites a file: a new character gets the next free `<Name>#<N>.json`. If a character with the same GUID exists, it is replaced only on request, after a backup. If the names match, the file is replaced in place. Otherwise the new file is written first and the old one is then moved to the backups folder.
- **Only in the game's folder layout.** These operations work only on files directly inside a `SaveCharacters` folder (next to its `SaveGames`), so the usual full snapshot always covers them. Export refuses to write into the character folder; use Duplicate there.

## What it deliberately does NOT do

- **No dedicated switch, lever, seal, door or world-event editing.** Raw values can be changed only in the experimental advanced views (the **Advanced browser** and **Stations / weather / events**), behind **Options > Enable experimental world edits**, with a specific warning and a second confirmation. These are world-side state: editing them can desync the world from your quests, and some edits amount to a forward quest jump. For example, flipping the Imaru spawn trigger or its progress tag would skip the lair-door step ([research/imaru_world.md](research/imaru_world.md), section 3: the minimal world edit).
- **No forward quest jumps.** You can only go *back*, on the main questline and on the listed side quests. The game moves you forward, so rewards, cutscenes and world events happen for real.
- **No arbitrary quest steps.** You can't set quest variables by hand or pick a step that isn't a known, verified checkpoint.
- **No tutorial quests.** First Steps, Getting Started, Ratcatcher and Rune Mysteries depend on hidden hand-offs, start-area trigger volumes and one-time pickups. They are excluded.
- **Almost no side quests.** Only the few listed under [Side quests](#side-quests-independent-revert-only) can be reverted. Side quests with world-side state, one-time pickups, tutorial ties or other quests depending on them are left out, and so is the side-quest progress a main-quest revert leaves behind.
- **No online multiplayer features**, and none will be added. The editor never connects to, hosts, joins or changes a live session or server. Editing the world files of a server you host, while it is stopped, is in scope (see [Purpose and direction](#purpose-and-direction)); cheating in shared play is not. The one server-related feature works only on files: from a copy of a world you already have (from a dedicated server or a friend's game), it writes a new local world file. That file is an ordinary local world, like any other.
- **No game-file mods.** Only save files are read and written.
- <a id="no-difficulty-mode-switching"></a>**No difficulty-mode switching** (Standard to Custom or back), anywhere in the editor. Another tool's two-byte switch is reported (its BUGS.md) to break the ownership of chests and protection totems, and the cause could not be established. So World > Settings keeps the mode read-only (custom values are editable only in a world that is already Custom), the local copy keeps the difficulty fields as they are, and World > Ownership only *detects* the damage such a switch leaves behind.
- Adding new world progress tags isn't supported. It also doesn't update the game's own `.sav.backup` copy.

## The main questline: linear, revert-only

The main questline (Dragon Slayer, Withering Heights, Black Knight's Fortress, Icthlarin's Little Helper, Regicide) is modelled as **one straight line of checkpoints**.
Each checkpoint is an exact snapshot of the quest record at a real resting point in the story, such as "all three seals broken, ready to challenge Imaru".

When you revert to a checkpoint:

1. Every earlier main quest must already be complete, and is left alone.
2. That quest's record is replaced by the checkpoint's exact values.
3. Every **later** main quest (and its hidden helper records) is reset to the game's own "not started" form.
4. Quest markers and the tracked quest are set, items the step needs are added back (for example the three Curse Fragments for Imaru's lair door), and "already picked up" records are cleared where the game needs to see a pickup again (for example a boss head that gives quest credit).
5. One-time region-intro cutscenes that come **later** in the story (Fellhollow, Dowdun Reach, Umbral Sands, Scorned Wilderness) are cleared from the character's triggered-hooks list, so they play again when you get there. Tutorial and repeatable hooks are never touched, and the map is not changed. After a revert, the Main Quest tab may *offer* (default No) to hide map areas whose gating quest is now not started.

Why revert-only and linear?

- **The game can't be in a mixed state.** A save where a later quest is in progress while an earlier one isn't complete never happens in normal play, and nobody knows how the game would handle it.
- **Going forward skips real events.** Rewards, world changes and one-time triggers fire when you play a step. Jumping ahead would skip them and leave the save inconsistent.
- **Going back replays content you've seen.** The target state is one the game wrote itself, and the game then moves you forward normally.

What a revert does **not** undo: items, XP, recipes, journal entries and side-quest progress you earned after that point. Only the main-quest records, markers, the tracked quest and the listed items change.

## Side quests: independent, revert-only

A few side quests can be stepped back, with the same verified checkpoints and confidence ratings as the main questline. They are listed only if all the state the quest *writes* is in its own quest record (A Room with a Garou also *reads* whether you have built a shelter around Caratacus, which is your own building in the world). That means no switches, doors, seals or world events, no one-time pickups needed to replay them, no tutorial ties, and no other quest (main or side) that depends on them.

| Side quest | Checkpoints | Rating |
|---|---|---|
| A Room with a Garou | not started | very high |
| A Melody Remembered | not started; box found, needs the ring; ring placed, needs the amulet | high |

The one inference behind the A Melody Remembered rating: the jewellery box hides itself once the quest is done, and it is expected to show again after the revert. This only matters when you revert a completed quest. If the box did not reappear, the quest could not be continued (or, at "not started", started again), and the fix would be to restore the backup made before saving (see [the research note](research/side_quests.md)).

When you revert a side quest:

1. That quest's record is replaced by the checkpoint's exact values (for "not started", the game's own not-started form).
2. That quest's own map marker is set or removed.
3. Nothing else changes: no main-quest record, no other side quest, no tracked quest, no items, rewards or recipes, and no world save. The house you built for Caratacus stays standing; if it still stands, talking to him completes the quest again straight away.

The editor refuses to revert a side quest if another quest that depends on it has been started (none do today), or to reset the quest you are currently tracking (track a different one in game first). As with the main questline, it only goes back, never forward, and saving first snapshots all character and world saves.

## Confidence levels

Every checkpoint has a confidence rating. It says how sure we are that the checkpoint matches what the game would have written.
Checkpoints are built from community datamined quest logic and checked against real saves and the official wiki.

| Rating | Meaning in plain words | In the editor |
|---|---|---|
| **Very high** | Every value was traced to the game's own quest logic or confirmed on the wiki, and nothing conflicts with real saves. | Applies after one confirmation. |
| **High** | Exactly one detail is inferred rather than traced, and it is believed to be safe either way. | Needs a **second confirmation** that shows you what was inferred. The engine refuses to apply it otherwise. |
| **Medium / low** | Too much is unknown. | Shown but disabled. |

The stored rating rule (`rating_rule` in `dragonwilds_save_editor/data/main_questline.json`):

> very high = every quest-record value traced to a flow write, continuation gates/world needs traced or wiki-CONFIRMED, no conflict with real saves; a remaining inference that is only an extra harmless cleanup action (e.g. removing a picked-up record) does not lower the rating. high = one untraced item that is safe either way.

The minimum enabled rating is set by `min_confidence` (currently `"high"`).
Current line: 24 checkpoints, 17 very high, 4 high and 3 medium (disabled). Side quests (`side_quests.json`, same rule and the same `min_confidence`): 4 checkpoints, 1 very high and 3 high. The research notes behind each one are indexed in [docs/research/](research/README.md).

## Safety model

1. **Per-file backup before every write.** Each save writes `<file>.<YYYYmmdd-HHMMSS>[-N].pyedit.bak` next to the original. Backups are never overwritten, and their size is checked.
2. **Full snapshot before quest, world and character-file changes.** Before a Main Quest, Side Quests or World save, and before any duplicate, rename, delete or import of a character file, *all* character and world saves are copied to
   `%LOCALAPPDATA%\DragonwildsSaveEditor\backups\pre-quest_<stamp>\`, `...\pre-world-edit_<stamp>\` or `...\pre-<action>_<stamp>\`, and the copies are verified. Quest state lives partly in the world files, so this snapshot is the complete rollback.
3. **Refuses to save while the game is running.** The game holds saves in memory and would overwrite your edit, or the files could clash.
4. **Byte-exact round trip.** The character file is rewritten in exactly the game's own formatting (tabs, line endings, number text, field order). Loading and saving an unedited file gives identical bytes. A `selftest` checks this.
5. **Verify after write.** Files are written to a temporary file, read back and checked, then swapped into place. World saves also refuse to save if the file changed on disk since you opened it. The experimental local copy never touches the original: it writes a **new** file (it refuses if that file exists), re-reads and verifies it, and deletes it again if the check fails.
6. **Unknown fields are never touched** (`Backup`, `HistoricCorruption`, `SaveCount`, the character GUID). The one exception is a new file made by Duplicate or by "import as a copy": it gets its own fresh character GUID (and fresh item GUIDs), see [Character files](#character-files). The original is never changed.
7. **Edits stay in memory until you press Save.** The app warns you about unsaved character and world edits when you close it or switch worlds.
8. **SpudCache is moved, never deleted.** If `Saved\SpudCache` has files when you save a world edit, the editor asks whether to clear it (default No, since clearing is untested in game). It only asks for a world in the game's own `SaveGames` folder: saving a copy elsewhere never touches the cache. Clearing *moves* the contents into that save's snapshot folder (`pre-world-edit_<stamp>\SpudCache`), so you can copy them back. After you restore a backup of a live world (Backups tab), the editor offers the same move (default No), into `%LOCALAPPDATA%\DragonwildsSaveEditor\backups\spudcache_<stamp>\SpudCache`. Only items directly inside `SpudCache` are moved (links are skipped, and the folder itself stays). Nothing is moved while the game is running. Files the game still has locked stay in place, and the editor says which.
9. **Read-only after a game update.** The editor opens a file **read-only** (a red banner explains why; Save and the experimental local copy are turned off) when:
   - a character save's `Version` is not 86 (for example the older Version 83);
   - a world save has level data from a newer game engine version than the editor has seen;
   - the installed game is newer than the 1.0.2.x build the editor was made for. The editor looks for the game the same way as **Help > Update item catalog** (offline, read only), but only on local fixed drives (never network shares or removable drives), and reads its version number. It checks once per session, so restart the editor after updating the game. If it doesn't find the game, it doesn't warn.

   A game update may change the save format, and saving with old assumptions could damage the file. You can still look around. To save anyway, click **Allow saving anyway...** in the banner. That covers the problems shown at that moment until you close the editor; a file opened later with a different problem is read-only again. On the command line, `dwsave` refuses to write in these cases unless you pass `--force-unsupported`.

## Known unknowns

These things are not known. Contributions with evidence are welcome.

**Character save**
- What the trailing `Backup` number is. It changes every save and isn't a CRC32 or FNV hash. Working it out would need game-binary reverse engineering. Edited saves have loaded so far, so it seems not to be strictly checked.
- What `HistoricCorruption`, `char_type` and `Hardcore.AssociatedWorld` mean.
- How the game picks the `#<N>` in a character's file name, what its real character-name rules are, and how it handles two characters with the same GUID (the editor gives duplicates a new one).
- The meaning of some status-effect fields (hashes, decay rates) and of map pin types and medal values.
- Where the inventory sections end. The section start slots are known from real saves; the end slots are inferred.
- What the game does with stacks above the normal maximum. The editor caps counts, so this doesn't come up in normal use.
- A few unlock IDs (killed-once creatures) and fill-type IDs (watering can, compost bucket) don't appear in any extracted game data and show as unknown.
- Some first-entry and one-time effects that may be account-wide rather than per character.
- Which save versions besides 86 the editor could handle safely. Others open read-only (see the [safety model](#safety-model)). A patch can also change the format without changing `Version`; the installed-game check is there for that, but it only works when the editor finds the game.

**Quests**
- Whether a few quest flags are first-pickup-only, or are set by level trigger volumes that aren't in the extracted data. These are the "inferred" parts of the **high** checkpoints.
- Whether clearing old quest markers affects side-quest markers (they are expected to be recreated when the game next touches them).
- Checkpoints *ahead* of the reference saves (late Black Knight's Fortress, Icthlarin's Little Helper, Regicide) are checked against the quest logic and wiki but not yet against a real save at that point.
- Whether the A Melody Remembered jewellery box shows again after a *completed* quest is reverted (its visibility is read from the quest record by native code that wasn't traced). This is the inferred part of the high side-quest checkpoints.
- What the game writes when no quest is tracked. Because of this, the editor refuses to reset the side quest you are tracking rather than clearing the tracked quest itself.

**World save**
- What any world edit does in game. For example, whether removing a defeated boss lets it respawn.
- Whether progress tag values are read as integers or floats (the editor writes integers).
- Whether a stale `Saved\SpudCache` could hide a world edit. The game keeps a working copy of the loaded world there (for example `L_World.lvl`). When it has files, **Save world** offers to clear it (see the [safety model](#safety-model)). Whether clearing it is needed, or has side effects, has not been tested in game.
- **World settings:**
  - Which copy the game reads: the header table, `WorldSaveSettings`, or something else.
  - Whether a renamed world still shows in the in-game list when its file name no longer matches.
  - What the difficulty mode codes mean. 0 = Standard is observed; 3 = Custom is inferred. What `HardcoreState` means is also unknown.
  - The names, ranges and defaults of the custom difficulty values.
  - That the stored time counts in-game minutes from midnight of day 0. This is inferred, not confirmed.
  - Whether chest respawn timers and world-event timestamps react badly to a changed clock. Moving it back could put them in the future, so the editor only moves it forward.
  - Whether an edited password or crossplay flag takes effect.
- Container capacities (not stored in the save; the editor only uses slots it has seen used), whether the game accepts items added to loot chests, and whether a respawning loot chest overwrites edited contents.
- What any raw world edit does in game: switch, lever and trigger positions, weather timers and types, world-event trigger states and times. The game may ignore the value, act on it at once, or overwrite it on the next save. Station data is view-only partly because its three inventory copies may be reconciled in ways nobody has observed.

## Tested status

- **Automated tests:** the libraries, the GUI's shared state, the questline engine and the side-quest engine have a unittest suite. The questline and side-quest tests apply every reachable checkpoint the same way. The questline test applies every reachable checkpoint to a copy of a synthetic test save built from real saves, saves it, reloads it and checks that it lands exactly on the checkpoint, with a byte-exact round trip.
- **Copies:** the edit types were exercised headlessly on copies of real character and world saves (the maintainer's own local worlds). The local copy of a server world was **not**: no real dedicated-server or friend's world was available, so it was only run on local worlds and synthetic test worlds.
- **In game: limited.** So far there has been little or no testing in the actual game. Treat every feature, and especially quest reverts and all World edits, as unproven in game until this section says otherwise.

Want to help fill this in? See the [testing guide](TESTING.md).

<!-- MAINTAINER: fill in as in-game testing happens. -->
The rows match the testing guide and the test report form. "Reports" counts confirmed reports, for example "2 worked, 1 partly".

| Feature | Game build | In-game result | Reports | Date |
|---|---|---|---|---|
| Read-only views (run summary, ownership, containers list) | _TBD_ | _not yet tested_ | 0 | |
| Skills | _TBD_ | _not yet tested_ | 0 | |
| Inventory edits / Add Items | _TBD_ | _not yet tested_ | 0 | |
| Unlocks | _TBD_ | _not yet tested_ | 0 | |
| Map (fog, urns, burrows) | _TBD_ | _not yet tested_ | 0 | |
| Characters (duplicate, rename, delete, export, import) | _TBD_ | _not yet tested_ | 0 | |
| Main Quest revert (which checkpoint?) | _TBD_ | _not yet tested_ | 0 | |
| Side Quests revert (which checkpoint?) | _TBD_ | _not yet tested_ | 0 | |
| SpudCache clearing (move on save or after a restore) | _TBD_ | _not yet tested_ | 0 | |
| Defeated bosses / progress tags | _TBD_ | _not yet tested_ | 0 | |
| Lodestones (activate/remove) | _TBD_ | _not yet tested_ | 0 | |
| World settings (name, password, crossplay, time of day, custom values) | _TBD_ | _not yet tested_ | 0 | |
| Local copy of a server world | _TBD_ | _not yet tested_ | 0 | |
| Containers (chest edits) | _TBD_ | _not yet tested_ | 0 | |
| Advanced browser / stations / weather / events | _TBD_ | _not yet tested_ | 0 | |
