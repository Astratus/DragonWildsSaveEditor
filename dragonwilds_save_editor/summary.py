"""Read-only run summary of a character save and, optionally, the focused world save.

build(save, world=None) returns a plain, JSON-serialisable dict; to_text() turns it into the
lines the Character tab shows and copies, and ``dwsave <save> summary`` prints. Nothing here
writes to either save, and nothing is guessed: a section the save does not have is left out,
and a part that could not be read is left out and named in "notes" (never with a full path).

Every value comes from an existing module, so the summary agrees with the tabs:
  * skills:     SaveFile.skills() (level from the bundled XP table)
  * main quest: questline.current_checkpoint / active_quest / quest_state (as the Main Quest tab)
  * map:        map.fog_bitmap / area_state / urn_rows / burrow_rows with data/map_points.json
  * world:      WorldFile.defeated_bosses() and lodestones.list_lodestones() / summary()
  * the rest:   plain list lengths in GameProgress (unlocks, journal, inventory slots)
Playtime is shown only if the save has Character.Playtime_sim / Playtime_wall.
"""

import math
import os

from . import lodestones as dw_lodestones
from . import map as dw_map
from . import questline as dw_questline

UNLOCK_LISTS = (("recipes", "RecipesUnlocked"), ("buildings", "BuildingsUnlocked"),
                ("spells", "SpellsUnlocked"))
FOOTER = "Read-only: making this summary changes nothing in the saves."
MAP_DATA_NOTE = ("Map: the bundled map data (map_points.json) is missing or could not be read, so "
                 "region totals come from the built-in table and Sanguine Urn and kebbit burrow "
                 "totals are unknown.")


def _num(v):
    """int or float for JSON (the save keeps its own number subclasses); None if v is not a
    finite number."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, int):
        return int(v)
    if not math.isfinite(v):
        return None
    return int(v) if float(v).is_integer() else float(v)


def describe_error(e):
    """Short, path-free description of an exception: its type, plus the base name of the
    file it names, if any. Messages can hold full paths (with the Windows user name), so the
    message itself is never shown."""
    name = type(e).__name__
    fn = getattr(e, "filename", None)
    if isinstance(fn, str) and fn:
        return "%s, %s" % (name, os.path.basename(fn))
    return name


def _part(notes, label, fn):
    """fn(), or None plus a note when the save holds something unexpected, so one odd field
    never stops the rest of the summary."""
    try:
        return fn()
    except Exception as e:
        notes.append("%s could not be read (%s)." % (label, describe_error(e)))
        return None


def load_questline():
    """(questline data, None), or (None, note) when the bundled file cannot be loaded."""
    try:
        return dw_questline.load(), None
    except Exception as e:  # missing or broken data file
        return None, "Main quest: quest data could not be loaded (%s)." % describe_error(e)


def _slot_items(section):
    """Item entries (with ItemData) in an inventory container, read without creating it."""
    if not isinstance(section, dict):
        return None
    return [it for k, it in section.items() if k.isdigit() and isinstance(it, dict) and "ItemData" in it]


def _identity(root):
    meta = root.get("meta_data") if isinstance(root.get("meta_data"), dict) else {}
    name, hc = meta.get("char_name"), root.get("Hardcore")
    if hc is not None and not isinstance(hc, dict):
        raise TypeError("Hardcore is not an object")
    return {"name": name if isinstance(name, str) else None, "save_version": _num(root.get("Version")),
            "hardcore": bool(hc.get("IsHardcore")) if hc else False}


def _playtime(prog):
    ch = prog.get("Character") if isinstance(prog.get("Character"), dict) else {}
    out = {}
    for key, src in (("in_game_seconds", "Playtime_sim"), ("wall_clock_seconds", "Playtime_wall")):
        v = _num(ch.get(src))
        if v is not None and v >= 0:    # negative, NaN or infinite: unknown, so left out
            out[key] = v
    return out or None


def _skills(save, prog):
    sk = prog.get("Skills")
    if not (isinstance(sk, dict) and isinstance(sk.get("Skills"), list)):
        return None
    rows = [{"name": str(n), "level": lvl, "xp": _num(xp) or 0} for n, xp, lvl in save.skills()]
    return {"count": len(rows), "total_level": sum(r["level"] for r in rows),
            "total_xp": sum(r["xp"] for r in rows),
            "levels": sorted(rows, key=lambda r: r["name"].lower())}


def _quest(save, prog, data):
    if data is None or not isinstance(prog.get("QuestProgress"), dict):
        return None      # questline helpers would create the key; leave the save alone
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


def _regions(prog, save, map_data):
    v = prog["RevealedFog"].get("RevealedRegionsBitmap", 0)
    if isinstance(v, bool) or not isinstance(v, int):
        raise TypeError("RevealedRegionsBitmap is not an integer")
    n = total = 0
    for a in map_data["areas"]:
        got, of = dw_map.area_state(save, a)
        n, total = n + got, total + of
    return {"regions_revealed": n, "regions_total": total}


def _urns(save, map_data):
    rows = [r for r in dw_map.urn_rows(save, map_data) if r["unlocked"]]
    return {"urns_used": sum(1 for r in rows if r["known"]),
            "urns_total": len(map_data["shrines"]) or None,     # None: no map data to count from
            "urns_not_in_map_data": sum(1 for r in rows if not r["known"])}


def _burrows(save, map_data):
    rows = dw_map.burrow_rows(save, map_data)
    return {"burrows_found": sum(1 for r in rows if r["in_found"] and r["known"]),
            "burrows_activated": sum(1 for r in rows if r["in_activated"] and r["known"]),
            "burrows_total": len(map_data["kebbit_burrows"]) or None,
            "burrows_not_in_map_data": sum(1 for r in rows if not r["known"]
                                           and (r["in_found"] or r["in_activated"]))}


def _map(save, prog, map_data, notes):
    out = {}
    if isinstance(prog.get("RevealedFog"), dict):
        out.update(_part(notes, "Map regions", lambda: _regions(prog, save, map_data)) or {})
    p = prog.get("Progress")
    if isinstance(p, dict):
        if isinstance(p.get(dw_map.SHRINES), list):
            out.update(_part(notes, "Sanguine Urns", lambda: _urns(save, map_data)) or {})
        if isinstance(p.get(dw_map.FOUND), list) or isinstance(p.get(dw_map.ACTIVATED), list):
            out.update(_part(notes, "Kebbit burrows", lambda: _burrows(save, map_data)) or {})
    return out or None


def _unlocks(prog):
    p = prog.get("Progress") if isinstance(prog.get("Progress"), dict) else {}
    return {k: len(p[src]) for k, src in UNLOCK_LISTS if isinstance(p.get(src), list)} or None


def _journal(prog):
    j = prog.get("Journal")
    if isinstance(j, dict) and isinstance(j.get("UnlockedEntries"), list):
        return len(j["UnlockedEntries"])
    return None


def _inventory(prog):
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
    return inv or None


def world_part(world):
    """The "world" section of a summary for an open spud.WorldFile (read-only).

    Separate from build() so a caller can keep it while only the character changes:
    listing lodestones walks every object in the world. The name falls back to the file's
    base name, as in the toolbar; the path itself is never included."""
    notes = []
    out = {"name": None, "notes": notes}
    try:
        name = world.world_name()
        out["name"] = name if isinstance(name, str) and name else None
    except Exception:
        pass
    path = getattr(world, "path", None)
    if out["name"] is None and isinstance(path, str) and path:
        out["name"] = os.path.splitext(os.path.basename(path))[0] or None
    try:
        out["bosses_defeated"] = [str(b) for b in world.defeated_bosses()]
    except Exception as e:  # no WorldProgressManager, or an unreadable property
        notes.append("World: defeated bosses could not be read (%s)." % describe_error(e))
    try:
        s = dw_lodestones.summary(dw_lodestones.list_lodestones(world))
        out["lodestones"] = {"fixed_active": s["world_registered"], "fixed_total": s["world_total"],
                             "built": s["built"]}
    except Exception as e:
        notes.append("World: lodestones could not be read (%s)." % describe_error(e))
    return out


def build(save, world=None, questline_data=None, map_data=None, world_summary=None):
    """Summary dict of an open SaveFile and, if given, an open spud.WorldFile. Read-only.

    Never raises for odd save contents: a part that cannot be read is left out and named
    in "notes". questline_data / map_data: the bundled data, already loaded (loaded here
    when None). world_summary: a world_part() result to use instead of reading `world` again."""
    notes = []
    root = save.root if isinstance(save.root, dict) else {}
    out = {"character": _part(notes, "Character", lambda: _identity(root))}
    if out["character"] is None:     # odd Hardcore field: keep the plain facts, hardcore unknown
        meta = root.get("meta_data") if isinstance(root.get("meta_data"), dict) else {}
        name = meta.get("char_name")
        out["character"] = {"name": name if isinstance(name, str) else None,
                            "save_version": _num(root.get("Version")), "hardcore": None}
    prog = root.get("GameProgress")
    if not isinstance(prog, dict):
        notes.append("The save has no GameProgress, so there is nothing else to summarise.")
        prog = None
    if prog is not None:
        if questline_data is None:
            questline_data, note = load_questline()
            if note:
                notes.append(note)
        if map_data is None:
            map_data = dw_map.load_map_data()
        if map_data.get("warnings"):
            notes.append(MAP_DATA_NOTE)
        parts = (("playtime", "Playtime", lambda: _playtime(prog)),
                 ("skills", "Skills", lambda: _skills(save, prog)),
                 ("main_quest", "Main quest", lambda: _quest(save, prog, questline_data)),
                 ("map", "Map", lambda: _map(save, prog, map_data, notes)),
                 ("unlocks", "Unlocks", lambda: _unlocks(prog)),
                 ("journal_entries", "Journal", lambda: _journal(prog)),
                 ("inventory", "Inventory", lambda: _inventory(prog)))
        for key, label, fn in parts:
            v = _part(notes, label, fn)
            if v is not None:
                out[key] = v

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


def _of(v):
    return "?" if v is None else str(v)


def to_text(s):
    """Plain-text lines of a build() result, for the GUI, the clipboard and the CLI."""
    c = s.get("character", {})
    lines = ["Run summary: %s%s" % (c.get("name") or "(unnamed character)",
                                    " (hardcore)" if c.get("hardcore")
                                    else " (hardcore: unknown)" if c.get("hardcore") is None else "")]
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
            lines.append("Sanguine Urns used: %d/%s%s" % (
                m["urns_used"], _of(m["urns_total"]),
                " (+%d not in the map data)" % m["urns_not_in_map_data"] if m["urns_not_in_map_data"] else ""))
        if "burrows_found" in m:
            lines.append("Kebbit burrows: %d/%s found, %d/%s activated%s" % (
                m["burrows_found"], _of(m["burrows_total"]), m["burrows_activated"],
                _of(m["burrows_total"]),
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
