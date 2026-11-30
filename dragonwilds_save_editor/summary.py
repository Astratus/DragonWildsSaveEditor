"""Read-only run summary of a character save and, optionally, the focused world save.

build(save, world=None) returns a plain, JSON-serialisable dict; to_text() turns it into the
lines the Character tab shows and copies, and ``dwsave <save> summary`` prints. Nothing here
writes to either save, and nothing is guessed: a section the save does not have is left out,
and a part that could not be read is listed in "notes".

Every value comes from an existing module, so the summary agrees with the tabs:
  * skills:     SaveFile.skills() (level from the bundled XP table)
  * main quest: questline.current_checkpoint / active_quest / quest_state (as the Main Quest tab)
  * map:        map.fog_bitmap / area_state / urn_rows / burrow_rows with data/map_points.json
  * world:      WorldFile.defeated_bosses() and lodestones.list_lodestones() / summary()
  * the rest:   plain list lengths in GameProgress (unlocks, journal, inventory slots)
Playtime is shown only if the save has Character.Playtime_sim / Playtime_wall.
"""

from . import lodestones as dw_lodestones
from . import map as dw_map
from . import questline as dw_questline

UNLOCK_LISTS = (("recipes", "RecipesUnlocked"), ("buildings", "BuildingsUnlocked"),
                ("spells", "SpellsUnlocked"))
FOOTER = "Read-only: making this summary changes nothing in the saves."


def _num(v):
    """int or float for JSON (the save keeps its own number subclasses)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return int(v) if isinstance(v, int) or float(v).is_integer() else float(v)


def _slot_items(section):
    """Item entries (with ItemData) in an inventory container, read without creating it."""
    if not isinstance(section, dict):
        return None
    return [it for k, it in section.items() if k.isdigit() and isinstance(it, dict) and "ItemData" in it]


def _quest(save, prog, data, notes):
    if not isinstance(prog.get("QuestProgress"), dict):
        return None      # questline helpers would create the key; leave the save alone
    if data is None:
        try:
            data = dw_questline.load()
        except Exception as e:  # missing or broken data file
            notes.append("Main quest: quest data could not be loaded (%s)." % e)
            return None
    order = data.get("main_quest_order", [])
    names = data.get("quest_names", {})
    cur = dw_questline.current_checkpoint(save, data)
    _, aq = dw_questline.active_quest(save, data)
    out = {"checkpoint_id": cur["id"] if cur else None,
           "checkpoint": cur["label"] if cur else None,
           "active_quest": names.get(aq, aq) if aq else None,
           "objective": None,
           "complete": aq is None,
           "quests_complete": sum(1 for q in order if dw_questline.quest_state(save, q) == 2),
           "quests_total": len(order)}
    if cur is None and aq:
        rec = dw_questline.find_quest(save, aq) or {}
        obj = rec.get("QuestObjective")
        if isinstance(obj, str) and obj and obj != "None":
            out["objective"] = obj
    return out


def _map(save, prog, map_data):
    out = {}
    if isinstance(prog.get("RevealedFog"), dict):
        n = total = 0
        for a in map_data["areas"]:
            got, of = dw_map.area_state(save, a)
            n, total = n + got, total + of
        out["regions_revealed"], out["regions_total"] = n, total
    p = prog.get("Progress")
    if not isinstance(p, dict):
        return out
    if isinstance(p.get(dw_map.SHRINES), list):
        rows = [r for r in dw_map.urn_rows(save, map_data) if r["unlocked"]]
        out["urns_used"] = sum(1 for r in rows if r["known"])
        out["urns_total"] = len(map_data["shrines"])
        out["urns_not_in_map_data"] = sum(1 for r in rows if not r["known"])
    if isinstance(p.get(dw_map.FOUND), list) or isinstance(p.get(dw_map.ACTIVATED), list):
        rows = dw_map.burrow_rows(save, map_data)
        out["burrows_found"] = sum(1 for r in rows if r["in_found"] and r["known"])
        out["burrows_activated"] = sum(1 for r in rows if r["in_activated"] and r["known"])
        out["burrows_total"] = len(map_data["kebbit_burrows"])
        out["burrows_not_in_map_data"] = sum(1 for r in rows if not r["known"]
                                             and (r["in_found"] or r["in_activated"]))
    return out


def world_part(world):
    """The "world" section of a summary for an open spud.WorldFile (read-only).

    Separate from build() so a caller can keep it while only the character changes:
    listing lodestones walks every object in the world."""
    notes = []
    out = {"name": None, "path": getattr(world, "path", None), "notes": notes}
    try:
        out["name"] = world.world_name()
    except Exception:
        pass
    try:
        out["bosses_defeated"] = list(world.defeated_bosses())
    except Exception as e:  # no WorldProgressManager, or an unreadable property
        notes.append("World: defeated bosses could not be read (%s)." % e)
    try:
        s = dw_lodestones.summary(dw_lodestones.list_lodestones(world))
        out["lodestones"] = {"fixed_active": s["world_registered"], "fixed_total": s["world_total"],
                             "built": s["built"]}
    except Exception as e:
        notes.append("World: lodestones could not be read (%s)." % e)
    return out


def build(save, world=None, questline_data=None, map_data=None, world_summary=None):
    """Summary dict of an open SaveFile and, if given, an open spud.WorldFile. Read-only.

    world_summary: a world_part() result to use instead of reading `world` again."""
    notes = []
    root = save.root if isinstance(save.root, dict) else {}
    meta = root.get("meta_data") if isinstance(root.get("meta_data"), dict) else {}
    out = {"character": {"name": meta.get("char_name"), "save_version": _num(root.get("Version")),
                         "hardcore": bool((root.get("Hardcore") or {}).get("IsHardcore"))}}
    prog = root.get("GameProgress")
    if not isinstance(prog, dict):
        notes.append("The save has no GameProgress, so there is nothing else to summarise.")
        prog = None
    if prog is not None:
        ch = prog.get("Character") if isinstance(prog.get("Character"), dict) else {}
        play = {k: _num(ch.get(src)) for k, src in (("in_game_seconds", "Playtime_sim"),
                                                     ("wall_clock_seconds", "Playtime_wall"))}
        play = {k: v for k, v in play.items() if v is not None}
        if play:
            out["playtime"] = play

        sk = prog.get("Skills")
        if isinstance(sk, dict) and isinstance(sk.get("Skills"), list):
            rows = [{"name": n, "level": lvl, "xp": _num(xp) or 0} for n, xp, lvl in save.skills()]
            out["skills"] = {"count": len(rows), "total_level": sum(r["level"] for r in rows),
                             "total_xp": sum(r["xp"] for r in rows),
                             "levels": sorted(rows, key=lambda r: str(r["name"]).lower())}

        q = _quest(save, prog, questline_data, notes)
        if q is not None:
            out["main_quest"] = q

        m = _map(save, prog, map_data if map_data is not None else dw_map.load_map_data())
        if m:
            out["map"] = m

        p = prog.get("Progress") if isinstance(prog.get("Progress"), dict) else {}
        unlocks = {k: len(p[src]) for k, src in UNLOCK_LISTS if isinstance(p.get(src), list)}
        if unlocks:
            out["unlocks"] = unlocks
        j = prog.get("Journal")
        if isinstance(j, dict) and isinstance(j.get("UnlockedEntries"), list):
            out["journal_entries"] = len(j["UnlockedEntries"])

        inv = {}
        items = _slot_items(prog.get("Inventory"))
        if items is not None:
            inv["stacks"] = len(items)
            inv["items"] = sum(1 if "Durability" in it else (_num(it.get("Count", 1)) or 0) for it in items)
        personal = _slot_items(prog.get("PersonalInventory"))
        if personal is not None:
            inv["personal_stacks"] = len(personal)
        gear = _slot_items(prog.get("Loadout"))
        if gear is not None:
            inv["equipped"] = len(gear)
        if inv:
            out["inventory"] = inv

    if world_summary is None and world is not None:
        world_summary = world_part(world)
    if world_summary is not None:
        out["world"] = {k: v for k, v in world_summary.items() if k != "notes"}
        notes.extend(world_summary.get("notes", []))
    out["notes"] = notes
    return out


def _fmt_seconds(sec):
    sec = int(sec)
    return "%dh %02dm %02ds" % (sec // 3600, (sec % 3600) // 60, sec % 60)


def _n(v):
    return "{:,}".format(v)


def to_text(s):
    """Plain-text lines of a build() result, for the GUI, the clipboard and the CLI."""
    c = s.get("character", {})
    lines = ["Run summary: %s%s" % (c.get("name") or "(unnamed character)",
                                    " (hardcore)" if c.get("hardcore") else "")]
    play = s.get("playtime")
    if play:
        parts = []
        if "in_game_seconds" in play:
            parts.append("%s in game" % _fmt_seconds(play["in_game_seconds"]))
        if "wall_clock_seconds" in play:
            parts.append("%s wall clock" % _fmt_seconds(play["wall_clock_seconds"]))
        lines.append("Playtime: " + ", ".join(parts))
    sk = s.get("skills")
    if sk:
        lines.append("Skills: total level %s across %d skills, %s XP in total" % (
            _n(sk["total_level"]), sk["count"], _n(sk["total_xp"])))
        if sk["levels"]:
            lines.append("  " + ", ".join("%s %d" % (r["name"], r["level"]) for r in sk["levels"]))
    q = s.get("main_quest")
    if q:
        if q["checkpoint"]:
            pos = q["checkpoint"]
        elif q["active_quest"]:
            pos = "%s (between checkpoints%s)" % (
                q["active_quest"], "; objective: %s" % q["objective"] if q["objective"] else "")
        else:
            pos = "main questline complete"
        lines.append("Main quest: %s" % pos)
        lines.append("  %d of %d quests on the main line complete (counting the tutorial quests)"
                     % (q["quests_complete"], q["quests_total"]))
    m = s.get("map")
    if m:
        if "regions_revealed" in m:
            lines.append("Map regions revealed: %d/%d" % (m["regions_revealed"], m["regions_total"]))
        if "urns_used" in m:
            lines.append("Sanguine Urns used: %d/%d%s" % (
                m["urns_used"], m["urns_total"],
                " (+%d not in the map data)" % m["urns_not_in_map_data"] if m["urns_not_in_map_data"] else ""))
        if "burrows_found" in m:
            lines.append("Kebbit burrows: %d/%d found, %d/%d activated%s" % (
                m["burrows_found"], m["burrows_total"], m["burrows_activated"], m["burrows_total"],
                " (+%d not in the map data)" % m["burrows_not_in_map_data"]
                if m["burrows_not_in_map_data"] else ""))
    u = s.get("unlocks")
    if u:
        lines.append("Unlocked: " + ", ".join("%s %s" % (_n(u[k]), k) for k, _ in UNLOCK_LISTS if k in u))
    if "journal_entries" in s:
        lines.append("Journal entries: %s" % _n(s["journal_entries"]))
    inv = s.get("inventory")
    if inv:
        parts = []
        if "stacks" in inv:
            parts.append("%d stacks (%s items)" % (inv["stacks"], _n(inv["items"])))
        if "personal_stacks" in inv:
            parts.append("personal storage %d stacks" % inv["personal_stacks"])
        if "equipped" in inv:
            parts.append("%d equipped pieces" % inv["equipped"])
        lines.append("Inventory: " + ", ".join(parts))
    w = s.get("world")
    if w:
        lines.append("World: %s" % (w.get("name") or "(name unknown)"))
        if "bosses_defeated" in w:
            b = w["bosses_defeated"]
            lines.append("  Bosses defeated: %d%s" % (len(b), " (%s)" % ", ".join(b) if b else ""))
        if "lodestones" in w:
            ls = w["lodestones"]
            lines.append("  Fixed lodestones active: %d/%d, built lodestones: %d"
                         % (ls["fixed_active"], ls["fixed_total"], ls["built"]))
    for note in s.get("notes", []):
        lines.append("Note: " + note)
    lines.append(FOOTER)
    return "\n".join(lines)
