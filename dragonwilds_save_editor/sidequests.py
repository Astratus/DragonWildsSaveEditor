"""Revert-only checkpoints for a few side quests (data/side_quests.json).

Same model as the main questline (questline.py), whose helpers this reuses, but per quest:
  * Each listed side quest has its own short ordered list of checkpoints, starting with the
    game's own "not started" form. Side quests are independent of each other and of the
    main questline.
  * Only REVERTS: the target must be behind the quest's current position. A completed quest
    is past every checkpoint; an in-progress quest at an unmapped point can only go back to
    "not started".
  * Applying a checkpoint replaces that one quest record with the checkpoint's exact values
    and sets or removes the quest's own map markers. Nothing else changes: no main-quest
    record, no other side quest, no tracked main quest, no items, no world save.
  * Refused when another quest depends on this one (its `dependents` are not all not started),
    when reverting a tracked quest to not started, and for any quest ID that belongs to the
    main questline (check_independent).
  * Confidence gating and the acknowledgement rule are the main questline's (min_confidence,
    needs_ack). The GUI snapshots all character AND world saves before writing.
"""

import json

from . import paths
from . import questline as L
from .questline import QuestlineError

DATA_PATH = paths.resource_path("data", "side_quests.json")

needs_ack = L.needs_ack
inference_text = L.inference_text


def load(path=DATA_PATH, main=None):
    """Load the side-quest data and mark checkpoints enabled by confidence. If `main` (the
    loaded main questline) is given, also check that no side quest overlaps it."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    for q in data["quests"]:
        for c in q["checkpoints"]:
            if c.get("quest_id", q["quest_id"]) != q["quest_id"]:
                raise QuestlineError("Checkpoint %s belongs to another quest." % c["id"])
            c["quest_id"] = q["quest_id"]
        L.mark_enabled(q["checkpoints"], data.get("min_confidence", "very high"))
    if main is not None:
        check_independent(data, main)
    return data


def main_record_ids(main):
    """Every quest-record ID the main questline reads or writes."""
    ids = set(main["main_quest_order"])
    for rel in main.get("related_quest_ids", {}).values():
        ids.update(rel)
    for c in main["checkpoints"]:
        ids.add(c["quest_id"])
        ids.update((c.get("related_records") or {}).keys())
    return ids


def main_location_ids(main):
    return {loc for c in main["checkpoints"] for loc in c.get("locations", {})}


def check_independent(data, main):
    """Raise QuestlineError if a side quest is (or touches) part of the main questline."""
    ids, locs = main_record_ids(main), main_location_ids(main)
    for q in data["quests"]:
        if q["quest_id"] in ids:
            raise QuestlineError("%s is part of the main questline." % q["name"])
        for c in q["checkpoints"]:
            shared = set(c.get("locations", {})) & locs
            if shared:
                raise QuestlineError("%s touches main-quest map markers: %s" % (c["id"], ", ".join(sorted(shared))))


def quest(data, qid):
    for q in data["quests"]:
        if q["quest_id"] == qid:
            return q
    raise KeyError(qid)


def checkpoint(data, cid):
    for q in data["quests"]:
        for c in q["checkpoints"]:
            if c["id"] == cid:
                return q, c
    raise KeyError(cid)


def current_checkpoint(save, q):
    """The checkpoint this quest's record sits on exactly, or None. A missing record counts as
    the not-started checkpoint (the game reads it as not started)."""
    rec = L.find_quest(save, q["quest_id"])
    for c in q["checkpoints"]:
        if rec is None:
            if c["state"] == 0:
                return c
        elif L.matches(save, c) and L._vars(rec, "QuestBools") == L._wanted_bools(c):
            return c
    return None


def position_text(save, q):
    state = L.quest_state(save, q["quest_id"])
    cur = current_checkpoint(save, q)
    if cur is not None:
        return cur["label"]
    return {2: "complete", 1: "in progress (between checkpoints)"}.get(state, "not started")


def is_behind(save, q, cp):
    """True if cp is strictly behind the quest's current position."""
    state = L.quest_state(save, q["quest_id"])
    if state == 2:
        return True                      # complete: every checkpoint is behind
    cur = current_checkpoint(save, q)
    if cur is None:
        return state == 1 and cp["state"] == 0   # unmapped mid-quest: only "not started" is safe
    ids = [c["id"] for c in q["checkpoints"]]
    return ids.index(cp["id"]) < ids.index(cur["id"])


def dependency_problem(save, data, q, cp):
    """Why this revert must be refused, or None."""
    names = {x["quest_id"]: x["name"] for x in data["quests"]}
    for dep in q.get("dependents", []):
        did = dep["quest_id"] if isinstance(dep, dict) else dep
        if L.quest_state(save, did) != 0:
            name = dep.get("name", did) if isinstance(dep, dict) else names.get(did, did)
            return "%s depends on %s and has been started, so this quest cannot be reverted." % (name, q["name"])
    if cp["state"] == 0 and L._qp(save).get("QuestTracked") == q["quest_id"]:
        return ("%s is the tracked quest in your quest log. Track a different quest in game first, then revert."
                % q["name"])
    return None


def status(save, data, q, cp):
    """'current' | 'available' | 'ahead' | 'disabled' (+ reason)."""
    cur = current_checkpoint(save, q)
    if cur is not None and cur["id"] == cp["id"]:
        return "current", "The quest is at this checkpoint."
    if not cp.get("enabled"):
        return "disabled", cp.get("disabled_reason", "Not enabled.")
    if is_behind(save, q, cp):
        problem = dependency_problem(save, data, q, cp)
        if problem:
            return "disabled", problem
        return "available", "Revert available."
    if cp["state"] == 0 and L.quest_state(save, q["quest_id"]) == 0:
        # state 0 but with leftover values: not a checkpoint, and there is nothing to go back to
        return "disabled", "The quest is already not started; there is nothing to revert."
    return "ahead", "Ahead of the quest. Play forward in game; the editor only reverts."


def plan(save, q, cp):
    """Human-readable change lines for applying cp."""
    return L.record_plan(save, cp, q["name"]) + L.location_plan(save, cp.get("locations", {}))


def apply(save, data, q, cp, acknowledged=False, main=None):
    """Apply side-quest checkpoint cp to the character save in memory. Returns the plan lines.
    Touches only q's own quest record and its own map markers."""
    if main is not None:
        check_independent(data, main)
    if cp["quest_id"] != q["quest_id"] or cp not in q["checkpoints"]:
        raise QuestlineError("Checkpoint %s does not belong to %s." % (cp["id"], q["name"]))
    if not cp.get("enabled"):
        raise QuestlineError(cp.get("disabled_reason", "Checkpoint is not enabled."))
    if needs_ack(cp) and not acknowledged:
        raise QuestlineError("This checkpoint is %s confidence and must be acknowledged first: %s"
                             % (cp.get("confidence"), inference_text(cp)))
    if not is_behind(save, q, cp):
        raise QuestlineError("Only reverts are allowed: this checkpoint is not behind the quest.")
    problem = dependency_problem(save, data, q, cp)
    if problem:
        raise QuestlineError(problem)
    lines = plan(save, q, cp)
    L.write_record(save, cp)
    L.set_locations(save, cp.get("locations", {}))
    return lines
