"""Side-quest checkpoints (dragonwilds_save_editor.sidequests). Works on temp copies of the save."""

import copy
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    from . import _helpers as H  # noqa: F401  (isolated LOCALAPPDATA + fixture catalog)
except ImportError:
    import _helpers as H  # noqa: F401

from dragonwilds_save_editor import save as dw_save  # noqa: E402
from dragonwilds_save_editor import questline as L  # noqa: E402
from dragonwilds_save_editor import sidequests as SQ  # noqa: E402

SAVE = os.path.join(ROOT, "tests", "fixtures", "sample_character.json")  # Garou complete, Melody given
GAROU = "4G_ph0XQeA1Nc72_CVO6HQ"
MELODY = "O3ruOkgGHBqwIheSH_7BBg"


def complete_melody(s):
    """Put A Melody Remembered in the state the flow writes on completion (no real save has it)."""
    q = L.find_quest(s, MELODY)
    q["QuestState"] = 2
    q["QuestObjective"] = "Objective2"
    q["QuestInts"] = [{"QuestVariableName": "AMelodyRemebered_Beat", "QuestVariableValue": 1}]
    q["QuestBools"] = [{"QuestVariableName": "IntroDialogueDone", "QuestVariableValue": True},
                       {"QuestVariableName": "ItemsAdded", "QuestVariableValue": True}]


def other_state(s, qid):
    """Everything in the save except qid's record and its own map markers."""
    d = copy.deepcopy(s.root)
    qp = d["GameProgress"]["QuestProgress"]
    qp["Quests"] = [q for q in qp["Quests"] if q["QuestId"] != qid]
    qp["QuestLocations"] = [x for x in qp["QuestLocations"]
                            if x["QuestLocationId"] not in ("ElderGarou", "JewelleryBox")]
    return d


class SideQuestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "copy.json")
        shutil.copy2(SAVE, self.path)
        self.s = dw_save.SaveFile(self.path)
        self.main = L.load()
        self.d = SQ.load(main=self.main)
        dw_save.game_is_running = lambda: False

    def tearDown(self):
        self.tmp.cleanup()

    def cp(self, cid):
        return SQ.checkpoint(self.d, cid)

    def test_fixture_positions(self):
        self.assertEqual(L.quest_state(self.s, GAROU), 2)
        self.assertIsNone(SQ.current_checkpoint(self.s, SQ.quest(self.d, GAROU)))
        self.assertEqual(SQ.current_checkpoint(self.s, SQ.quest(self.d, MELODY))["id"], "melody_given")

    def test_side_quests_are_not_main_quest_records(self):
        ids = SQ.main_record_ids(self.main)
        for q in self.d["quests"]:
            self.assertNotIn(q["quest_id"], ids)
            self.assertEqual(q["dependents"], [])
            self.assertEqual(q["checkpoints"][0]["state"], 0)         # first one = not started
            for c in q["checkpoints"]:
                self.assertEqual(c["quest_id"], q["quest_id"])

    def test_overlap_with_main_is_refused(self):
        bad = copy.deepcopy(self.d)
        bad["quests"][0]["quest_id"] = self.main["main_quest_order"][-1]
        with self.assertRaises(L.QuestlineError):
            SQ.check_independent(bad, self.main)
        bad = copy.deepcopy(self.d)
        bad["quests"][0]["checkpoints"][0]["locations"]["NPCDeath"] = True
        with self.assertRaises(L.QuestlineError):
            SQ.check_independent(bad, self.main)

    def test_not_started_is_the_games_own_form(self):
        for q in self.d["quests"]:
            c = q["checkpoints"][0]
            self.assertEqual((c["state"], c["objective"], c["ints"], c["bools_true"], c["bools_false"]),
                             (0, "None", {}, [], []))

    def test_every_high_checkpoint_states_its_inference(self):
        for q in self.d["quests"]:
            for c in q["checkpoints"]:
                self.assertIn(c["confidence"], ("very high", "high", "med", "medium", "low"))
                if c["confidence"] == "high":
                    self.assertTrue(c.get("inference"), c["id"])
                if c["confidence"] in ("high", "very high"):
                    self.assertTrue(c["enabled"], c["id"])

    def test_revert_garou_is_exact_and_touches_nothing_else(self):
        q, c = self.cp("garou_not_started")
        before = other_state(self.s, GAROU)
        lines = SQ.apply(self.s, self.d, q, c, main=self.main)
        self.assertTrue(any("map marker ElderGarou" in ln for ln in lines))
        self.assertEqual(L.find_quest(self.s, GAROU),
                         {"QuestId": GAROU, "QuestState": 0, "QuestObjective": "None",
                          "QuestInts": [], "QuestBools": []})
        self.assertEqual(L._location(self.s, "ElderGarou"), L.ABSENT)
        self.assertEqual(other_state(self.s, GAROU), before)
        self.assertEqual(SQ.current_checkpoint(self.s, q)["id"], "garou_not_started")

    def test_main_quest_untouched(self):
        main_before = L.current_checkpoint(self.s, self.main)["id"]
        recs = {r: copy.deepcopy(L.find_quest(self.s, r)) for r in SQ.main_record_ids(self.main)}
        tracked = dict(L._qp(self.s))
        for cid in ("garou_not_started", "melody_not_started"):
            q, c = self.cp(cid)
            SQ.apply(self.s, self.d, q, c, acknowledged=True)
        self.assertEqual(L.current_checkpoint(self.s, self.main)["id"], main_before)
        for r, rec in recs.items():
            self.assertEqual(L.find_quest(self.s, r), rec, r)
        self.assertEqual(L._qp(self.s)["QuestTrackedMain"], tracked["QuestTrackedMain"])
        self.assertEqual(L._qp(self.s)["QuestTracked"], tracked["QuestTracked"])

    def test_high_needs_acknowledgement(self):
        q, c = self.cp("melody_not_started")
        self.assertEqual(c["confidence"], "high")
        self.assertTrue(SQ.needs_ack(c))
        with self.assertRaises(L.QuestlineError):
            SQ.apply(self.s, self.d, q, c)
        SQ.apply(self.s, self.d, q, c, acknowledged=True)
        self.assertEqual(L.quest_state(self.s, MELODY), 0)

    def test_very_high_needs_no_acknowledgement(self):
        self.assertFalse(SQ.needs_ack(self.cp("garou_not_started")[1]))

    def test_forward_and_current_are_refused(self):
        q, given = self.cp("melody_given")
        _, placed = self.cp("melody_ring_placed")
        with self.assertRaises(L.QuestlineError):
            SQ.apply(self.s, self.d, q, given, acknowledged=True)     # current
        with self.assertRaises(L.QuestlineError):
            SQ.apply(self.s, self.d, q, placed, acknowledged=True)    # ahead
        self.assertEqual(SQ.status(self.s, self.d, q, placed)[0], "ahead")
        q, c = self.cp("garou_not_started")
        SQ.apply(self.s, self.d, q, c)
        with self.assertRaises(L.QuestlineError):
            SQ.apply(self.s, self.d, q, c)                             # now current

    def test_unmapped_mid_quest_only_reverts_to_not_started(self):
        q = SQ.quest(self.d, MELODY)
        L.find_quest(self.s, MELODY)["QuestObjective"] = "Objective2"   # not a checkpoint
        self.assertIsNone(SQ.current_checkpoint(self.s, q))
        st = {c["id"]: SQ.status(self.s, self.d, q, c)[0] for c in q["checkpoints"]}
        self.assertEqual(st, {"melody_not_started": "available", "melody_given": "ahead",
                              "melody_ring_placed": "ahead"})

    def test_dependent_quest_blocks_revert(self):
        d = copy.deepcopy(self.d)
        q = SQ.quest(d, GAROU)
        q["dependents"] = [{"quest_id": MELODY, "name": "A Melody Remembered"}]   # started in fixture
        c = q["checkpoints"][0]
        self.assertEqual(SQ.status(self.s, d, q, c)[0], "disabled")
        with self.assertRaises(L.QuestlineError):
            SQ.apply(self.s, d, q, c)

    def test_tracked_quest_is_not_reset(self):
        L._qp(self.s)["QuestTracked"] = GAROU
        q, c = self.cp("garou_not_started")
        self.assertEqual(SQ.status(self.s, self.d, q, c)[0], "disabled")
        with self.assertRaises(L.QuestlineError):
            SQ.apply(self.s, self.d, q, c)

    def test_missing_record_counts_as_not_started(self):
        qp = L._qp(self.s)
        qp["Quests"] = [x for x in qp["Quests"] if x["QuestId"] != MELODY]
        q = SQ.quest(self.d, MELODY)
        self.assertEqual(SQ.current_checkpoint(self.s, q)["id"], "melody_not_started")
        for c in q["checkpoints"][1:]:
            self.assertEqual(SQ.status(self.s, self.d, q, c)[0], "ahead")

    def test_every_enabled_checkpoint_lands_exactly(self):
        """Apply each enabled checkpoint to a fresh copy (with Melody completed, so every Melody
        checkpoint is behind), write, reload: exact record, byte-exact round trip."""
        applied = 0
        for q in self.d["quests"]:
            for c in q["checkpoints"]:
                if not c["enabled"]:
                    continue
                with self.subTest(cp=c["id"]):
                    shutil.copy2(SAVE, self.path)
                    s = dw_save.SaveFile(self.path)
                    complete_melody(s)
                    self.assertEqual(SQ.status(s, self.d, q, c)[0], "available")
                    others = other_state(s, q["quest_id"])
                    SQ.apply(s, self.d, q, c, acknowledged=True, main=self.main)
                    s.save()
                    s2 = dw_save.SaveFile(self.path)
                    self.assertEqual(s2.to_text(), s2.original_text)
                    self.assertEqual((SQ.current_checkpoint(s2, q) or {}).get("id"), c["id"])
                    rec = L.find_quest(s2, q["quest_id"])
                    self.assertEqual(rec["QuestState"], c["state"])
                    self.assertEqual(rec["QuestObjective"], c["objective"])
                    self.assertEqual(L._vars(rec, "QuestInts"), c["ints"])
                    self.assertEqual(L._vars(rec, "QuestBools"), L._wanted_bools(c))
                    for loc, want in c["locations"].items():
                        self.assertEqual(L._location(s2, loc), want)
                    self.assertEqual(other_state(s2, q["quest_id"]), others)
                    applied += 1
        self.assertEqual(applied, 4)

    def test_melody_given_matches_fixture_record(self):
        """melody_given is the genuine record the game wrote (kept in the synthetic fixture)."""
        _, c = self.cp("melody_given")
        rec = L.find_quest(self.s, MELODY)
        self.assertEqual((rec["QuestState"], rec["QuestObjective"], L._vars(rec, "QuestInts"),
                          L._vars(rec, "QuestBools")), (c["state"], c["objective"], c["ints"], L._wanted_bools(c)))
        self.assertIs(L._location(self.s, "JewelleryBox"), True)


try:
    import tkinter as tk
except ImportError:  # pragma: no cover
    tk = None


@unittest.skipIf(tk is None, "tkinter not available")
class SideQuestsTabTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest("no display: %s" % e)
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from dragonwilds_save_editor.gui.context import AppContext
        from dragonwilds_save_editor.gui import side_quests_tab as T
        self.T = T
        self.ctx = AppContext(self.root)
        self.ctx.load(SAVE)
        self.tab = T.SideQuestsTab(self.root, self.ctx)

    def select(self, iid):
        self.tab.tree.selection_set(iid)
        self.tab._show()

    def test_tab_lists_quests_and_statuses(self):
        self.assertIsNone(self.tab.load_error)
        self.assertEqual(set(self.tab.tree.get_children()), {GAROU, MELODY})
        self.assertIn("available", self.tab.tree.item("garou_not_started", "tags"))
        self.assertIn("current", self.tab.tree.item("melody_given", "tags"))
        self.assertIn("ahead", self.tab.tree.item("melody_ring_placed", "tags"))

    def test_very_high_needs_one_confirmation(self):
        self.select("garou_not_started")
        with mock.patch.object(self.T.messagebox, "askyesno", return_value=True) as ask:
            self.assertTrue(self.tab.apply_selected())
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(L.quest_state(self.ctx.save, GAROU), 0)
        self.assertTrue(self.ctx.needs_full_snapshot)

    def test_high_needs_second_confirmation(self):
        self.select("melody_not_started")
        with mock.patch.object(self.T.messagebox, "askyesno", side_effect=[True, False]) as ask:
            self.assertFalse(self.tab.apply_selected())
        self.assertEqual(ask.call_count, 2)
        self.assertIn("NOT very high", ask.call_args_list[1][0][1])
        self.assertEqual(L.quest_state(self.ctx.save, MELODY), 1)     # declined: unchanged
        self.assertFalse(self.ctx.needs_full_snapshot)
        with mock.patch.object(self.T.messagebox, "askyesno", return_value=True):
            self.assertTrue(self.tab.apply_selected())
        self.assertEqual(L.quest_state(self.ctx.save, MELODY), 0)

    def test_quest_row_cannot_be_applied(self):
        self.select(GAROU)
        self.assertIn("disabled", self.tab.apply_btn.state())
        self.assertFalse(self.tab.apply_selected())


if __name__ == "__main__":
    unittest.main()
