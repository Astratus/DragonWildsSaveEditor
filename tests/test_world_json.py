"""Tests for dragonwilds_save_editor/world_json.py (station, weather and world-event JSON embedded
in world properties) and its GUI view (gui/world_advanced.EmbeddedJsonView).

A SYNTHETIC world (built here with tests/test_spud's chunk helpers) holds a weather actor, a world
event manager, a station and a chest, with hand-written JSON in the game's format and obviously
made-up values. The real-world tests run only when DW_TEST_WORLD names world saves (temporary
copies only).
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
from dragonwilds_save_editor import world_json as WJ  # noqa: E402

try:
    from .test_spud import CORA, FS, VER, chunk, meta, prop_block
except ImportError:  # discovered as a top-level module
    from test_spud import CORA, FS, VER, chunk, meta, prop_block

try:
    import tkinter as tk
    from tkinter import messagebox
except ImportError:  # pragma: no cover
    tk = None

WORLDS = H.test_worlds()

WEATHER = ('{\r\n\t"Version": 86,\r\n\t"Definitions": [\r\n\t\t{\r\n\t\t\t"WeatherName": "base",\r\n'
           '\t\t\t"WeatherData":\r\n\t\t\t{\r\n\t\t\t\t"ALT_PROFILE": true,\r\n'
           '\t\t\t\t"TYPE": "EWeatherType::Rain_Light",\r\n\t\t\t\t"DAY_COUNT": 3,\r\n'
           '\t\t\t\t"REMAINING_TIME": 1234.5\r\n\t\t\t}\r\n\t\t}\r\n\t]\r\n}')
EVENTS = ('{\r\n\t"Version": 86,\r\n\t"Definitions": [\r\n\t\t{\r\n\t\t\t"EventName": "raid_1",\r\n'
          '\t\t\t"EventData":\r\n\t\t\t{\r\n\t\t\t\t"Triggers": [\r\n\t\t\t\t\t{\r\n'
          '\t\t\t\t\t\t"TriggerName": "cooldown",\r\n\t\t\t\t\t\t"TriggerData":\r\n\t\t\t\t\t\t{\r\n'
          '\t\t\t\t\t\t\t"CurrentValue": false,\r\n\t\t\t\t\t\t\t"TriggerTime": "+3.01:02:03.004"\r\n'
          '\t\t\t\t\t\t}\r\n\t\t\t\t\t}\r\n\t\t\t\t]\r\n\t\t\t}\r\n\t\t}\r\n\t]\r\n}')
STATION = ('{\r\n\t"Version": 86,\r\n\t"Resources":\r\n\t{\r\n\t\t"MaxSlotIndex": -1\r\n\t},\r\n'
           '\t"Output":\r\n\t{\r\n\t},\r\n\t"Ratios": [ 0.5, 2 ],\r\n\t"FuelTimeRemaining": -1,\r\n'
           '\t"RecipeTimeRemaining": 12.5\r\n}')
INVENTORY = '{\r\n\t"Version": 86,\r\n\t"MaxSlotIndex": -1\r\n}'


def build_json_world():
    classes = ["/Game/W/BP_WeatherActor.BP_WeatherActor_C", "/Game/E/BP_WorldEventManager.BP_WorldEventManager_C",
               "/Game/S/BP_Station_Smelter.BP_Station_Smelter_C", "/Game/C/BP_Chest.BP_Chest_C",
               "/Script/Dominion.ProcessingStation"]
    props = ["WeathersJSONData", "DefinitionsJSONData", "LastEventStartTimespan", "Ticks", "bCanBeDamaged",
             "ProcessingStation", "CustomSaveData", "JsonInventory", "Label"]
    defs = {
        classes[0]: [("WeathersJSONData", None, 30), ("bCanBeDamaged", None, 0)],
        classes[1]: [("Ticks", "LastEventStartTimespan", 7), ("DefinitionsJSONData", None, 30)],
        classes[2]: [("ProcessingStation", None, 40), ("JsonInventory", None, 30), ("Label", None, 30)],
        classes[3]: [("JsonInventory", None, 30)],
        classes[4]: [("CustomSaveData", None, 30)],
    }
    m = meta(classes, props, defs)

    def nobj(cid, name, values):
        return chunk(b"NOBJ", struct.pack("<I", cid) + FS(name) + b"\0\0\0\0" + VER + CORA +
                     chunk(b"PROP", prop_block(values)))
    comp = struct.pack("<I", 4) + prop_block([FS(STATION)])
    objs = (nobj(0, "Weather_1", [FS(WEATHER), b"\x01"]) +
            nobj(1, "WorldEventManager_1", [struct.pack("<q", 5), FS(EVENTS)]) +
            nobj(2, "BP_Station_Smelter_C_1", [comp, FS(INVENTORY), FS("not json")]) +
            nobj(3, "BP_Chest_C_1", [FS(INVENTORY)]))
    levl = chunk(b"LEVL", FS("L_World") + VER + m + chunk(b"LATS", objs) + chunk(b"SATS", b"") + chunk(b"DATS", b""))
    return chunk(b"SAVE", chunk(b"LVLS", levl))


class CodecTests(unittest.TestCase):
    def test_round_trip(self):
        for text in (WEATHER, EVENTS, STATION, INVENTORY, INVENTORY.replace("\r\n", "\n"), STATION + "\r\n"):
            self.assertEqual(WJ.dumps(WJ.loads(text), text), text)
            self.assertEqual(WJ.validate(text, text), text)
            # the editor shows LF; validating that unchanged text still gives the game's bytes
            self.assertEqual(WJ.validate(text, text.replace("\r\n", "\n")), text)
            # any whitespace layout is re-written in the game's format
            self.assertEqual(WJ.validate(text, text.replace("\r\n", " ").replace("\t", "")), text)

    def test_value_edits(self):
        out = WJ.validate(WEATHER, WEATHER.replace("1234.5", "100").replace('"DAY_COUNT": 3', '"DAY_COUNT": 7')
                          .replace("true", "false").replace("Rain_Light", "Sunny"))
        d = WJ.loads(out)["Definitions"][0]["WeatherData"]
        self.assertEqual((d["REMAINING_TIME"], d["DAY_COUNT"], d["ALT_PROFILE"], d["TYPE"]),
                         (100.0, 7, False, "EWeatherType::Sunny"))
        self.assertIn('"REMAINING_TIME": 100\r\n', out)                       # %.17g style
        out = WJ.validate(STATION, STATION.replace("12.5", "0.1").replace("[ 0.5, 2 ]", "[0.5,3]"))
        self.assertIn('"RecipeTimeRemaining": 0.10000000000000001', out)       # changed: game format
        self.assertIn('"Ratios": [ 0.5, 3 ]', out)                              # unchanged 0.5 kept
        self.assertEqual(out.count("\r\n"), STATION.count("\r\n"))
        out = WJ.validate(EVENTS, EVENTS.replace("+3.01:02:03.004", "-0.00:00:01.500"))
        self.assertIn('"TriggerTime": "-0.00:00:01.500"', out)

    def test_number_leaves_int_float(self):
        out = WJ.validate(STATION, STATION.replace('"FuelTimeRemaining": -1', '"FuelTimeRemaining": 30.5'))
        self.assertIn('"FuelTimeRemaining": 30.5,\r\n', out)                    # whole -> fractional
        out = WJ.validate(STATION, STATION.replace("12.5", "40"))
        self.assertIn('"RecipeTimeRemaining": 40\r\n', out)                    # fractional -> whole
        out = WJ.validate(WEATHER, WEATHER.replace('"DAY_COUNT": 3', '"DAY_COUNT": 3.0'))
        self.assertEqual(out, WEATHER)                                         # same value: original text
        out = WJ.validate(WEATHER, WEATHER.replace("1234.5", "1234.50"))
        self.assertEqual(out, WEATHER)
        out = WJ.validate(WEATHER, WEATHER.replace('"DAY_COUNT": 3', '"DAY_COUNT": 1e15'))
        self.assertIn('"DAY_COUNT": 1000000000000000,\r\n', out)                # the bound itself is allowed

    def test_shape_and_value_errors(self):
        bad = [
            (WEATHER, WEATHER.replace('"DAY_COUNT": 3', '"DAY_COUNT": "3"'), "now a string"),
            (WEATHER, WEATHER.replace("true", "1"), "boolean"),
            (WEATHER, WEATHER.replace('"base"', "null"), "now a null"),
            (WEATHER, WEATHER.replace('"TYPE"', '"KIND"'), "keys must stay the same"),
            (WEATHER, WEATHER.replace('"Version": 86,', '"Version": 86, "Extra": 1,'), "keys must stay"),
            (WEATHER, WEATHER.replace('"DAY_COUNT": 3', '"DAY_COUNT": 1000000000000001'), "out of range"),
            (WEATHER, WEATHER.replace('"DAY_COUNT": 3', '"DAY_COUNT": %s' % ("9" * 400)), "out of range"),
            (WEATHER, WEATHER.replace("1234.5", "-2e15"), "at most"),
            (WEATHER, WEATHER.replace("Rain_Light", "Rain Light"), "EWeatherType::Value"),
            (WEATHER, WEATHER.replace("EWeatherType::Rain_Light", "Sunny"), "EWeatherType::Value"),
            (WEATHER, WEATHER.replace("EWeatherType::", "EOther::"), "EWeatherType::Value"),
            (EVENTS, EVENTS.replace("+3.01:02:03.004", "tomorrow"), "timespan"),
            (EVENTS, EVENTS.replace("+3.01:02:03.004", "+3.25:02:03.004"), "timespan"),
            (EVENTS, EVENTS.replace("+3.01:02:03.004", "+3.01:60:03.004"), "timespan"),
            (EVENTS, EVENTS.replace("+3.01:02:03.004", "+3.1:02:03.004"), "timespan"),
            (STATION, STATION.replace("[ 0.5, 2 ]", "[ 0.5 ]"), "list must keep"),
            (STATION, STATION.replace("[ 0.5, 2 ]", "[ 0.5, 2, 3 ]"), "list must keep"),
            (STATION, STATION.replace("12.5", "NaN"), "NaN"),
            (STATION, STATION.replace("12.5", "1e999"), "at most"),
            (STATION, STATION[:-1], "not valid JSON"),
            (STATION, "[" * 100000, "not valid JSON"),
            (STATION, '{"Version": 86}', "keys must stay"),
            (INVENTORY, '{"MaxSlotIndex": -1, "Version": 86}', "same order"),
            (INVENTORY, "[]", "was a object"),
        ]
        for old, new, msg in bad:
            with self.subTest(msg=msg, new=new[-60:]):
                with self.assertRaises(ValueError) as cm:
                    WJ.validate(old, new)
                self.assertIn(msg, str(cm.exception))

    def test_view_helpers(self):
        d = WJ.loads(EVENTS)
        self.assertEqual(WJ.node_label(0, d["Definitions"][0]), "0: raid_1")
        self.assertEqual(WJ.leaf_text(d["Definitions"]), "[1]")
        self.assertEqual(WJ.leaf_text(WJ.loads(STATION)["RecipeTimeRemaining"]), "12.5")


class SyntheticWorldTests(unittest.TestCase):
    def setUp(self):
        self.raw = build_json_world()
        self.w = S.WorldFile.from_bytes(self.raw)

    def entry(self, kind, path):
        return next(e for e in WJ.find_entries(self.w) if e.kind == kind and e.prop.path == path)

    def test_find(self):
        es = WJ.find_entries(self.w)
        self.assertEqual([(e.kind, e.prop.path) for e in es],
                         [("weather", "WeathersJSONData"), ("world event", "DefinitionsJSONData"),
                          ("station", "ProcessingStation/CustomSaveData"), ("station", "JsonInventory")])
        self.assertEqual(es[0].path, "L_World|Weather_1|WeathersJSONData")
        self.assertEqual([r[0] for r in WJ.summary(es[0])], ["base"])
        self.assertIn("Rain_Light, day 3, 1234.5 s left", WJ.summary(es[0])[0][1])
        self.assertIn("cooldown=false @+3.01:02:03.004", WJ.summary(es[1])[0][1])
        self.assertIn(("FuelTimeRemaining", "-1"), WJ.summary(es[2]))
        self.assertTrue(WJ.is_world_event(es[1]))
        self.assertFalse(WJ.is_world_event(es[0]))
        self.assertEqual([e.editable for e in es], [True, True, False, False])
        self.assertIn("view-only", es[2].read_only_reason)
        self.assertIn("three places", es[2].read_only_reason)

    def test_stations_read_only(self):
        st = self.entry("station", "ProcessingStation/CustomSaveData")
        with self.assertRaises(ValueError) as cm:
            WJ.apply_edit(self.w, st, STATION.replace("12.5", "30"))
        self.assertIn("view-only", str(cm.exception))
        self.assertFalse(self.w.dirty)

    def test_edits_verify(self):
        w = self.w
        we = self.entry("weather", "WeathersJSONData")
        self.assertFalse(WJ.apply_edit(w, we, WEATHER.replace("\r\n", "\n")))     # unchanged
        self.assertFalse(w.dirty)
        self.assertTrue(WJ.apply_edit(w, we, WEATHER.replace("Rain_Light", "Thunderstorm_Heavy")))
        ev = self.entry("world event", "DefinitionsJSONData")
        self.assertTrue(WJ.apply_edit(w, ev, EVENTS.replace("false", "true")))
        with self.assertRaises(ValueError):
            WJ.apply_edit(w, ev, EVENTS.replace('"TriggerName"', '"Name"'))
        out = w.to_bytes()
        w2 = S.WorldFile.validate_bytes(out)
        w._verify_new(w2)
        self.assertEqual(w2.object_by_key("L_World|Weather_1").prop("WeathersJSONData").value,
                         WEATHER.replace("Rain_Light", "Thunderstorm_Heavy"))
        self.assertEqual(w2.object_by_key("L_World|WorldEventManager_1").prop("DefinitionsJSONData").value,
                         EVENTS.replace("false", "true"))
        self.assertEqual(len(out), len(self.raw) + len("Thunderstorm_Heavy") - len("Rain_Light") + len("true") - len("false"))

    def test_duplicate_path_refused(self):
        we = self.entry("weather", "WeathersJSONData")
        twin = S.Property(we.prop.block, 9, we.prop.name, "", 30, we.prop.path, we.prop.raw, None)
        with mock.patch.object(type(we.obj), "properties", lambda self: [we.prop, twin]):
            self.assertFalse(we.editable)
            with self.assertRaises(ValueError):
                WJ.apply_edit(self.w, we, WEATHER.replace("3,", "4,"))

    def test_unedited_round_trip(self):
        for e in WJ.find_entries(self.w):
            if e.editable:
                self.assertFalse(WJ.apply_edit(self.w, e, e.text))
            self.assertEqual(WJ.validate(e, e.text), e.text)
        self.assertEqual(self.w.to_bytes(), self.raw)


@unittest.skipUnless(WORLDS, "set DW_TEST_WORLD to world .sav file(s) to run real-world tests")
class RealWorldTests(unittest.TestCase):
    def test_every_entry(self):
        for src in WORLDS:
            with self.subTest(world=os.path.basename(src)), tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "copy.sav")
                shutil.copyfile(src, path)
                raw = H.read_bytes(path)
                w = S.WorldFile(path)
                es = WJ.find_entries(w)
                for e in es:
                    self.assertEqual(WJ.validate(e, e.text.replace("\r\n", "\n")), e.text, e.path)
                    # force a full re-serialisation from a compact layout
                    compact = e.text.replace("\r\n", "").replace("\t", "")
                    self.assertEqual(WJ.validate(e, compact), e.text, e.path)
                    WJ.summary(e)
                    self.assertEqual(e.editable, e.kind != WJ.KIND_STATION)
                self.assertTrue({e.kind for e in es}, "no station/weather/event JSON found")
                weather = [e for e in es if e.kind == WJ.KIND_WEATHER]
                if weather:
                    e = weather[0]
                    new = e.text.replace("EWeatherType::", "EWeatherType::X", 1)
                    self.assertTrue(WJ.apply_edit(w, e, new))
                    w._verify_new(S.WorldFile.validate_bytes(w.to_bytes()))
                self.assertEqual(H.read_bytes(path), raw)


@unittest.skipIf(tk is None, "tkinter not available")
class JsonGuiTests(unittest.TestCase):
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
            f.write(build_json_world())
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
        self.ctx = C.AppContext(self.tk)
        self.ctx.load_world(self.path)
        self.view = WA.EmbeddedJsonView(self.tk, self.ctx)

    def _destroy(self):
        try:
            self.tk.destroy()
        except tk.TclError:
            pass

    def _ask(self, title, msg, **kw):
        self.asked.append((msg, kw))
        return self.answers.pop(0) if self.answers else True

    def test_read_only_by_default(self):
        self.assertEqual(len(self.view.list.get_children()), 4)
        self.view.select(0)
        self.assertEqual(str(self.view.text.cget("state")), "disabled")
        self.assertTrue(self.view.btn_apply.instate(["disabled"]))
        self.assertEqual(self.view.editor_text(), WEATHER.replace("\r\n", "\n"))
        labels = [self.view.data_tree.item(i, "text") for i in self.view.data_tree.get_children()]
        self.assertIn("Summary: base", labels)
        self.assertIsNone(self.view.apply_edit(WEATHER.replace('"DAY_COUNT": 3', '"DAY_COUNT": 1')))
        self.assertFalse(self.ctx.world.dirty)
        self.assertEqual(self.asked, [])
        self.assertIsNotNone(self.view.validate_text())                 # validation works read-only
        self.assertEqual(self.view.copy_path(), "L_World|Weather_1|WeathersJSONData")

    def test_station_view_only(self):
        self.ctx.experimental_enabled.set(True)
        self.view.select(2)
        self.assertEqual(str(self.view.text.cget("state")), "disabled")
        self.assertTrue(self.view.btn_apply.instate(["disabled"]))
        self.assertIn("view-only", self.view.check_var.get())
        self.assertIsNone(self.view.apply_edit(STATION.replace("12.5", "30")))
        self.assertIn("view-only", self.shown[-1])
        self.assertFalse(self.ctx.world.dirty)

    def test_weather_edit_one_confirmation(self):
        self.ctx.experimental_enabled.set(True)
        self.view.select(0)
        self.assertEqual(str(self.view.text.cget("state")), "normal")
        self.view.set_editor_text(self.view.editor_text().replace('"DAY_COUNT": 3', '"DAY_COUNT": "x"'))
        self.assertIsNone(self.view.apply_edit())
        self.assertIn("Invalid", self.shown[-1])
        self.assertEqual(self.asked, [])
        self.view.set_editor_text(self.view.editor_text().replace('"x"', "9" * 400))
        self.assertIsNone(self.view.apply_edit())                       # huge int: clean error
        self.assertIn("out of range", self.shown[-1])
        self.view.revert_text()
        self.assertFalse(self.view.apply_edit())                        # unchanged, no prompt
        self.view.set_editor_text(self.view.editor_text().replace('"DAY_COUNT": 3', '"DAY_COUNT": 30'))
        self.assertTrue(self.view.apply_edit())
        self.assertEqual(len(self.asked), 1)
        self.assertNotIn("QUEST DESYNC", self.asked[0][0])
        self.assertIn('"DAY_COUNT": 30', self.ctx.world.object_by_key("L_World|Weather_1").prop("WeathersJSONData").value)
        self.assertEqual(self.view.current().path, "L_World|Weather_1|WeathersJSONData")   # selection kept
        self.assertTrue(self.ctx.world_changes())

    def test_world_event_needs_two_confirmations(self):
        self.ctx.experimental_enabled.set(True)
        self.view.select(1)
        new = self.view.editor_text().replace("false", "true")
        self.answers = [True, False]
        self.assertIsNone(self.view.apply_edit(new))
        self.assertFalse(self.ctx.world.dirty)
        self.assertIn("QUEST DESYNC", self.asked[0][0])
        self.assertIn("world event", self.asked[0][0])
        self.assertIn("Second confirmation", self.asked[1][0])
        self.assertTrue(all(kw.get("default") == "no" for _, kw in self.asked))
        self.answers = [True, True]
        self.assertTrue(self.view.apply_edit(new))
        self.assertIn('"CurrentValue": true', self.ctx.world.object_by_key(
            "L_World|WorldEventManager_1").prop("DefinitionsJSONData").value)

    def test_unapplied_text_survives_unrelated_change(self):
        self.ctx.experimental_enabled.set(True)
        self.view.select(1)
        pending = self.view.editor_text().replace("false", "true")
        self.view.set_editor_text(pending)
        w = self.ctx.world                                              # an edit elsewhere
        WJ.apply_edit(w, WJ.find_entries(w)[0], WEATHER.replace('"DAY_COUNT": 3', '"DAY_COUNT": 4'))
        self.ctx.mark_world_dirty("weather edited elsewhere")
        self.assertEqual(self.view.current().path, "L_World|WorldEventManager_1|DefinitionsJSONData")
        self.assertEqual(self.view.editor_text(), pending)
        self.assertIn("kept", self.view.check_var.get())
        self.ctx.close_world()                                          # world gone: discarded, said so
        self.assertIsNone(self.view.current())
        self.assertIn("discarded", self.view.check_var.get())


if __name__ == "__main__":
    unittest.main()
