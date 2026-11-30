"""Tests for dragonwilds_save_editor/world_settings.py, spud's INFO/CINF edits, the World tab's
Settings panel and the app-wide experimental flag.

Synthetic worlds are built in memory (no real save needed) and always run. The real-world
tests run only when DW_TEST_WORLD names world saves; they work on temporary copies and
check round trips and edit invariants, never world-specific values.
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
from dragonwilds_save_editor import world_settings as WS  # noqa: E402

try:
    from .test_spud import VER, check_lengths, chunk, meta, prop_block, strtab, tag_map
except ImportError:  # discovered as a top-level module
    from test_spud import VER, check_lengths, chunk, meta, prop_block, strtab, tag_map

try:
    import tkinter as tk
except ImportError:  # pragma: no cover
    tk = None

FS = S.encode_fstring
F = lambda v: struct.pack("<f", v)   # noqa: E731
CUSTOM = (("Difficulty.Combat.DamageTaken", F(1.5)), ("Difficulty.Environment.FriendlyFire", b"\0\0\0\0"),
          ("Difficulty.Survival.MaxPlayers", F(4.0)))          # one map = one value type (float)
INT_CUSTOM = (("Difficulty.Combat.Level", struct.pack("<i", 2)), ("Difficulty.Survival.MaxPlayers", struct.pack("<i", 4)),
              ("Difficulty.Environment.FriendlyFire", b"\0\0\0\0"))
ZERO_CUSTOM = (("Difficulty.A.One", b"\0\0\0\0"), ("Difficulty.A.Two", b"\0\0\0\0"))


def build_settings_world(mode=3, custom=CUSTOM, header_only=(), name="Test World", password="",
                         crossplay=0, stored_time=1440.0 * 3 + 600.5, with_clock=True, header_custom=None,
                         raw_cinf=None):
    """A tiny SPUD world with the settings layout of the real saves (synthetic values)."""
    hc = dict(custom if header_custom is None else header_custom)
    hc.update(dict(header_only))
    table = [("VERSION", struct.pack("<I", 9)), ("WorldName", FS(name)), ("WorldMapName", FS("L_World")),
             ("FriendlyFire", b"\0"), ("SurvivalDifficulty", struct.pack("<I", mode)),
             ("HardcoreState", struct.pack("<I", 1))]
    table += list(hc.items())
    table += [("TimeOfSave", bytes(8)), ("SessionPrivacy", bytes(4)), ("SessionPasswd", FS(password)),
              ("CrossplayEnabled", struct.pack("<I", crossplay)), ("Meta_SaveFileRevision", struct.pack("<I", 3))]
    cinf = strtab([k for k, _ in table]) + prop_block([v for _, v in table])
    if raw_cinf is not None:
        cinf = raw_cinf
    info_hdr = b"\x08\x00" + VER + b"\0\0\0\0" + b"\xff" + b"\0\0\0\0" + FS("2026-11-25T00:00:00.000Z")
    info = chunk(b"INFO", info_hdr + chunk(b"CINF", cinf))
    gclasses = ["/Script/Dominion.PersistenceSubsystem"]
    gprops = ["WorldSaveSettings", "WorldName", "WorldSlotName", "SurvivalDifficulty", "HardcoreState",
              "CustomDifficultySettings", "SaveFileRevision"]
    gdefs = {gclasses[0]: [("WorldName", "WorldSaveSettings", 30), ("WorldSlotName", "WorldSaveSettings", 30),
                           ("SurvivalDifficulty", "WorldSaveSettings", 1), ("HardcoreState", "WorldSaveSettings", 1),
                           ("CustomDifficultySettings", "WorldSaveSettings", 64),
                           ("SaveFileRevision", "WorldSaveSettings", 6)]}
    gobj = chunk(b"NOBJ", struct.pack("<I", 0) + FS("DomPersistence") + b"\0\0\0\0" + VER + chunk(
        b"PROP", prop_block([FS(name), FS(name), struct.pack("<H", mode), struct.pack("<H", 1),
                             tag_map(list(custom)), struct.pack("<i", 3)])))
    glai = chunk(b"GLAI", chunk(b"LVNI", strtab(["L_World"])) + FS("Actor_1") + struct.pack("<I", 0))
    glob = chunk(b"GLOB", FS("L_World") + meta(gclasses, gprops, gdefs) + chunk(b"GOBS", gobj) + glai)
    classes = ["/Game/Gameplay/World/Time/BP_InGameTimeActor.BP_InGameTimeActor_C"]
    props = ["StoredTime", "bCanBeDamaged"]
    objs = b""
    if with_clock:
        objs = chunk(b"NOBJ", struct.pack("<I", 0) + FS("BP_InGameTimeActor_C_UAID_1") + b"\0\0\0\0" + VER +
                     chunk(b"PROP", prop_block([F(stored_time), b"\x01"])))
    m = meta(classes, props, {classes[0]: [("StoredTime", None, 8), ("bCanBeDamaged", None, 0)]})
    levl = chunk(b"LEVL", FS("L_World") + VER + m + chunk(b"LATS", objs) + chunk(b"SATS", b"") +
                 chunk(b"DATS", b""))
    return chunk(b"SAVE", info + glob + chunk(b"LVLS", levl))


def world(**kw):
    return S.WorldFile.from_bytes(build_settings_world(**kw))


def reparse(w):
    out = w.to_bytes()
    check_lengths(out)
    w2 = S.WorldFile.validate_bytes(out)
    w._verify_new(w2)
    return w2


class ReadTests(unittest.TestCase):
    def test_reads_every_setting(self):
        s = WS.WorldSettings(world(password="hunter2", crossplay=1))
        self.assertEqual(s.name(), "Test World")
        self.assertEqual(s.name_copies(), {"header": "Test World", "settings": "Test World"})
        self.assertEqual(s.slot_name(), "Test World")
        self.assertEqual(s.password(), "hunter2")
        self.assertTrue(s.crossplay())
        self.assertEqual(s.clock(), (3, 10, 0))
        self.assertEqual(s.mode(), (3, "Custom"))
        self.assertTrue(s.is_custom())
        self.assertTrue(s.mode_consistent())
        self.assertEqual(s.hardcore_state(), 1)
        cs = {c.tag: c for c in s.custom_settings()}
        self.assertEqual(list(cs), [t for t, _ in CUSTOM])
        self.assertEqual((cs["Difficulty.Combat.DamageTaken"].kind, cs["Difficulty.Combat.DamageTaken"].value),
                         ("float", 1.5))
        self.assertEqual({c.kind for c in cs.values()}, {"float"})               # one kind per map
        self.assertEqual(cs["Difficulty.Survival.MaxPlayers"].value, 4.0)
        self.assertEqual(cs["Difficulty.Survival.MaxPlayers"].kind_label, "float?")
        self.assertTrue(all(c.consistent for c in cs.values()))
        self.assertIsNone(s.custom_read_only_reason())

    def test_summary_never_contains_password(self):
        s = WS.WorldSettings(world(password="hunter2"))
        d = s.summary()
        self.assertTrue(d["password_set"])
        self.assertNotIn("hunter2", repr(d))

    def test_standard_world_is_read_only(self):
        s = WS.WorldSettings(world(mode=0, custom=CUSTOM[1:2]))
        self.assertEqual(s.mode(), (0, "Standard"))
        self.assertFalse(s.is_custom())
        self.assertIn("Standard", s.custom_read_only_reason())
        before = s.world.to_bytes()
        with self.assertRaises(WS.ReadOnlyError):
            s.set_custom("Difficulty.Environment.FriendlyFire", 1)
        self.assertFalse(s.world.dirty)
        self.assertEqual(s.world.to_bytes(), before)

    def test_unknown_mode_label(self):
        self.assertEqual(WS.mode_label(7), "Unknown (7)")
        self.assertEqual(WS.mode_label(None), "Unknown")
        self.assertEqual(WS.mode_display(3), "Custom (code 3, inferred)")
        self.assertEqual(WS.mode_display(0), "Standard (code 0)")
        self.assertEqual(WS.mode_display(None), "Unknown")

    def test_int_map(self):
        s = WS.WorldSettings(world(custom=INT_CUSTOM))
        cs = {c.tag: c for c in s.custom_settings()}
        self.assertEqual({c.kind for c in cs.values()}, {"int"})                 # zero entry follows the map
        self.assertEqual(cs["Difficulty.Combat.Level"].value, 2)
        self.assertEqual(cs["Difficulty.Environment.FriendlyFire"].kind_label, "int?")
        s.set_custom("Difficulty.Environment.FriendlyFire", 1)
        self.assertEqual(s.world.custom_info()["Difficulty.Environment.FriendlyFire"], struct.pack("<i", 1))
        with self.assertRaises(WS.SettingsError):
            s.set_custom("Difficulty.Combat.Level", 1.5)

    def test_all_zero_map_is_read_only(self):
        s = WS.WorldSettings(world(custom=ZERO_CUSTOM))
        self.assertEqual({c.kind for c in s.custom_settings()}, {"unknown"})
        with self.assertRaises(WS.ReadOnlyError):
            s.set_custom("Difficulty.A.One", 1)
        self.assertFalse(s.world.dirty)

    def test_map_kind(self):
        self.assertEqual(WS.map_kind([F(1.0), struct.pack("<i", 3)]), "int")
        self.assertEqual(WS.map_kind([F(1.0), b"\0\0\0\0", None]), "float")
        self.assertEqual(WS.map_kind([b"\0\0\0\0"]), "unknown")


class RoundTripTests(unittest.TestCase):
    def test_noop_sets_are_byte_exact(self):
        raw = build_settings_world(password="pw", crossplay=1)
        w = S.WorldFile.from_bytes(raw)
        s = WS.WorldSettings(w)
        s.set_name(s.name())
        s.set_password(s.password())
        s.set_crossplay(s.crossplay())
        s.set_clock(*s.clock()[1:])
        for c in s.custom_settings():
            s.set_custom(c.tag, c.value)
        self.assertFalse(w.dirty)
        self.assertEqual(w.to_bytes(), raw)
        self.assertEqual(w.to_bytes(rebuild=True), raw)

    def test_encode_custom_info_inverse(self):
        w = world()
        cinf = w.root.child(b"INFO").child(b"CINF").data
        self.assertEqual(S.WorldFile.encode_custom_info(w.custom_info()), bytes(cinf))


class EditTests(unittest.TestCase):
    def test_name_edits_both_copies_and_keeps_slot(self):
        w = world()
        s = WS.WorldSettings(w)
        warnings = s.set_name("  A Much Longer World Name  ")
        self.assertTrue(warnings)
        self.assertTrue(w.dirty)
        s2 = WS.WorldSettings(reparse(w))
        self.assertEqual(s2.name_copies(), {"header": "A Much Longer World Name",
                                            "settings": "A Much Longer World Name"})
        self.assertEqual(s2.slot_name(), "Test World")
        self.assertEqual(s2.world.world_name(), "A Much Longer World Name")

    def test_name_validation(self):
        s = WS.WorldSettings(world())
        for bad in ("", "   ", "a/b", "x" * 65, "tab\there", 5):
            with self.assertRaises(WS.SettingsError):
                s.set_name(bad)
        self.assertFalse(s.world.dirty)

    def test_password_set_and_remove(self):
        w = world()
        s = WS.WorldSettings(w)
        s.set_password("s3cret")
        w2 = reparse(w)
        self.assertEqual(WS.WorldSettings(w2).password(), "s3cret")
        s2 = WS.WorldSettings(w2)
        s2.set_password("")
        self.assertEqual(WS.WorldSettings(reparse(w2)).password(), "")
        self.assertEqual(w2.custom_info()["SessionPasswd"], b"\0\0\0\0")

    def test_password_errors_do_not_echo_it(self):
        s = WS.WorldSettings(world())
        for bad in ("bad\npass", "été", "y" * 65):
            with self.assertRaises(WS.SettingsError) as cm:
                s.set_password(bad)
            self.assertNotIn(bad, str(cm.exception))

    def test_crossplay(self):
        w = world(crossplay=0)
        s = WS.WorldSettings(w)
        s.set_crossplay(True)
        self.assertEqual(w.custom_info()["CrossplayEnabled"], b"\x01\0\0\0")
        self.assertTrue(WS.WorldSettings(reparse(w)).crossplay())
        with self.assertRaises(WS.SettingsError):
            s.set_crossplay(1)
        odd = world(crossplay=7)
        self.assertIsNone(WS.WorldSettings(odd).crossplay())
        with self.assertRaises(WS.SettingsError):
            WS.WorldSettings(odd).set_crossplay(False)
        self.assertFalse(odd.dirty)

    def test_clock_keeps_day(self):
        w = world(stored_time=1440.0 * 266 + 1065.8)
        s = WS.WorldSettings(w)
        self.assertEqual(s.clock(), (266, 17, 45))
        with self.assertRaises(WS.SettingsError):
            s.set_clock(6, 30)                                   # backwards: refused
        with self.assertRaises(WS.SettingsError):
            s.set_clock(17, 44)
        self.assertFalse(w.dirty)
        self.assertTrue(s.set_clock(17, 45))                    # unchanged: warnings, no edit
        self.assertFalse(w.dirty)
        s.set_clock(20, 15)
        self.assertEqual(WS.WorldSettings(reparse(w)).clock(), (266, 20, 15))
        self.assertEqual(WS.WorldSettings(w).stored_time(), 1440.0 * 266 + 1215)
        for h, m in ((24, 0), (-1, 0), (0, 60), (21.5, 0), (True, 0)):
            with self.assertRaises(WS.SettingsError):
                s.set_clock(h, m)

    def test_no_clock(self):
        s = WS.WorldSettings(world(with_clock=False))
        self.assertIsNone(s.clock())
        with self.assertRaises(WS.SettingsError):
            s.set_clock(1, 2)

    def test_custom_value_edits_both_copies(self):
        w = world()
        s = WS.WorldSettings(w)
        warnings = s.set_custom("Difficulty.Combat.DamageTaken", "2.25")
        self.assertTrue(any("inferred" in x for x in warnings))
        s.set_custom("Survival.MaxPlayers", 6)                    # short name works too
        w2 = reparse(w)
        cs = {c.tag: c for c in WS.WorldSettings(w2).custom_settings()}
        self.assertEqual(cs["Difficulty.Combat.DamageTaken"].value, 2.25)
        self.assertEqual(cs["Difficulty.Survival.MaxPlayers"].value, 6)
        self.assertTrue(all(c.consistent for c in cs.values()))
        self.assertEqual(w2.custom_info()["Difficulty.Survival.MaxPlayers"], F(6.0))

    def test_custom_validation(self):
        s = WS.WorldSettings(world())
        for tag, bad in (("Difficulty.Combat.DamageTaken", "abc"), ("Difficulty.Combat.DamageTaken", "inf"),
                         ("Difficulty.Combat.DamageTaken", 1e12), ("Difficulty.Combat.DamageTaken", True),
                         ("Difficulty.Nope", 1)):
            with self.assertRaises(WS.SettingsError):
                s.set_custom(tag, bad)
        self.assertFalse(s.world.dirty)
        warnings = s.set_custom("Difficulty.Combat.DamageTaken", -1)
        self.assertTrue(any("range" in x for x in warnings))
        self.assertTrue(any("Negative" in x for x in warnings))

    def test_header_only_key_is_read_only(self):
        s = WS.WorldSettings(world(header_only=(("Difficulty.Extra.Only", F(1.0)),)))
        c = s.custom_setting("Difficulty.Extra.Only")
        self.assertEqual(c.copies, ["header"])
        with self.assertRaises(WS.ReadOnlyError):
            s.set_custom("Difficulty.Extra.Only", 2)

    def test_mismatched_copies_are_reunited(self):
        hdr = (("Difficulty.Combat.DamageTaken", F(3.0)),) + CUSTOM[1:]
        w = world(header_custom=hdr)
        s = WS.WorldSettings(w)
        self.assertFalse(s.custom_setting("Difficulty.Combat.DamageTaken").consistent)
        warnings = s.set_custom("Difficulty.Combat.DamageTaken", 1.5)   # = the settings copy
        self.assertTrue(any("disagreed" in x for x in warnings))
        self.assertTrue(WS.WorldSettings(reparse(w)).custom_setting("Difficulty.Combat.DamageTaken").consistent)


class SpudCinfTests(unittest.TestCase):
    def test_unknown_key_and_noop(self):
        w = world()
        with self.assertRaises(KeyError):
            w.set_custom_info("NoSuchKey", b"")
        self.assertFalse(w.set_custom_info("CrossplayEnabled", b"\0\0\0\0"))
        self.assertFalse(w.dirty)

    def test_verify_catches_unexpected_cinf_change(self):
        w = world()
        w.set_custom_info("CrossplayEnabled", b"\x01\0\0\0")
        good = reparse(w)
        self.assertTrue(good.custom_info()["CrossplayEnabled"] == b"\x01\0\0\0")
        other = world(password="x")                       # a different CINF value, no edit recorded
        with self.assertRaises(S.FormatError):
            w._verify_new(other)

    def test_undecodable_cinf_still_saves_other_edits(self):
        raw_cinf = struct.pack("<I", 3) + b"\xff" * 9                 # a CINF that doesn't decode
        w = world(raw_cinf=raw_cinf)
        s = WS.WorldSettings(w)
        self.assertEqual(s.name(), "Test World")                    # from WorldSaveSettings
        with self.assertRaises(WS.SettingsError):
            s.set_name("Other")                                     # would only reach one copy
        self.assertFalse(w.dirty)
        s.set_clock(23, 0)
        w2 = S.WorldFile.validate_bytes(w.to_bytes())
        w._verify_new(w2)                                           # raw CINF compare: OK
        self.assertEqual(bytes(w2._cinf_chunk().data), raw_cinf)

    def test_save_writes_cinf_edit(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "World.sav")
            with open(path, "wb") as f:
                f.write(build_settings_world())
            with mock.patch.object(S, "_game_is_running", return_value=False), \
                    mock.patch.object(S, "_snapshot_saves", return_value="SNAP"):
                w = S.WorldFile(path)
                WS.WorldSettings(w).set_name("Saved Name")
                WS.WorldSettings(w).set_crossplay(True)
                res = w.save()
            self.assertTrue(res["written"])
            self.assertEqual(res["edits"], 3)
            s = WS.WorldSettings(S.WorldFile(path))
            self.assertEqual(s.name_copies(), {"header": "Saved Name", "settings": "Saved Name"})
            self.assertTrue(s.crossplay())
            self.assertFalse(w.dirty)


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
@unittest.skipIf(tk is None, "tkinter not available")
class PanelTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest("no display: %s" % e)
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from dragonwilds_save_editor.gui import context as C
        from dragonwilds_save_editor.gui import world_settings_panel as P
        self.P = P
        self.ctx = C.AppContext(self.root)
        self.ctx.game = H.game_data()

    def load(self, **kw):
        path = os.path.join(self.tmp.name, "World.sav")
        with open(path, "wb") as f:
            f.write(build_settings_world(**kw))
        self.ctx.load_world(path)
        return path

    def test_flag_defaults_off_and_gates_edits(self):
        self.assertFalse(self.ctx.experimental_enabled.get())
        self.load(password="hunter2")
        panel = self.P.WorldSettingsPanel(self.root, self.ctx)
        self.assertEqual(panel.name_var.get(), "Test World")
        self.assertEqual(panel.e_pw.cget("show"), "*")
        self.assertTrue(panel.btn_apply.instate(["disabled"]))
        panel.name_var.set("Other")
        with mock.patch.object(self.P.messagebox, "showinfo") as info:
            self.assertIsNone(panel.apply(confirm=False))
        info.assert_called_once()
        self.assertFalse(self.ctx.world_dirty)
        self.ctx.experimental_enabled.set(True)            # trace -> refill, buttons enabled
        self.assertTrue(panel.btn_apply.instate(["!disabled"]))

    def test_apply_and_password_never_in_notes(self):
        self.load(password="hunter2")
        self.ctx.experimental_enabled.set(True)
        messages = []
        self.ctx._status = messages.append
        panel = self.P.WorldSettingsPanel(self.root, self.ctx)
        panel.reveal_var.set(True)
        panel._apply_reveal()
        self.assertEqual(panel.e_pw.cget("show"), "")
        panel.name_var.set("Renamed")
        panel.pw_var.set("n3wpass")
        panel.cross_var.set(True)
        panel.hour_var.set("11")
        panel.minute_var.set("05")
        done = panel.apply(confirm=False)
        self.assertEqual(len(done), 4)
        s = WS.WorldSettings(self.ctx.world)
        self.assertEqual((s.name(), s.password(), s.crossplay(), s.clock()[1:]), ("Renamed", "n3wpass", True, (11, 5)))
        text = " ".join(self.ctx.world_changes() + messages)
        for secret in ("hunter2", "n3wpass"):
            self.assertNotIn(secret, text)
        self.assertEqual(panel.pending_changes(), [])         # form refilled from the world

    def test_bad_input_changes_nothing(self):
        self.load()
        self.ctx.experimental_enabled.set(True)
        panel = self.P.WorldSettingsPanel(self.root, self.ctx)
        panel.name_var.set("bad/name")
        panel.hour_var.set("07")
        with mock.patch.object(self.P.messagebox, "showerror") as err:
            self.assertIsNone(panel.apply(confirm=False))
        err.assert_called_once()
        self.assertFalse(self.ctx.world_dirty)

    def test_mode_shown_as_inferred(self):
        self.load()
        panel = self.P.WorldSettingsPanel(self.root, self.ctx)
        self.assertIn("Custom (code 3, inferred)", panel.mode_var.get())
        self.assertEqual(panel.custom_tree.set("s0", "type"), "float?")

    def test_name_whitespace_and_backwards_clock(self):
        self.load()
        self.ctx.experimental_enabled.set(True)
        panel = self.P.WorldSettingsPanel(self.root, self.ctx)
        panel.name_var.set(" Test World ")
        self.assertEqual(panel.pending_changes(), [])            # untouched name is not stripped
        panel.hour_var.set("09")                                  # world is at 10:00
        with mock.patch.object(self.P.messagebox, "showerror") as err:
            self.assertIsNone(panel.apply(confirm=False))
        err.assert_called_once()
        self.assertFalse(self.ctx.world_dirty)

    def test_half_typed_values_survive_other_edits(self):
        self.load()
        self.ctx.experimental_enabled.set(True)
        panel = self.P.WorldSettingsPanel(self.root, self.ctx)
        panel.name_var.set("Half typ")
        self.ctx.mark_world_dirty("another tab's edit")           # world_event "edit"
        self.assertEqual(panel.name_var.get(), "Half typ")
        self.ctx.reload_world()                                   # a reload resets the form
        self.assertEqual(panel.name_var.get(), "Test World")

    def test_library_errors_are_caught_and_partial_edits_marked(self):
        self.load()
        self.ctx.experimental_enabled.set(True)
        panel = self.P.WorldSettingsPanel(self.root, self.ctx)
        panel.cross_var.set(True)
        panel.hour_var.set("12")
        with mock.patch.object(WS.WorldSettings, "set_clock", side_effect=S.FormatError("boom")), \
                mock.patch.object(self.P.messagebox, "showerror") as err:
            done = panel.apply(confirm=False)
        err.assert_called_once()
        self.assertEqual(done, ["Crossplay: on"])
        self.assertEqual(self.ctx.world_changes(), ["Crossplay: on"])

    def test_decode_failure_clears_form(self):
        self.load(raw_cinf=struct.pack("<I", 3) + b"\xff" * 9)
        panel = self.P.WorldSettingsPanel(self.root, self.ctx)
        with mock.patch.object(WS.WorldSettings, "clock", side_effect=S.FormatError("bad")):
            self.ctx.reload_world()
        self.assertEqual(panel.name_var.get(), "")
        self.assertIn("Could not decode", panel.custom_note.get())

    def test_custom_edit_and_standard_refusal(self):
        self.load()
        self.ctx.experimental_enabled.set(True)
        panel = self.P.WorldSettingsPanel(self.root, self.ctx)
        self.assertEqual(len(panel.custom_tree.get_children()), len(CUSTOM))
        old = panel.set_custom("Difficulty.Combat.DamageTaken", "0.5", confirm=False)
        self.assertEqual(old, 1.5)
        self.assertTrue(self.ctx.world_dirty)
        self.load(mode=0)
        with mock.patch.object(self.P.messagebox, "showinfo") as info:
            self.assertIsNone(panel.set_custom("Difficulty.Combat.DamageTaken", "0.5", confirm=False))
        info.assert_called_once()
        self.assertIn("read-only", panel.custom_note.get())

    def test_world_tab_has_settings_subtab(self):
        from dragonwilds_save_editor.gui.world_tab import WorldTab
        self.load()
        tab = WorldTab(self.root, self.ctx)
        labels = [tab.nb.tab(t, "text") for t in tab.nb.tabs()]
        self.assertIn("Settings (experimental)", labels)
        # Display order: the gated and ownership views first, the diagnostics last.
        self.assertEqual(labels, ["Settings (experimental)", "Ownership", "Containers (experimental)",
                                  "Defeated bosses", "Progress tags", "Lodestones", "Cached characters",
                                  "Find objects", "Advanced browser (experimental)",
                                  "Stations / weather / events (experimental)"])
        self.assertEqual(tab.nb.index(tab.nb.select()), 0)

    def test_non_edit_world_events_keep_the_form(self):
        # "Allow saving anyway" (readonly) and a new file written elsewhere (created) keep the
        # same world in memory: what is half typed in the form stays.
        self.load()
        self.ctx.experimental_enabled.set(True)
        panel = self.P.WorldSettingsPanel(self.root, self.ctx)
        panel.name_var.set("Half typed")
        for event in ("readonly", "created"):
            self.ctx.refresh_world(event)
            self.assertEqual(panel.name_var.get(), "Half typed", event)
        self.ctx.reload_world()                                   # a reload resets the form
        self.assertEqual(panel.name_var.get(), "Test World")

    def test_options_menu_toggle_warns(self):
        from dragonwilds_save_editor.gui import app as A
        a = A.App(self.root)
        menubar = self.root.nametowidget(self.root.cget("menu"))
        labels = [menubar.entrycget(i, "label") for i in range(menubar.index("end") + 1)
                  if menubar.type(i) == "cascade"]
        self.assertIn("Options", labels)
        a.ctx.experimental_enabled.set(True)
        with mock.patch.object(A.messagebox, "askyesno", return_value=False) as ask:
            self.assertFalse(a.on_toggle_experimental())
        ask.assert_called_once()
        self.assertFalse(a.ctx.experimental_enabled.get())
        a.ctx.experimental_enabled.set(True)
        with mock.patch.object(A.messagebox, "askyesno", return_value=True):
            self.assertTrue(a.on_toggle_experimental())
        a.ctx.experimental_enabled.set(False)                  # turning off never asks
        with mock.patch.object(A.messagebox, "askyesno") as ask:
            self.assertFalse(a.on_toggle_experimental())
        ask.assert_not_called()


class HeadlessContextTests(unittest.TestCase):
    def test_flag_without_tk_root(self):
        from dragonwilds_save_editor.gui import context as C
        with mock.patch.object(C.tk, "BooleanVar", side_effect=RuntimeError("no root")):
            ctx = C.AppContext(None)
        self.assertFalse(ctx.experimental_enabled.get())
        ctx.experimental_enabled.set(True)
        self.assertTrue(ctx.experimental_enabled.get())


# ---------------------------------------------------------------------------
# Real worlds (DW_TEST_WORLD)
# ---------------------------------------------------------------------------
WORLDS = H.test_worlds()


@unittest.skipUnless(WORLDS, "set DW_TEST_WORLD to world .sav file(s) to run real-world tests")
class RealWorldSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = {p: H.read_bytes(p) for p in WORLDS}

    def tearDown(self):
        for p, raw in self.src.items():
            self.assertEqual(H.read_bytes(p), raw, "a DW_TEST_WORLD original changed")

    def copy(self, src):
        dst = os.path.join(self.tmp.name, "w%d.sav" % WORLDS.index(src))
        shutil.copyfile(src, dst)
        return dst

    def test_read_and_noop_round_trip(self):
        for src in WORLDS:
            with self.subTest(world=WORLDS.index(src)):
                raw = self.src[src]
                w = S.WorldFile.from_bytes(raw)
                s = WS.WorldSettings(w)
                self.assertEqual(S.WorldFile.encode_custom_info(w.custom_info()),
                                 bytes(w.root.child(b"INFO").child(b"CINF").data))
                s.summary()
                if s.name() is not None:
                    s.set_name(s.name())
                if s.password() is not None:
                    s.set_password(s.password())
                if s.crossplay() is not None:
                    s.set_crossplay(s.crossplay())
                if s.clock() is not None:
                    s.set_clock(*s.clock()[1:])
                if s.custom_read_only_reason() is None:
                    for c in s.custom_settings():
                        if c.consistent and c.kind != "unknown":
                            s.set_custom(c.tag, c.value)
                self.assertFalse(w.dirty)
                self.assertEqual(w.to_bytes(), raw)

    def test_edit_and_save_copy(self):
        for src in WORLDS:
            with self.subTest(world=WORLDS.index(src)):
                path = self.copy(src)
                with mock.patch.object(S, "_game_is_running", return_value=False), \
                        mock.patch.object(S, "_snapshot_saves", return_value="SNAP"):
                    w = S.WorldFile(path)
                    s = WS.WorldSettings(w)
                    before = s.summary()
                    s.set_name("Edited Test World")
                    if s.password() is not None:
                        s.set_password("pw123")
                    if s.crossplay() is not None:
                        s.set_crossplay(not s.crossplay())
                    target = None
                    if s.clock() is not None:
                        _d, h, m = s.clock()
                        target = (h, m + 1) if m < 59 else ((h + 1, 0) if h < 23 else (h, m))
                        s.set_clock(*target)
                    if s.custom_read_only_reason():
                        for c in s.custom_settings():
                            with self.assertRaises(WS.ReadOnlyError):
                                s.set_custom(c.tag, 1)
                    self.assertTrue(w.save()["written"])
                s2 = WS.WorldSettings(S.WorldFile(path))
                self.assertEqual(s2.name_copies()["settings"] or s2.name_copies()["header"], "Edited Test World")
                if before["crossplay"] is not None:
                    self.assertEqual(s2.crossplay(), not before["crossplay"])
                if target is not None:
                    self.assertEqual(s2.clock(), (before["clock"][0],) + target)
                self.assertEqual(s2.mode(), (before["mode"], before["mode_label"]))
                self.assertEqual(s2.slot_name(), before["slot_name"])


if __name__ == "__main__":
    unittest.main()
