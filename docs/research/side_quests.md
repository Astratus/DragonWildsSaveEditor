# Side-quest checkpoints (build 1.0.2.0)

Written 2026-11-29. This note backs `side_quests.json` and `sidequests.py`. Labels are as in the [index](README.md): **[C]** confirmed, **[I]** inferred, **[U]** unknown.

## Sources

- **Quest index:** RSDWArchive `QuestData.json` (build 1.0.2.0, 61 quests, 111 flow files): https://raw.githubusercontent.com/RSDWArchive/RSDWArchive/main/website/tools/QuestData/QuestData.json. Used for every quest's flow files, variable writes, item checks, quest-location writes and cross-quest references.
- **Flows and quest assets** (under https://github.com/RSDWArchive/RSDWArchive/tree/main/1.0.2.0/json/RSDragonwilds/Content/Gameplay/Quests/):
  - `ElderGarou/QF_ElderGarou.json`, `ElderGarou/Quest_ElderGarou.json`
  - `AMelodyRemebered/QF_AMelodyRemebered.json`, `AMelodyRemebered/Quest_AMelodyRemebered.json`
  - The rejected candidates: `WiseOldManQuestFlow/QF_GraniteMauled.json`, `Quest_GraniteMauled.json`, `ScarecrowScavening/QF_ScarecrowScavening.json`, `ScarecrowScavening/Quest_ScarecrowScavenging.json`.
- **NPC blueprints** (under `.../Content/Gameplay/NPCs/`): `BP_NPC_Elder_Garou.json`, `GreatBodyRobbery_NPCs/BP_NPC_Jewellery_Box.json`, `BP_BaseInteractableNPC.json`.
- **A full path listing of the 1.0.2.0 dump** (74,086 files, walked through the GitHub trees API; working file, not included). Used to look for other assets tied to the two quests.
- **The fixture** `tests/fixtures/sample_character.json`, which keeps the quest records of the real reference save.
- **Wiki:** https://dragonwilds.runescape.wiki/w/A_Room_With_A_Garou, https://dragonwilds.runescape.wiki/w/A_Melody_Remembered, https://dragonwilds.runescape.wiki/w/List_of_quests.

Region labels (`region` in the data) come from each quest asset's `QuestRegion` (`EQuestRegion::Ghornfell` for both). The wiki names local areas instead: the Fractured Plains (A Room with a Garou) and the Stormtouched Highlands (A Melody Remembered).

The write semantics are the ones confirmed in [checkpoints_flow.md](checkpoints_flow.md#write-semantics-confirmed-in-the-flows). `ModifyQuestInt` with no operator is a SET. Bools and locations are absent until something first writes them. An absent int reads as 0.

## Selection rule

A side quest qualifies only if all of these hold:

1. **No dependents.** No other quest flow, main or side, has a crossQuestRef or prerequisite on it, reads its variables, or writes its quest locations.
2. **No world-side switches, levers, seals, doors, puzzles or world events** in its flow.
3. **No unrepeatable pickups.** Replaying needs no one-time pickup that can't be obtained again.
4. **Not a tutorial (FTUE) quest.**
5. **Not part of the main questline.** Its ID is neither a main quest nor one of a main quest's helper records (`related_quest_ids`, for example the nine ILH tasks).

The quests were ranked by flow size and variable count from QuestData.json, and the smallest were read node by node.

## Chosen

### A Room with a Garou (`4G_ph0XQeA1Nc72_CVO6HQ`, Ghornfell)

The flow has 47 nodes and one entry tag, `QuestFlow.Entry.ElderGarou`, used when you talk to Caratacus. Every write is listed below.

| Node | Write | When |
|---|---|---|
| QFT_SetQuestBool_C_11 | IntroDialogueDone=true | end of the intro dialogue (quest not Complete, not sheltered, state exactly Ungiven) |
| QFT_GiveQuest_C_0 | state 1 | right after |
| QFT_SetQuestObjective_C_0 | objective `Objective1` | right after |
| QFT_UpdateQuestLocation_C_0 | ElderGarou revealed (true) | right after |
| QFT_UnlockBuildingPieces_C_1 | Hanging Tools, Pots on a Bench, Sawhorse | when `QFR_IsSheltered` is true and the quest is not Complete |
| QFT_CompleteQuest_C_0 | state 2 | right after |

- **[C]** No other writes exist, and no flow hides the ElderGarou marker. That is why the completed record keeps it true. The fixture holds state 2, objective `None`, the single bool IntroDialogueDone, and ElderGarou=true.
- **[C]** The quest asset's Objectives map has a single key, `None` ("Build a home around Caratacus the Elder."). The flow sets `Objective1`, but the completed record in the fixture shows `None`. **[I]** The game apparently stores only objective keys that exist in the map. This affects only an in-progress checkpoint, so none is offered for this quest: the value is untraced, and that state is one conversation away anyway.
- **[C]** `BP_NPC_Elder_Garou` declares no variables of its own (only `QuestData` = Quest_ElderGarou and the conversation participant). Its `SpudPostRestore` and `OnRep_HasReceivedQuestItem` handlers call `UpdateQuestIndicator` with the local player's quest state. The NPC has no `NPCVisibilitySettings`.
- **[C]** QuestData.json: no other quest references Quest_ElderGarou or the ElderGarou location. [checkpoints_ilh.md](checkpoints_ilh.md) already lists the quest as unrelated to ILH. The asset listing has no other gameplay asset named for the quest.
- **[C]** The wiki confirms the steps: talk to Caratacus in the Fractured Plains, build a house with four walls and a roof around him, then talk to him again. The rewards are the three decoration recipes.

**Checkpoint `garou_not_started` (very high).**
- The record becomes state 0, objective `None`, with no ints or bools. This is the game's own not-started form, the same as the fixture's untouched side-quest records (for example Animal Magnetism, `0WS3LUBsaPUDeuiPT_akhQ`).
- The ElderGarou marker is removed, because only the intro writes it.
- Replay: if your house still stands, the sheltered branch completes the quest at once, and it does so even from state 0, because that branch has no GiveQuest. The house is your own world building and is not touched. The decorations stay unlocked.

### A Melody Remembered (`O3ruOkgGHBqwIheSH_7BBg`, Ghornfell)

The flow has 66 nodes and one entry tag, `QuestFlow.Entry.AMelodyRemebered`, used when you interact with the jewellery box. Every write is listed below.

| Node | Write | When |
|---|---|---|
| QFT_SetQuestBool_C_3 | IntroDialogueDone=true | first look at the box (IntroDialogueDone false) |
| QFT_GiveQuest_C_0 | state 1 | right after |
| QFT_SetQuestObjective_C_3 | objective `Objective1` | right after |
| QFT_UpdateQuestLocation_C_0 | JewelleryBox revealed (true) | right after |
| QFT_TakeItemFromPlayer_C_1 | takes the inspiring ring of Runecrafting | "Place ring", needs AMelodyRemebered_Beat==0 and the ring |
| QFT_SetQuestObjective_C_5 | objective `Objective2` | right after |
| QFT_ModifyQuestInt_C_1 | AMelodyRemebered_Beat SET 1 | right after |
| QFT_TakeItemFromPlayer_C_0 | takes the amulet of Magic | "Place amulet", needs Beat==1, the amulet and inventory space |
| QFT_GiveItemToPlayer_C_13, QFT_GiveCraftingRecipe_C_0 | Ravanna's Ring and its recipe | right after |
| QFT_SetQuestBool_C_6 | ItemsAdded=true | right after |
| QFT_CompleteQuest_C_1 | state 2 | right after |

- **[C]** The Objectives map keys are `Objective1` ("…requires a specific ring.") and `Objective2` ("…requires a specific amulet."). The fixture holds the genuine "box found" record: state 1, `Objective1`, the single bool IntroDialogueDone, no ints, JewelleryBox=true. That is exactly what the intro writes.
- **[C]** Both consumed items can be crafted: RECIPE_Trinket_Inspiring_Runecrafting and RECIPE_Trinket_Amulet_of_Magic. The latter comes from the "Softly Vibrating Orb" vestige, as the catalog shows. The wiki lists both recipes. No other quest consumes or requires them (QuestData item indexes).
- **[C]** `BP_NPC_Jewellery_Box`: `NPCVisibilitySettings` = {QuestData Quest_AMelodyRemebered, VisibilityQuestBoolName `ItemsAdded`, `InvisibleWhenQuestBoolIsTrue`}. The box hides once the quest is done, and that is driven by the character's quest bool. Like the garou, its restore and replication hooks only refresh the indicator from the local player's quest state.
- **[I]** After you revert a completed quest, the box shows again when the save loads, because ItemsAdded is gone. The re-evaluation is native code and not traced. This only matters when the quest was completed; an in-progress quest never had ItemsAdded set.
- **Worst case if the box does not reappear.** The save is not damaged, but the quest cannot be played:
  - At `melody_not_started`, the quest can't be started again.
  - At `melody_given` or `melody_ring_placed`, the quest is stuck in progress for good, with its marker pointing at an invisible box.
  - The only remedy is restoring the backup made before the save (the pre-quest snapshot or the character's `.pyedit.bak`).
  - The checkpoints' `inference` text, which the second confirmation shows, says so. The rating stays high because the risk is stated plainly and fully recoverable.
- **[U]** `BP_NPC_Jewellery_Box` (like `BP_NPC_Elder_Garou`) overrides the native `OnRep_HasReceivedQuestItem`. The property belongs to the native NPC base class. Whether it is persisted in the world save, and whether this quest ever sets it (the flow only uses TakeItemFromPlayer), is untraced. The blueprint's own handler only refreshes the quest indicator.
- **[C]** The wiki lists Dragon Slayer as the requirement for obtaining the amulet of Magic. That gates crafting the item, not the quest record. The revert does not touch Dragon Slayer, and a save that completed this quest already met it.
- **[C]** QuestData.json: no other quest references Quest_AMelodyRemebered, its int, or the JewelleryBox location. The "Jewellery" hits in other quests are only item asset paths.
- **[C]** The wiki confirms the steps: the box asks first for the inspiring ring of Runecrafting, then for the amulet of Magic, and rewards Ravanna's Ring.

**Checkpoints (all high: the box re-evaluation is the one untraced item).**

| id | state | objective | ints | bools | JewelleryBox |
|---|---|---|---|---|---|
| melody_not_started | 0 | None | none | none | absent |
| melody_given | 1 | Objective1 | none | IntroDialogueDone | true (genuine fixture record) |
| melody_ring_placed | 1 | Objective2 | AMelodyRemebered_Beat 1 | IntroDialogueDone | true (traced; no real save at this step) |

Rewards (Ravanna's Ring and its recipe) are kept. The ring placed at `melody_ring_placed` was consumed in play, so nothing is added back. Reverting further back means crafting the ring (and the amulet) again.

## Rejected

| Quest | Why |
|---|---|
| Shrimp Catcher (`8gKiWUPU…`, Quest_DR_FTUE_Fishing) | A main-quest flow depends on it: `QF_WiseOldMan` (Withering Heights) tests its state. It is also an FTUE quest with a `FishingTool` progression row. |
| Growing Pains (`_L6IAEaH…`, Quest_FTUE_Farming) | Tutorial (FTUE), with `Spade` and `WateringCan` progression rows. |
| Warding Off Danger (Quest_FTUE_WardStones) | Tutorial. |
| Granite Mauled (`bsfNlkgT…`) | A dragonkin-sealed vault door ("The door is sealed by Dragonkin magic"), a statue puzzle (`BP_NPC_Vault_GraniteMauled_Statue_Puzzle`, "A seal somewhere has broken") and a blueprint statue. All world side. |
| Scarecrow Scavenging (`kTD_70L2…`) | A hidden activity (`bHideInQuestList`) built on three treasure-map pickups, a key and a chest (ChestOpen). |
| Highlighting the Problem (`jP8SfEP3…`) | Pedestal actors that are charged (`BP_NPC_HighLightingTheProbem_Pedestal`), plus a vault statue. |
| Heartstrings (`xsgOzUS-…`) | 13 bools set by a trail of location triggers (`Location*Active`, `Location*CompleteAudio`). |
| Restless Ghosts (`eKV5vkDq…`) and the larger quests | Many variables and prerequisites (Restless Ghosts writes 11 bools and has 14 prerequisite checks, including the well VFX bool `IsHideWellVFX`). There was too much to trace for this pass. |
| Things That Go Boom In The Night (`wwEK50EP…`) | Its flow references another quest (`Quest_FH_WitherBeast`). |
| [PH] Penguin Hunting, [PH] Saradomin Statue, [PH] Vannaka UmS | Placeholder ("[PH]") names. The Saradomin statue also has six item-consume nodes. |
| The Mirror Crack'd, Rag and Bone Garou, Scaling Difficulties, Song of the Ancients, Beast in the Sand, The Dig Site, Rogue Trader, Saga of the Adventurer, Mark Day | These are Icthlarin's Little Helper helper records (`related_quest_ids`), so they are part of the main questline. |

## What a side-quest revert changes

- That one quest record: state, objective, ints and bools, written exactly.
- That quest's own map marker (ElderGarou or JewelleryBox).
- Nothing else: no main-quest record, no other side quest, no `QuestTrackedMain` or `QuestTracked`, no items, recipes, building pieces, journal entries or `ItemsPickedUp`, and no world save.
- **Refused:**
  - When a listed dependent quest has been started. The list is empty for both quests, but the check is enforced.
  - When the quest is the tracked quest (`QuestTracked`) and the target is not started. **[U]** It is not known what the game writes for "no tracked quest", so the editor doesn't guess.
  - For any side-quest entry that overlaps the main questline's record IDs or map markers (`check_independent`).

## Open questions

- [U] Whether the game ever writes an in-progress A Room with a Garou record with objective `Objective1` or `None`. This would be needed for a "given" checkpoint.
- [U] Whether the jewellery box reappears without a reload. The edit happens with the game closed, so it is loaded fresh anyway.
