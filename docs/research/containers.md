# Chest and container inventories in world saves

Written 2026-11-29/30 for `containers.py` and the World tab's **Containers** view. Labels: **[C]** confirmed by a read-only decode of real saves, **[I]** inferred, **[U]** unknown.

## Sources and clean-room note

- The SPUD format as already implemented in `spud.py` (see [spud_cleanroom.md](spud_cleanroom.md)) and this repository's notes: [world_save_survey.md](world_save_survey.md), [../save-format.md](../save-format.md).
- The project's own `save.py` (the character item model and the UE-JSON writer).
- Real saves, read only: **World A** (large), **World B** (small) and World A's game `.backup` copy, copied into a fresh private temp folder and probed there with throwaway scripts. The originals were never opened for writing; no save, name or path from them is in the repository.
- **Not opened:** the source code of OogaBoogaCode/RSDWSaveEditor, haithemobeidi/RSDragonWilds-WorldEditor or any other third-party Dragonwilds tool. Only the prose already summarised in `world_save_survey.md` was used (in particular the haithem BUGS.md report that a mode conversion breaks chest ownership).

## Where inventories live [C]

Every inventory is a SPUD **String** (type 30) property named `JsonInventory` inside an inventory component (type 40). The large reference world has several hundred of them, the small one a handful.

| Property path | Objects | Kind in the editor |
|---|---|---|
| `BP_Components_WorldItemInventory/JsonInventory` | Player-built storage, spawned (SPWN) in `L_World`: `BP_BaseBuilding_Chest_Small_C`, `BP_BaseBuilding_Chest_C`, `BP_BaseBuilding_Chest_Iron_C`, `BP_BaseBuilding_Crate_C`, `BP_BaseBuilding_PersonalChest_C` | Built storage, editable |
| `InventoryComponent/JsonInventory` | Placed (NOBJ) loot and buried chests in the `RSACell*` levels: `BP_LootChest_Prefab_Tier*_{World,Vault}*_C`, `BP_BuriedChest_*_C`, `BP_DR_BuriedChest_C`, `BP_SpectralChest_*_C` | Loot chest, editable |
| `InventoryComponent/JsonInventory` on `BP_BuriedLever_DR_C` | A Dowdun Reach quest lever that also has a loot inventory | Read-only (quest mechanism) |
| `ResourcesInventory/…`, `FuelInventory/…`, `CatalystInventory/…`, `ProcessingStation/Resources/…`, `ProcessingStation/Fuel/…`, `ComposterComponent/Resources/…` | Crafting stations (`BP_Station_*_C`) | Station, read-only |

Stations keep the **same** inventory in several places: `ResourcesInventory` equals `ProcessingStation/Resources` and `FuelInventory` equals `ProcessingStation/Fuel` in every station seen, and `ProcessingStation/CustomSaveData` (or `ComposterComponent/CustomSaveData`) embeds a third copy plus timers [C]. Which copy the game trusts is [U], so the editor lists stations but never edits them.

Other embedded JSON strings exist (`BP_WorldEventManager_C.DefinitionsJSONData`, `BP_WeatherActor_C.WeathersJSONData`) and are not inventories.

## JSON layout [C]

Exactly the character save's UE JSON formatting (tabs, CRLF, no trailing newline, `%.17g` floats, object values on the next line). `save.ue_dumps(save.ue_loads(text))` reproduces **every** inventory string in both worlds byte for byte. All were ASCII (8-bit FString).

```text
{
	"Version": 86,
	"<slot>":
	{ "GUID", "ItemData", "Count" | "Durability" [, "NumUpgradesApplied"], "AddedToInventoryTimestamp" },
	...
	"MaxSlotIndex": <highest occupied slot, -1 when empty>[,
	"AllowAdds": false]
}
```

- Key order is always `Version`, slots ascending, `MaxSlotIndex`, then `AllowAdds` if present. `AllowAdds: false` appears on every loot/buried chest and never on built storage.
- `MaxSlotIndex` equals the highest occupied slot in every inventory, including those with gaps (slots emptied by taking items). The game recomputes it, so the editor does too after every edit.
- Item entries use the character model: `Count` omitted when 1, gear has `Durability` (no gear without it). Across a few thousand items none was above the catalog's `max_stack`; some gear was damaged.
- `AddedToInventoryTimestamp` is FDateTime ticks (about 6.39e17) or a small integer, as in character saves.

## Capacity [U]

The slot count of a container is not stored in the save. The highest slot seen per class gives a lower bound: Small chest 32 (slots 0-31 used), Chest 47, Iron chest 64, Crate 9 (`KNOWN_MIN_SLOTS`). At runtime the bound is raised to the highest slot used by any container of the same class in the focused world. The editor never puts an item at or above the bound, so a container whose known slots are all used (for example a full loot chest, or an empty personal chest with no evidence) cannot receive new items.

## Location [C]

Every object's `CORA` chunk is 159 bytes: u32 155, 3 header bytes, an FTransform as 10 doubles (rotation quaternion, translation, scale), then 72 bytes (usually zero). Every transform in both worlds (over ten thousand objects) has a unit quaternion and finite translation; `location` returns None for any other CORA length. `spud.WorldObject.location` returns the translation.

## Ownership, lock and permission fields: never written [C names, I meaning]

Seen on the container objects alongside the inventory:

| Field | On | Probable meaning |
|---|---|---|
| `OwnershipComponent/OwningPlayerId` | built storage | account ID of the builder |
| `OwnershipComponent/OwningCharacterGuid/InnerGuid` | built storage | builder's character GUID |
| `OwnershipComponent/bIsPrivatelyOwned` | built storage | the lock |
| `OwnerCharacterGuid/InnerGuid`, `OwnerAccountGuidStr`, `OwnerCharacterDisplayName` | personal chest | owner |
| `NameSetterStr`, `CustomName` | built storage | custom label and who set it |
| `LinkedInventoryComponent/bIsLinkable` | built storage | whether crafting can pull from it |
| `ChestState`, `ChestType`, `RespawnTimerInGameTimeStartTicks`, `bRespawnDisabled` | loot chests | game-managed loot state (ChestState 0/1/2; empty final chests have 2) |

Another tool reportedly broke chest ownership (locked chests unusable) with a world edit. `containers.py` only ever calls `set_raw_property` on the chosen `JsonInventory` path; the tests check that every other property of the edited object, and every other container's JSON, is byte-identical after an edit and a save (`PROTECTED_FIELDS` lists the fields above).

## Unknowns [U]

- What `AllowAdds: false` means: the game may ignore or drop items added to loot chests, and a respawning loot chest may reset or refill its contents. The GUI asks once per session before the first loot-chest edit.
- Unknown inventory keys: an inventory with any non-slot key other than `Version`, `MaxSlotIndex` and `AllowAdds` is shown read-only.
- True capacities, and what the game does with slots beyond them.
- Whether `NumUpgradesApplied` must be consistent with anything else.
- Nothing here has been tested in game.
