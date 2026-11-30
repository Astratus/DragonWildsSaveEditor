# World settings: where they live in a world save

Written 2026-11-30 for the experimental World > Settings sub-tab (`dragonwilds_save_editor/world_settings.py`). Labels: **[C]** confirmed by a read-only decode of World A and World B (and their game `.backup` copies and an older snapshot of World A), **[I]** inferred, **[U]** unknown.

## Sources read / not opened

- **Read:** the SPUD spec (sinbad/SPUD, MIT) via this repo's `spud.py` and [spud_cleanroom.md](spud_cleanroom.md); this repo's own notes ([world_save_survey.md](world_save_survey.md)); and the prose of three third-party documents: the OogaBoogaCode/RSDWSaveEditor README, and the haithemobeidi/RSDragonWilds-WorldEditor `docs/DRAGONWILDS_SAVE_FORMAT_GUIDE.md` and `BUGS.md`. Those were read through a summary that excluded code. They supplied the claims that there are 66 custom values, that they are floats, that Custom is mode 3, and that mode switching breaks ownership. They did not supply the time-of-day location or any value ranges.
- **Real saves:** World A and World B were copied to a private temp folder and probed with throwaway scripts. The originals were never opened for writing. No names, passwords or paths from them are in this repository.
- **Not opened:** the source code of OogaBoogaCode/RSDWSaveEditor, haithemobeidi/RSDragonWilds-WorldEditor and every other third-party Dragonwilds tool.

## The two copies

A world stores most settings twice:

1. **The INFO/CINF header table** (`WorldFile.custom_info()`). It is a key list (u32 count + FStrings), then a PROP-shaped block (u32 count, offsets, u32 data length, data). The table re-encodes byte for byte in every reference save [C]. The world list probably shows this copy, because the game can read it without loading the world [I].
2. **`WorldSaveSettings/*` on the global object** `@GLOB|DomPersistence` (`/Script/Dominion.PersistenceSubsystem`) [C].

| Setting | CINF key (type) | WorldSaveSettings property (type) | Editor |
|---|---|---|---|
| World name | `WorldName` (FString) | `WorldName` (String) | edits both; `WorldSlotName` and the file name are left alone |
| Password | `SessionPasswd` (FString, empty = none) | none | edits the CINF copy |
| Crossplay | `CrossplayEnabled` (u32 0/1) | none | edits the CINF copy |
| Difficulty mode | `SurvivalDifficulty` (u32) | `SurvivalDifficulty` (UInt16) | read-only |
| Hardcore state | `HardcoreState` (u32) | `HardcoreState` (UInt16) | read-only (both worlds hold 1, meaning unknown) |
| Friendly fire | `FriendlyFire` (u8) | `bFriendlyFire` (UInt8) | not shown (not in scope) |
| Custom difficulty values | one `Difficulty.<Group>.<Name>` key each, 4 bytes, between `HardcoreState` and `TimeOfSave` | `CustomDifficultySettings`: a TMap of GameplayTag to 4 bytes (u32 0, u32 n, then a tagged `TagName` key and 4 value bytes per entry) | edits both, only in a Custom world |
| Session privacy | `SessionPrivacy` (u32) | none | not shown |

World B (Standard) has an empty `CustomDifficultySettings` and no `Difficulty.*` keys. World A (also mode 0) has exactly one entry in both copies, `Difficulty.Environment.FriendlyFire` = 0 [C]. A Standard world can therefore still carry custom entries, and the mode code decides whether they are editable, not whether entries exist.

## The clock

`StoredTime` (Float) is on the L_World `BP_InGameTimeActor_C` (`/Game/Gameplay/World/Time/BP_InGameTimeActor`) [C]. In every reference save, `floor(StoredTime / 1440)` equals the weather JSON's `DAY_COUNT` (a world with a few hundred in-game days and a fresh one at day 0) [C]. The editor therefore reads it as in-game minutes since midnight of day 0 [I]. Whether 0 really is midnight is [U]. Edits change only the time within the current day, so the day count, and with it the weather's `DAY_COUNT`, stays the same. Edits can only move the time **forward**. Moving it back could leave chest `RespawnTimerInGameTimeStartTicks` values and `WorldEventManager` timestamps in the future (see [world_save_survey.md](world_save_survey.md#3-how-quest-related-world-state-is-represented-decoded-read-only)). The new value is stored only if it is exactly representable as a float32.

## Decisions

- **Both copies edited together.** If they disagree before an edit, the edit sets both and warns. A custom value stored in only one copy is read-only. Keys and map entries are never added or removed.
- **No mode switching.** Standard to Custom is reported to break ownership of chests and totems (haithem `BUGS.md` #001). Custom values are editable only when both mode copies hold 3. The UI shows that mode as "Custom (code 3, inferred)".
- **Value types.** One type is inferred per world (the map holds one value type), from both copies of every value. If any non-zero value only makes sense as an integer (a NaN, inf or tiny-denormal float reading, e.g. `01 00 00 00`), all values are integers; otherwise, if any value is non-zero, all are float32. If every value is zero, the type is unknown and the values are read-only. The UI marks the type as inferred ("float?", "int?"). Ranges are unknown, so only the type is enforced, with a sanity cap of |v| <= 1e9, and every edit warns about this.
- **Name:** 1-64 characters, no control characters, and none of `\ / : * ? " < > |`. The 64-character cap is ours, not the game's. **Password:** 0-64 printable ASCII characters (our cap). It is never logged or shown in change notes.
- **spud.py:** `set_custom_info(key, bytes)` rebuilds CINF from its decoded table. `save()`'s verification compares CINF value by value against the recorded edits, as it already does for PROP. When no header edit was made, it compares the raw CINF bytes instead, so a world whose CINF doesn't decode can still save other edits.
- **Two-copy edits** check both writes before making either (a header table that doesn't re-encode refuses the edit), so the copies can't end up half-edited. `CrossplayEnabled` is never overwritten when it holds something other than 0 or 1.
- **The game's `.sav.backup`** is not updated, so it keeps the old name and password.

## Unknowns

- What each mode code other than 0 (Standard) means. 3 = Custom is inferred from third-party prose and has not been seen in a real save. Also unknown: what `HardcoreState` 1 means, and the `SessionPrivacy` values.
- The names, count (said to be 66), ranges and defaults of the custom values. No real Custom world was available.
- Which copy the game actually reads. One third-party document says the header copy, another says a tagless array, and the two contradict each other.
- Whether a world whose `WorldName` no longer matches its file name or `WorldSlotName` still shows in the in-game list. One third-party guide says it must match.
- Whether the game honours an edited password or crossplay flag in a hosted session.
- Whether chest respawn timers, world-event timestamps or other in-game-time values react badly to a changed clock. Moving it back is refused for this reason; even moving it forward is untested.
- None of these edits has been tested in game.
