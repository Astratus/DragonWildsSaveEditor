"""Tests for dragonwilds_save_editor/world_browser.py (advanced property browser) and its GUI
(gui/world_advanced.AdvancedBrowser, the Options > experimental toggle).

The library and GUI tests use the SYNTHETIC in-memory world from tests/test_spud.build_world
(always run). The real-world tests run only when DW_TEST_WORLD names world saves; they parse
temporary copies and check that every editable value's text form round-trips to the exact
bytes, and that an in-memory edit verifies.
"""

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

from dragonwilds_save_editor import spud as S  # noqa: E402
from dragonwilds_save_editor import world_browser as WB  # noqa: E402

try:
    from .test_spud import build_world
except ImportError:  # discovered as a top-level module
    from test_spud import build_world

try:
    import tkinter as tk
    from tkinter import messagebox, simpledialog
except ImportError:  # pragma: no cover
    tk = None

FS = S.encode_fstring
WORLDS = H.test_worlds()


def fake(t, raw, path="X"):
    """A free-standing spud.Property (no block) for codec tests."""
    return S.Property(None, 0, path, "", t, path, bytes(raw), None)


class _Stub:
    """Minimal object for sensitivity(): short_class, class_name, properties()."""

    def __init__(self, cls, paths=(), components=(), piece_id=b"\x01\x00\x00\x00"):
        self.class_name = "/Game/X/%s.%s" % (cls, cls)
        self.short_class = cls
        self.label = cls + "_1"
        self._props = [fake(2, piece_id, p) if p == "BuildingPieceID" else fake(0, b"\x01", p) for p in paths]
        for name, comp_cls in components:
            comp = type("Comp", (), {"class_name": "/Script/Dominion.%s" % comp_cls})()
            self._props.append(S.Property(None, 0, name, "", 40, name, b"", comp))

    def properties(self):
        return list(self._props)

    def prop(self, path):
        return next((p for p in self._props if p.path == path), None)


class TypeTests(unittest.TestCase):
    def test_editable_types(self):
        for t in list(range(10)) + [20, 21, 23, 30, 31, 0x1000, 0x1006, 0x1009, 0x1017, 0x101E, 0x101F]:
            self.assertTrue(WB.is_editable_type(t), S.type_name(t))
        for t in (22, 29, 32, 40, 64, 0x1014, 0x1016, 0x1020, 0x1040):
            self.assertFalse(WB.is_editable_type(t), S.type_name(t))

    def test_round_trip_text(self):
        cases = [
            (0, b"\x01"), (1, struct.pack("<H", 65535)), (2, struct.pack("<I", 7)), (3, struct.pack("<Q", 2 ** 63)),
            (4, struct.pack("<b", -5)), (5, struct.pack("<h", -300)), (6, struct.pack("<i", -1)),
            (7, struct.pack("<q", 1234567890123)), (8, struct.pack("<f", 0.1)), (9, struct.pack("<d", 1234.5)),
            (9, struct.pack("<d", 0.1)), (8, struct.pack("<f", -3.4e38)), (7, struct.pack("<q", -2 ** 63)),
            (20, struct.pack("<3d", 1.5, -2.0, 1e10)), (21, struct.pack("<3f", 0.1, 0.2, 0.3)),
            (23, bytes(range(16))), (30, FS("hello")), (31, FS("None")), (30, FS("")), (30, FS("café")),
            (0x1006, struct.pack("<H", 2) + struct.pack("<ii", 5, -6)), (0x1002, struct.pack("<H", 0)),
            (0x1008, struct.pack("<H", 1) + struct.pack("<f", 0.25)),
            (0x101E, struct.pack("<H", 2) + FS("a") + FS("bb")),
            (0x1017, struct.pack("<H", 1) + bytes(range(16, 32))),
        ]
        for t, raw in cases:
            with self.subTest(type=S.type_name(t), raw=raw.hex()):
                p = fake(t, raw)
                self.assertTrue(WB.is_editable(p))
                text = WB.edit_text(p)
                self.assertEqual(WB.parse_value(p, text), raw)
                # the encoders themselves (no "unchanged" shortcut) reproduce the bytes
                self.assertEqual(WB.encode_value(p, text), raw)
                if p.type not in (30, 31):
                    # perturbed whitespace forces parse_value through the encoder too
                    self.assertEqual(WB.parse_value(p, "  %s \n" % text.replace(", ", " ,  ")), raw)
                self.assertIsInstance(WB.display_value(p), str)

    def test_parse_values(self):
        self.assertEqual(WB.parse_value(fake(0, b"\x01"), " 0 "), b"\x00")
        self.assertEqual(WB.parse_value(fake(6, b"\0\0\0\0"), "-2147483648"), struct.pack("<i", -2 ** 31))
        self.assertEqual(WB.parse_value(fake(8, b"\0\0\0\0"), "12.5"), struct.pack("<f", 12.5))
        self.assertEqual(WB.parse_value(fake(20, bytes(24)), "1, 2, 3"), struct.pack("<3d", 1, 2, 3))
        self.assertEqual(WB.parse_value(fake(20, bytes(12)), "(1 2 3)"), struct.pack("<3f", 1, 2, 3))
        g = WB.parse_value(fake(23, bytes(16)), "{00010203-0405-0607-0809-0A0B0C0D0E0F}")
        self.assertEqual(S.decode_value(23, g)[0], "000102030405060708090A0B0C0D0E0F")
        self.assertEqual(WB.parse_value(fake(30, FS("a")), "a much longer string"), FS("a much longer string"))
        self.assertEqual(WB.parse_value(fake(31, FS("a")), "üml"), FS("üml"))   # UTF-16 FString
        self.assertEqual(WB.parse_value(fake(0x1006, struct.pack("<H", 0)), "[1, -2, 3]"),
                         struct.pack("<H", 3) + struct.pack("<3i", 1, -2, 3))
        self.assertEqual(WB.parse_value(fake(0x101F, struct.pack("<H", 0)), '["x"]'), struct.pack("<H", 1) + FS("x"))

    def test_rejects_bad_input(self):
        bad = [
            (0, b"\x01", "256"), (0, b"\x01", "-1"), (0, b"\x01", "1.5"), (0, b"\x01", "true"), (6, bytes(4), "abc"),
            (6, bytes(4), str(2 ** 31)), (8, bytes(4), "nan"), (8, bytes(4), "inf"), (8, bytes(4), "1e39"),
            (9, bytes(8), "x"), (20, bytes(24), "1, 2"), (20, bytes(24), "1, 2, nan"), (23, bytes(16), "1234"),
            (30, FS("a"), "nul\x00char"), (0x1006, struct.pack("<H", 0), "[1, true]"),
            (0x1006, struct.pack("<H", 0), "{}"), (0x1006, struct.pack("<H", 0), "[1.5]"),
            (0x1008, struct.pack("<H", 0), "[NaN]"), (0x101E, struct.pack("<H", 0), "[1]"),
            (0x1017, struct.pack("<H", 0), "[5]"), (0x1006, struct.pack("<H", 0), "not json"),
            # huge numbers: a clean ValueError, never OverflowError
            (6, bytes(4), "9" * 400), (8, bytes(4), "9" * 400), (9, bytes(8), "1" + "0" * 400),
            (20, bytes(24), "1, 2, %s" % ("9" * 400)), (0x1008, struct.pack("<H", 0), "[%s]" % ("9" * 400)),
            (0x1009, struct.pack("<H", 0), "[1e400]"), (0x1006, struct.pack("<H", 0), "[%s]" % ("9" * 400)),
            (0x1006, struct.pack("<H", 0), "[" * 100000),
        ]
        for t, raw, text in bad:
            with self.subTest(type=S.type_name(t), text=text):
                with self.assertRaises(ValueError):
                    WB.parse_value(fake(t, raw), text)

    def test_read_only(self):
        for p in (fake(22, bytes(80)), fake(32, bytes.fromhex("12000000ff00000000")), fake(64, b"\0" * 8),
                  fake(29, b"abc"), fake(40, b"\xff\xff\xff\xff"), fake(6, b"\x01\x02"),   # bad size
                  fake(30, FS('{\r\n\t"Version": 86\r\n}')),                                # embedded JSON
                  fake(8, struct.pack("<f", float("nan"))), fake(9, struct.pack("<d", float("inf"))),
                  fake(20, struct.pack("<3d", 1, float("nan"), 2)),
                  fake(0x1008, struct.pack("<H", 2) + struct.pack("<2f", 1.0, float("-inf")))):   # non-finite
            with self.subTest(type=p.type_name):
                self.assertFalse(WB.is_editable(p))
                self.assertIsNotNone(WB.read_only_reason(p))
                self.assertIsNone(WB.edit_text(p))
                with self.assertRaises(ValueError):
                    WB.parse_value(p, "1")
        self.assertIn("non-finite", WB.read_only_reason(fake(0x1009, struct.pack("<H", 1) + struct.pack("<d", float("nan")))))
        self.assertEqual(WB.display_value(fake(64, b"\0" * 8)), "8 bytes")
        self.assertIn("JSON", WB.display_value(fake(30, FS('{"a": 1}'))))

    def test_sensitivity(self):
        cases = {
            "WorldProgressManager": "world progress", "BP_WorldEventManager_C": "world event",
            "BP_Seal_Switchable_C": "seal", "BP_BossAltar_Region1_C": "altar",
            "BP_SwitchableDoubleDoor_2_DR_C": "door", "BP_EnergyBarrier_C": "door",
            "BP_BinaryLever_DR_C": "switch", "BP_DragonImaru_SpawnTrigger_C": "switch",
            "BP_NPC_Vault_GraniteMauled_Statue_Puzzle_C": "statue",
        }
        for cls, want in cases.items():
            with self.subTest(cls=cls):
                s = WB.sensitivity(_Stub(cls))
                self.assertIsNotNone(s)
                self.assertIn(want, s["category"])
                self.assertIn("QUEST DESYNC", s["warning"])
                self.assertIn(cls, s["warning"])
        cat = lambda *a, **k: (WB.sensitivity(*a, **k) or {}).get("category")   # noqa: E731
        self.assertIn("switch", cat(_Stub("GameplaySwitch2", ["SwitchState/SwitchPosition"])))
        self.assertIn("switch", cat(_Stub("BP_Thing_C", ["Comp/SwitchState/SwitchPosition"])))   # nested path
        self.assertIn("switch", cat(_Stub("BP_Thing_C", components=[("Comp", "LeverComponent")])))
        self.assertIn("door", cat(_Stub("BP_Thing_C", components=[("Comp", "BP_DoorLogic_C")])))
        self.assertIn("chest", cat(_Stub("BP_LootChest_C", ["ChestState"])))
        self.assertIn("chest", cat(_Stub("BP_LootChest_C", ["bRespawnDisabled"])))
        self.assertIn("chest", cat(_Stub("BP_DR_BuriedChest_C")))
        self.assertIn("quest", cat(_Stub("BP_InteractablePlayerTeleporter_RequiresQuestStep_X_C")))
        self.assertIsNone(cat(_Stub("BP_Rock_C", ["SwitchStateless", "NotSwitchState2/X"])))
        # player-built pieces: exempt only with a non-empty BuildingPieceID
        self.assertIsNone(cat(_Stub("BP_T1_Door_C", ["Hinge/HingeState", "BuildingPieceID"])))
        self.assertIn("door", cat(_Stub("BP_T1_Door_C", ["BuildingPieceID"], piece_id=bytes(4))))
        self.assertIn("door", cat(_Stub("BP_T1_Door_C", [])))
        # property level: ownership and lodestone registry, even on otherwise harmless objects
        for path in ("OwnershipComponent/OwningPlayerId", "OwnerAccountGuidStr", "WorldSaveSettings/OwnerName",
                     "ClaimingPlayer"):
            s = WB.sensitivity(_Stub("BP_BaseBuilding_Chest_C", ["BuildingPieceID"]), path)
            self.assertEqual(s["category"], "ownership", path)
            self.assertIn("OWNERSHIP", s["warning"])
        self.assertIsNone(WB.sensitivity(_Stub("BP_BaseBuilding_Chest_C", ["BuildingPieceID"]), "Label"))
        s = WB.sensitivity(_Stub("BP_BaseBuilding_Lodestone_C", ["BuildingPieceID"]),
                           "Lodestone Component/GameplayObjectRegistryIdentifier")
        self.assertEqual(s["category"], "lodestone registry")
        self.assertEqual(cat(_Stub("GameplayObjectRegistry")), "lodestone registry")
        self.assertIn("Imaru spawn trigger", WB.sensitivity(_Stub("BP_Seal_C"))["warning"])
        self.assertIn("Second confirmation", WB.second_confirmation_text(_Stub("BP_Seal_C"), "P", "seal"))


class SyntheticWorldTests(unittest.TestCase):
    def setUp(self):
        self.raw = build_world()
        self.w = S.WorldFile.from_bytes(self.raw)
        self.lever = self.w.object_by_key("L_World|BP_Lever_C_UAID_1")
        self.spawned = self.w.find_objects("BP_Spawned")[0]

    def test_paths(self):
        for o in self.w.all_objects():
            self.assertEqual(WB.resolve_path(self.w, WB.property_path(o)), (o, None))
            for p in o.properties():
                path = WB.property_path(o, p)
                self.assertEqual(WB.resolve_path(self.w, path), (o, p))
        self.assertEqual(WB.property_path(self.lever, "Health Component/Label"),
                         "L_World|BP_Lever_C_UAID_1|Health Component/Label")
        for bad in ("nope", "L_World|missing", "L_World|BP_Lever_C_UAID_1|NoSuchProp"):
            with self.assertRaises(KeyError):
                WB.resolve_path(self.w, bad)
        self.assertEqual(WB.object_kind(self.w.all_objects()[0]), "global")
        self.assertEqual(WB.object_kind(self.lever), "placed")
        self.assertEqual(WB.object_kind(self.spawned), "spawned")

    def test_search(self):
        keys = lambda hits: [o.key for o, _ in hits]   # noqa: E731
        self.assertEqual(len(WB.search(self.w, "")), self.w.object_count())
        self.assertEqual(keys(WB.search(self.w, "bp_lever", "class")),
                         ["L_World|BP_Lever_C_UAID_1", "RSACell12800_X1_Y1|BP_Lever_C_UAID_2"])
        self.assertEqual(keys(WB.search(self.w, "UAID_2", "name")), ["RSACell12800_X1_Y1|BP_Lever_C_UAID_2"])
        hits = WB.search(self.w, "authoritative", "property")
        self.assertEqual(keys(hits), [self.lever.key])
        self.assertEqual(hits[0][1], ["Health Component/AuthoritativeHealth"])
        self.assertEqual(WB.search(self.w, "lever", "property"), [])
        self.assertEqual(len(WB.search(self.w, "SWITCHSTATE")), 1)
        with self.assertRaises(ValueError):
            WB.search(self.w, "x", "value")

    def test_level_summary(self):
        rows = WB.level_summary(self.w)
        self.assertEqual([lv.name for lv, _, _ in rows], ["@GLOB", "L_World", "RSACell12800_X1_Y1"])
        self.assertEqual([(len(a), len(b)) for _, a, b in rows], [(1, 0), (3, 1), (1, 0)])

    def test_edits_verify(self):
        w = self.w
        self.assertIn("switch", WB.sensitivity(self.lever)["category"])
        self.assertIn("world progress", WB.sensitivity(w.progress_manager())["category"])
        self.assertIsNone(WB.sensitivity(self.spawned))
        r = WB.apply_edit(w, self.lever, "SwitchState/SwitchPosition", "0")
        self.assertTrue(r["changed"])
        self.assertEqual((r["old"], r["new"]), ("1", "0"))
        self.assertIsNotNone(r["sensitive"])
        self.assertFalse(WB.apply_edit(w, self.lever, "SwitchState/SwitchPosition", "0")["changed"])
        WB.apply_edit(w, self.lever, "Health Component/Label", "a longer label")       # component, grows
        WB.apply_edit(w, self.lever.key, "Health Component/AuthoritativeHealth", "1.25")
        WB.apply_edit(w, self.spawned, "Counts", "[1, 2, 3, 4]")                        # array, grows
        WB.apply_edit(w, self.spawned, "Owner", "N")                                     # name, shrinks
        WB.apply_edit(w, w.all_objects()[0], "WorldSaveSettings/WorldName", "Renamed")
        for path in ("WorldHooksTriggered", "bogus"):
            with self.assertRaises((ValueError, KeyError)):
                WB.apply_edit(w, w.progress_manager(), path, "1")
        with self.assertRaises(KeyError):
            WB.apply_edit(w, "L_World|nobody", "X", "1")
        out = w.to_bytes()
        w2 = S.WorldFile.validate_bytes(out)
        w._verify_new(w2)
        lv2 = w2.object_by_key(self.lever.key)
        self.assertEqual(lv2.prop("SwitchState/SwitchPosition").value, 0)
        self.assertEqual(lv2.prop("Health Component/Label").value, "a longer label")
        self.assertEqual(lv2.prop("Health Component/AuthoritativeHealth").value, 1.25)
        sp2 = w2.object_by_key(self.spawned.key)
        self.assertEqual(sp2.prop("Counts").value, [1, 2, 3, 4])
        self.assertEqual(sp2.prop("Owner").value, "N")
        self.assertEqual(w2.world_name(), "Renamed")
        self.assertEqual(w2.defeated_bosses(), w.defeated_bosses())     # untouched records intact
        self.assertNotEqual(len(out), len(self.raw))

    def test_duplicate_paths_refused(self):
        p = self.lever.prop("SwitchState/SwitchPosition")
        twin = S.Property(p.block, 99, p.name, p.prefix, p.type, p.path, p.raw, None)
        real = self.lever.properties()
        with mock.patch.object(self.lever, "properties", lambda: real + [twin]):
            with self.assertRaises(ValueError):
                WB.check_unique(self.lever, p)
            with self.assertRaises(ValueError):
                WB.apply_edit(self.w, self.lever, p.path, "0")
            with self.assertRaises(KeyError):
                WB.resolve_path(self.w, WB.property_path(self.lever, p))
        with self.assertRaises(ValueError):
            WB.check_unique(self.lever, twin)                 # not the property the path resolves to
        self.assertFalse(self.w.dirty)

    def test_encoders_on_every_value(self):
        n = 0
        for o in self.w.all_objects():
            for p in o.properties():
                if WB.is_editable(p):
                    n += 1
                    self.assertEqual(WB.encode_value(p, WB.edit_text(p)), p.raw, WB.property_path(o, p))
        self.assertGreaterEqual(n, 8)

    def test_unedited_round_trip(self):
        for o in self.w.all_objects():
            for p in o.properties():
                if WB.is_editable(p):
                    self.assertFalse(WB.apply_edit(self.w, o, p.path, WB.edit_text(p))["changed"])
        self.assertFalse(self.w.dirty)
        self.assertEqual(self.w.to_bytes(), self.raw)

    def test_save(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(S, "_game_is_running", return_value=False), \
                mock.patch.object(S, "_snapshot_saves", return_value="SNAP"):
            path = os.path.join(d, "World.sav")
            with open(path, "wb") as f:
                f.write(self.raw)
            w = S.WorldFile(path)
            WB.apply_edit(w, "L_World|BP_Lever_C_UAID_1", "SwitchState/SwitchPosition", "0")
            WB.apply_edit(w, w.find_objects("BP_Spawned")[0], "Counts", "[]")
            res = w.save()
            self.assertTrue(res["written"])
            self.assertEqual(H.read_bytes(res["backup"]), self.raw)
            w2 = S.WorldFile(path)
            self.assertEqual(w2.object_by_key("L_World|BP_Lever_C_UAID_1").prop("SwitchState/SwitchPosition").value, 0)
            self.assertEqual(w2.find_objects("BP_Spawned")[0].prop("Counts").value, [])


@unittest.skipUnless(WORLDS, "set DW_TEST_WORLD to world .sav file(s) to run real-world tests")
class RealWorldTests(unittest.TestCase):
    def test_every_property(self):
        for src in WORLDS:
            with self.subTest(world=os.path.basename(src)), tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "copy.sav")
                shutil.copyfile(src, path)
                raw = H.read_bytes(path)
                w = S.WorldFile(path)
                n_edit = 0
                seen_types = set()
                for o in w.all_objects():
                    WB.sensitivity(o)
                    for p in o.properties():
                        WB.display_value(p)
                        if WB.is_editable(p):
                            n_edit += 1
                            text = WB.edit_text(p)
                            self.assertEqual(WB.parse_value(p, text), p.raw, WB.property_path(o, p))
                            # through the encoder itself, for every editable type in the file
                            self.assertEqual(WB.encode_value(p, text), p.raw, WB.property_path(o, p))
                            seen_types.add(p.type)
                self.assertGreater(n_edit, 0)
                self.assertTrue({0, 6, 8, 30} <= seen_types, sorted(seen_types))
                if w.progress_manager() is not None:
                    self.assertIsNotNone(WB.sensitivity(w.progress_manager()))
                hits = [o for o, _ in WB.search(w, "SwitchState/SwitchPosition", "property")]
                if hits:
                    o = hits[0]
                    self.assertIsNotNone(WB.sensitivity(o))
                    cur = o.prop("SwitchState/SwitchPosition").value
                    WB.apply_edit(w, o, "SwitchState/SwitchPosition", str(1 - cur if cur in (0, 1) else 0))
                    out = w.to_bytes()
                    self.assertEqual(len(out), len(raw))
                    w._verify_new(S.WorldFile.validate_bytes(out))
                self.assertEqual(H.read_bytes(path), raw)


# ---------------------------------------------------------------------------
# GUI (hidden Tk root)
# ---------------------------------------------------------------------------
@unittest.skipIf(tk is None, "tkinter not available")
class BrowserGuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest("no display: %s" % e)
        self.tk.withdraw()
        self.addCleanup(self._destroy)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "World.sav")
        with open(self.path, "wb") as f:
            f.write(build_world())
        self.asked, self.shown, self.answers = [], [], []
        for name in ("showinfo", "showerror", "showwarning"):
            p = mock.patch.object(messagebox, name, side_effect=lambda t, m, **k: self.shown.append(m))
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(messagebox, "askyesno", side_effect=self._ask)
        p.start()
        self.addCleanup(p.stop)
        from dragonwilds_save_editor.gui import context as C
        from dragonwilds_save_editor.gui import world_advanced as WA
        self.WA = WA
        self.ctx = C.AppContext(self.tk)
        self.ctx.load_world(self.path)
        self.view = WA.AdvancedBrowser(self.tk, self.ctx)

    def _destroy(self):
        try:
            self.tk.destroy()
        except tk.TclError:
            pass

    def _ask(self, title, msg, **kw):
        self.asked.append((msg, kw))
        return self.answers.pop(0) if self.answers else True

    def test_non_edit_events_keep_the_tree(self):
        # "Allow saving anyway" and a new file written elsewhere don't collapse the tree.
        with mock.patch.object(self.view, "rebuild") as rebuild, \
                mock.patch.object(self.view, "refresh_values") as values:
            for event in ("edit", "readonly", "created"):
                self.ctx.refresh_world(event)
            self.assertEqual(values.call_count, 3)
            rebuild.assert_not_called()
            self.ctx.refresh_world("reload")
            rebuild.assert_called_once()

    def test_flag_default_off(self):
        self.assertIsInstance(self.ctx.experimental_enabled, tk.BooleanVar)
        self.assertFalse(self.ctx.experimental_enabled.get())
        from dragonwilds_save_editor.gui import context as C
        self.assertFalse(C.AppContext(None).experimental_enabled.get())   # no Tk root: plain stand-in

    def test_tree_lazy(self):
        tree = self.view.tree
        levels = tree.get_children()
        self.assertEqual([tree.item(i, "text") for i in levels],
                         ["Global objects (L_World)", "L_World", "RSACell12800_X1_Y1"])
        self.view.expand(levels[1])
        groups = tree.get_children(levels[1])
        self.assertEqual([tree.item(g, "text") for g in groups], ["Placed (NOBJ): 3", "Spawned (SPWN): 1"])
        self.view.expand(groups[0])
        objs = tree.get_children(groups[0])
        self.assertEqual(len(objs), 3)
        self.assertIn("sens", tree.item(objs[0], "tags"))              # WorldProgressManager
        self.view.expand(objs[1])                                        # the lever
        props = [tree.item(i, "text") for i in tree.get_children(objs[1])]
        self.assertIn("SwitchState/SwitchPosition", props)
        comp = next(i for i in tree.get_children(objs[1]) if tree.item(i, "text") == "Health Component")
        self.assertEqual([tree.item(i, "text") for i in tree.get_children(comp)],
                         ["Health Component/AuthoritativeHealth", "Health Component/Label"])
        self.view.expand(objs[0])
        rec = next(i for i in tree.get_children(objs[0]) if tree.item(i, "text") == "WorldHooksTriggered")
        self.assertRegex(tree.item(rec, "values")[2], r"^\d+ bytes$")
        self.assertIn("ro", tree.item(rec, "tags"))

    def test_read_only_by_default(self):
        lever = self.ctx.world.object_by_key("L_World|BP_Lever_C_UAID_1")
        self.assertIsNotNone(self.view.select(lever, "SwitchState/SwitchPosition"))
        self.assertTrue(self.view.btn_edit.instate(["disabled"]))
        self.assertIsNone(self.view.edit_selected("0"))
        self.assertFalse(self.ctx.world.dirty)
        self.assertEqual(self.asked, [])
        self.assertIn("experimental", self.shown[-1])

    def test_sensitive_edit_needs_two_confirmations(self):
        self.ctx.experimental_enabled.set(True)
        w = self.ctx.world
        lever = w.object_by_key("L_World|BP_Lever_C_UAID_1")
        self.view.select(lever, "SwitchState/SwitchPosition")
        self.assertTrue(self.view.btn_edit.instate(["!disabled"]))
        self.answers = [True, False]                                    # warning yes, second no
        self.assertIsNone(self.view.edit_selected("0"))
        self.assertFalse(w.dirty)
        self.assertEqual(len(self.asked), 2)
        self.assertIn("QUEST DESYNC", self.asked[0][0])
        self.assertIn("Second confirmation", self.asked[1][0])
        self.assertTrue(all(kw.get("default") == "no" for _, kw in self.asked))
        self.answers = [False]                                          # warning declined
        self.assertIsNone(self.view.edit_selected("0"))
        self.assertEqual(len(self.asked), 3)
        self.answers = [True, True]
        self.assertTrue(self.view.edit_selected("0"))
        self.assertEqual(lever.prop("SwitchState/SwitchPosition").value, 0)
        self.assertTrue(w.dirty)
        self.assertIn("SwitchState/SwitchPosition", self.ctx.world_changes()[0])
        sel = self.view.tree.selection()[0]                             # selection kept, value redrawn
        self.assertEqual(self.view.tree.item(sel, "values")[2], "0")
        n = len(self.asked)
        self.assertFalse(self.view.edit_selected("0"))                  # unchanged: no prompt
        self.assertEqual(len(self.asked), n)

    def test_plain_edit_one_confirmation_and_validation(self):
        self.ctx.experimental_enabled.set(True)
        sp = self.ctx.world.find_objects("BP_Spawned")[0]
        self.view.select(sp, "Counts")
        self.assertIsNone(self.view.edit_selected("[1, oops]"))         # invalid: error, no prompt
        self.assertEqual(self.asked, [])
        self.assertIn("Not a valid", self.shown[-1])
        with mock.patch.object(simpledialog, "askstring", return_value="[7]"):
            self.assertTrue(self.view.edit_selected())
        self.assertEqual(len(self.asked), 1)
        self.assertNotIn("QUEST DESYNC", self.asked[0][0])
        self.assertEqual(sp.prop("Counts").value, [7])
        with mock.patch.object(simpledialog, "askstring", return_value=None):
            self.assertIsNone(self.view.edit_selected())                # cancelled
        # read-only type refused even with the toggle on
        self.view.select(self.ctx.world.progress_manager(), "DefeatedBossesInternalNames")
        self.assertTrue(self.view.btn_edit.instate(["disabled"]))
        self.assertIsNone(self.view.edit_selected("x"))

    def test_ownership_field_needs_two_confirmations(self):
        self.ctx.experimental_enabled.set(True)
        sp = self.ctx.world.find_objects("BP_Spawned")[0]                 # harmless object, "Owner" field
        self.view.select(sp, "Owner")
        self.answers = [True, False]
        self.assertIsNone(self.view.edit_selected("Someone"))
        self.assertIn("OWNERSHIP", self.asked[0][0])
        self.assertIn("Second confirmation", self.asked[1][0])
        self.answers = [True, True]
        self.assertTrue(self.view.edit_selected("Someone"))
        self.assertEqual(sp.prop("Owner").value, "Someone")

    def test_multiline_string_uses_multiline_dialog(self):
        self.ctx.experimental_enabled.set(True)
        lever = self.ctx.world.object_by_key("L_World|BP_Lever_C_UAID_1")
        WB.apply_edit(self.ctx.world, lever, "Health Component/Label", "line 1\r\nline 2")
        self.view.select(lever, "Health Component/Label")
        with mock.patch.object(self.WA, "ask_multiline", return_value="line 1\r\nline 3") as ml, \
                mock.patch.object(simpledialog, "askstring") as one_line:
            self.assertTrue(self.view.edit_selected())
        self.assertEqual(ml.call_args[0][3], "line 1\r\nline 2")
        one_line.assert_not_called()
        self.assertEqual(lever.prop("Health Component/Label").value, "line 1\r\nline 3")

    def test_huge_number_is_a_clean_error(self):
        self.ctx.experimental_enabled.set(True)
        sp = self.ctx.world.find_objects("BP_Spawned")[0]
        self.view.select(sp, "Counts")
        self.assertIsNone(self.view.edit_selected("[%s]" % ("9" * 400)))
        self.assertIn("Not a valid", self.shown[-1])
        self.assertEqual(self.asked, [])

    def test_filter_and_copy_path(self):
        self.assertEqual(len(self.view.apply_filter("authoritative", "property")), 1)
        self.assertIn("1 matching", self.view.count_var.get())
        prop_rows = [i for i, n in self.view._nodes.items() if n[0] == "prop"]
        self.assertTrue(prop_rows)                                      # matching objects open
        iid = next(i for i in prop_rows if self.view._nodes[i][2].path == "Health Component/AuthoritativeHealth")
        self.view.tree.selection_set(iid)
        self.view._on_select()
        path = self.view.copy_path()
        self.assertEqual(path, "L_World|BP_Lever_C_UAID_1|Health Component/AuthoritativeHealth")
        self.assertEqual(self.tk.clipboard_get(), path)
        self.assertEqual(self.view.apply_filter("no such thing"), [])
        self.view.clear_filter()
        self.assertEqual(len(self.view.tree.get_children()), 3)

    def test_world_reload_rebuilds(self):
        self.ctx.experimental_enabled.set(True)
        lever = self.ctx.world.object_by_key("L_World|BP_Lever_C_UAID_1")
        self.view.select(lever)
        self.ctx.reload_world()
        self.assertEqual(self.view.tree.selection(), ())
        self.ctx.close_world()
        self.assertEqual(self.view.tree.get_children(), ())
        self.assertIn("No world", self.view.count_var.get())


@unittest.skipIf(tk is None, "tkinter not available")
class ExperimentalToggleTests(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest("no display: %s" % e)
        self.tk.withdraw()
        self.addCleanup(self._destroy)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        p = mock.patch.object(S, "WORLD_SAVE_DIR", self.dir.name)
        p.start()
        self.addCleanup(p.stop)

    def _destroy(self):
        try:
            self.tk.destroy()
        except tk.TclError:
            pass

    def test_options_toggle_warns(self):
        from dragonwilds_save_editor.gui.app import App
        app = App(self.tk)
        var = app.ctx.experimental_enabled
        self.assertFalse(var.get())
        self.assertIn("Advanced browser (experimental)",
                      [app.tabs["World"].nb.tab(t, "text") for t in app.tabs["World"].nb.tabs()])
        asked = []
        with mock.patch.object(messagebox, "askyesno", side_effect=lambda t, m, **k: asked.append((m, k)) or False):
            var.set(True)
            self.assertFalse(app.on_toggle_experimental())
        self.assertFalse(var.get())
        self.assertIn("experimental world edits", asked[0][0])
        self.assertEqual(asked[0][1].get("default"), "no")
        with mock.patch.object(messagebox, "askyesno", return_value=True):
            var.set(True)
            self.assertTrue(app.on_toggle_experimental())
        adv = app.tabs["World"].advanced
        self.assertIn("EXPERIMENTAL EDITING ON", adv.mode_var.get())
        with mock.patch.object(messagebox, "askyesno") as ask:
            var.set(False)
            self.assertFalse(app.on_toggle_experimental())              # switching off: no prompt
            ask.assert_not_called()
        self.assertIn("Read-only", adv.mode_var.get())


if __name__ == "__main__":
    unittest.main()
