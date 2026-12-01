# Help test the pre-release

The editor's code has a large automated test suite, but **very little of it has been tried in the actual game**. That is the gap testers can fill: does the game load the edited save, and does the edit do what it should?

"It worked" reports are just as valuable as bug reports. Every confirmed result goes into the [Tested status](SCOPE.md#tested-status) table, and features move out of "experimental" once they have enough reports. **Everyone whose report confirms a result is credited by GitHub name** in [CREDITS.md](../CREDITS.md#testers) and the next release notes (say so if you'd rather not be named).

**Only have 10 minutes?** Open the editor and compare the **Run summary** on the Character tab with your game. It changes nothing, and "it matches" is a useful report.

## Before you start

1. **Back up your whole save folder.** Copy `%LOCALAPPDATA%\RSDragonwilds\Saved` somewhere safe (paste that path into the Explorer address bar). The editor makes its own backups too, but keep one it can't touch.
2. **Close the game completely**, including the launcher.
3. **Turn off Steam Cloud while you test** (in Steam, right-click the game, **Properties > General**). Otherwise Steam may restore an older copy and it will look like the edit did nothing.
4. **Test on a throwaway copy when you can.** **Characters... > Duplicate** makes a copy of a character, and you can copy a world `.sav` in Explorer. A spare world is the safest place for world edits.
5. **Test on your own saves.** Single-player is easiest. A world from a server you host is fine too, edited while the server is stopped, but leave live sessions and other people's worlds alone.

## How to report

- **Quick result:** reply in the pinned testing thread in [Discussions](https://github.com/Astratus/DragonWildsSaveEditor/discussions) with one line: `Feature / Worked, Partly or Failed / editor version / what you saw`.
- **More detail, or it went wrong in game:** open an [in-game test report](https://github.com/Astratus/DragonWildsSaveEditor/issues/new?template=test_report.yml).
- **The editor itself showed an error or crashed:** open a [bug report](https://github.com/Astratus/DragonWildsSaveEditor/issues/new?template=bug_report.yml).
- **Questions, ideas, "has anyone tried...?":** use [Discussions](https://github.com/Astratus/DragonWildsSaveEditor/discussions).

**Please don't attach save files.** Character saves contain your character name and IDs, and world saves also contain other players' characters. Describe what you did instead; a maintainer will ask if a small excerpt is needed.

The editor version is shown in **Help > About Dragonwilds Save Editor**. Add the game build if you know it.

## What to test

Ordered from safest to riskiest. Each item says what to check once you start the game.

### 1. Read-only views (no risk)

These never change a file. Report anything that looks wrong or crashes.

- **Run summary** (Character tab) and **Copy summary as text**: do the playtime, skills, quest position and map progress match the game?
- **World > Ownership**: does it name the right owner and chest owners?
- **World > Containers**: do the listed chests and their contents match what you see in game?
- **Read-only banner after a game update**: if the game updates, does the editor open saves read-only with the red banner?

### 2. Character edits

- **Skills**: set a skill's level or XP. *In game:* the level and XP bar match, and the next level-up works.
- **Inventory**: change a stack count, repair an item, remove an item. *In game:* the changes show, and nothing else in the bag moved.
- **Add Items**: add a few items, including one that stacks and one piece of gear. *In game:* they appear in the right section and can be used or equipped.
- **Unlocks**: unlock a recipe or building piece. *In game:* it shows in the crafting or build menu and can be made.
- **Map**: hide or reveal a region; add or remove a Sanguine Urn or kebbit burrow. *In game:* the map matches. For urns, does max health change by 10?
- **Characters dialog**: duplicate, rename, delete (then restore from backups), export and import. *In game:* the character list shows the right names, and a duplicate or renamed character still loads into its worlds.

### 3. Quest reverts

- **Main Quest**: revert to a checkpoint (say which one). *In game:* the quest journal shows that step, the next objective can be completed, and the story carries on from there. Do the regions' intro cutscenes play again?
- **Side Quests**: revert A Room with a Garou or A Melody Remembered. *In game:* the quest can be done again, and other quests are unchanged. For A Melody Remembered, does the jewellery box show again?

### 4. World edits (experimental)

Use a spare world if you can. **World > Settings**, the **Make a local copy...** button in Ownership, **Containers** edits and the **Advanced browser / Stations / weather / events** edits need **Options > Enable experimental world edits**, which is off every time the app starts. Defeated bosses, progress tags and lodestones don't need it; they ask you to confirm each change instead.

- **SpudCache** (the game's temporary copy of a loaded world): when **Save world** asks whether to clear it, try Yes on one test and No on another, and say whether your edit showed up in game.
- **Defeated bosses / progress tags**: remove a defeated boss. *In game:* does it respawn?
- **Lodestones**: activate or remove one of the four fixed lodestones. *In game:* is it usable (or gone) for fast travel?
- **World > Settings**: rename the world, change the password, crossplay or time of day, or a custom difficulty value. *In game:* which of these changes show up? Does the world still appear in the list under its new name?
- **Local copy** (the **Make a local copy...** button in World > Ownership): if you host a dedicated server or have a copy of a friend's world, make a local copy. *In game:* does it load as your own world, with your buildings and chests? **This one has never been tried on a real server world, so reports are especially welcome.**
- **World > Containers**: change, add or remove items in a chest you built, and in a loot chest. *In game:* are the changes there? Does a loot chest keep the added items after it respawns?
- **Advanced browser / Stations / weather / events**: if you are comfortable with raw values, change a weather or world-event value. *In game:* what happened?

## Open questions

The [known unknowns](SCOPE.md#known-unknowns) in SCOPE.md list what nobody has confirmed yet, such as which copy of the world settings the game reads, or what the difficulty mode codes mean. If you have evidence for any of them, a Discussion or a test report is very welcome; confirmed answers are folded into SCOPE.md with credit.
