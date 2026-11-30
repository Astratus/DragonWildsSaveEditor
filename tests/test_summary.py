"""Tests for dragonwilds_save_editor/summary.py (read-only run summary), its CLI command and
the Character tab's run summary section.

Uses a temp copy of the synthetic sample save (Black Knight's Fortress step 7) and synthetic
in-memory worlds from tests/test_spud.build_world. The summary must never change either save.
"""

import contextlib
import copy
import io
import json
import os
import unittest
from unittest import mock

try:
    from . import _helpers as H
except ImportError:  # discovered as a top-level module
    import _helpers as H

from dragonwilds_save_editor import map as M  # noqa: E402
from dragonwilds_save_editor import questline as L  # noqa: E402
from dragonwilds_save_editor import spud as dw_spud  # noqa: E402
from dragonwilds_save_editor import summary as S  # noqa: E402

try:
    from .test_spud import build_world
except ImportError:  # discovered as a top-level module
    from test_spud import build_world

dw_save = H.dw_save

try:
    import tkinter as tk
except ImportError:  # pragma: no cover
    tk = None


def _world(**kw):
    return dw_spud.WorldFile.from_bytes(build_world(**kw))


class SummaryTests(H.TempSaveCase):
    def setUp(self):
        super().setUp()
        self.s = self.open()
        self.prog = self.s.root["GameProgress"]

    def assert_unchanged(self, s=None):
        s = s or self.s
        self.assertEqual(s.to_text(), s.original_text)

    def test_character_sections(self):
        r = S.build(self.s)
        self.assertEqual(r["character"], {"name": "SampleHero", "save_version": 86, "hardcore": False})
        ch = self.prog["Character"]
        self.assertAlmostEqual(r["playtime"]["in_game_seconds"], ch["Playtime_sim"])
        self.assertAlmostEqual(r["playtime"]["wall_clock_seconds"], ch["Playtime_wall"])

        rows = self.s.skills()
        self.assertEqual(r["skills"]["count"], 12)
        self.assertEqual(r["skills"]["total_level"], sum(lvl for _, _, lvl in rows))
        self.assertEqual(r["skills"]["total_xp"], sum(int(xp) for _, xp, _ in rows))
        self.assertEqual({x["name"]: x["level"] for x in r["skills"]["levels"]},
                         {n: lvl for n, _, lvl in rows})

        p = self.prog["Progress"]
        self.assertEqual(r["unlocks"], {"recipes": len(p["RecipesUnlocked"]),
                                        "buildings": len(p["BuildingsUnlocked"]),
                                        "spells": len(p["SpellsUnlocked"])})
        self.assertEqual(r["journal_entries"], len(self.prog["Journal"]["UnlockedEntries"]))
        self.assertEqual(r["inventory"]["stacks"], 43)
        self.assertEqual(r["inventory"]["personal_stacks"], 3)
        self.assertGreater(r["inventory"]["items"], r["inventory"]["stacks"])
        self.assertNotIn("world", r)
        self.assertEqual(r["notes"], [])
        self.assert_unchanged()

    def test_main_quest_uses_questline(self):
        data = L.load()
        r = S.build(self.s, questline_data=data)["main_quest"]
        cur = L.current_checkpoint(self.s, data)
        self.assertIsNotNone(cur)
        self.assertEqual(r["checkpoint_id"], cur["id"])
        self.assertEqual(r["checkpoint"], cur["label"])
        self.assertEqual(r["active_quest"], "Black Knight's Fortress")
        self.assertFalse(r["complete"])
        self.assertEqual((r["quests_complete"], r["quests_total"]), (6, len(data["main_quest_order"])))

    def test_between_checkpoints_reports_objective(self):
        data = L.load()
        q = L.find_quest(self.s, L.active_quest(self.s, data)[1])
        q["QuestObjective"] = "Some untracked step"
        r = S.build(self.s, questline_data=data)["main_quest"]
        self.assertIsNone(r["checkpoint"])
        self.assertEqual(r["objective"], "Some untracked step")
        self.assertIn("Black Knight's Fortress (between checkpoints; objective: Some untracked step)",
                      S.to_text(S.build(self.s, questline_data=data)))

    def test_map_counts(self):
        md = M.load_map_data()
        r = S.build(self.s, map_data=md)["map"]
        self.assertEqual(r["regions_total"], 31)
        self.assertEqual(r["regions_revealed"], bin(M.fog_bitmap(self.s) >> 1).count("1"))
        self.assertEqual((r["urns_used"], r["urns_total"], r["urns_not_in_map_data"]), (15, 21, 0))
        self.assertEqual((r["burrows_found"], r["burrows_activated"], r["burrows_total"]), (8, 6, 19))

    def test_unknown_urn_is_not_counted_against_the_catalog(self):
        self.prog["Progress"]["ShrinesUnlocked"].append("0" * 32)
        r = S.build(self.s)["map"]
        self.assertEqual((r["urns_used"], r["urns_not_in_map_data"]), (15, 1))
        self.assertIn("Sanguine Urns used: 15/21 (+1 not in the map data)", S.to_text(S.build(self.s)))

    def test_missing_parts_are_omitted_not_guessed(self):
        for k in ("RevealedFog", "Journal", "QuestProgress", "Skills"):
            del self.prog[k]
        del self.prog["Character"]["Playtime_sim"]
        del self.prog["Character"]["Playtime_wall"]
        before = copy.deepcopy(self.s.root)
        r = S.build(self.s)
        for k in ("playtime", "skills", "main_quest", "journal_entries"):
            self.assertNotIn(k, r)
        self.assertNotIn("regions_revealed", r["map"])
        self.assertIn("urns_used", r["map"])
        self.assertEqual(self.s.root, before, "the summary must not create missing keys")
        text = S.to_text(r)
        for word in ("Playtime", "Skills", "Main quest", "Map regions", "Journal"):
            self.assertNotIn(word, text)

    def test_no_game_progress(self):
        del self.s.root["GameProgress"]
        r = S.build(self.s)
        self.assertEqual(set(r), {"character", "notes"})
        self.assertTrue(r["notes"])
        self.assertNotIn("GameProgress", self.s.root)

    def test_world_section(self):
        w = _world(name="World A")
        before = w.to_bytes()
        r = S.build(self.s, w)
        self.assertEqual(r["world"]["name"], "World A")
        self.assertEqual(r["world"]["bosses_defeated"], ["ai_boss_velgar", "ai_boss_imaru"])
        self.assertEqual(r["world"]["lodestones"], {"fixed_active": 0, "fixed_total": 4, "built": 0})
        self.assertEqual(r["notes"], [])
        self.assertEqual(w.to_bytes(), before)
        self.assertFalse(w.dirty)
        self.assert_unchanged()
        text = S.to_text(r)
        self.assertIn("World: World A", text)
        self.assertIn("Bosses defeated: 2 (ai_boss_velgar, ai_boss_imaru)", text)
        self.assertIn("Fixed lodestones active: 0/4, built lodestones: 0", text)

        r = S.build(self.s, _world(bosses=(), tags=(), hooks=(), name="World B"))
        self.assertEqual(r["world"]["bosses_defeated"], [])
        self.assertIn("Bosses defeated: 0", S.to_text(r))

    def test_unreadable_world_parts_become_notes(self):
        secret = os.path.join("C:\\", "Users", "SecretUser", "Saved", "SaveGames")

        class Broken:
            path = os.path.join(secret, "My World.sav")

            def world_name(self):
                return None

            def defeated_bosses(self):
                raise LookupError("no WorldProgressManager in %s" % self.path)

            def all_objects(self):
                raise FileNotFoundError(2, "No such file", os.path.join(secret, "x.sav"))

        r = S.build(self.s, Broken())
        self.assertNotIn("bosses_defeated", r["world"])
        self.assertNotIn("lodestones", r["world"])
        self.assertEqual(len(r["notes"]), 2)
        self.assertNotIn("path", r["world"])
        text = S.to_text(r)
        self.assertIn("World: My World", text)     # falls back to the file's base name
        self.assertNotIn("SecretUser", text)
        self.assertNotIn("SecretUser", json.dumps(r))
        self.assertIn("(LookupError)", text)

    def test_describe_error_is_path_free(self):
        p = os.path.join("C:\\", "Users", "SecretUser", "x.json")
        self.assertEqual(S.describe_error(FileNotFoundError(2, "No such file", p)),
                         "FileNotFoundError, x.json")
        self.assertEqual(S.describe_error(ValueError("bad value in %s" % p)), "ValueError")

    def test_questline_load_failure_note_is_path_free(self):
        p = os.path.join("C:\\", "Users", "SecretUser", "main_questline.json")
        with mock.patch.object(L, "load", side_effect=FileNotFoundError(2, "No such file", p)):
            r = S.build(self.s)
        self.assertNotIn("main_quest", r)
        self.assertIn("Main quest: quest data could not be loaded (FileNotFoundError, "
                      "main_questline.json).", r["notes"])
        self.assertNotIn("SecretUser", json.dumps(r))
        self.assertIn("skills", r)

    def test_odd_save_contents_fail_soft(self):
        cases = {
            "Character": lambda root, p: root.__setitem__("Hardcore", [1, 2]),
            "Skills": lambda root, p: p["Skills"]["Skills"].append({"Xp": 5}),
            "Skills ": lambda root, p: p["Skills"]["Skills"].append("not a skill"),
            "Main quest": lambda root, p: p["QuestProgress"].__setitem__("Quests", None),
            "Map regions": lambda root, p: p["RevealedFog"].__setitem__("RevealedRegionsBitmap", "abc"),
        }
        for label, breaker in cases.items():
            with self.subTest(label):
                s = self.open()
                breaker(s.root, s.root["GameProgress"])
                before = copy.deepcopy(s.root)
                r = S.build(s)
                self.assertIn("%s could not be read" % label.strip(), " ".join(r["notes"]))
                self.assertIn("unlocks", r)          # the other parts are still there
                self.assertEqual(s.root, before)
                text = S.to_text(r)
                json.dumps(r, allow_nan=False)
                if label == "Character":
                    self.assertIsNone(r["character"]["hardcore"])
                    self.assertIn("Run summary: SampleHero (hardcore: unknown)", text)

    def test_bad_playtime_is_left_out(self):
        for sim, wall in ((float("nan"), -5.0), (float("inf"), float("-inf"))):
            ch = self.prog["Character"]
            ch["Playtime_sim"], ch["Playtime_wall"] = sim, wall
            r = S.build(self.s)
            self.assertNotIn("playtime", r)
            json.dumps(r, allow_nan=False)
            self.assertNotIn("Playtime", S.to_text(r))
        ch["Playtime_wall"] = 60.0
        self.assertEqual(S.build(self.s)["playtime"], {"wall_clock_seconds": 60})

    def test_missing_map_data_is_noted(self):
        md = M.load_map_data(os.path.join(self.dir, "missing_map_points.json"))
        r = S.build(self.s, map_data=md)
        self.assertIn(S.MAP_DATA_NOTE, r["notes"])
        self.assertIsNone(r["map"]["urns_total"])
        self.assertIsNone(r["map"]["burrows_total"])
        text = S.to_text(r)
        self.assertIn("Sanguine Urns used: 0/? (+15 not in the map data)", text)
        self.assertIn("Kebbit burrows: 0/? found, 0/? activated", text)
        self.assertNotIn(self.dir, text)

    def test_world_summary_is_reused(self):
        part = S.world_part(_world(name="World A"))
        r = S.build(self.s, world_summary=part)
        self.assertEqual(r["world"]["bosses_defeated"], ["ai_boss_velgar", "ai_boss_imaru"])
        self.assertNotIn("notes", r["world"])

    def test_json_and_text(self):
        r = S.build(self.s, _world(name="World A"))
        self.assertEqual(json.loads(json.dumps(r)), r)
        text = S.to_text(r)
        self.assertTrue(text.startswith("Run summary: SampleHero"))
        self.assertTrue(text.endswith(S.FOOTER))
        for part in ("Playtime: 104h", "Skills: total level", "Main quest: ", "Map regions revealed: ",
                     "Sanguine Urns used: 15/21", "Kebbit burrows: 8/19 found, 6/19 activated",
                     "Unlocked: ", "Journal entries: ", "Inventory: 43 stacks"):
            self.assertIn(part, text)


class SummaryCliTests(H.TempSaveCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = dw_save.main([self.path, "summary"] + list(args))
        return rc, out.getvalue()

    def test_text(self):
        rc, out = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertIn("Run summary: SampleHero", out)
        self.assertNotIn("World:", out)
        self.assertEqual(H.read_bytes(self.path), self.orig_bytes)
        self.assertEqual(self.backups(), [])

    def test_json_with_world(self):
        world = os.path.join(self.dir, "World A.sav")
        with open(world, "wb") as f:
            f.write(build_world(name="World A"))
        world_bytes = H.read_bytes(world)
        rc, out = self.run_cli("--world", world, "--json")
        self.assertEqual(rc, 0)
        r = json.loads(out)
        self.assertEqual(r["character"]["name"], "SampleHero")
        self.assertEqual(r["world"]["bosses_defeated"], ["ai_boss_velgar", "ai_boss_imaru"])
        self.assertEqual(H.read_bytes(world), world_bytes)
        self.assertEqual(H.read_bytes(self.path), self.orig_bytes)
        self.assertNotIn("path", r["world"])
        self.assertNotIn(self.dir.replace("\\", "\\\\"), out)
        self.assertNotIn(self.dir, out)

    def test_json_is_ascii_on_a_cp1252_stdout(self):
        name = "Sämple中"
        with open(self.path, "rb") as f:
            raw = f.read()
        with open(self.path, "wb") as f:
            f.write(raw.replace(b"SampleHero", name.encode("utf-8")))
        buf = io.BytesIO()
        out = io.TextIOWrapper(buf, encoding="cp1252", newline="")   # a redirected Windows console
        with contextlib.redirect_stdout(out):
            rc = dw_save.main([self.path, "summary", "--json"])
        out.flush()
        self.assertEqual(rc, 0)
        data = buf.getvalue()
        self.assertTrue(data)
        data.decode("ascii")                       # raises if any byte is not ASCII
        self.assertEqual(json.loads(data.decode("ascii"))["character"]["name"], name)

    def test_odd_save_never_gives_a_traceback(self):
        s = dw_save.SaveFile(self.path, self.game)
        s.root["Hardcore"] = []
        s.root["GameProgress"]["Skills"]["Skills"].append("not a skill")
        s.root["GameProgress"]["QuestProgress"]["Quests"] = None
        s.root["GameProgress"]["RevealedFog"]["RevealedRegionsBitmap"] = "abc"
        self.quiet_save(s)
        for args in ((), ("--json",)):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc, out = self.run_cli(*args)
            self.assertEqual(rc, 0)
            self.assertNotIn("Traceback", err.getvalue() + out)
            self.assertIn("could not be read", out)


@unittest.skipIf(tk is None, "tkinter not available")
class CharacterTabSummaryTests(H.TempSaveCase):
    def setUp(self):
        super().setUp()
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest("no display: %s" % e)
        self.tk.withdraw()
        self.addCleanup(self.tk.destroy)
        from dragonwilds_save_editor.gui.character_tab import CharacterTab
        from dragonwilds_save_editor.gui.context import AppContext
        self.ctx = AppContext(self.tk)
        self.ctx.game = self.game
        self.messages = []
        self.ctx._status = self.messages.append
        self.tab = CharacterTab(self.tk, self.ctx)

    def shown(self):
        return self.tab.summary_text.get("1.0", "end-1c")

    def test_summary_follows_save_and_world(self):
        self.assertEqual(self.tab.summary, "")
        self.assertIn("disabled", self.tab.btn_copy.state())
        self.ctx.load(self.path)
        self.assertTrue(self.tab.summary.startswith("Run summary: SampleHero"))
        self.assertEqual(self.shown(), self.tab.summary)
        self.assertNotIn("World:", self.tab.summary)

        self.ctx.world = _world(name="World A")
        self.ctx.refresh_world("load")
        self.assertIn("Bosses defeated: 2", self.tab.summary)

        self.ctx.save.set_skill("Fishing", level=99)
        self.ctx.mark_dirty("Fishing set")
        self.assertIn("Fishing 99", self.tab.summary)
        self.assertIn("not saved yet", self.tab.summary)

    def test_copy(self):
        self.ctx.load(self.path)
        self.tab.copy_summary()
        self.assertEqual(self.tk.clipboard_get(), self.tab.summary)
        self.assertIn("Copied", self.messages[-1])
        self.assertEqual(self.ctx.save.to_bytes(), self.orig_bytes)

    def test_copy_hint_mentions_names(self):
        def texts(w):
            out = []
            for c in w.winfo_children():
                try:
                    out.append(str(c.cget("text")))
                except tk.TclError:
                    pass
                out += texts(c)
            return out
        self.assertTrue(any("character and world names" in t for t in texts(self.tab)))

    def test_bundled_data_loaded_once(self):
        from dragonwilds_save_editor.gui.character_tab import CharacterTab
        with mock.patch.object(L, "load", wraps=L.load) as ql, \
                mock.patch.object(M, "load_map_data", wraps=M.load_map_data) as ml:
            tab = CharacterTab(self.tk, self.ctx)
            self.ctx.load(self.path)
            self.ctx.mark_dirty("x")
            self.ctx.refresh_all()
        self.assertEqual((ql.call_count, ml.call_count), (1, 1))
        self.assertIn("Main quest: ", tab.summary)
        self.assertIn("Sanguine Urns used: 15/21", tab.summary)


if __name__ == "__main__":
    unittest.main()
