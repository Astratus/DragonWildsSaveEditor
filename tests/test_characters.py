"""Tests for dragonwilds_save_editor/characters.py (character file management) and the
Characters dialog (gui/characters_dialog.py).

Everything runs in a temporary folder laid out like the game's:
    <tmp>/Saved/SaveCharacters/   copies of the synthetic fixtures
    <tmp>/Saved/SaveGames/        one dummy world file (so snapshots include a world)
    <tmp>/backups/                the editor's snapshot root (save.snapshot_root is patched)
game_is_running is patched to False (tests that check the refusal patch it to True).
"""

import contextlib
import glob
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

try:
    from . import _helpers as H
except ImportError:  # discovered as a top-level module
    import _helpers as H

from dragonwilds_save_editor import characters as C  # noqa: E402

dw_save = H.dw_save

try:
    import tkinter as tk
    from tkinter import messagebox, simpledialog
except ImportError:  # pragma: no cover
    tk = None

HEX32 = re.compile(r"^[0-9A-F]{32}$")


def item_guids(root):
    out = []

    def walk(n):
        if isinstance(n, dict):
            if "GUID" in n and "ItemData" in n:
                out.append(n["GUID"])
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(root)
    return out


class _CharsCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.saved = os.path.join(self.dir, "Saved")
        self.chars = os.path.join(self.saved, "SaveCharacters")
        self.worlds = os.path.join(self.saved, "SaveGames")
        self.snaps = os.path.join(self.dir, "backups")
        for d in (self.chars, self.worlds, self.snaps):
            os.makedirs(d)
        with open(os.path.join(self.worlds, "MyWorld.sav"), "wb") as f:
            f.write(b"world")
        self.hero = os.path.join(self.chars, "SampleHero#1.json")
        shutil.copyfile(H.SAMPLE_SAVE, self.hero)
        self.hero_bytes = H.read_bytes(self.hero)
        self.game_running = False
        for p in (mock.patch.object(dw_save, "snapshot_root", return_value=self.snaps),
                  mock.patch.object(dw_save, "game_is_running", side_effect=lambda: self.game_running),
                  mock.patch.object(C.paths, "game_saved_dir", return_value=self.saved)):
            p.start()
            self.addCleanup(p.stop)

    def load(self, path):
        return dw_save.SaveFile(path, dw_save.GameData(items=[]))

    def snapshots(self, label):
        return sorted(glob.glob(os.path.join(self.snaps, label + "_*")))

    def files(self):
        return sorted(os.listdir(self.chars))

    def write_variant(self, path, **meta):
        s = self.load(H.SAMPLE_SAVE)
        for k, v in meta.items():
            if k == "Version":
                s.root["Version"] = v
            else:
                s.root["meta_data"][k] = v
        with open(path, "wb") as f:
            f.write(s.to_bytes())
        return path


# --------------------------------------------------------------------------
class NameTests(unittest.TestCase):
    def test_validate_name(self):
        for ok in ("Bob", "Sir Bob", "a-b_c", "X1", "A" * C.NAME_MAX_LEN, "  Padded  "):
            self.assertEqual(C.validate_name(ok), ok.strip())
        for bad in ("", "   ", "A" * (C.NAME_MAX_LEN + 1), "Bob#2", "Bo/b", "Two  spaces", "-Bob", "Bob_",
                    "Bob.", "Böb", "Bo\tb", "Bob\nX", None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                C.validate_name(bad)

    def test_parse_file_name(self):
        self.assertEqual(C.parse_file_name("My Hero#3.json"), ("My Hero", 3))
        self.assertEqual(C.parse_file_name("Plain.json"), ("Plain", None))

    def test_new_char_guid(self):
        g = {C.new_char_guid() for _ in range(50)}
        self.assertEqual(len(g), 50)
        self.assertTrue(all(HEX32.match(x) for x in g))


class FolderTests(_CharsCase):
    def test_characters_dir_follows_game_saved_dir(self):
        self.assertEqual(C.characters_dir(), self.chars)

    def test_next_free_path_counts_companions(self):
        self.assertEqual(os.path.basename(C.next_free_path(self.chars, "SampleHero")), "SampleHero#2.json")
        open(os.path.join(self.chars, "samplehero#2.json.backup"), "wb").close()
        self.assertEqual(os.path.basename(C.next_free_path(self.chars, "SampleHero")), "SampleHero#3.json")
        self.assertEqual(os.path.basename(C.next_free_path(self.chars, "Other")), "Other#1.json")
        with self.assertRaises(ValueError):
            C.next_free_path(self.chars, "Bad#Name")

    def test_companion_files(self):
        names = ["SampleHero#1.json.backup", "SampleHero#1.json.3.verbackup",
                 "SampleHero#1.json.20260101-120000.pyedit.bak", "SampleHero#1.json.20260101-120000-2.pyedit.bak"]
        for n in names + ["SampleHero#1.json.other", "SampleHero#10.json"]:
            open(os.path.join(self.chars, n), "wb").close()
        self.assertEqual([os.path.basename(p) for p in C.companion_files(self.hero)], sorted(names))

    def test_list_characters(self):
        other = self.write_variant(os.path.join(self.chars, "Zed#1.json"), char_name="Zed")
        os.utime(self.hero, (1000000000, 1000000000))
        with open(os.path.join(self.chars, "broken.json"), "wb") as f:
            f.write(b"{ not json")
        os.utime(os.path.join(self.chars, "broken.json"), (900000000, 900000000))
        open(os.path.join(self.chars, "SampleHero#1.json.backup"), "wb").close()
        rows = C.list_characters(self.chars)
        self.assertEqual([r.file for r in rows], ["Zed#1.json", "SampleHero#1.json", "broken.json"])
        zed, hero, bad = rows
        self.assertEqual(zed.path, other)
        self.assertEqual((hero.name, hero.version, hero.hardcore), ("SampleHero", 86, False))
        root = self.load(self.hero).root
        self.assertEqual(hero.guid, root["meta_data"]["char_guid"])
        self.assertAlmostEqual(hero.playtime, root["GameProgress"]["Character"]["Playtime_sim"])
        game = dw_save.GameData(items=[])
        expected = sum(game.level_for_xp(s["Xp"]) for s in root["GameProgress"]["Skills"]["Skills"])
        expected += len(game.skills_by_id) - len(root["GameProgress"]["Skills"]["Skills"])
        self.assertEqual(hero.total_level, expected)
        self.assertGreater(hero.total_level, len(game.skills_by_id))
        self.assertIsNotNone(bad.error)
        self.assertIsNone(bad.name)
        self.assertEqual(C.list_characters(os.path.join(self.dir, "missing")), [])
        self.assertEqual(C.format_playtime(3725), "1h 02m")


# --------------------------------------------------------------------------
class DuplicateTests(_CharsCase):
    def test_duplicate_same_name(self):
        new = C.duplicate_character(self.hero)
        self.assertEqual(os.path.basename(new), "SampleHero#2.json")
        self.assertEqual(H.read_bytes(self.hero), self.hero_bytes, "the original must not change")
        a, b = self.load(self.hero), self.load(new)
        self.assertEqual(b.to_bytes(), H.read_bytes(new), "byte-exact format")
        ga, gb = a.root["meta_data"]["char_guid"], b.root["meta_data"]["char_guid"]
        self.assertNotEqual(ga, gb)
        self.assertTrue(HEX32.match(gb))
        self.assertEqual(b.root["meta_data"]["char_name"], "SampleHero")
        ia, ib = item_guids(a.root), item_guids(b.root)
        self.assertEqual(len(ia), len(ib))
        self.assertFalse(set(ia) & set(ib), "item instance GUIDs are regenerated")
        # Nothing else differs.
        b.root["meta_data"]["char_guid"] = ga
        text_b = b.to_text()
        for old, new_g in zip(ia, ib):
            text_b = text_b.replace(new_g, old)
        self.assertEqual(text_b, a.to_text())
        snap = self.snapshots("pre-duplicate")
        self.assertEqual(len(snap), 1)
        self.assertEqual(H.read_bytes(os.path.join(snap[0], "SaveCharacters", "SampleHero#1.json")),
                         self.hero_bytes)
        self.assertTrue(os.path.isfile(os.path.join(snap[0], "SaveGames", "MyWorld.sav")))

    def test_duplicate_new_name_and_third_copy(self):
        C.duplicate_character(self.hero)
        new = C.duplicate_character(self.hero, new_name="Copy Cat")
        self.assertEqual(os.path.basename(new), "Copy Cat#1.json")
        self.assertEqual(self.load(new).root["meta_data"]["char_name"], "Copy Cat")
        third = C.duplicate_character(self.hero)
        self.assertEqual(os.path.basename(third), "SampleHero#3.json")
        guids = {i.guid for i in C.list_characters(self.chars)}
        self.assertEqual(len(guids), 4)

    def test_duplicate_refusals(self):
        with self.assertRaises(ValueError):
            C.duplicate_character(self.hero, new_name="bad#name")
        self.game_running = True
        with self.assertRaises(C.GameRunningError):
            C.duplicate_character(self.hero)
        self.assertEqual(self.files(), ["SampleHero#1.json"])
        self.assertEqual(os.listdir(self.snaps), [])
        new = C.duplicate_character(self.hero, force=True)
        self.assertTrue(os.path.isfile(new))


# --------------------------------------------------------------------------
class RenameTests(_CharsCase):
    def test_rename(self):
        for n in ("SampleHero#1.json.backup", "SampleHero#1.json.2.verbackup"):
            with open(os.path.join(self.chars, n), "wb") as f:
                f.write(n.encode())
        guid = self.load(self.hero).root["meta_data"]["char_guid"]
        new = C.rename_character(self.hero, "New Name")
        self.assertEqual(os.path.basename(new), "New Name#1.json")
        baks = [f for f in self.files() if f.endswith(".pyedit.bak")]
        self.assertEqual([f for f in self.files() if f not in baks],
                         ["New Name#1.json", "New Name#1.json.2.verbackup", "New Name#1.json.backup"])
        self.assertEqual(len(baks), 1, "a .pyedit.bak of the old content moves with the save")
        self.assertTrue(baks[0].startswith("New Name#1.json."))
        self.assertEqual(H.read_bytes(os.path.join(self.chars, baks[0])), self.hero_bytes)
        s = self.load(new)
        self.assertEqual(s.root["meta_data"]["char_name"], "New Name")
        self.assertEqual(s.root["meta_data"]["char_guid"], guid, "rename keeps the identity")
        self.assertEqual(s.to_bytes(), H.read_bytes(new))
        self.assertEqual(H.read_bytes(os.path.join(self.chars, "New Name#1.json.backup")),
                         b"SampleHero#1.json.backup")
        expected = self.load(H.SAMPLE_SAVE)
        expected.root["meta_data"]["char_name"] = "New Name"
        self.assertEqual(H.read_bytes(new), expected.to_bytes(), "only the name changes")
        snap = self.snapshots("pre-rename")
        self.assertEqual(H.read_bytes(os.path.join(snap[0], "SaveCharacters", "SampleHero#1.json")),
                         self.hero_bytes)

    def test_rename_next_number_and_case_only(self):
        self.write_variant(os.path.join(self.chars, "Bob#1.json"), char_name="Bob",
                           char_guid=C.new_char_guid())
        new = C.rename_character(self.hero, "Bob")
        self.assertEqual(os.path.basename(new), "Bob#2.json")
        again = C.rename_character(new, "BOB")
        self.assertEqual(os.path.basename(again), "BOB#2.json")
        self.assertIn("BOB#2.json", self.files())
        self.assertNotIn("Bob#2.json", self.files())
        self.assertEqual(self.load(again).root["meta_data"]["char_name"], "BOB")
        self.assertEqual(C.rename_character(again, "BOB"), again)   # no-op
        self.assertFalse([f for f in self.files() if f.startswith("Bob#2.json")], "companions follow the case")

    def test_rename_to_reserved_device_name(self):
        new = C.rename_character(self.hero, "CON")
        self.assertEqual(os.path.basename(new), "CON#1.json")
        self.assertEqual(self.load(new).root["meta_data"]["char_name"], "CON")

    def test_rename_rollback(self):
        comp = os.path.join(self.chars, "SampleHero#1.json.backup")
        with open(comp, "wb") as f:
            f.write(b"prev")
        real_remove = os.remove

        def failing_remove(p, *a, **k):
            if os.path.normcase(os.path.abspath(p)) == os.path.normcase(self.hero):
                raise PermissionError("locked")
            return real_remove(p, *a, **k)
        with mock.patch.object(os, "remove", side_effect=failing_remove):
            with self.assertRaises(PermissionError):
                C.rename_character(self.hero, "Other")
        self.assertEqual(H.read_bytes(self.hero), self.hero_bytes)
        self.assertEqual(H.read_bytes(comp), b"prev")
        self.assertFalse([f for f in self.files() if f.startswith("Other")], "no second file with the same GUID")

    def test_rename_refusals(self):
        with self.assertRaises(ValueError):
            C.rename_character(self.hero, "x" * 40)
        self.assertEqual(os.listdir(self.snaps), [], "an invalid name is refused before the snapshot")
        self.game_running = True
        with self.assertRaises(C.GameRunningError):
            C.rename_character(self.hero, "Fine")
        self.assertEqual(self.files(), ["SampleHero#1.json"])
        self.assertEqual(H.read_bytes(self.hero), self.hero_bytes)


# --------------------------------------------------------------------------
class DeleteTests(_CharsCase):
    def test_delete_moves_to_backups(self):
        comp = os.path.join(self.chars, "SampleHero#1.json.backup")
        with open(comp, "wb") as f:
            f.write(b"prev")
        dest = C.delete_character(self.hero)
        self.assertEqual(self.files(), [])
        self.assertTrue(os.path.basename(dest).startswith(C.DELETED_LABEL + "_"))
        self.assertEqual(os.path.dirname(dest), self.snaps)
        self.assertEqual(H.read_bytes(os.path.join(dest, "SaveCharacters", "SampleHero#1.json")), self.hero_bytes)
        self.assertEqual(H.read_bytes(os.path.join(dest, "SaveCharacters", "SampleHero#1.json.backup")), b"prev")
        self.assertEqual(len(self.snapshots("pre-delete")), 1)

    def test_delete_removes_save_last(self):
        open(os.path.join(self.chars, "SampleHero#1.json.backup"), "wb").close()
        removed = []
        real_remove = os.remove
        with mock.patch.object(os, "remove", side_effect=lambda p: removed.append(os.path.basename(p)) or real_remove(p)):
            C.delete_character(self.hero)
        self.assertEqual(removed, ["SampleHero#1.json.backup", "SampleHero#1.json"])

    def test_delete_refuses_other_folders(self):
        other = os.path.join(self.dir, "copies")
        os.makedirs(other)
        p = os.path.join(other, "A#1.json")
        shutil.copyfile(H.SAMPLE_SAVE, p)
        with self.assertRaisesRegex(ValueError, "SaveCharacters"):
            C.delete_character(p)
        self.assertTrue(os.path.isfile(p))
        self.assertEqual(os.listdir(self.snaps), [])

    def test_delete_refused_while_game_runs(self):
        self.game_running = True
        with self.assertRaises(C.GameRunningError):
            C.delete_character(self.hero)
        self.assertEqual(H.read_bytes(self.hero), self.hero_bytes)
        with self.assertRaises(FileNotFoundError):
            C.delete_character(os.path.join(self.chars, "nope.json"), force=True)


# --------------------------------------------------------------------------
class ExportImportTests(_CharsCase):
    def setUp(self):
        super().setUp()
        self.out = os.path.join(self.dir, "out")
        os.makedirs(self.out)

    def test_export(self):
        dest = os.path.join(self.out, "hero.json")
        self.assertEqual(C.export_character(self.hero, dest), dest)
        self.assertEqual(H.read_bytes(dest), self.hero_bytes)
        with self.assertRaises(FileExistsError):
            C.export_character(self.hero, dest)
        C.export_character(self.hero, dest, overwrite=True)
        with self.assertRaises(ValueError):
            C.export_character(self.hero, self.hero, overwrite=True)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            C.export_character(self.hero, os.path.join(self.chars, "Copy#1.json"))
        self.assertEqual(self.files(), ["SampleHero#1.json"])
        self.assertEqual(os.listdir(self.snaps), [], "export writes nothing into the backups folder")

    def test_import_new_character(self):
        src = self.write_variant(os.path.join(self.out, "x.json"), char_name="Visitor",
                                 char_guid=C.new_char_guid())
        r = C.import_character(src, self.chars)
        self.assertEqual(os.path.basename(r.path), "Visitor#1.json")
        self.assertEqual(H.read_bytes(r.path), H.read_bytes(src))
        self.assertIsNone(r.replaced)
        self.assertEqual(len(self.snapshots("pre-import")), 1)
        self.assertEqual(H.read_bytes(self.hero), self.hero_bytes)

    def test_import_into_empty_folder(self):
        os.remove(self.hero)
        os.remove(os.path.join(self.worlds, "MyWorld.sav"))
        r = C.import_character(H.SAMPLE_SAVE, self.chars)
        self.assertEqual(H.read_bytes(r.path), self.hero_bytes)
        self.assertEqual(os.listdir(self.snaps), [], "nothing to snapshot")

    def test_plain_import_is_byte_copy(self):
        # Valid JSON in a layout the editor's writer would not reproduce (extra spaces).
        text = self.hero_bytes.decode("utf-8").replace('"Version": 86', '"Version":   86', 1)
        text = text.replace(self.load(self.hero).root["meta_data"]["char_guid"], C.new_char_guid())
        src = os.path.join(self.out, "odd.json")
        with open(src, "wb") as f:
            f.write(text.encode("utf-8"))
        r = C.import_character(src, self.chars)
        self.assertEqual(H.read_bytes(r.path), H.read_bytes(src))
        os.remove(r.path)
        with self.assertRaisesRegex(ValueError, "round-trip"):
            C.import_character(src, self.chars, new_name="Renamed")
        self.assertEqual(self.files(), ["SampleHero#1.json"])

    def test_version_guard(self):
        v83 = os.path.join(self.out, "old.json")
        shutil.copyfile(H.SAMPLE_V83, v83)
        with self.assertRaises(C.UnsupportedVersionError):
            C.import_character(v83, self.chars)
        self.assertEqual(self.files(), ["SampleHero#1.json"])
        self.assertEqual(os.listdir(self.snaps), [])
        r = C.import_character(v83, self.chars, allow_unsupported=True)
        self.assertEqual(H.read_bytes(r.path), H.read_bytes(v83))
        for fn, args in ((C.duplicate_character, ()), (C.rename_character, ("Oldie",))):
            with self.assertRaises(C.UnsupportedVersionError):
                fn(r.path, *args)
        self.assertTrue(os.path.isfile(C.duplicate_character(r.path, allow_unsupported=True)))
        self.assertTrue(os.path.isfile(C.rename_character(r.path, "Oldie", allow_unsupported=True)))
        # Replacing an existing character with an unsupported file is refused too.
        src = self.write_variant(os.path.join(self.out, "v99.json"), Version=99)
        with self.assertRaises(C.UnsupportedVersionError):
            C.import_character(src, self.chars, replace=True)
        self.assertEqual(H.read_bytes(self.hero), self.hero_bytes)

    def test_import_rejects_bad_files(self):
        notchar = os.path.join(self.out, "n.json")
        with open(notchar, "w") as f:
            json.dump({"Version": 86}, f)
        with self.assertRaises(ValueError):
            C.import_character(notchar, self.chars)
        junk = os.path.join(self.out, "j.json")
        with open(junk, "wb") as f:
            f.write(b"\x00\x01 nope")
        with self.assertRaises(ValueError):
            C.import_character(junk, self.chars)
        with self.assertRaises(ValueError):
            C.import_character(self.hero, self.chars)   # already in the folder
        badname = self.write_variant(os.path.join(self.out, "b.json"), char_guid=C.new_char_guid(),
                                     char_name="Bad/Name")
        with self.assertRaises(ValueError):
            C.import_character(badname, self.chars)
        r = C.import_character(badname, self.chars, new_name="Good Name")
        self.assertEqual(os.path.basename(r.path), "Good Name#1.json")
        self.assertEqual(self.files(), ["Good Name#1.json", "SampleHero#1.json"])

    def test_import_same_guid_refused_then_replace_in_place(self):
        src = self.write_variant(os.path.join(self.out, "edited.json"), char_type=5)
        with self.assertRaises(C.CharacterExistsError) as cm:
            C.import_character(src, self.chars)
        self.assertEqual(cm.exception.existing, self.hero)
        self.assertEqual(self.files(), ["SampleHero#1.json"])
        r = C.import_character(src, self.chars, replace=True)
        self.assertEqual(r.path, self.hero)
        self.assertEqual(r.replaced, self.hero)
        self.assertEqual(H.read_bytes(self.hero), H.read_bytes(src))
        self.assertEqual(H.read_bytes(r.backup), self.hero_bytes)
        self.assertEqual(len(self.snapshots("pre-import")), 1)

    def test_import_replace_with_other_name_retires_old(self):
        src = self.write_variant(os.path.join(self.out, "renamed.json"), char_name="Renamed")
        r = C.import_character(src, self.chars, replace=True)
        self.assertEqual(os.path.basename(r.path), "Renamed#1.json")
        self.assertEqual(self.files(), ["Renamed#1.json"])
        self.assertEqual(H.read_bytes(os.path.join(r.retired, "SaveCharacters", "SampleHero#1.json")),
                         self.hero_bytes)

    def test_import_replace_undone_if_retiring_fails(self):
        src = self.write_variant(os.path.join(self.out, "renamed.json"), char_name="Renamed")
        with mock.patch.object(C, "_retire", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                C.import_character(src, self.chars, replace=True)
        self.assertEqual(self.files(), ["SampleHero#1.json"])
        self.assertEqual(H.read_bytes(self.hero), self.hero_bytes)

    def test_import_as_copy(self):
        r = C.import_character(H.SAMPLE_SAVE, self.chars, as_copy=True)
        self.assertEqual(os.path.basename(r.path), "SampleHero#2.json")
        self.assertTrue(HEX32.match(r.new_guid))
        self.assertNotEqual(r.new_guid, self.load(self.hero).root["meta_data"]["char_guid"])
        self.assertEqual(H.read_bytes(self.hero), self.hero_bytes)
        with self.assertRaises(ValueError):
            C.import_character(H.SAMPLE_SAVE, self.chars, replace=True, as_copy=True)

    def test_import_refused_while_game_runs(self):
        self.game_running = True
        src = self.write_variant(os.path.join(self.out, "x.json"), char_guid=C.new_char_guid())
        with self.assertRaises(C.GameRunningError):
            C.import_character(src, self.chars)
        self.assertEqual(self.files(), ["SampleHero#1.json"])


# --------------------------------------------------------------------------
class SnapshotTests(_CharsCase):
    def test_snapshot_only_game_layout(self):
        other = os.path.join(self.dir, "copies")
        os.makedirs(other)
        shutil.copyfile(H.SAMPLE_SAVE, os.path.join(other, "A#1.json"))
        with self.assertRaises(ValueError):
            C.snapshot(other, "pre-test")
        self.assertEqual(os.listdir(self.snaps), [])
        snap = C.snapshot(self.chars, "pre-test")
        self.assertEqual(sorted(os.listdir(snap)), ["SaveCharacters", "SaveGames"])
        empty = os.path.join(self.dir, "e", "SaveCharacters")
        os.makedirs(empty)
        self.assertIsNone(C.snapshot(empty, "pre-test"))

    def test_write_verified_never_overwrites(self):
        with self.assertRaises(FileExistsError):
            C._write_verified(self.hero, self.hero_bytes)
        self.assertEqual(self.files(), ["SampleHero#1.json"], "temp file cleaned up")
        with self.assertRaises(ValueError):
            C._write_verified(os.path.join(self.chars, "x.json"), b'{"a": 1}')
        self.assertEqual(self.files(), ["SampleHero#1.json"])


# --------------------------------------------------------------------------
class CliTests(_CharsCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = dw_save.main(["chars", "--dir", self.chars] + list(args))
        return rc, out.getvalue(), err.getvalue()

    def test_list_and_operations(self):
        rc, out, _ = self.run_cli("list")
        self.assertEqual(rc, 0)
        self.assertIn("SampleHero#1.json", out)
        self.assertEqual(self.run_cli("duplicate", "SampleHero", "--name", "Twin")[0], 0)
        self.assertIn("Twin#1.json", self.files())
        self.assertEqual(self.run_cli("rename", "Twin#1.json", "Triplet")[0], 0)
        self.assertIn("Triplet#1.json", self.files())
        rc, _, _ = self.run_cli("delete", "Triplet")
        self.assertEqual(rc, 1, "delete needs --yes")
        self.assertIn("Triplet#1.json", self.files())
        self.assertEqual(self.run_cli("delete", "Triplet", "--yes")[0], 0)
        self.assertNotIn("Triplet#1.json", self.files())
        dest = os.path.join(self.dir, "exp.json")
        self.assertEqual(self.run_cli("export", "SampleHero", dest)[0], 0)
        self.assertEqual(H.read_bytes(dest), self.hero_bytes)
        rc, _, err = self.run_cli("import", dest)
        self.assertEqual(rc, C.EXIT_EXISTS)
        self.assertIn("--replace", err)
        self.assertEqual(self.run_cli("import", dest, "--as-copy")[0], 0)
        self.assertIn("SampleHero#2.json", self.files())
        rc, _, err = self.run_cli("rename", "SampleHero#1.json", "bad#name")
        self.assertEqual(rc, 1)
        rc, _, err = self.run_cli("rename", "Nobody", "Fine")
        self.assertEqual(rc, 1)
        self.assertIn("No character", err)

    def test_ambiguous_name(self):
        C.duplicate_character(self.hero)
        rc, _, err = self.run_cli("export", "SampleHero", os.path.join(self.dir, "e.json"))
        self.assertEqual(rc, 1)
        self.assertIn("use the file name", err)

    def test_game_running(self):
        self.game_running = True
        rc, _, err = self.run_cli("duplicate", "SampleHero")
        self.assertEqual(rc, 1)
        self.assertIn("running", err)
        self.assertIn("--force", err)
        self.assertEqual(self.run_cli("--force", "duplicate", "SampleHero")[0], 0)
        self.assertEqual(self.run_cli("duplicate", "SampleHero#1.json", "--force")[0], 0,
                         "options after the subcommand")

    def test_options_after_subcommand_and_unsupported(self):
        out, err = io.StringIO(), io.StringIO()
        v83 = os.path.join(self.dir, "old.json")
        shutil.copyfile(H.SAMPLE_V83, v83)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = dw_save.main(["chars", "import", v83, "--dir", self.chars])
        self.assertEqual(rc, 1)
        self.assertIn("--force-unsupported", err.getvalue())
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = dw_save.main(["chars", "import", v83, "--dir", self.chars, "--force-unsupported"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.files()), 2)

    def test_global_flags_before_chars(self):
        # dwsave --force-unsupported chars ...: the global flags go to the chars command line.
        out, err = io.StringIO(), io.StringIO()
        v83 = os.path.join(self.dir, "old.json")
        shutil.copyfile(H.SAMPLE_V83, v83)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = dw_save.main(["--force-unsupported", "chars", "import", v83, "--dir", self.chars])
        self.assertEqual(rc, 0, err.getvalue())
        self.assertEqual(len(self.files()), 2)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = dw_save.main(["--force", "--force-unsupported", "characters", "list", "--dir", self.chars])
        self.assertEqual(rc, 0, err.getvalue())

    def test_resolve_prefers_folder_and_refuses_outside(self):
        cwd = os.path.join(self.dir, "cwd")
        os.makedirs(cwd)
        decoy = os.path.join(cwd, "SampleHero#1.json")
        shutil.copyfile(H.SAMPLE_SAVE, decoy)
        old = os.getcwd()
        os.chdir(cwd)
        try:
            self.assertEqual(C.resolve("SampleHero#1.json", self.chars), os.path.join(self.chars, "SampleHero#1.json"))
            rc, _, _ = self.run_cli("delete", "SampleHero#1.json", "--yes")
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.isfile(decoy), "the copy in the current folder is left alone")
            self.assertEqual(self.files(), [])
            rc, _, err = self.run_cli("delete", decoy, "--yes")
            self.assertEqual(rc, 1)
            self.assertIn("outside the character folder", err)
            self.assertTrue(os.path.isfile(decoy))
        finally:
            os.chdir(old)
        for d in os.listdir(self.snaps):
            self.assertNotIn("cwd", os.listdir(os.path.join(self.snaps, d)))

    def test_hardcore_duplicate_warns(self):
        s = self.load(self.hero)
        s.root["Hardcore"]["IsHardcore"] = True
        with open(self.hero, "wb") as f:
            f.write(s.to_bytes())
        rc, _, err = self.run_cli("duplicate", "SampleHero")
        self.assertEqual(rc, 0)
        self.assertIn("HARDCORE", err)
        self.assertIn("AssociatedWorld", err)


# --------------------------------------------------------------------------
@unittest.skipIf(tk is None, "tkinter not available")
class DialogTests(_CharsCase):
    def setUp(self):
        super().setUp()
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest("no display: %s" % e)
        self.tk.withdraw()
        self.addCleanup(self.tk.destroy)
        from dragonwilds_save_editor.gui.context import AppContext
        from dragonwilds_save_editor.gui import characters_dialog as CD
        self.CD = CD
        self.ctx = AppContext(self.tk)
        self.ctx.game = H.game_data()
        self.opened = []
        for name in ("showinfo", "showerror", "showwarning"):
            p = mock.patch.object(messagebox, name)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)
        self.dlg = CD.CharactersDialog(self.tk, self.ctx, open_fn=self.opened.append, folder=self.chars)

    def test_lists_and_opens(self):
        self.assertEqual(len(self.dlg._rows), 1)
        self.assertTrue(self.dlg.select_path(self.hero))
        self.assertEqual(self.dlg.open_selected(), self.hero)
        self.assertEqual(self.opened, [self.hero])

    def test_duplicate_rename_delete_open_character(self):
        self.ctx.load(self.hero)
        self.dlg.refresh()
        self.dlg.select_path(self.hero)
        dup = self.dlg.duplicate_selected(new_name="Twin")
        self.assertEqual(os.path.basename(dup), "Twin#1.json")
        self.assertEqual(len(self.dlg._rows), 2)

        self.dlg.select_path(self.hero)
        self.ctx.mark_dirty("edit")
        self.assertIsNone(self.dlg.rename_selected(new_name="Hero"))
        self.showwarning.assert_called()
        self.assertTrue(os.path.isfile(self.hero))
        self.ctx.reload()

        new = self.dlg.rename_selected(new_name="Hero")
        self.assertEqual(os.path.basename(new), "Hero#1.json")
        self.assertEqual(self.ctx.path, new, "the open character follows the rename")
        self.assertEqual(self.ctx.save.root["meta_data"]["char_name"], "Hero")

        self.dlg.select_path(new)
        with mock.patch.object(messagebox, "askyesno", return_value=False):
            self.assertIsNone(self.dlg.delete_selected())
        self.assertTrue(os.path.isfile(new))
        with mock.patch.object(messagebox, "askyesno", return_value=True):
            dest = self.dlg.delete_selected()
        self.assertTrue(os.path.isdir(dest))
        self.assertFalse(os.path.exists(new))
        self.assertIsNone(self.ctx.save, "the deleted character is closed")

    def test_game_running_prompt(self):
        self.game_running = True
        self.dlg.select_path(self.hero)
        with mock.patch.object(messagebox, "askyesno", return_value=False):
            self.assertIsNone(self.dlg.duplicate_selected(new_name="Twin"))
        self.assertEqual(self.files(), ["SampleHero#1.json"])
        with mock.patch.object(messagebox, "askyesno", return_value=True):
            self.assertTrue(self.dlg.duplicate_selected(new_name="Twin"))

    def test_name_prompt_reasks_until_valid(self):
        self.dlg.select_path(self.hero)
        with mock.patch.object(simpledialog, "askstring", side_effect=["bad#", "Okay"]):
            path = self.dlg.rename_selected()
        self.assertEqual(os.path.basename(path), "Okay#1.json")
        self.showerror.assert_called_once()

    def test_export_and_import(self):
        out = os.path.join(self.dir, "exp.json")
        self.dlg.select_path(self.hero)
        self.assertEqual(self.dlg.export_selected(dest=out), out)
        self.ctx.load(self.hero)
        # Same GUID: Cancel does nothing, No imports a copy, Yes replaces (backup first).
        with mock.patch.object(messagebox, "askyesnocancel", return_value=None):
            self.assertIsNone(self.dlg.import_file(out))
        with mock.patch.object(messagebox, "askyesnocancel", return_value=False):
            r = self.dlg.import_file(out)
        self.assertEqual(os.path.basename(r.path), "SampleHero#2.json")
        self.assertTrue(r.new_guid)
        with mock.patch.object(messagebox, "askyesnocancel", return_value=True):
            r = self.dlg.import_file(out)
        self.assertEqual(r.path, self.hero)
        self.assertTrue(os.path.isfile(r.backup))
        self.assertEqual(self.ctx.path, self.hero)
        notchar = os.path.join(self.dir, "n.json")
        with open(notchar, "w") as f:
            f.write("{}")
        self.assertIsNone(self.dlg.import_file(notchar))
        self.showerror.assert_called()

    def test_unsupported_version_offers_session_override(self):
        v83 = os.path.join(self.dir, "old.json")
        shutil.copyfile(H.SAMPLE_V83, v83)
        with mock.patch.object(messagebox, "askyesno", return_value=False) as ask:
            self.assertIsNone(self.dlg.import_file(v83))
        self.assertIn("Allow saving anyway", ask.call_args[0][1])
        self.assertFalse(self.ctx.acknowledged_problems)
        self.assertEqual(self.files(), ["SampleHero#1.json"])
        with mock.patch.object(messagebox, "askyesno", return_value=True):
            r = self.dlg.import_file(v83)
        self.assertTrue(os.path.isfile(r.path))
        problem = C.compat.save_version_problem(self.load(v83).root)
        self.assertEqual(self.ctx.acknowledged_problems, {problem}, "exactly that problem is acknowledged")
        self.assertEqual(self.ctx.world_event, "readonly", "the world row and World tab are refreshed")
        # The same problem is not asked again this session...
        self.dlg.select_path(r.path)
        with mock.patch.object(messagebox, "askyesno", side_effect=AssertionError("asked")):
            self.assertTrue(self.dlg.duplicate_selected(new_name="Oldie"))
        # ...but a different problem (another Version) is.
        v99 = self.write_variant(os.path.join(self.dir, "v99.json"), char_guid=C.new_char_guid(), Version=99)
        with mock.patch.object(messagebox, "askyesno", return_value=False) as ask:
            self.assertIsNone(self.dlg.import_file(v99))
        self.assertIn("99", ask.call_args[0][1])
        self.assertEqual(len(self.ctx.acknowledged_problems), 1)

    def test_acknowledged_in_app_covers_character_operations(self):
        v83 = os.path.join(self.dir, "old.json")
        shutil.copyfile(H.SAMPLE_V83, v83)
        self.ctx.acknowledged_problems.add(C.compat.save_version_problem(self.load(v83).root))
        with mock.patch.object(messagebox, "askyesno", side_effect=AssertionError("asked")):
            self.assertTrue(self.dlg.import_file(v83))

    def test_duplicate_keeps_nonstrict_name(self):
        odd = self.write_variant(os.path.join(self.chars, "Bob_#1.json"), char_name="Bob_",
                                 char_guid=C.new_char_guid())
        self.dlg.refresh()
        self.dlg.select_path(odd)
        self.ctx.load(odd)
        self.ctx.mark_dirty("edit")
        with mock.patch.object(simpledialog, "askstring", return_value="Bob_") as ask:
            path = self.dlg.duplicate_selected()
        self.assertIn("NOT included", ask.call_args[0][1])
        self.assertEqual(os.path.basename(path), "Bob_#2.json")
        self.assertEqual(self.load(path).root["meta_data"]["char_name"], "Bob_")

    def test_import_replace_other_name_opens_imported(self):
        self.ctx.load(self.hero)
        src = self.write_variant(os.path.join(self.dir, "renamed.json"), char_name="Renamed")
        with mock.patch.object(messagebox, "askyesnocancel", return_value=True):
            r = self.dlg.import_file(src)
        self.assertEqual(os.path.basename(r.path), "Renamed#1.json")
        self.assertEqual(self.ctx.path, r.path)

    def test_documents_dir(self):
        self.assertTrue(os.path.isdir(self.CD.documents_dir()))


if __name__ == "__main__":
    unittest.main()
