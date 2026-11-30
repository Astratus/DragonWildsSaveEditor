# World ownership, server-to-local copies and the Standard/Custom mode flip

Written 2026-11-29/30 for `dragonwilds_save_editor/ownership.py` and the World tab's **Ownership** view. Game build 1.0.2.x, world `Meta_SaveFileRevision` as written by 1.0.2.

Labels: **[C]** confirmed by a read-only decode of real saves or by a cited source, **[I]** inferred, **[U]** unknown.

## Sources

- **Real saves, read-only.** The two local worlds (**World A**, large, played with four guests; **World B**, small, single player), the game's `.backup` copies and an older copy of World A, plus one character save. All were copied into a private temp folder and probed there with throwaway scripts using the project's own `spud.py`. Nothing was written to the originals. No names, IDs or paths from them are in this repository.
- **No dedicated-server world was available.** Everything said about server worlds below comes from the prose sources, not from a server file. This is the biggest gap.
- **Prose only** (no code opened, see [spud_cleanroom.md](spud_cleanroom.md)):
  - B1GM4NT1NGS/RSDRagonwilds-Server-to-local-coverter, README: <https://github.com/B1GM4NT1NGS/RSDRagonwilds-Server-to-local-coverter>
  - haithemobeidi/RSDragonWilds-WorldEditor, BUGS.md #001 (reported 2026-04-06): <https://github.com/haithemobeidi/RSDragonWilds-WorldEditor/blob/main/BUGS.md>
  - the same project's format guide (April 2026, builds 189251–189399): <https://github.com/haithemobeidi/RSDragonWilds-WorldEditor/blob/main/docs/DRAGONWILDS_SAVE_FORMAT_GUIDE.md>
- Unreal Engine's documented delta serialization of map properties (a map is written as a count of keys to remove, those keys, then the count of entries and the entries) and the existing decoders in `spud.py` (`decode_tag_map`).

## Three kinds of identity [C]

| Identity | Form | Where it comes from |
|---|---|---|
| **Player ID** (world owner) | display string like `Name#1234` | Account level. Not in the character save. The converter README says the game shows it in its settings menu. |
| **Account string** | `RedpointEOS:<hex>,<platform>:<id>` | Account + platform. Not in the character save; recorded in world files for every character that visited. |
| **Character GUID** | 32 hex digits (`meta_data.char_guid` in the character save) | Per character. |

In the world file, a character GUID is stored as a 16-byte GUID whose text form (4 little-endian u32s printed `%08X`) equals `char_guid` exactly [C: the local character's `char_guid` was found 45 times as those bytes in World A].

## Where each identity appears (World A, every occurrence located) [C]

Searching the whole file for the owner's player ID, the host character's GUID bytes and the account string, and mapping every hit to its chunk/object/property:

**World owner (player ID)**: exactly four places, all holding the same string in both local worlds:

| Location | Notes |
|---|---|
| INFO/CINF `WorldOwnerId` | FString |
| INFO/CINF `WorldNameOwner` | FString (same value as `WorldOwnerId` in both worlds) |
| GLOB PersistenceSubsystem `WorldSaveSettings/PlayerOwnerGuid/GuidData` | String (despite the name, not a GUID) |
| GLOB PersistenceSubsystem `WorldSaveSettings/OwnerName` | String |

These are the same four fields the converter README says it rewrites to the local player ID.

**Object ownership (character GUID)**:

| Record | Fields | World A |
|---|---|---|
| Chests and crates (`BP_BaseBuilding_Chest*`, `_Crate`) | component `OwnershipComponent`: `OwningPlayerId` (String, empty in every local chest), `OwningCharacterGuid/InnerGuid` (Guid), `bIsPrivatelyOwned` (u8) | 31 containers: 27 host, 4 guest; one guest chest has `bIsPrivatelyOwned=1` |
| `BP_BaseBuilding_PersonalChest_C` | `OwnerCharacterGuid/InnerGuid`, `OwnerAccountGuidStr`, `OwnerCharacterDisplayName` (character name) | 1, host |
| L_World `GameplayObjectRegistry.Beds` (type-64 TArray of tagged structs) | `ClaimingCharacterGuid` (DomCharacterGuid), `ClaimingAccountGuidStr`, `ClaimingCharName` (empty), `RespawnRotationByte`, `Identifier` (links to the bed actor's `Bed/GameplayObjectRegistryIdentifier`) | 4 claims, one per character |

Bed and bedroll actors themselves carry no owner, only the registry identifier.

**Visitor records (who has been here)**, not ownership:

- `BP_GameState_C` `DisplayNameComponent/OriginalCharacterNames`: `{AccountGuidSaveStr, CharacterGuid, CharacterName}` per character (5 in World A, 1 in World B).
- `SavedCharacterTransformsManager.SavedCharacterTransforms`: last position per character GUID.
- `CachedCharacterStates`: full JSON of guest characters (the host is not cached).
- `PoiDiscoverySystemActor` CUST blob: per-character discovery data (binary, not decoded).
- Dropped items (`BP_RuntimeSpawnedWorldItem*`): `OnlineAccountGuidStrOfUserThatDroppedItem`, `GuidOfPlayerCharacterThatDroppedItem`.
- 11 chests' `NameSetterStr` (account that renamed the chest).

No protection-totem class exists in either world, so totem ownership could not be observed [U]. Processing stations have `ProcessInstigator/InnerGuid`, all zero.

**World identity**: `WorldSaveSettings/WorldSaveGuid` and CINF `GUID_A..D` (the same 16 bytes, split into four u32 values) [C]; world name in CINF `WorldName`, `WorldSaveSettings/WorldName` and `WorldSlotName` (the slot name equals the file name without `.sav` in both worlds) [C]. The world GUID also appears inside guest characters' cached JSON (`worlds_playtime`). The format guide says a cloned world needs a new GUID or the game hides one of the two [C quote, untested here].

**Session (CINF only)**: `SessionPrivacy` (u32, 0 in both local worlds), `SessionPasswd` (FString; a local world can have a password), `CrossplayEnabled`.

## A. Server-to-local copy: what ships [I, medium]

`ownership.make_local_copy()` (World tab > Ownership > *Make a local copy for the open character*, behind Options > Enable experimental world edits) always writes a **new** file through `WorldFile.save_as()` (exclusive create, full re-parse, read-back check). In memory it:

1. sets all four world-owner fields to the given player ID (suggested from the owner IDs of the user's other worlds);
2. gives the copy a fresh world GUID (WorldSaveSettings + CINF `GUID_A..D`), the new file name as slot name, and a new world name (WorldSaveSettings + CINF);
3. sets CINF `SessionPrivacy` to 0 (the value of every local world seen [C]; that it is what the game expects of a local world is [I], matching the converter README's "local/private-client compatible metadata") and clears `SessionPasswd` (optional, default on, as the converter README does);
4. optionally moves the objects of a **previous owner** character (picked from the characters the world has seen) to the open character: container `OwningCharacterGuid` (and any non-empty `OwningPlayerId`, which becomes the open character's account string), its personal chest (GUID, account string, display name) and its bed claim (GUID, account string). One personal chest and one bed claim per character are enforced in both directions: they move only if the previous owner has exactly one and the open character has none. Otherwise they are skipped and listed, and a skipped personal chest is left whole, including any ownership component [I: World A has exactly one bed claim and at most one personal chest per character].

Everything is checked before anything is changed. The copy is refused, and nothing is written, if an account string or a character name would have to be written and is not known (the open character's account string is looked up in this world and the user's other worlds), or if a field the copy must write is missing (the four owner fields, the world GUID in both places, the world name). After the edits the four owner fields must agree and both copies of the world GUID must match. If the difficulty fields look damaged (see B), the confirmation dialog and the report warn that owner-bound features may still not work.

It never changes visitor records, dropped items, `NameSetterStr`, cached characters or the CUST blob. In every file seen, INFO is the only chunk with a CINF table; `spud.py` checks that table field by field when it was edited and byte for byte otherwise, and compares any other CINF chunk byte for byte.

Why the previous-owner step is optional: on a dedicated server the "host" is the server, which has no character [I], and the player's own chests already carry their own character GUID [C: chests carry the GUID of whichever character built them]. So bringing your own server world home usually needs only steps 1–3. The step exists for a world copied from a friend's hosted game, or a server where another player built the base.

Not known [U]: what a real dedicated-server world holds in these fields (the owner ID may be a server ID or empty), whether the game checks anything else before loading a world locally, what protection totems store, and whether `OwningPlayerId` is used on servers. **Not tested in game.**

## B. Standard <-> Custom mode flip: held back, read-only detection only

### What the old tool changed [C, from its prose]

BUGS #001 says the conversion flips two bytes: "the `L_World+9` enum" and "the first byte of the `CustomDifficultySettings` PROP field", and leaves the owner fields alone. After it, locked chests and protection totems stop working for their owners, while the world loads and difficulty settings work. Its suspected cause (unverified) is a size/offset mismatch in the WorldSaveSettings PROP block.

### What the current format shows

- In WorldSaveSettings, the value 9 bytes after the start of the `L_World` text (`WorldMapName`) is, after the 1-byte `bFriendlyFire`, **`SurvivalDifficulty` (u16)** [C: field order from the game's own schema, i.e. the PersistenceSubsystem class definition (CDEF) the game writes into every save, as decoded by the project's `spud.py`; not from another tool]. So that is the mode field [I, strong].
- `CustomDifficultySettings` is a type-64 record holding a `TMap<GameplayTag, int32>`. Its **first u32 is the map's "keys to remove" count**, 0 in all three game-written samples, followed by the entry count and the entries (World A: one entry, `Difficulty.Environment.FriendlyFire = 0`; World B: empty) [C].
- Every custom entry, and `SurvivalDifficulty` and `HardcoreState`, is **mirrored in INFO/CINF** (World A has a CINF key `Difficulty.Environment.FriendlyFire`) [C].
- The PROP offsets bound each value, and `PlayerOwnerGuid/GuidData` and `OwnerName` come right after `CustomDifficultySettings` and `LastSavedByEntries` [C].

So setting "the first byte" of an empty `CustomDifficultySettings` to 1 makes it claim one key to remove with none following: a malformed record. If the game reads the map as a stream without honouring the PROP offset, it would read into the following values, which are the owner fields. That is consistent with BUGS #001 and with its hypothesis, and it would also explain why only owner-bound features break. The CINF mirrors would also no longer match.

### Why there is no write path

The cause is **not established with evidence**:

- there is no real Custom-mode world to compare against, so the value of `SurvivalDifficulty` for Custom, and which entries a Custom world must have (in the record and in CINF), are [U];
- whether the game bounds its read of the record by the PROP offsets is [U]; if it does, the malformed record alone would not shift into the owner fields, and the cause is something else (for example ownership rules that depend on a custom setting) [U];
- BUGS #001 predates the 1.0 and October 2026 layout changes, so its byte offsets may not describe the current format [I].

A "fixed" flip would be a guess, so none ships. Instead `ownership.difficulty_info()` and the Ownership view show, read-only: `SurvivalDifficulty` (WorldSaveSettings and CINF), `HardcoreState`, the decoded custom settings, and these problems: a non-zero keys-to-remove count (the signature of the old flip), an undecodable record, and any mismatch between WorldSaveSettings and CINF. Which value means Standard or Custom is deliberately not labelled.

What would settle it: a world created as Custom in game (and the same world before and after changing settings in game), compared field by field with a Standard one.

## Reproducing

`python -m dragonwilds_save_editor.spud <copy.sav> objects Chest --props` lists the chests and their owners; `ownership.ownership_summary(WorldFile(path))` and `ownership.difficulty_info(...)` give the rest. Tests: `tests/test_world_ownership.py` (synthetic server world; real-world tests with `DW_TEST_WORLD`).
