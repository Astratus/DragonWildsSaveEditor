"""containers: chest and storage-container inventories in a world save (EXPERIMENTAL).

Stdlib only. Works on a parsed ``spud.WorldFile`` in memory; nothing is written until the
caller saves the world (``WorldFile.save()``: game check, snapshot, backup, verify).

Format (worked out from real world saves, see docs/research/containers.md)
--------------------------------------------------------------------------
* A container's items are a JSON document stored as a SPUD String property named
  ``JsonInventory`` inside an inventory component of the object:
    - ``BP_Components_WorldItemInventory/JsonInventory``: chests, crates and the personal
      chest that players build (spawned SPWN objects in L_World);
    - ``InventoryComponent/JsonInventory``: placed loot and buried chests in the world cells
      (NOBJ objects; they also carry ``ChestState``, ``ChestType``, respawn fields);
    - crafting stations keep the same inventory under several properties at once
      (``ResourcesInventory`` and ``ProcessingStation/Resources``, plus a copy inside
      ``ProcessingStation/CustomSaveData``). They are listed read-only.
* The JSON uses exactly the character save's item model and formatting (tabs, CRLF, no
  trailing newline, ``%.17g`` floats): ``{"Version": 86, "<slot>": {item}, ...,
  "MaxSlotIndex": n[, "AllowAdds": false]}``. Slot keys are ascending; ``MaxSlotIndex`` is
  always the highest occupied slot (-1 when empty); loot chests add ``"AllowAdds": false``
  after it. Items: ``GUID, ItemData, Count | Durability [, NumUpgradesApplied],
  AddedToInventoryTimestamp``, Count omitted when 1.

Only the ``JsonInventory`` string of the chosen container is ever replaced. Ownership,
lock and permission fields (``PROTECTED_FIELDS``) and every other property are left
byte-identical.
"""

from __future__ import annotations

import argparse
import sys

from . import paths
from . import save as dw_save
from . import spud

__all__ = ["Container", "ContainerError", "list_containers", "find_container",
           "PROTECTED_FIELDS", "STORAGE_PATHS", "KNOWN_MIN_SLOTS"]

INVENTORY_PROP = "JsonInventory"

# Inventory property path -> container kind. Objects with exactly one of these (and no
# other inventory or CustomSaveData) are editable.
STORAGE_PATHS = {
    "BP_Components_WorldItemInventory/JsonInventory": "built",
    "InventoryComponent/JsonInventory": "loot",
}
KIND_LABELS = {"built": "Built storage", "loot": "Loot chest", "station": "Station", "other": "Other"}

# Fields that decide who owns, may open or may rename a container, plus the loot-chest
# state the game manages itself. This module never writes them (it only ever replaces the
# JsonInventory string); they are listed so the documentation and the tests can check it.
PROTECTED_FIELDS = (
    "OwnershipComponent/OwningPlayerId",              # account ID of the builder
    "OwnershipComponent/OwningCharacterGuid/InnerGuid",
    "OwnershipComponent/bIsPrivatelyOwned",           # the lock
    "OwnerCharacterGuid/InnerGuid",                   # personal chest owner
    "OwnerAccountGuidStr",
    "OwnerCharacterDisplayName",
    "NameSetterStr",                                  # who set the custom name
    "CustomName",
    "LinkedInventoryComponent/bIsLinkable",
    "ChestState", "ChestType", "RespawnTimerInGameTimeStartTicks", "bRespawnDisabled",
)

# The JSON keys that follow the slot keys, in the game's order.
TAIL_KEYS = ("MaxSlotIndex", "AllowAdds")
# Every non-slot key seen in real inventories. A container with any other key is read-only.
KNOWN_KEYS = ("Version",) + TAIL_KEYS

# Objects whose inventory is part of a quest mechanism: listed read-only.
READ_ONLY_CLASSES = {
    "BP_BuriedLever_DR_C": "a quest lever (its inventory is part of the quest mechanism)",
}

# Lower bounds for the slot count of built storage, from the highest slot index seen in
# real saves (the real capacity may be larger; it is not stored in the save). At runtime
# the bound is raised to the highest slot used by any container of the same class in the
# focused world. Slots at or above the bound are never filled.
KNOWN_MIN_SLOTS = {
    "BP_BaseBuilding_Chest_Small_C": 32,
    "BP_BaseBuilding_Chest_C": 47,
    "BP_BaseBuilding_Chest_Iron_C": 64,
    "BP_BaseBuilding_Crate_C": 9,
}

FRIENDLY_NAMES = {
    "BP_BaseBuilding_Chest_Small_C": "Small chest",
    "BP_BaseBuilding_Chest_C": "Chest",
    "BP_BaseBuilding_Chest_Iron_C": "Iron chest",
    "BP_BaseBuilding_Crate_C": "Crate",
    "BP_BaseBuilding_PersonalChest_C": "Personal chest",
}


class ContainerError(ValueError):
    """A container edit was refused (read-only container, full, bad slot, ...)."""


def _friendly(short_class):
    if short_class in FRIENDLY_NAMES:
        return FRIENDLY_NAMES[short_class]
    name = short_class
    if name.startswith("BP_"):
        name = name[3:]
    if name.endswith("_C"):
        name = name[:-2]
    return name.replace("_", " ")


def _is_slot(key):
    return key.isdigit()


class Container:
    """One inventory (one JsonInventory property) of one world object."""

    def __init__(self, world, obj, prop, kind, class_slots=0):
        self.world = world
        self.obj = obj
        self.path = prop.path
        self.kind = kind
        self.read_only_reason = None
        self._class_slots = class_slots
        self.data = None
        self.nl = "\r\n"
        text = prop.value
        self.text = text if isinstance(text, str) else None
        self._parse(prop)
        if self.read_only_reason is None and obj.short_class in READ_ONLY_CLASSES:
            self.read_only_reason = READ_ONLY_CLASSES[obj.short_class]
        if self.read_only_reason is None and kind not in ("built", "loot"):
            self.read_only_reason = ("a crafting station keeps this inventory in several places at "
                                     "once" if kind == "station" else "not a known storage container")

    def _parse(self, prop):
        text = self.text
        if not text:
            self.read_only_reason = "no inventory JSON"
            return
        try:
            data = dw_save.ue_loads(text)
        except ValueError as e:
            self.read_only_reason = "inventory JSON does not parse (%s)" % e
            return
        if not isinstance(data, dict):
            self.read_only_reason = "inventory JSON is not an object"
            return
        self.nl = "\r\n" if "\r\n" in text else "\n"
        self.data = data
        # Refuse to edit anything this writer would not reproduce byte for byte.
        if dw_save.ue_dumps(data, self.nl) != text or spud.encode_fstring(text) != prop.raw:
            self.read_only_reason = "unrecognised JSON formatting"
            return
        msi = data.get("MaxSlotIndex")
        if not isinstance(msi, int) or isinstance(msi, bool):
            self.read_only_reason = "no MaxSlotIndex"
            return
        # Only the keys seen in real saves; anything else could be moved by the reorder.
        extra = [k for k in data if not _is_slot(k) and k not in KNOWN_KEYS]
        if extra or "Version" not in data or ("AllowAdds" in data and not isinstance(data["AllowAdds"], bool)):
            self.read_only_reason = "unknown inventory keys (%s)" % ", ".join(extra or ["Version/AllowAdds"])
            return
        for k, v in data.items():
            if _is_slot(k) and not (isinstance(v, dict) and isinstance(v.get("ItemData"), str)):
                self.read_only_reason = "slot %s is not a plain item" % k
                return

    # ---- identity / display --------------------------------------------------------
    @property
    def key(self):
        return "%s|%s" % (self.obj.key, self.path)

    @property
    def class_name(self):
        return self.obj.class_name

    @property
    def short_class(self):
        return self.obj.short_class

    @property
    def level(self):
        return self.obj.level.name

    @property
    def location(self):
        return self.obj.location

    @property
    def inventory_name(self):
        """The inventory component's path (e.g. 'InventoryComponent')."""
        return self.path[:-len("/" + INVENTORY_PROP)] if self.path.endswith("/" + INVENTORY_PROP) else self.path

    @property
    def label(self):
        name = _friendly(self.short_class)
        if self.kind == "station":
            name += " (%s)" % self.inventory_name
        return name

    @property
    def editable(self):
        return self.read_only_reason is None

    @property
    def allow_adds(self):
        """The JSON's AllowAdds flag (False on loot chests), or None when absent."""
        return None if self.data is None else self.data.get("AllowAdds")

    # ---- contents -------------------------------------------------------------------
    def slots(self):
        """[(slot, item dict)] in slot order."""
        if self.data is None:
            return []
        return sorted(((int(k), v) for k, v in self.data.items() if _is_slot(k) and isinstance(v, dict)),
                      key=lambda kv: kv[0])

    def entry(self, slot):
        it = self.data.get(str(slot)) if self.data is not None else None
        if not isinstance(it, dict):
            raise KeyError("slot %s is empty" % slot)
        return it

    @property
    def item_count(self):
        return len(self.slots())

    @property
    def max_slot_index(self):
        msi = self.data.get("MaxSlotIndex") if self.data is not None else None
        return msi if isinstance(msi, int) else -1

    @property
    def capacity(self):
        """Known lower bound for the number of slots (the real capacity is not in the save)."""
        used = max([s for s, _ in self.slots()], default=-1) + 1
        return max(KNOWN_MIN_SLOTS.get(self.short_class, 0), self._class_slots, used,
                   self.max_slot_index + 1)

    def free_slots(self):
        used = {s for s, _ in self.slots()}
        return [s for s in range(self.capacity) if s not in used]

    def text_matches(self, text, game=None):
        """Case-insensitive search over label, class, level and the item names/IDs inside."""
        t = text.lower()
        hay = [self.label, self.class_name, self.level]
        for _, it in self.slots():
            hay.append(it.get("ItemData", ""))
            if game is not None:
                hay.append(game.item_name(it.get("ItemData", "")))
        return any(t in h.lower() for h in hay)

    # ---- edits (in memory; each one replaces this container's JsonInventory) ---------
    def _require_editable(self):
        if not self.editable:
            raise ContainerError("%s is read-only: %s." % (self.label, self.read_only_reason))

    def set_count(self, slot, n, game, allow_overstack=False):
        """Change a stack count (capped at the item's max_stack unless allow_overstack)."""
        self._require_editable()
        it = self.entry(slot)
        dw_save.set_item_count(it, int(n), game.items_by_id.get(it.get("ItemData")), allow_overstack)
        self._commit()
        return it

    def repair(self, game, slots=None):
        """Set gear to full durability. Returns [(slot, item name, old, new)]."""
        self._require_editable()
        fixed = []
        for slot, it in self.slots():
            if slots is not None and slot not in slots:
                continue
            hit = dw_save.repair_entry(it, game.items_by_id)
            if hit:
                fixed.append((slot, game.item_name(it["ItemData"]), hit[0], hit[1]))
        if fixed:
            self._commit()
        return fixed

    def remove(self, slot):
        """Delete the item in a slot. Returns the removed entry."""
        self._require_editable()
        it = self.entry(slot)
        del self.data[str(slot)]
        self._commit()
        return it

    def add_item(self, game, query, count=None, slot=None, allow_overstack=False):
        """Add a catalog item (name or ID) to the first free slot (or `slot`), within the
        known capacity. Gear is added at full durability. Returns (slot, catalog item)."""
        self._require_editable()
        item = game.resolve_item(query)
        if count is not None and not item.get("max_durability"):
            dw_save.check_stack(item, int(count), allow_overstack)
        free = self.free_slots()
        if slot is None:
            if not free:
                raise ContainerError("%s has no free slot within the %d slots known to exist."
                                     % (self.label, self.capacity))
            slot = free[0]
        else:
            slot = int(slot)
            if str(slot) in self.data:
                raise ContainerError("slot %d is occupied (%s)" % (slot, game.item_name(self.data[str(slot)]["ItemData"])))
            if not 0 <= slot < self.capacity:
                raise ContainerError("slot %d is outside the %d slots known to exist in %s."
                                     % (slot, self.capacity, self.label))
        ts = dw_save.newest_timestamp(it for _, it in self.slots())
        entry = dw_save.new_item_entry(item, count, ts if ts is not None else dw_save.now_ticks())
        self.data[str(slot)] = entry
        self._commit()
        return slot, item

    def _commit(self):
        """Re-serialize in the game's layout and replace the JsonInventory string in the world."""
        used = [s for s, _ in self.slots()]
        if "MaxSlotIndex" in self.data:
            self.data["MaxSlotIndex"] = max(used, default=-1)
        dw_save.reorder_slots(self.data, TAIL_KEYS)
        text = dw_save.ue_dumps(self.data, self.nl)
        self.world.set_raw_property(self.obj, self.path, spud.encode_fstring(text))
        self.text = text
        return text


def _inventory_props(obj):
    return [p for p in obj.properties()
            if p.type == 30 and (p.name == INVENTORY_PROP or p.path.endswith("/" + INVENTORY_PROP))]


def _kind(obj, prop, inv_props):
    if len(inv_props) > 1 or any(p.name == "CustomSaveData" for p in obj.properties()):
        return "station"
    return STORAGE_PATHS.get(prop.path, "other")


def list_containers(world):
    """Every inventory in the world (one Container per JsonInventory property), in file order."""
    found = []
    for o in world.all_objects():
        invs = _inventory_props(o)
        for p in invs:
            found.append((o, p, _kind(o, p, invs)))
    # Capacity lower bound per class: the highest slot index the game used in this world.
    per_class = {}
    out = []
    for o, p, kind in found:
        c = Container(world, o, p, kind)
        out.append(c)
        used = max([s for s, _ in c.slots()], default=-1) + 1
        per_class[o.class_name] = max(per_class.get(o.class_name, 0), used)
    for c in out:
        c._class_slots = per_class.get(c.class_name, 0)
    return out


def find_container(world, key):
    for c in list_containers(world):
        if c.key == key:
            return c
    return None


def format_location(loc):
    if not loc:
        return ""
    return "%.0f, %.0f, %.0f" % loc


# --------------------------------------------------------------------------
# Read-only CLI: python -m dragonwilds_save_editor.containers "MyWorld.sav" [filter] [--items]
# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="List the chests and containers in a Dragonwilds world save (read only)")
    paths.add_saved_dir_argument(ap)
    ap.add_argument("file")
    ap.add_argument("filter", nargs="?", default="", help="only containers whose name, class, level or items contain this")
    ap.add_argument("--items", action="store_true", help="also list each container's items")
    ap.add_argument("--all", action="store_true", help="include empty containers")
    a = ap.parse_args(argv)
    with paths.saved_dir_override(a.saved_dir):
        return _run_command(a)


def _run_command(a):
    try:
        w = spud.WorldFile(a.file)
    except (spud.FormatError, OSError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    game = dw_save.GameData(require_catalog=False)
    shown = 0
    for c in list_containers(w):
        if not a.all and not c.item_count:
            continue
        if a.filter and not c.text_matches(a.filter, game):
            continue
        shown += 1
        print("%-34s %-13s %3d/%-3d %-24s %s%s" % (
            c.label[:34], KIND_LABELS.get(c.kind, c.kind), c.item_count, c.capacity,
            format_location(c.location), c.level, "" if c.editable else "  [read-only: %s]" % c.read_only_reason))
        if a.items:
            for slot, it in c.slots():
                qty = ("dur %s" % it["Durability"]) if "Durability" in it else "x%s" % it.get("Count", 1)
                print("      %3d  %-40s %-10s %s" % (slot, game.item_name(it.get("ItemData", ""))[:40], qty,
                                                    it.get("ItemData", "")))
    print("%d container(s)" % shown)
    return 0


if __name__ == "__main__":
    sys.exit(main())
