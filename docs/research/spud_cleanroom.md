# spud.py clean-room log

`dragonwilds_save_editor/spud.py` (developed as `dw_spud.py`) and `tests/test_spud.py` were
written from scratch on 2026-11-25 so the
world-save reader/writer can be redistributed under MIT. This log records what was and
was not used.

## Sources read
- sinbad/SPUD (MIT), `Source/SPUD/Public/SpudData.h` on GitHub: chunk header, FSpudPropertyDef,
  storage type codes, PROP offsets + data, NOBJ/SPWN/KILL/LEVL fields. Only the format
  description was used.
- Project prose notes (the maintainer's own research): `world_save_survey.md`,
  `lodestones.md`, `player_hooks.md`, `world_quest_stubs.json`, and a grep of
  a private findings log. Prose only. These describe other tools in words; none of their code was read.
- `save.py` (the project's own module): `game_is_running` and `snapshot_game_saves` signatures.
- The first 30 lines of `tests/test_questline.py`, for the project's unittest conventions.
- The real saves, read-only. They were copied to a private temp dir and hex-dumped and
  probed with throwaway scripts: `World A.sav`, `World B.sav`, both game `.backup`
  files, and an older full-snapshot copy of `World A.sav`.

## Not opened
- the earlier ported world module (`dw_world.py`, released as `world.py`), `lodestones.py`, `tests/test_dw_world.py`, `tests/test_lodestones.py`,
  `tests/_helpers.py`.
- Any scratch folder used by earlier work sessions. Work files went to a fresh temp folder instead.
- Any backup copy of a .py file.
- The OogaBoogaCode/RSDWSaveEditor and haithemobeidi/RSDragonWilds-WorldEditor repos, and
  any other third-party Dragonwilds tool.

## Format facts verified on the real files
- SAVE length = file size - 8. All IFF lengths are payload-only.
- Container headers:
  - INFO: 48+ bytes, then CINF.
  - GLOB: FString level name, then META, GOBS, GLAI.
  - LEVL: FString name + 8 version bytes.
  - NOBJ: u32 ClassID, FString name, u32 0, 8 version bytes.
  - SPWN: u32 ClassID, 16-byte GUID, 48 bytes of doubles, u8, 8 version bytes, u32 n, n x u32.
  - CDVE: 1 byte (0x00) + CDEF, or empty (classes without a definition).
- Leaves:
  - KILL: FString name.
  - GLAI: an LVNI chunk (u32 n + level names), then (FString actor name, u32 level index) pairs. It holds no byte offsets.
- CDEF: FString class name, **u16** count, then {u32 PropertyID, u32 PrefixID, u16 type}.
- PROP: u32 n, n offsets, u32 data length, data. The offsets are contiguous, start at 0 and
  are in CDEF order (true for every object in all files).
- Type 40 values are u32 ClassID + a PROP-shaped block, or FFFFFFFF for none.
- Type 64 values have no length prefix:
  - TSet/TMap: u32 0 + u32 n + elements.
  - TArray: u32 n + elements.
  - Structs inside use UE5.4+ tagged properties: name, FPropertyTypeName tree (FString + u32
    param count), u32 size, u8 flags (0x08 binary struct, 0x10 bool true), value, "None".

## Integration (2026-11-26)
- The callers (`lodestones.py`, `dragonwilds_save_editor/gui/context.py`, `dragonwilds_save_editor/gui/world_tab.py`, `dragonwilds_save_editor/gui/app.py`) and the
  old tests (`tests/test_dw_world.py`, `tests/test_lodestones.py`, `tests/test_world_focus.py`) were
  adapted to spud. `dw_world.py` was NOT opened during this; it was deleted unread (and `world.py`
  and `tests/test_world.py` were removed from the release).
- Added to spud during integration: `WorldFile.original` and `WorldFile.changed_on_disk()`.
- The old behavioural tests were re-expressed against spud in `tests/test_world_edits.py`.

## Version guard and SpudCache (2026-11-29/30)
- Added `KNOWN_ENGINE_VERSION` (the UE4/UE5 file versions, 522/1017, in the level headers of the real saves
  the reader was written against), `WorldFile.engine_versions()` and `WorldFile.unsupported_reason()`, and the
  `allow_unsupported` argument of `WorldFile.save()` (later also of `save_as()`), for `compat.py`'s read-only mode.
- Added `SPUD_CACHE_DIR`, `spud_cache_files()`, `move_spud_cache()` and `spud_cache_summary()`, and
  `WorldFile.save(clear_spud_cache=...)`: the reversible move of `Saved\SpudCache` into the save's snapshot.
- Sources: only this module, the project's own notes and the level headers of the private temp copies of
  World A and World B (read-only). The SpudCache behaviour was taken from the project's earlier notes (which
  cite haithemobeidi's SAVE_FORMAT.md tip, prose only). No third-party code was opened.

## World settings (2026-11-30)
- Added `WorldFile.set_custom_info()` / `encode_custom_info()` (INFO/CINF edits) and CINF value checks in
  `_verify_new`, for `world_settings.py`.
- Third-party documents read (prose only, via a code-free summary): the OogaBoogaCode/RSDWSaveEditor
  `README.md`; haithemobeidi/RSDragonWilds-WorldEditor `docs/DRAGONWILDS_SAVE_FORMAT_GUIDE.md`; and
  haithemobeidi/RSDragonWilds-WorldEditor `BUGS.md`.
- Project files read: `README.md`, `CONTRIBUTING.md`, `docs/SCOPE.md`, `docs/development.md`,
  `docs/save-format.md`, `docs/research/world_save_survey.md`, `docs/research/spud_cleanroom.md`,
  `docs/research/README.md`, `dragonwilds_save_editor/spud.py`, `dragonwilds_save_editor/gui/context.py`,
  `dragonwilds_save_editor/gui/world_tab.py`, `dragonwilds_save_editor/gui/app.py`, `tests/_helpers.py`,
  `tests/test_spud.py`, `tests/test_world_edits.py`, `tests/test_world_focus.py` and part of
  `tests/test_catalog_setup.py`.
- Real saves: copies of World A and World B (and their game `.backup` copies and an older snapshot of
  World A) in a private temp folder, probed read-only with throwaway scripts.
- Not opened: the source code of those two tools or any other third-party Dragonwilds tool.
- Details: [world_settings.md](world_settings.md).

## World ownership (2026-11-29/30)
Uses the world-settings `WorldFile.set_custom_info()` for INFO/CINF edits; added
`WorldFile.save_as()` and the new module `ownership.py`; details in
[world_ownership.md](world_ownership.md).
- Sources read: prose only. The README of B1GM4NT1NGS/RSDRagonwilds-Server-to-local-coverter,
  BUGS.md and `docs/DRAGONWILDS_SAVE_FORMAT_GUIDE.md` of haithemobeidi/RSDragonWilds-WorldEditor
  (fetched as rendered pages and summarised; no source file of either repo was opened). The
  project's own `spud.py`, `gui/context.py`, `gui/app.py`, `gui/world_tab.py` and tests.
- Real saves: the two local worlds, their game `.backup` files, an older copy of World A and
  one character save, copied into a fresh private temp folder and probed read-only there.
- Also used: Unreal Engine's documented delta serialization of map properties (a keys-to-remove
  count and those keys, then the entry count and the entries), to read the first u32 of
  `CustomDifficultySettings`.
- Not opened: any source code of OogaBoogaCode/RSDWSaveEditor,
  haithemobeidi/RSDragonWilds-WorldEditor (including `parser.py`, named in its BUGS.md),
  B1GM4NT1NGS/RSDRagonwilds-Server-to-local-coverter or any other third-party Dragonwilds tool.
- Format facts verified on the real files: CINF = u32 n + n FString keys + a PROP-shaped
  value block (u32 n, offsets, u32 length, data) in key order; `GUID_A..D` are the four u32s of
  `WorldSaveSettings/WorldSaveGuid`; the owner, object-owner and visitor fields listed in
  world_ownership.md.

## Containers (2026-11-29)
- Added `WorldObject.location` (CORA translation) and a read-only `containers` CLI subcommand.
- Sources: this module, the project's notes and `save.py`, plus fresh private temp copies of
  World A, World B and World A's `.backup`, probed read-only. Third-party tools' code was
  again not opened. Findings and sources: [containers.md](containers.md).

## Advanced browser and embedded JSON (2026-11-29/30)
- Added: `world_browser.py`, `world_json.py`, `gui/world_advanced.py`, `tests/test_world_browser.py` and
  `tests/test_world_json.py`. Edited: `gui/app.py` (Options menu, experimental toggle), `gui/context.py`
  (the `experimental_enabled` flag) and `gui/world_tab.py` (the two new sub-tabs). At integration the
  flag, the Options menu item and the toggle were merged into the single world-settings implementation.
- Read for this work: `spud.py`; `save.py` (its UE JSON reader/writer `ue_loads`/`ue_dumps`, `RawFloat`,
  `RawInt`); the project's GUI modules `gui/app.py`, `gui/context.py` and `gui/world_tab.py`; the tests
  `tests/_helpers.py`, `tests/test_spud.py` (synthetic world builder), `tests/test_world_edits.py`,
  `tests/test_world_focus.py` and `tests/test_context.py`; and the docs (README, `SCOPE.md`,
  `development.md`, `save-format.md`, `CONTRIBUTING.md`, `world_save_survey.md` and `imaru_world.md`,
  prose only).
- JSON handling in `world_json.py`: the embedded documents are parsed with `save.ue_loads` (numbers keep
  their exact text; NaN and Infinity are refused) and written with `save.ue_dumps` (the character save's
  Unreal formatter: tabs, the original line ending, `%.17g` floats), keeping any trailing newlines. An edit
  is merged leaf by leaf with the original: same keys in the same order, same list lengths, same JSON type for
  strings, booleans, nulls, objects and lists; numbers may switch between whole and fractional but must be
  finite and at most 1e15 in size; `Enum::Value` strings keep their enum prefix and `TriggerTime` keeps its
  `+d.hh:mm:ss.fff` form. Unchanged leaves are written from the original objects, so an unedited document
  round-trips byte for byte. Station documents are view-only.
- Real saves, read-only: both worlds were copied to a fresh private temp folder and probed there with
  throwaway scripts (property type counts, which string properties hold JSON, class and property names with
  switch/door/seal/altar/ownership/lodestone-like state, a JSON re-serialisation check, an encoder check over
  every editable value). The originals were never opened for writing, and no file, name, path or value from
  them is committed; the tests use made-up values.
- Not opened: the source code of OogaBoogaCode/RSDWSaveEditor, haithemobeidi/RSDragonWilds-WorldEditor or
  any other third-party Dragonwilds tool. The browser's feature set (editable type list, "N bytes" display)
  was modelled on the survey's prose description of another editor's Advanced view: ideas only, no code
  (see `docs/LICENSING.md`).
