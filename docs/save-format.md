# Character save format

This page describes the RuneScape: Dragonwilds **character** save (`SaveCharacters\<CharacterName>.json`) as far as the community understands it, and how to edit it without breaking it.
It applies to save `Version` 86, written by game patch 1.0.1 and later; the editor was made for game builds 1.0.2.x. It opens saves with any other `Version` read-only, and also opens every save read-only while the installed game is newer than 1.0.2.x, since a patch can change the format without changing `Version` ([SCOPE.md](SCOPE.md#safety-model)). World saves (`SaveGames\<WorldName>.sav`) use a different, binary format (SPUD) and are mostly not covered here; see [research/world_save_survey.md](research/world_save_survey.md) for what is known about them. The exceptions are [chest and container inventories](#containers-in-world-saves), which world saves store as JSON in this same format, and [the last section](#world-saves-property-types-and-embedded-json), on the property types and embedded JSON the editor's advanced views handle.

Jagex does not document this format. Everything below was worked out from real saves and cross-checked against other community editors, so treat it as best current knowledge rather than a specification.

## Contents

- [Identifiers](#identifiers)
- [Top-level structure](#top-level-structure)
- [Inventory containers](#inventory-containers)
- [Item entries](#item-entries)
- [Skills](#skills)
- [File formatting](#file-formatting)
- [Fields to leave alone](#fields-to-leave-alone)
- [Is editing detected?](#is-editing-detected)
- [Safe editing procedure](#safe-editing-procedure)
- [Containers in world saves](#containers-in-world-saves)
- [Data files](#data-files)
- [World saves: property types and embedded JSON](#world-saves-property-types-and-embedded-json)

## Identifiers

All item, skill, recipe, spell and journal IDs are **22-character base64url GUIDs without padding** (alphabet `A-Z a-z 0-9 - _`), for example `hKYyX0vQ_pgLRAi2ugGK3w`.
Shrine, burrow and world IDs are 32-character uppercase hex instead.

Each item instance in an inventory also has its own `GUID` in the same 22-character format. A new item needs a fresh random GUID: 16 random bytes, encoded as base64url with the `=` padding removed. Never reuse an existing one.

## Top-level structure

```text
Version: int                      # 86 at the time of writing
meta_data: { char_guid, worlds_playtime{worldGuid: int}, char_name, char_type }
SaveCount: int                    # bumped by the game on every save
HistoricCorruption: int
Customization.CustomizationData.{BodyType, Head, HairPreset, ...}: { dataTable, rowName }
Hardcore: { IsHardcore: bool, AssociatedWorld }
GameProgress:
  Version
  Character: Health/Stamina/SpecialCharge {CurrentValue}, Sustenance/Hydration/Endurance,
             StatusEffects{...}, Mount{MountEquipped, MountsUnlockedList}, ...
  Inventory                       # main inventory (hotbar, bag, pouches)
  PersonalInventory               # small personal stash
  Loadout                         # equipped gear
  Progress: ItemsPickedUp[], RecipesUnlocked[], RecipesNew[], BuildingsUnlocked[],
            SpellsUnlocked[], AgilityCourseScores[], ...
  QuestProgress: { QuestTrackedMain, QuestTracked,
                   Quests[{QuestId, QuestState, QuestObjective, QuestInts[], QuestBools[]}],
                   QuestLocations[] }
  Skills.Skills: [{ Id, Xp }]     # 12 entries
  Journal, MapCustomization.Pins[], Spellcasting.SelectedSpells[], RevealedFog, RevealedLandmarks
Backup: uint32                    # always the last key; game-managed
```

The top-level keys appear in this order: `Version`, `meta_data`, `SaveCount`, `HistoricCorruption`, `Customization`, `Hardcore`, `GameProgress`, `Backup`.

## Inventory containers

`Inventory`, `PersonalInventory` and `Loadout` are **objects keyed by slot number as a string** (`"0"`, `"1"`, ...), not arrays.

- A missing key means an empty slot.
- Non-numeric keys such as `MaxSlotIndex` may be present. Put any metadata keys first and `MaxSlotIndex` last, and keep slot keys in ascending numeric order.
- If a container has `MaxSlotIndex` and you put an item in a higher slot, raise `MaxSlotIndex` to match. In the reference save it is 113 for `Inventory` and 11 for `Loadout`. There is no `Version` key inside these containers.

### Inventory sections (patch 1.0.1+)

| Section | Slots | Catalog `inv_tab` |
|---|---|---|
| Hotbar | 0-7 | n/a |
| Bag | 8-39 | `bag` |
| Rune pouch | 40-71 | `rune` |
| Ammo pouch | 72-103 | `ammo` |
| Quest items | 104-135 | `quest` |

These ranges are inferred from the reference save, where each section's first used slot is 8, 40, 72 and 104. Only the start offsets are confirmed; each section probably has fewer usable slots than its range. Put each item in the section named by its `inv_tab`.

Older editors document the pre-1.0.1 layout (bag 8-31, runes 32-55, ammo 56-79, quest 80-103). Patch 1.0.1 (around 2026-10-14) grew the inventory, so that layout is out of date.

### Personal inventory and loadout

- `PersonalInventory` uses slots 0-19.
- `Loadout` slots 0-4 hold equipped items: 0 Head, 1 Body, 2 Legs, 3 Cape, 4 Jewellery.
- `Loadout` slots 5-8 are not items but **pointers** into `Inventory`: `{ "PlayerInventoryItemIndex": n }` for the weapon, shield, ammo and amulet. Removing the inventory item an equipped pointer refers to must also clear the pointer.
- Don't add new `Loadout` slots.

## Item entries

Each entry has exactly one of `Count` or `Durability`, or neither:

```jsonc
{ "GUID": "<22-char>", "ItemData": "<item id>", "Count": 22,        "AddedToInventoryTimestamp": 140698833649664 } // stackable
{ "GUID": "<22-char>", "ItemData": "<item id>", "Durability": 1750, "AddedToInventoryTimestamp": 6.39e17 }         // gear
{ "GUID": "<22-char>", "ItemData": "<item id>",                     "AddedToInventoryTimestamp": 140698833649664 } // single item
{ "PlayerInventoryItemIndex": 12 }                                                                                 // Loadout pointer only
```

Rules:

- **Gear** (any item whose catalog entry has a `max_durability`) uses `Durability`, normally set to that maximum. Everything else uses `Count`.
- **`Count` is omitted when it is 1.**
- **Keep `Count` at or below the item's `max_stack`** (the game's own `MaxStackSize`). Typical values: 99 for most resources and food, 50 for some consumables, 999 for arrows and bolts, 9999 for runes, 1 for gear. One editor's README reports that counts above the maximum split or revert in game.
- **`AddedToInventoryTimestamp`**: copy it from an existing item. Values are either a small integer or a large .NET-ticks-like double.
- Some items carry extra keys: `NumUpgradesApplied`, or `RemainingFillCharges` with `ContentItemData` for filled containers. Keep them as they are.
- Avoid catalog items flagged **retired**, **placeholder** or **derived** unless you know what you're doing; they may not load.

## Skills

`GameProgress.Skills.Skills` is a list of `{ "Id": "<skill id>", "Xp": <int> }`. The level isn't stored; it is derived from XP using the game's XP table (bundled as `xp_table.json`, where `xp_for_level[i]` is the total XP for level `i + 1`).

To set level L, set `Xp` to `xp_for_level[L - 1]`. Level 99 is 1,000,000 XP. XP above that is allowed.

| Skill | Id |
|---|---|
| Agility | `pJggvotwOkuoc98igUn7xA` |
| Artisan | `Wf3i7Ha-B06DH719j1vtBw` |
| Attack | `4pefO9k1lUqfA6mvHNi1SA` |
| Construction | `waK-8EyQFQ2xEjCGYmuTRQ` |
| Cooking | `Tn7t6DQyX0-Q0cM5K7B90A` |
| Farming | `PyUi-0LU_riFY46AnnFiWg` |
| Fishing | `vwY5IkQJJDwb2PKEfoc8MQ` |
| Magic | `0hreSMRVXUihq9qjDO2CFA` |
| Mining | `jqX0Gh6QI0GFFPCDFK_CJQ` |
| Ranged | `heq7u88Q2UuLXFqLGTVwQw` |
| Runecrafting | `NOqC-z-2ckqi0El22qMFlw` |
| Woodcutting | `4zYUGF5u_0KbMLkWJmmBbQ` |

## File formatting

The game writes Unreal-style JSON. A standard JSON serializer produces valid JSON that the game very likely accepts, but the editor reproduces the original layout byte for byte so that an unedited load-and-save gives an identical file and diffs stay minimal:

- **Tab** indentation.
- **CRLF** line endings, **no BOM**, and **no trailing newline** after the final `}`.
- `": "` between a key and its value; members are separated by `,` and a newline.
- An object value opens on the next line (`"Key":` newline, then `{`). An array opens on the same line (`"Key": [`).
- An empty object is `{` newline `}` at the same indent. An empty array is `[]`.
- Arrays that contain only numbers or booleans stay on one line: `"PinLocation": [ 74051.7734375, 158204.53125 ]`.
- Other arrays put one element per line, one tab deeper.
- Floats are written in `%.17g` form (for example `6.3930928151894003e+17`). Integers stay integers.

## Fields to leave alone

| Field | Why |
|---|---|
| `Backup` | The last key in the file, a uint32 that changes on every save. It looks like a checksum, but it is not a CRC32 or FNV hash of the text (both were tested). Public editors leave it unchanged and their edits still load, so it seems not to be strictly checked. |
| `HistoricCorruption` | Undocumented; appeared in newer save versions. Probably a corruption counter. |
| `SaveCount` | Bumped by the game on every save. |
| `meta_data.char_guid` | The character's identity. |

## Is editing detected?

Researched on 2026-11-24:

- **No "modded" flag.** The character JSON has none. The only related keys are `HistoricCorruption`, `Hardcore` and `Backup`, and no source mentions an in-game "modded" message triggered by save edits.
- **Jagex's position.** The [Dragonwilds Community Modding Guidelines](https://legal.jagex.com/docs/policies/runescape-dragonwilds-community-modding-guidelines) say single-player cheats are fine and cheating in shared or multiplayer play is not.
- **No anti-cheat** is listed for the game; the only requirement is an Epic Online Services account.
- **Achievements.** Players report that Custom or Creative **world** settings, which live in the world `.sav`, disable achievements. Character edits are not reported to.
- **Steam Cloud** can overwrite local edits with an older cloud copy.

## Safe editing procedure

1. Close the game, or at least make sure this character isn't loaded. The game overwrites the file when it saves.
2. Copy the save first, ideally the whole `%LOCALAPPDATA%\RSDragonwilds\Saved` folder. The game's own `.backup` and `.verbackup` files rotate and are not a reliable backup.
3. Edit only the fields described above, and keep the formatting exactly as described.
4. Check that the result parses as JSON before writing it.
5. Better still, use the editor or its command-line tool (see [development.md](development.md#command-line-tool)), which backs up, checks for the running game, keeps the formatting and verifies the write.

## Containers in world saves

Chests, crates, loot chests and crafting stations in a world save keep their items as a JSON string (a SPUD String property named `JsonInventory` inside an inventory component). The JSON uses the item entries and formatting described above, with its own top-level layout:

```text
{
	"Version": 86,
	"<slot>": { item entry },        # slots ascending, from 0
	"MaxSlotIndex": <highest occupied slot, -1 when empty>,
	"AllowAdds": false               # loot and buried chests only
}
```

- `MaxSlotIndex` is always the highest occupied slot (it shrinks when items are removed), unlike the character save's fixed value.
- The number of slots is not stored. Known lower bounds: small chest 32, chest 47, iron chest 64, crate 9.
- Crafting stations store the same inventory two or three times (separate component properties and a `CustomSaveData` JSON); editing only one copy is not safe.
- Leave the container's ownership, lock and name fields (`OwnershipComponent/*`, `Owner*`, `NameSetterStr`, `CustomName`) and loot-chest state (`ChestState`, respawn fields) alone.

Full details: [research/containers.md](research/containers.md).

## Data files

### Item catalog

The editor ships its own item catalog in the package's `data/catalog/` folder. It is generated from an installed copy of the game (version 1.0.2.2, read only) by the editor's own reader (`gamedata/`) and rules (`catalog.py`):

| File | Contents |
|---|---|
| `items.json` | One object per item: `id`, `name`, `category`, `hint`, `max_durability`, `max_stack`, `inv_tab`, `retired`, `placeholder_name`, `derived_name`, `source`. |
| `unlock_names.json` | Display names for recipe, building, spell, journal, AI and player-hook IDs, plus name tables for skill perks and skills. |
| `build_info.json` | The source ("installed game"), game version, build date, generator version, decode statistics, counts and file hashes. No local paths. |

**Help > Update item catalog** (or `dwsave catalog build`) can rebuild it on your computer from your own installed game (read only, no network connection; the result must pass a self-check). That catalog goes to `%LOCALAPPDATA%\DragonwildsSaveEditor\catalog\` (with `items.csv`, a spreadsheet copy, and `items_ai.tsv`, a compact table for grepping by name) and is used instead of the bundled one until **Help > Reset to bundled catalog**.

Every field is derived from the game's assets: the item ID is the asset's `PersistenceID`, `max_stack` its max stack size, `max_durability` its base durability, and the inventory tab comes from the item's tags; each entry's `source` is its game package path. The full rules, and the cross-checks (against the earlier catalog built from the RSDWArchive dump: every ID and field agrees; against the hand-curated lists used during development: 1,605 of 1,606 IDs match), are in [research/catalog_build.md](research/catalog_build.md).

### Bundled data

These files ship in the package's `data` folder:

| File | Contents |
|---|---|
| `skills.json` | The 12 skill IDs and names. |
| `xp_table.json` | `xp_for_level`: 99 entries, total XP per level. |
| `main_questline.json` | The main-quest checkpoints (see [development.md](development.md#quest-checkpoints)). |
| `main_quests.json`, `world_quest_stubs.json` | Quest research data behind the checkpoints. |
| `map_points.json` | Fog-of-war regions, map areas and their quest gates, Sanguine Urns and kebbit burrows (see [research/map_points.md](research/map_points.md)). |
| `lodestones.json` | The four fixed world lodestones (see [research/lodestones.md](research/lodestones.md)). |
| `catalog/` | The item catalog (above). |

Where each file comes from is recorded in [LICENSING.md](LICENSING.md), and the sources are credited in [CREDITS.md](../CREDITS.md).

## World saves: property types and embedded JSON

World saves are SPUD files (see `spud.py` and [research/spud_cleanroom.md](research/spud_cleanroom.md)). Each object's properties are stored in class-definition order, each with a SPUD storage type. The World tab's **Advanced browser** shows every one; with **Options > Enable experimental world edits** on, it edits these types only:

| Type codes | Type | Edit input | Size |
|---|---|---|---|
| 0-7 | UInt8 ... Int64 | a whole number in the type's range | fixed |
| 8, 9 | Float, Double | a finite number | fixed |
| 20, 21 | Vector, Rotator | three finite numbers; the stored float width (3 x float or 3 x double) is kept | fixed |
| 23 | Guid | 32 hex digits (dashes and braces are ignored) | fixed |
| 30, 31 | String, Name | any text without NUL; ASCII is written as 8-bit, anything else as UTF-16 | may change |
| 0x1000 + one of the above (not vectors) | Array | a JSON list of the element type, at most 65535 elements (u16 count) | may change |

Everything else (Transform 22, CustomStruct 29, Text 32, Component 40, Record 64, any value whose bytes don't decode as their type, and any value holding NaN or infinity) is read-only and shown as its size in bytes. A string that holds embedded JSON is read-only as free text. Size changes are structurally safe for these types: the writer rebuilds the PROP offset table and every ancestor chunk length, then re-parses the output and checks that only the edited values changed. Whether the game accepts the new value is a separate, unknown question. A property path that occurs twice on one object is refused, because an edit by path could hit the other one.

**Sensitive edits** need a specific warning and a second confirmation. An object is quest-sensitive when its class name, or the class of one of its components, contains WorldProgressManager, WorldEvent, seal, altar, door, gate, barrier, switch, lever, trigger, statue, puzzle, quest, BuriedChest or BuriedLever, or when it has a `SwitchState` property at any depth (`SwitchState/...` or `Comp/SwitchState/...`) or chest state (`ChestState`, `bRespawnDisabled`, `RespawnTimer*`). Player-built pieces (a non-empty `BuildingPieceID`) are exempt from these object rules. Independently of the object, ownership fields (a property name starting with `Owning`, `Owner` or `Claiming`) and the lodestone registry (`GameplayObjectRegistry` objects, lodestone components and paths) always warn: changing ownership broke locked chests and protection totems in another tool, and hand-editing the registry can unlock fast travel past quest gates.

**Copy path** gives `<level>|<object name or spawned GUID>|<property path>`, for example `L_World|BP_Lever_C_UAID_1|SwitchState/SwitchPosition`. Global objects use the level name `@GLOB`.

### Embedded JSON

Some world objects keep their state as a JSON document inside a String property, written in the same Unreal JSON style as the character save (see [File formatting](#file-formatting)):

| Kind | Object class | Property | Contents |
|---|---|---|---|
| Weather | `BP_WeatherActor_C` (L_World) | `WeathersJSONData` | `Definitions[]`: `WeatherName` (a region, e.g. `base`) and `WeatherData` (`ALT_PROFILE`, `TYPE` such as `EWeatherType::Sunny`, `DAY_COUNT`, `REMAINING_TIME`). |
| World events | `BP_WorldEventManager_C` (L_World) | `DefinitionsJSONData` | `Definitions[]`: `EventName` (raids, ambushes, dragon flyovers) and `EventData.Triggers[]` (`TriggerName`, `TriggerData.CurrentValue`, `TriggerData.TriggerTime` as a `+days.hh:mm:ss.fff` timespan). |
| Stations | `BP_Station_*` (player-built) | `ProcessingStation/CustomSaveData`, `ComposterComponent/CustomSaveData`, `*/JsonInventory` | Station inventories (`Resources`, `Fuel`, `Output`, keyed by slot like the character inventory), `FuelTimeRemaining`, `RecipeTimeRemaining` (-1 when idle). |

What the game does with edited values (for example whether an event trigger time in the past fires at once) is unknown. The editor's JSON view edits **weather and world-event** documents only; **station documents are view-only**, because a station keeps the same inventory in up to three places (`ResourcesInventory` / `FuelInventory`, `ProcessingStation/Resources` / `Fuel` and the copy inside `CustomSaveData`) and counts typed by hand would bypass stack-size caps. An edit is accepted only if it parses (no NaN or Infinity) and keeps the same keys in the same order, the same list lengths and the same JSON type for every string, boolean, null, object and list. Number values may change between whole and fractional (`-1` to `30.5` is fine) but must be finite and at most 1e15 in size. Strings in the game's `Enum::Value` form (`EWeatherType::Sunny`) must keep that form and enum prefix, and `TriggerTime` must stay a `+d.hh:mm:ss.fff` timespan. Unchanged numbers keep their exact original text, changed ones are written in `%.17g` form, and an unedited document is reproduced byte for byte. All station, weather and event documents in the reference worlds re-serialise byte for byte. Chest inventories (`*/JsonInventory` on chests) use the same format but are not part of this view.
