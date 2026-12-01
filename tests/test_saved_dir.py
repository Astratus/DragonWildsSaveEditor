"""Save-root overrides use synthetic files and never access real game saves."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    from . import _helpers as H
except ImportError:
    import _helpers as H

from dragonwilds_save_editor import characters, containers, lodestones, paths, spud
from dragonwilds_save_editor.gamedata import install

dw_save = H.dw_save


class SavedDirTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = temp.name
        self.env_root = os.path.join(self.temp, "environment saves")
        self.cli_root = os.path.join(self.temp, "command line saves")
        self.backups = os.path.join(self.temp, "editor backups")
        patcher = mock.patch.dict(os.environ, {"DWSAVE_SAVED_DIR": self.env_root})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, main, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(args)
        return rc, out.getvalue(), err.getvalue()

    def make_saves(self, root, filename):
        chars = os.path.join(root, "SaveCharacters")
        worlds = os.path.join(root, "SaveGames")
        os.makedirs(chars)
        os.makedirs(worlds)
        shutil.copyfile(H.SAMPLE_SAVE, os.path.join(chars, filename))
        with open(os.path.join(worlds, "Synthetic.sav"), "wb") as f:
            f.write(b"synthetic world snapshot content")
        return chars

    def test_environment_is_read_after_modules_are_imported(self):
        self.assertEqual(paths.game_saved_dir(), self.env_root)
        self.assertEqual(characters.characters_dir(), os.path.join(self.env_root, "SaveCharacters"))
        self.assertEqual(install.default_log_dir(), os.path.join(self.env_root, "Logs"))
        with mock.patch.dict(os.environ, {"DWSAVE_SAVED_DIR": self.cli_root}):
            self.assertEqual(paths.game_saved_dir(), self.cli_root)
            self.assertEqual(characters.characters_dir(), os.path.join(self.cli_root, "SaveCharacters"))

    def test_empty_or_missing_environment_uses_existing_default(self):
        local = os.path.join(self.temp, "local app data")
        expected = os.path.join(local, "RSDragonwilds", "Saved")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": local, "DWSAVE_SAVED_DIR": ""}):
            self.assertEqual(paths.game_saved_dir(), expected)
            del os.environ["DWSAVE_SAVED_DIR"]
            self.assertEqual(paths.game_saved_dir(), expected)
        self.assertFalse(os.path.exists(local))

    def test_lookup_never_creates_save_root(self):
        self.assertEqual(paths.game_saved_dir(), self.env_root)
        self.assertEqual(characters.list_characters(), [])
        self.assertEqual(spud.spud_cache_files(), [])
        self.assertFalse(os.path.exists(self.env_root))

    def test_nested_override_precedence_and_restoration(self):
        nested = os.path.join(self.temp, "nested saves")
        with paths.saved_dir_override(self.cli_root):
            self.assertEqual(paths.game_saved_dir(), self.cli_root)
            self.assertEqual(os.environ["DWSAVE_SAVED_DIR"], self.env_root)
            with paths.saved_dir_override(None):
                self.assertEqual(paths.game_saved_dir(), self.cli_root)
            with self.assertRaisesRegex(RuntimeError, "test failure"):
                with paths.saved_dir_override(nested):
                    self.assertEqual(paths.game_saved_dir(), nested)
                    raise RuntimeError("test failure")
            self.assertEqual(paths.game_saved_dir(), self.cli_root)
        self.assertEqual(paths.game_saved_dir(), self.env_root)
        self.assertFalse(os.path.exists(self.cli_root))

    def test_empty_cli_root_is_rejected_without_changing_root(self):
        commands = (
            (dw_save.main, ["--saved-dir", "", "character.json", "info"]),
            (dw_save.main, ["chars", "list", "--saved-dir="]),
            (characters.main, ["--saved-dir", "", "list"]),
            (spud.main, ["--saved-dir", "", "world.sav", "info"]),
            (containers.main, ["--saved-dir=", "world.sav"]),
            (lodestones.main, ["--saved-dir", "", "world.sav"]),
        )
        for main, args in commands:
            with self.subTest(module=main.__module__, args=args):
                with self.assertRaises(SystemExit) as error:
                    self.run_cli(main, args)
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(paths.game_saved_dir(), self.env_root)
                self.assertEqual(os.environ["DWSAVE_SAVED_DIR"], self.env_root)
        self.assertFalse(os.path.exists(self.env_root))

    def test_first_world_import_does_not_cache_invocation_root(self):
        code = """
import json
import sys
from dragonwilds_save_editor import paths

with paths.saved_dir_override(sys.argv[1]):
    from dragonwilds_save_editor import spud
    selected = paths.game_saved_dir()
print(json.dumps([selected, paths.game_saved_dir(), spud.WORLD_SAVE_DIR,
                  spud.SPUD_CACHE_DIR]))
"""
        result = subprocess.run([sys.executable, "-c", code, self.cli_root], cwd=H.ROOT,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            self.cli_root, self.env_root,
            os.path.join(self.env_root, "SaveGames"),
            os.path.join(self.env_root, "SpudCache"),
        ])

    def test_character_cli_flag_positions_aliases_and_leading_flags(self):
        self.make_saves(self.env_root, "Environment#1.json")
        self.make_saves(self.cli_root, "Selected#1.json")
        commands = [
            ["--saved-dir", self.cli_root, "chars", "list"],
            ["--saved-dir=" + self.cli_root, "characters", "list"],
            ["chars", "--saved-dir", self.cli_root, "list"],
            ["chars", "list", "--saved-dir", self.cli_root],
            ["--force", "--saved-dir", self.cli_root, "characters", "list"],
            ["--saved-dir", self.cli_root, "--force-unsupported", "chars", "list"],
        ]
        for args in commands:
            with self.subTest(args=args):
                rc, out, err = self.run_cli(dw_save.main, args)
                self.assertEqual(rc, 0, err)
                self.assertIn("Selected#1.json", out)
                self.assertNotIn("Environment#1.json", out)
                self.assertEqual(paths.game_saved_dir(), self.env_root)
                self.assertEqual(os.environ["DWSAVE_SAVED_DIR"], self.env_root)
        rc, out, err = self.run_cli(dw_save.main, ["chars", "list"])
        self.assertEqual(rc, 0, err)
        self.assertIn("Environment#1.json", out)
        self.assertNotIn("Selected#1.json", out)

    def test_explicit_character_folder_wins_over_root(self):
        self.make_saves(self.cli_root, "Root#1.json")
        explicit = self.make_saves(os.path.join(self.temp, "explicit saves"), "Explicit#1.json")
        for args in (
            ["--saved-dir", self.cli_root, "chars", "--dir", explicit, "list"],
            ["chars", "list", "--saved-dir", self.cli_root, "--dir", explicit],
        ):
            with self.subTest(args=args):
                rc, out, err = self.run_cli(dw_save.main, args)
                self.assertEqual(rc, 0, err)
                self.assertIn("Explicit#1.json", out)
                self.assertNotIn("Root#1.json", out)

    def test_direct_character_cli_and_failed_invocation_restore_root(self):
        self.make_saves(self.cli_root, "Selected#1.json")
        rc, out, err = self.run_cli(characters.main, ["list", "--saved-dir", self.cli_root])
        self.assertEqual(rc, 0, err)
        self.assertIn("Selected#1.json", out)
        rc, _, err = self.run_cli(dw_save.main, ["--saved-dir", self.cli_root, "chars", "duplicate", "Missing"])
        self.assertEqual(rc, 1)
        self.assertIn("No character", err)
        self.assertEqual(paths.game_saved_dir(), self.env_root)

    def test_snapshot_reads_both_siblings_from_current_root(self):
        self.make_saves(self.cli_root, "Selected#1.json")
        with paths.saved_dir_override(self.cli_root):
            snapshot = dw_save.snapshot_game_saves(dest_root=self.backups)
        self.assertEqual(os.path.dirname(snapshot), self.backups)
        self.assertEqual(sorted(os.listdir(snapshot)), ["SaveCharacters", "SaveGames"])
        self.assertEqual(H.read_bytes(os.path.join(snapshot, "SaveCharacters", "Selected#1.json")),
                         H.read_bytes(H.SAMPLE_SAVE))
        self.assertEqual(H.read_bytes(os.path.join(snapshot, "SaveGames", "Synthetic.sav")),
                         b"synthetic world snapshot content")

    def test_character_mutation_snapshots_selected_root(self):
        selected = self.make_saves(self.cli_root, "Selected#1.json")
        untouched = self.make_saves(self.env_root, "Environment#1.json")
        with mock.patch.object(dw_save, "snapshot_root", return_value=self.backups), \
                mock.patch.object(dw_save, "game_is_running", return_value=False):
            rc, _, err = self.run_cli(dw_save.main, ["--saved-dir", self.cli_root, "chars",
                                                   "duplicate", "Selected#1.json", "--name", "Twin"])
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(os.path.join(selected, "Twin#1.json")))
        self.assertEqual(os.listdir(untouched), ["Environment#1.json"])
        snapshots = os.listdir(self.backups)
        self.assertEqual(len(snapshots), 1)
        snapshot = os.path.join(self.backups, snapshots[0])
        self.assertEqual(os.listdir(os.path.join(snapshot, "SaveCharacters")), ["Selected#1.json"])
        self.assertEqual(os.listdir(os.path.join(snapshot, "SaveGames")), ["Synthetic.sav"])

    def test_cache_lookup_follows_environment_and_invocation(self):
        for root, name in ((self.env_root, "environment.lvl"), (self.cli_root, "selected.lvl")):
            cache = os.path.join(root, "SpudCache")
            os.makedirs(cache)
            with open(os.path.join(cache, name), "wb") as f:
                f.write(b"synthetic cache")
        self.assertEqual(spud.spud_cache_files(), ["environment.lvl"])
        with paths.saved_dir_override(self.cli_root):
            self.assertEqual(spud.spud_cache_files(), ["selected.lvl"])
            self.assertEqual(spud.spud_cache_files(os.path.join(self.env_root, "SpudCache")),
                             ["environment.lvl"])
        self.assertEqual(spud.spud_cache_files(), ["environment.lvl"])

    def test_world_commands_use_root_without_rewriting_explicit_paths(self):
        for filename in (os.path.join("copies", "Synthetic.sav"), os.path.join(self.temp, "Synthetic.sav")):
            for command in ("spud", "containers", "lodestones"):
                with self.subTest(command=command, filename=filename):
                    observed = []

                    def load(path):
                        observed.append((path, paths.game_saved_dir()))
                        return []

                    with contextlib.ExitStack() as stack:
                        if command == "lodestones":
                            stack.enter_context(mock.patch.object(lodestones, "list_lodestones", side_effect=load))
                            main, args = lodestones.main, [filename, "--json"]
                        else:
                            stack.enter_context(mock.patch.object(spud, "WorldFile", side_effect=load))
                            if command == "spud":
                                stack.enter_context(mock.patch.object(spud, "_cmd_info"))
                                main, args = spud.main, [filename, "info"]
                            else:
                                stack.enter_context(mock.patch.object(containers, "list_containers", return_value=[]))
                                main, args = containers.main, [filename]
                        rc, _, err = self.run_cli(main, ["--saved-dir", self.cli_root] + args)
                    self.assertEqual(rc, 0, err)
                    self.assertEqual(observed, [(filename, self.cli_root)])
                    self.assertEqual(paths.game_saved_dir(), self.env_root)

    def test_character_file_cli_uses_root_without_rewriting_path(self):
        observed = []

        def load(filename, game):
            observed.append((filename, paths.game_saved_dir()))
            return mock.Mock()

        filename = os.path.join("copies", "character.json")
        with mock.patch.object(dw_save, "SaveFile", side_effect=load), \
                mock.patch.object(dw_save, "cmd_info", return_value=0):
            rc, _, err = self.run_cli(dw_save.main, ["--saved-dir", self.cli_root, filename, "info"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(observed, [(filename, self.cli_root)])
        self.assertEqual(paths.game_saved_dir(), self.env_root)


if __name__ == "__main__":
    unittest.main()
