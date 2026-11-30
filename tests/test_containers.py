"""Tests for dragonwilds_save_editor/containers.py (chest / container inventories in world saves)
and the Containers sub-tab of the World tab.

Synthetic tests build a tiny SPUD world in memory (a built small chest with ownership fields,
a loot chest, a crafting station) and always run. Real-world tests run only when
DW_TEST_WORLD names world saves; they work on temporary copies and check that every
container's JSON round-trips and that edits change nothing but the edited JsonInventory.
"""

import contextlib
import glob
import hashlib
import io
import os
import shutil
import struct
import tempfile
import unittest
from unittest import mock

try:
    from . import _helpers as H
except ImportError:  # discovered as a top-level module
    import _helpers as H

from dragonwilds_save_editor import containers as DC  # noqa: E402
from dragonwilds_save_editor import spud as S  # noqa: E402

try:
    from .test_spud import VER, chunk, meta, prop_block, strtab
except ImportError:  # discovered as a top-level module
    from test_spud import VER, chunk, meta, prop_block, strtab

dw_save = H.dw_save
FS = S.encode_fstring
WORLDS = H.test_worlds()

ASH, COWL, ARROW = "2rxJ495rm0GDn4h5OWKiyQ", "-mOez0ZysUa2kkuZQY4s0w", "1-eS15sb9UW_8kRzIMyV6g"
TS = "6.4e+17"   # synthetic FDateTime ticks
NL = "\r\n"


def inv_json(slots, tail=""):
    """Game-format inventory JSON. slots: [(slot, [(key, raw value text)])]."""
    parts = ['\t"Version": 86']
    for s, kv in slots:
        body = (",\r\n").join('\t\t"%s": %s' % (k, v) for k, v in kv)
        parts.append('\t"%d":\r\n\t{\r\n%s\r\n\t}' % (s, body))
    parts.append('\t"MaxSlotIndex": %d' % (max([s for s, _ in slots], default=-1)))
    if tail:
        parts.append(tail)
    return "{\r\n" + ",\r\n".join(parts) + "\r\n}"


def item(guid, item_id, count=None, durability=None, ts=TS):
    kv = [("GUID", '"%s"' % guid), ("ItemData", '"%s"' % item_id)]
    if count is not None:
        kv.append(("Count", str(count)))
    if durability is not None:
        kv.append(("Durability", str(durability)))
    kv.append(("AddedToInventoryTimestamp", ts))
    return kv


CHEST_JSON = inv_json([(0, item("AAAAAAAAAAAAAAAAAAAAAA", ASH, count=20)),
                       (2, item("BBBBBBBBBBBBBBBBBBBBBB", COWL, durability=400)),
                       (3, item("CCCCCCCCCCCCCCCCCCCCCC", ARROW, count=50, ts="1000"))])
LOOT_JSON = inv_json([(0, item("DDDDDDDDDDDDDDDDDDDDDD", ASH, count=5)),
                      (1, item("EEEEEEEEEEEEEEEEEEEEEE", ARROW, count=3))], '\t"AllowAdds": false')
EMPTY_JSON = '{\r\n\t"Version": 86,\r\n\t"MaxSlotIndex": -1\r\n}'
OWNER_GUID = bytes(range(32, 48))


def cora(x, y, z, tail=72):
    tf = struct.pack("<10d", 0.0, 0.0, 0.0, 1.0, x, y, z, 1.0, 1.0, 1.0)
    return chunk(b"CORA", struct.pack("<I", 83 + tail) + b"\x01\x00\x00" + tf + bytes(tail))   # 159 bytes, as in the real saves


def build_container_world(chest_json=CHEST_JSON, loot_json=LOOT_JSON):
    classes = ["/Game/Props/BP_BaseBuilding_Chest_Small.BP_BaseBuilding_Chest_Small_C",
               "/Script/Dominion.OwnershipComponent",
               "/Game/Components/BP_Components_WorldItemInventory.BP_Components_WorldItemInventory_C",
               "/Game/Chests/BP_LootChest_Prefab_Tier2_World.BP_LootChest_Prefab_Tier2_World_C",
               "/Script/Dominion.InventoryComponent",
               "/Game/Stations/BP_Station_Grill.BP_Station_Grill_C",
               "/Script/Dominion.ProcessingStationComponent"]
    props = ["OwnershipComponent", "OwningPlayerId", "bIsPrivatelyOwned", "BP_Components_WorldItemInventory",
             "JsonInventory", "CustomName", "bCanBeDamaged", "InventoryComponent", "ChestState",
             "bRespawnDisabled", "ResourcesInventory", "ProcessingStation", "CustomSaveData", "OwnerGuid"]
    defs = {
        classes[0]: [("OwnershipComponent", None, 40), ("BP_Components_WorldItemInventory", None, 40),
                     ("CustomName", None, 30), ("OwnerGuid", None, 23), ("bCanBeDamaged", None, 0)],
        classes[1]: [("OwningPlayerId", None, 30), ("bIsPrivatelyOwned", None, 0)],
        classes[2]: [("JsonInventory", None, 30)],
        classes[3]: [("InventoryComponent", None, 40), ("ChestState", None, 1), ("bRespawnDisabled", None, 0),
                     ("bCanBeDamaged", None, 0)],
        classes[4]: [("JsonInventory", None, 30)],
        classes[5]: [("ResourcesInventory", None, 40), ("ProcessingStation", None, 40), ("bCanBeDamaged", None, 0)],
        classes[6]: [("JsonInventory", None, 30), ("CustomSaveData", None, 30)],
    }
    m = meta(classes, props, defs)
    own = struct.pack("<I", 1) + prop_block([FS("EOS:example-account"), b"\x01"])
    inv = struct.pack("<I", 2) + prop_block([FS(chest_json)])
    spawn_hdr = struct.pack("<I", 0) + bytes(range(16)) + bytes(48) + b"\x01" + VER + struct.pack("<II", 1, 7)
    chest = chunk(b"SPWN", spawn_hdr + cora(1000.5, 2000.25, -300.0) +
                  chunk(b"PROP", prop_block([own, inv, FS("Test chest"), OWNER_GUID, b"\x01"])) +
                  chunk(b"CUST", b"\x04\x00\x00\x00CUST"))
    st_inv = struct.pack("<I", 4) + prop_block([FS(EMPTY_JSON)])
    st_proc = struct.pack("<I", 6) + prop_block([FS(EMPTY_JSON), FS('{\r\n\t"Version": 86\r\n}')])
    station = chunk(b"SPWN", struct.pack("<I", 5) + bytes(range(16, 32)) + bytes(48) + b"\x01" + VER +
                    struct.pack("<II", 1, 7) + cora(1.0, 2.0, 3.0) +
                    chunk(b"PROP", prop_block([st_inv, st_proc, b"\x01"])))
    levl = chunk(b"LEVL", FS("L_World") + VER + m + chunk(b"LATS", b"") +
                 chunk(b"SATS", chest + station) + chunk(b"DATS", b""))
    # a world cell with a loot chest
    m2 = meta(classes, props, defs)
    lcomp = struct.pack("<I", 4) + prop_block([FS(loot_json)])
    loot = chunk(b"NOBJ", struct.pack("<I", 3) + FS("BP_LootChest_UAID_1") + b"\0\0\0\0" + VER +
                 cora(5000.0, 6000.0, -400.0) +
                 chunk(b"PROP", prop_block([lcomp, struct.pack("<H", 0), b"\x00", b"\x01"])))
    cell = chunk(b"LEVL", FS("RSACell12800_X1_Y1") + VER + m2 + chunk(b"LATS", loot) +
                 chunk(b"SATS", b"") + chunk(b"DATS", b""))
    info = chunk(b"INFO", b"\x08\x00" + VER + b"\0\0\0\0\xff\0\0\0\0" + FS("2026-01-01T00:00:00.000Z") +
                 chunk(b"CINF", strtab(["WorldName"]) + prop_block([FS("Chests")])))
    return chunk(b"SAVE", info + chunk(b"LVLS", levl + cell))


def _by_class(world):
    return {c.short_class: c for c in DC.list_containers(world) if c.kind != "station"}


def _other_props(world, obj_key, skip_path):
    o = world.object_by_key(obj_key)
    return {p.path: p.raw for p in o.properties() if p.path != skip_path and p.type != 40}


class SharedItemHelperTests(unittest.TestCase):
    def test_reorder_slots_tail(self):
        d = {"Version": 86, "MaxSlotIndex": 1, "AllowAdds": False, "1": {}, "0": {}}
        dw_save.reorder_slots(d, ("MaxSlotIndex", "AllowAdds"))
        self.assertEqual(list(d), ["Version", "0", "1", "MaxSlotIndex", "AllowAdds"])
        d = {"MaxSlotIndex": 1, "X": 1, "1": {}}
        dw_save.reorder_slots(d)     # character default: unchanged behaviour
        self.assertEqual(list(d), ["X", "1", "MaxSlotIndex"])

    def test_entry_helpers(self):
        game = H.game_data()
        e = dw_save.new_item_entry(game.items_by_id[ASH], 1, 5.0)
        self.assertEqual(list(e), ["GUID", "ItemData", "AddedToInventoryTimestamp"])
        dw_save.set_item_count(e, 7, game.items_by_id[ASH])
        self.assertEqual(list(e), ["GUID", "ItemData", "Count", "AddedToInventoryTimestamp"])
        with self.assertRaises(ValueError):
            dw_save.set_item_count(e, 100, game.items_by_id[ASH])
        dw_save.set_item_count(e, 1)
        self.assertNotIn("Count", e)
        g = dw_save.new_item_entry(game.items_by_id[COWL], None, 5.0)
        self.assertEqual(g["Durability"], 1000)
        g["Durability"] = 3
        self.assertEqual(dw_save.repair_entry(g, game.items_by_id), (3, 1000))
        self.assertIsNone(dw_save.repair_entry(g, game.items_by_id))


class ContainerTests(unittest.TestCase):
    def setUp(self):
        self.raw = build_container_world()
        self.w = S.WorldFile.from_bytes(self.raw)
        self.game = H.game_data()

    def test_listing(self):
        cs = DC.list_containers(self.w)
        self.assertEqual(len(cs), 4)           # chest, 2 station inventories, loot chest
        self.assertEqual(self.w.to_bytes(), self.raw)
        self.assertEqual(self.w.to_bytes(rebuild=True), self.raw)
        by = _by_class(self.w)
        chest, loot = by["BP_BaseBuilding_Chest_Small_C"], by["BP_LootChest_Prefab_Tier2_World_C"]
        self.assertEqual((chest.kind, chest.label, chest.editable), ("built", "Small chest", True))
        self.assertEqual(chest.path, "BP_Components_WorldItemInventory/JsonInventory")
        self.assertEqual(chest.location, (1000.5, 2000.25, -300.0))
        self.assertEqual(chest.capacity, 32)
        self.assertEqual([s for s, _ in chest.slots()], [0, 2, 3])
        self.assertIsNone(chest.allow_adds)
        self.assertEqual((loot.kind, loot.level, loot.allow_adds, loot.capacity), ("loot", "RSACell12800_X1_Y1", False, 2))
        stations = [c for c in DC.list_containers(self.w) if c.kind == "station"]
        self.assertEqual(len(stations), 2)
        self.assertTrue(all(not c.editable for c in stations))
        with self.assertRaises(DC.ContainerError):
            stations[0].add_item(self.game, ASH)
        self.assertTrue(chest.text_matches("ash logs", self.game))
        self.assertFalse(chest.text_matches("nature rune", self.game))
        self.assertFalse(self.w.dirty)

    def test_set_count_capped(self):
        chest = _by_class(self.w)["BP_BaseBuilding_Chest_Small_C"]
        with self.assertRaises(ValueError):
            chest.set_count(0, 100, self.game)        # Ash Logs stack to 99
        self.assertFalse(self.w.dirty)
        with self.assertRaises(ValueError):
            chest.set_count(2, 5, self.game)          # gear uses durability
        chest.set_count(0, 99, self.game)
        self.assertTrue(self.w.dirty)
        self.assertEqual(chest.text, CHEST_JSON.replace('"Count": 20', '"Count": 99'))
        chest.set_count(3, 1, self.game)              # Count is dropped at 1
        self.assertNotIn('"Count": 50', chest.text)
        self.assertIn('"ItemData": "%s",\r\n\t\t"AddedToInventoryTimestamp": 1000' % ARROW, chest.text)

    def test_repair_and_remove(self):
        chest = _by_class(self.w)["BP_BaseBuilding_Chest_Small_C"]
        self.assertEqual(chest.repair(self.game), [(2, "Leather Cowl", 400, 1000)])
        self.assertEqual(chest.text, CHEST_JSON.replace('"Durability": 400', '"Durability": 1000'))
        self.assertEqual(chest.repair(self.game), [])
        chest.remove(3)
        self.assertEqual(chest.data["MaxSlotIndex"], 2)
        loot = _by_class(self.w)["BP_LootChest_Prefab_Tier2_World_C"]
        loot.remove(0)
        loot.remove(1)
        self.assertEqual(loot.text, '{\r\n\t"Version": 86,\r\n\t"MaxSlotIndex": -1,\r\n\t"AllowAdds": false\r\n}')

    def test_add_matches_game_format(self):
        chest = _by_class(self.w)["BP_BaseBuilding_Chest_Small_C"]
        with mock.patch.object(dw_save, "new_item_guid", side_effect=["NEW1NEW1NEW1NEW1NEW1NE", "NEW2NEW2NEW2NEW2NEW2NE"]):
            slot, it = chest.add_item(self.game, ASH, count=12)    # fills the gap at slot 1
            self.assertEqual((slot, it["name"]), (1, "Ash Logs"))
            slot2, _ = chest.add_item(self.game, COWL, count=5)    # gear: count ignored, full durability
            self.assertEqual(slot2, 4)
        want = inv_json([(0, item("AAAAAAAAAAAAAAAAAAAAAA", ASH, count=20)),
                         (1, item("NEW1NEW1NEW1NEW1NEW1NE", ASH, count=12)),
                         (2, item("BBBBBBBBBBBBBBBBBBBBBB", COWL, durability=400)),
                         (3, item("CCCCCCCCCCCCCCCCCCCCCC", ARROW, count=50, ts="1000")),
                         (4, item("NEW2NEW2NEW2NEW2NEW2NE", COWL, durability=1000))])
        self.assertEqual(chest.text, want)
        with self.assertRaises(ValueError):
            chest.add_item(self.game, ASH, count=100)
        with self.assertRaises(DC.ContainerError):
            chest.add_item(self.game, ASH, slot=0)           # occupied
        with self.assertRaises(DC.ContainerError):
            chest.add_item(self.game, ASH, slot=32)          # beyond the known capacity
        loot = _by_class(self.w)["BP_LootChest_Prefab_Tier2_World_C"]
        with self.assertRaises(DC.ContainerError):
            loot.add_item(self.game, ASH)                    # full within the known slots
        loot.remove(1)
        self.assertEqual(loot.add_item(self.game, ARROW, count=999)[0], 1)
        self.assertTrue(loot.text.endswith('"MaxSlotIndex": 1,\r\n\t"AllowAdds": false\r\n}'))

    def test_only_json_changes(self):
        by = _by_class(self.w)
        chest, loot = by["BP_BaseBuilding_Chest_Small_C"], by["BP_LootChest_Prefab_Tier2_World_C"]
        before_c = _other_props(self.w, chest.obj.key, chest.path)
        before_l = _other_props(self.w, loot.obj.key, loot.path)
        chest.add_item(self.game, ARROW, count=999)
        chest.remove(0)
        loot.set_count(0, 9, self.game)
        out = self.w.to_bytes()
        w2 = S.WorldFile.validate_bytes(out)
        self.w._verify_new(w2)
        self.assertEqual(_other_props(w2, chest.obj.key, chest.path), before_c)
        self.assertEqual(_other_props(w2, loot.obj.key, loot.path), before_l)
        for f in ("OwnershipComponent/OwningPlayerId", "OwnershipComponent/bIsPrivatelyOwned", "CustomName",
                  "ChestState", "bRespawnDisabled"):
            self.assertIn(f, DC.PROTECTED_FIELDS)
        self.assertEqual(w2.object_by_key(chest.obj.key).prop("OwnershipComponent/bIsPrivatelyOwned").raw, b"\x01")
        self.assertEqual(w2.object_by_key(chest.obj.key).prop(chest.path).value, chest.text)

    def test_unrecognised_formatting_is_read_only(self):
        odd = CHEST_JSON.replace("\r\n", "\n").replace('"Count": 20', '"Count":  20')
        w = S.WorldFile.from_bytes(build_container_world(chest_json=odd))
        chest = _by_class(w)["BP_BaseBuilding_Chest_Small_C"]
        self.assertFalse(chest.editable)
        self.assertIn("formatting", chest.read_only_reason)
        with self.assertRaises(DC.ContainerError):
            chest.remove(0)

    def test_unknown_keys_are_read_only(self):
        odd = CHEST_JSON.replace('\t"Version": 86,', '\t"Version": 86,\r\n\t"Locked": true,')
        w = S.WorldFile.from_bytes(build_container_world(chest_json=odd))
        chest = _by_class(w)["BP_BaseBuilding_Chest_Small_C"]
        self.assertEqual(chest.text, odd)
        self.assertFalse(chest.editable)
        self.assertIn("Locked", chest.read_only_reason)

    def test_read_only_classes(self):
        with mock.patch.dict(DC.READ_ONLY_CLASSES, {"BP_BaseBuilding_Chest_Small_C": "a quest object"}):
            chest = _by_class(self.w)["BP_BaseBuilding_Chest_Small_C"]
        self.assertFalse(chest.editable)
        self.assertIn("BP_BuriedLever_DR_C", DC.READ_ONLY_CLASSES)

    def test_location_fails_closed(self):
        obj = _by_class(self.w)["BP_BaseBuilding_Chest_Small_C"].obj
        self.assertEqual(obj.location, (1000.5, 2000.25, -300.0))
        cora_chunk = obj.chunk.child(b"CORA")
        for tail in (48, 96):                      # any length other than the real 159 bytes
            raw = cora(1.0, 2.0, 3.0, tail)
            cora_chunk.data = raw[8:]
            self.assertEqual(len(cora_chunk.data), 83 + tail + 4)
            self.assertIsNone(obj.location)
        cora_chunk.data = cora(1.0, 2.0, 3.0)[8:]
        self.assertEqual(obj.location, (1.0, 2.0, 3.0))

    def test_save_to_disk(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "Chests.sav")
            with open(path, "wb") as f:
                f.write(self.raw)
            w = S.WorldFile(path)
            chest = _by_class(w)["BP_BaseBuilding_Chest_Small_C"]
            chest.repair(self.game)
            with mock.patch.object(S, "_game_is_running", return_value=False), \
                    mock.patch.object(S, "_snapshot_saves", return_value="SNAP"):
                res = w.save()
            self.assertTrue(res["written"])
            self.assertEqual(len(glob.glob(glob.escape(path) + ".*.pyedit.bak")), 1)
            again = _by_class(S.WorldFile(path))["BP_BaseBuilding_Chest_Small_C"]
            self.assertEqual(again.entry(2)["Durability"], 1000)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "Chests.sav")
            with open(path, "wb") as f:
                f.write(self.raw)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(S.main([path, "containers", "--items"]), 0)
            text = out.getvalue()
            self.assertIn("Small chest", text)
            self.assertIn("Leather Cowl", text)
            self.assertIn("2 container(s)", text)     # the empty station inventories are hidden
            with open(path, "rb") as f:
                self.assertEqual(f.read(), self.raw)


# ---------------------------------------------------------------------------
# GUI (hidden root)
# ---------------------------------------------------------------------------
try:
    import tkinter as tk
except ImportError:  # pragma: no cover
    tk = None


@unittest.skipIf(tk is None, "tkinter not available")
class ContainersGuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest("no display: %s" % e)
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.worlds = os.path.join(self._tmp.name, "SaveGames")
        os.makedirs(self.worlds)
        self.path = os.path.join(self.worlds, "Chests.sav")
        with open(self.path, "wb") as f:
            f.write(build_container_world())
        from dragonwilds_save_editor.gui import app as A
        from dragonwilds_save_editor.gui import containers_tab as CT
        self.A, self.CT = A, CT
        self.msgs, self.asked = [], []
        self.answer = True
        patches = [mock.patch.object(S, "WORLD_SAVE_DIR", self.worlds),
                   mock.patch.object(dw_save, "game_is_running", return_value=False),
                   mock.patch.object(dw_save, "snapshot_game_saves", return_value="SNAP")]
        for mod in (CT.messagebox, A.messagebox):
            patches += [mock.patch.object(mod, n, side_effect=lambda t, m, **k: self.msgs.append(m))
                        for n in ("showinfo", "showerror")]
            patches.append(mock.patch.object(mod, "askyesno", side_effect=self._ask))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _ask(self, title, msg, **kw):
        self.asked.append(msg)
        return self.answer

    def test_non_edit_events_keep_the_add_dialog(self):
        app = self.A.App(self.root)
        self.assertTrue(app.open_world_path(self.path))
        frame = app.tabs["World"].containers
        dialog = mock.Mock()
        for event in ("edit", "readonly", "created"):
            frame._dialog = dialog
            app.ctx.refresh_world(event)
            dialog.destroy.assert_not_called()
        frame._dialog = dialog
        app.ctx.refresh_world("reload")
        dialog.destroy.assert_called_once()
        frame._dialog = None

    def test_view_gate_and_edit(self):
        app = self.A.App(self.root)
        self.assertTrue(app.open_world_path(self.path))
        frame = app.tabs["World"].containers
        self.assertIsInstance(frame, self.CT.ContainersFrame)
        self.assertEqual(len(frame.tree.get_children()), 2)      # empty station inventories hidden
        key = next(c.key for c in DC.list_containers(app.ctx.world) if c.kind == "built")
        c = frame.select(key)
        self.assertEqual(len(frame.items.get_children()), 3)
        frame.search_var.set("leather cowl")
        self.assertEqual(len(frame.tree.get_children()), 1)
        frame.search_var.set("")

        # Experimental flag off: viewing works, edits are refused.
        self.assertFalse(app.ctx.experimental_enabled.get())
        self.assertTrue(frame.buttons["add"].instate(["disabled"]))
        self.assertIsNone(frame.add_item(ASH, count=3))
        self.assertIn("Enable experimental world edits", self.msgs[-1])
        self.assertFalse(app.ctx.world_dirty)

        # Options toggle: declining the warning keeps it off; accepting turns it on.
        app.ctx.experimental_enabled.set(True)
        self.answer = False
        self.assertFalse(app.on_toggle_experimental())
        self.assertFalse(app.ctx.experimental_enabled.get())
        self.answer = True
        app.ctx.experimental_enabled.set(True)
        self.assertTrue(app.on_toggle_experimental())
        self.assertIn("EXPERIMENTAL", self.asked[-1])

        frame.select(key)
        self.assertTrue(frame.buttons["add"].instate(["!disabled"]))
        self.assertEqual(frame.add_item(ASH, count=3), 1)
        self.assertTrue(app.ctx.world_dirty)
        self.assertEqual(frame.set_count(slot=0, n=99), 99)
        self.assertIsNone(frame.set_count(slot=0, n=100))        # over max stack: refused
        self.assertEqual(frame.remove_selected(slots=[3]), [3])
        self.assertEqual(len(frame.repair_all()), 1)
        self.assertEqual(len(app.ctx.world_changes()), 4)
        c = frame.selected_container()
        self.assertEqual(c.key, key)
        self.assertEqual([s for s, _ in c.slots()], [0, 1, 2])

        # Station inventories are listed but read-only.
        frame.hide_empty_var.set(False)
        frame.kind_var.set("Stations (read-only)")
        frame.apply_filter()
        st = frame._containers[frame.tree.get_children()[0]]
        frame.select(st.key)
        self.assertTrue(frame.buttons["remove"].instate(["disabled"]))

        # Loot chests: one confirmation per session, then no more.
        loot_key = next(x.key for x in DC.list_containers(app.ctx.world) if x.kind == "loot")
        frame.kind_var.set("All")
        frame.select(loot_key)
        n_asked = len(self.asked)
        self.answer = False
        self.assertIsNone(frame.set_count(slot=0, n=6))
        self.assertIn("ignore or drop items you add", self.asked[-1])
        self.answer = True
        self.assertEqual(frame.set_count(slot=0, n=6), 6)
        self.assertEqual(frame.set_count(slot=0, n=7), 7)
        self.assertEqual(len(self.asked), n_asked + 2)
        self.assertIn("meaning is unknown", frame.edit_note.get())

        result = app.ctx.write_world()
        self.assertTrue(result["written"])
        w = S.WorldFile(self.path)
        chest = next(x for x in DC.list_containers(w) if x.key == key)
        self.assertEqual(chest.entry(0)["Count"], 99)
        self.assertEqual(chest.entry(2)["Durability"], 1000)
        self.assertEqual(chest.data["MaxSlotIndex"], 2)
        self.assertEqual(w.object_by_key(chest.obj.key).prop("CustomName").value, "Test chest")


    def test_add_dialog_keeps_its_target(self):
        app = self.A.App(self.root)
        self.assertTrue(app.open_world_path(self.path))
        app.ctx.experimental_enabled.set(True)
        frame = app.tabs["World"].containers
        cs = DC.list_containers(app.ctx.world)
        chest_key = next(c.key for c in cs if c.kind == "built")
        loot_key = next(c.key for c in cs if c.kind == "loot")
        frame.select(chest_key)
        dlg = frame.add_item_dialog()
        self.assertIs(frame._dialog, dlg)
        frame.select(loot_key)                        # selection changes while the dialog is open
        dlg.search_var.set("ash logs")
        dlg.listbox.selection_set(0)
        dlg._on_select()
        dlg.count_var.set("100")                      # over the stack size: refused, dialog stays
        self.assertIsNone(dlg._ok())
        self.assertIn("between 1 and 99", self.msgs[-1])
        dlg.count_var.set("4")
        self.assertEqual(dlg._ok(), 1)                # slot 1 of the CHEST, not the loot chest
        self.assertIsNone(frame._dialog)
        w = app.ctx.world
        chest = next(c for c in DC.list_containers(w) if c.key == chest_key)
        loot = next(c for c in DC.list_containers(w) if c.key == loot_key)
        self.assertEqual(chest.entry(1)["Count"], 4)
        self.assertEqual(loot.item_count, 2)
        self.assertFalse(any("loot chest" in m.lower() for m in self.asked))

        # Items without a known stack size are added one at a time.
        self.assertEqual(self.CT.AddItemDialog.max_count({"max_stack": None}), 1)
        self.assertEqual(self.CT.AddItemDialog.max_count({"max_stack": 50}), 50)
        self.assertEqual(self.CT.AddItemDialog.max_count({"max_stack": 50, "max_durability": 9}), 1)

        # The dialog closes when the world is reverted.
        frame.select(chest_key)
        dlg = frame.add_item_dialog()
        self.assertTrue(dlg.winfo_exists())
        app.ctx.reload_world()
        self.assertIsNone(frame._dialog)

        # With the flag off, shortcuts are inert (no message boxes).
        app.ctx.experimental_enabled.set(False)
        frame.select(chest_key)
        self.assertFalse(frame._can_edit())


# ---------------------------------------------------------------------------
# Real worlds (DW_TEST_WORLD): copies only
# ---------------------------------------------------------------------------
def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


@unittest.skipUnless(WORLDS, "set DW_TEST_WORLD to world .sav file(s) to run real-world tests")
class RealWorldContainerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.game = H.game_data()
        self.hashes = {src: _sha(src) for src in WORLDS}

    def tearDown(self):
        for src, h in self.hashes.items():
            self.assertEqual(_sha(src), h, "source world was modified: %s" % src)

    def copy(self, src):
        dst = os.path.join(self._tmp.name, os.path.basename(src))
        shutil.copyfile(src, dst)
        return dst

    def test_every_inventory_round_trips(self):
        for src in WORLDS:
            with self.subTest(world=os.path.basename(src)):
                w = S.WorldFile(self.copy(src))
                for c in DC.list_containers(w):
                    self.assertIsNotNone(c.data, c.key)
                    self.assertEqual(dw_save.ue_dumps(c.data, c.nl), c.text)
                    if c.kind in ("built", "loot") and c.short_class not in DC.READ_ONLY_CLASSES:
                        self.assertTrue(c.editable, "%s: %s" % (c.key, c.read_only_reason))
                        slots = [s for s, _ in c.slots()]
                        self.assertEqual(c.max_slot_index, max(slots, default=-1))
                self.assertFalse(w.dirty)

    def test_edit_changes_only_the_inventory(self):
        for src in WORLDS:
            with self.subTest(world=os.path.basename(src)):
                path = self.copy(src)
                raw = H.read_bytes(path)
                w = S.WorldFile(path)
                cands = [c for c in DC.list_containers(w) if c.editable and c.item_count]
                if not cands:
                    continue
                c = cands[0]
                before = _other_props(w, c.obj.key, c.path)
                others = {x.key: x.text for x in DC.list_containers(w) if x.key != c.key}
                c.remove(c.slots()[-1][0])
                c.add_item(self.game, ASH, count=1)      # an item the test catalog knows
                w2 = S.WorldFile.validate_bytes(w.to_bytes())
                w._verify_new(w2)
                self.assertEqual(_other_props(w2, c.obj.key, c.path), before)
                self.assertEqual({x.key: x.text for x in DC.list_containers(w2) if x.key != c.key}, others)
                with mock.patch.object(S, "_game_is_running", return_value=False), \
                        mock.patch.object(S, "_snapshot_saves", return_value="SNAP"):
                    self.assertTrue(w.save()["written"])
                self.assertNotEqual(H.read_bytes(path), raw)


if __name__ == "__main__":
    unittest.main()
