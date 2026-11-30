"""Tests for the version guard (dragonwilds_save_editor/compat.py) and where it is enforced:
SaveFile.save(), the dwsave CLI, WorldFile.save(), the GUI context and the app's banner.

Unsupported saves are temp copies of the synthetic fixtures with a changed Version (or the v83
fixture); installed-game detection runs only against fake installs in a temp folder
(tests/gamedata_fixture.py). _helpers switches the session-wide detection off.
"""

import contextlib
import io
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

try:
    from . import _helpers as H
    from . import gamedata_fixture as F
    from .test_spud import VER, build_world
except ImportError:  # discovered as a top-level module
    import _helpers as H
    import gamedata_fixture as F
    from test_spud import VER, build_world

from dragonwilds_save_editor import compat  # noqa: E402
from dragonwilds_save_editor import spud as dw_spud  # noqa: E402

dw_save = H.dw_save
NEWER_VER = b"\x0a\x02\x00\x00\xfa\x03\x00\x00"    # UE5 file version 1018 (> 1017)


def with_version(src, dst, version):
    """Copy a fixture save, replacing its top-level Version number (byte-exact otherwise)."""
    data = H.read_bytes(src)
    new, n = re.subn(rb'^(\{\r?\n\t"Version": )\d+', lambda m: m.group(1) + str(version).encode(), data, count=1)
    assert n == 1
    with open(dst, "wb") as f:
        f.write(new)
    return dst


class VersionLogicTests(unittest.TestCase):
    def test_parse_and_compare(self):
        self.assertEqual(compat.parse_version("1.0.2.2"), (1, 0, 2, 2))
        self.assertEqual(compat.parse_version("1.0.x"), (1, 0))
        self.assertEqual(compat.parse_version("1.0.3-hotfix"), (1, 0, 3))
        self.assertEqual(compat.parse_version("v1.0.3"), (1, 0, 3))
        self.assertIsNone(compat.parse_version("garbage"))
        self.assertIsNone(compat.parse_version(None))
        self.assertTrue(compat.build_is_newer("1.0.3-hotfix", "1.0.2"))
        self.assertTrue(compat.build_is_newer("v1.0.3"))
        self.assertFalse(compat.build_is_newer("1.0.2.7"))                 # default target: 1.0.2.x
        self.assertFalse(compat.build_is_newer("1.0.2"))
        self.assertFalse(compat.build_is_newer("1.0.2.2", "1.0.2"))
        self.assertFalse(compat.build_is_newer("1.0.2.9", "1.0.2"))   # same 1.0.2.x series
        self.assertFalse(compat.build_is_newer("1.0.1.0", "1.0.2"))
        self.assertTrue(compat.build_is_newer("1.0.3.0", "1.0.2"))
        self.assertTrue(compat.build_is_newer("1.1", "1.0.2"))
        self.assertFalse(compat.build_is_newer(None, "1.0.2"))
        self.assertFalse(compat.build_is_newer("garbage", "1.0.2"))

    def test_target_is_its_own_constant(self):
        self.assertEqual(compat.TARGET_GAME_SERIES, "1.0.2")
        self.assertEqual(compat.target_game_version(), "1.0.2")
        # A catalog rebuilt from a newer game does not move the target.
        with mock.patch("dragonwilds_save_editor.catalog.bundled_status", return_value={"game_version": "1.0.3.0"}):
            self.assertIsNotNone(compat.game_build_problem("1.0.3.0"))

    def test_save_versions(self):
        self.assertEqual(compat.SUPPORTED_SAVE_VERSIONS, (86,))
        s86 = dw_save.SaveFile(H.SAMPLE_SAVE, H.game_data())
        self.assertEqual(s86.version, 86)
        self.assertIsNone(compat.save_version_problem(s86.root))
        s83 = dw_save.SaveFile(H.SAMPLE_V83, H.game_data())
        self.assertIn("Version 83", compat.save_version_problem(s83.root))
        self.assertIn("1.0.1 and 1.0.2.x", compat.save_version_problem(s83.root))
        self.assertIn("(missing)", compat.save_version_problem({}))
        self.assertIsNotNone(compat.save_version_problem({"Version": True}))

    def test_build_problem_and_combined(self):
        self.assertIsNone(compat.game_build_problem(None))                  # no game found: no warning
        self.assertIsNone(compat.game_build_problem(compat.target_game_version()))
        msg = compat.game_build_problem("1.0.3.0")
        self.assertIn("1.0.3.0", msg)
        self.assertIn("newer", msg)
        root = dw_save.SaveFile(H.SAMPLE_SAVE, H.game_data()).root
        self.assertEqual(compat.character_problems(root, None), [])
        self.assertEqual(len(compat.character_problems(root, "1.0.3.0")), 1)
        self.assertEqual(len(compat.character_problems({"Version": 99}, "1.0.3.0")), 2)
        self.assertEqual(compat.character_problems(root), [])               # session detection is off


class CloseTests(unittest.TestCase):
    def test_close_clears_save_problems(self):
        # Deleting the open character (Characters dialog) closes it: no stale read-only banner.
        from dragonwilds_save_editor.gui import context as C
        ctx = C.AppContext(None)
        ctx.game = H.game_data()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "old.json")
            shutil.copyfile(H.SAMPLE_V83, path)
            ctx.load(path)
            self.assertTrue(ctx.save_problems)
            self.assertTrue(ctx.save_read_only)
            ctx.close()
        self.assertEqual(ctx.save_problems, [])
        self.assertFalse(ctx.save_read_only)


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name

    def detect(self):
        return compat.detect_installed_game_version(steam_roots=[], log_dir=self.tmp, drives=[self.tmp])

    def test_not_found_is_none(self):
        self.assertIsNone(self.detect())

    def test_reads_project_version_of_fake_install(self):
        F.make_game(os.path.join(self.tmp, "Games", "Dragonwilds"), version="1.0.3.0")
        self.assertEqual(self.detect(), "1.0.3.0")

    def damage_pak(self, root, data=b"not a pak"):
        with open(os.path.join(root, "RSDragonwilds", "Content", "Paks", "RSDragonwilds-Windows.pak"), "wb") as f:
            f.write(data)

    def test_fails_soft(self):
        from dragonwilds_save_editor.gamedata import install
        with mock.patch.object(install, "steam_candidates", side_effect=RuntimeError("boom")):
            self.assertIsNone(self.detect())
        # An install folder whose pak is damaged: no version, no exception.
        root, _ = F.make_game(os.path.join(self.tmp, "Games", "Dragonwilds"))
        self.damage_pak(root)
        self.assertIsNone(self.detect())
        with mock.patch("dragonwilds_save_editor.gamedata.game.PakFile",
                        side_effect=__import__("struct").error("odd pak")):
            self.assertIsNone(self.detect())

    def test_odd_pak_does_not_end_the_search_and_first_hit_wins(self):
        bad, _ = F.make_game(os.path.join(self.tmp, "Games", "Dragonwilds1"), version="1.0.9.0")
        F.make_game(os.path.join(self.tmp, "Games", "Dragonwilds2"), version="1.0.3.0")
        F.make_game(os.path.join(self.tmp, "Games", "Dragonwilds3"), version="1.0.4.0")
        self.damage_pak(bad, b"\0" * 64)
        self.assertEqual(self.detect(), "1.0.3.0")

    def test_skips_non_local_folders(self):
        F.make_game(os.path.join(self.tmp, "Games", "Dragonwilds"), version="1.0.3.0")
        seen = []
        found = compat.detect_installed_game_version(is_local=lambda p: seen.append(p) or False,
                                                     steam_roots=[], log_dir=self.tmp, drives=[self.tmp])
        self.assertIsNone(found)
        self.assertTrue(seen)
        self.assertFalse(compat._drive_is_fixed("\\\\server\\share\\Dragonwilds"))
        self.assertFalse(compat._drive_is_fixed("//server/share/Dragonwilds"))
        if os.name == "nt":
            self.assertTrue(compat._drive_is_fixed(self.tmp))

    def test_network_and_removable_libraries_are_never_touched(self):
        # A Steam root whose libraryfolders.vdf lists a UNC share, a mapped network drive and a
        # USB drive: none of them may reach isdir/glob/listdir/open in the automatic check.
        import builtins
        import glob as glob_mod
        steam = os.path.join(self.tmp, "Steam")
        os.makedirs(os.path.join(steam, "steamapps"))
        with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), "w", encoding="utf-8") as f:
            f.write('"libraryfolders"\n{\n'
                    '\t"0"\n\t{\n\t\t"path"\t\t"\\\\\\\\server\\\\share\\\\SteamLibrary"\n\t}\n'
                    '\t"1"\n\t{\n\t\t"path"\t\t"Z:\\\\SteamLibrary"\n\t}\n'
                    '\t"2"\n\t{\n\t\t"path"\t\t"E:\\\\SteamLibrary"\n\t}\n}\n')
        from dragonwilds_save_editor.gamedata import install
        with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), encoding="utf-8") as f:
            self.assertEqual(len(install.parse_library_folders(f.read())), 3)    # the stub parses
        logs = os.path.join(self.tmp, "Logs")
        os.makedirs(logs)
        with open(os.path.join(logs, "game.log"), "w", encoding="utf-8") as f:
            f.write("Loaded Z:/Games/Dragonwilds/RSDragonwilds/Binaries/Win64/x.exe\n"
                    "Loaded //server/share/Dragonwilds/RSDragonwilds/Content/Paks\n")
        bad = ("\\\\", "//", "Z:", "E:")

        def is_local(p):   # Z: and E: stand for a mapped network drive and a USB stick
            return compat._drive_is_fixed(p) and not str(p).upper().startswith(("Z:", "E:"))
        touched = []

        def spy(fn):
            def wrapper(p, *a, **k):
                touched.append(str(p))
                return fn(p, *a, **k)
            return wrapper
        real_open = builtins.open
        with mock.patch.object(os.path, "isdir", spy(os.path.isdir)), \
                mock.patch.object(os.path, "isfile", spy(os.path.isfile)), \
                mock.patch.object(os, "listdir", spy(os.listdir)), \
                mock.patch.object(glob_mod, "glob", spy(glob_mod.glob)), \
                mock.patch.object(builtins, "open", spy(real_open)):
            found = compat.detect_installed_game_version(
                is_local=is_local, steam_roots=[steam, "\\\\server\\Steam", "Z:\\Steam"],
                log_dir=logs, drives=["Z:\\", "\\\\server\\share\\", self.tmp])
        self.assertIsNone(found)
        self.assertTrue(any(t.startswith(steam) for t in touched))     # the local root was searched
        offending = [t for t in touched if t.replace("\\\\?\\", "").upper().startswith(bad)
                     or "SERVER" in t.upper() or t.upper().startswith(("Z:", "E:"))]
        self.assertEqual(offending, [])

    def test_cached_per_session(self):
        with mock.patch.object(compat, "_installed", compat._UNSET), \
                mock.patch.object(compat, "detect_installed_game_version", return_value="1.0.2.2") as d:
            self.assertEqual(compat.installed_game_version(), "1.0.2.2")
            self.assertEqual(compat.installed_game_version(), "1.0.2.2")
            self.assertEqual(d.call_count, 1)
            compat.installed_game_version(refresh=True)
            self.assertEqual(d.call_count, 2)


class SaveGuardTests(H.TempSaveCase):
    def test_library_refuses_unsupported_version(self):
        path = with_version(H.SAMPLE_SAVE, os.path.join(self.dir, "v87.json"), 87)
        before = H.read_bytes(path)
        s = dw_save.SaveFile(path, self.game)
        self.assertEqual(s.to_bytes(), before)       # still reads byte-exact
        s.set_skill("Fishing", level=30)
        with self.assertRaises(compat.UnsupportedVersionError) as cm:
            self.quiet_save(s)
        self.assertIn("Version 87", str(cm.exception))
        self.assertEqual(H.read_bytes(path), before)
        self.assertEqual([p for p in os.listdir(self.dir) if p.endswith(".pyedit.bak")], [])
        self.assertTrue(self.quiet_save(s, allow_unsupported=True))
        self.assertNotEqual(H.read_bytes(path), before)
        self.assertIsNone(self.quiet_save(s, dry_run=True))

    def _cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = dw_save.main(list(args))
        return rc, out.getvalue(), err.getvalue()

    def test_cli_refuses_without_force_unsupported(self):
        path = with_version(H.SAMPLE_SAVE, os.path.join(self.dir, "v87.json"), 87)
        before = H.read_bytes(path)
        rc, _, err = self._cli(path, "set-skill", "Fishing", "--level", "30")
        self.assertEqual(rc, 2)
        self.assertIn("--force-unsupported", err)
        self.assertEqual(H.read_bytes(path), before)
        rc, _, err = self._cli(path, "--dry-run", "set-skill", "Fishing", "--level", "30")
        self.assertEqual(rc, 0)
        self.assertIn("Warning", err)
        self.assertEqual(H.read_bytes(path), before)
        rc, out, _ = self._cli(path, "info")
        self.assertEqual(rc, 0)
        self.assertIn("WARNING", out)
        rc, _, _ = self._cli(path, "--force-unsupported", "set-skill", "Fishing", "--level", "30")
        self.assertEqual(rc, 0)
        self.assertNotEqual(H.read_bytes(path), before)

    def test_cli_refuses_when_installed_game_is_newer(self):
        before = H.read_bytes(self.path)
        with mock.patch.object(compat, "_installed", "1.0.3.0"):
            rc, _, err = self._cli(self.path, "set-skill", "Fishing", "--level", "30")
            self.assertEqual(rc, 2)
            self.assertIn("1.0.3.0", err)
            self.assertEqual(H.read_bytes(self.path), before)
            rc, out, _ = self._cli(self.path, "info")
            self.assertEqual(rc, 0)
            self.assertIn("WARNING", out)
            self.assertIn("1.0.3.0", out)
            rc, _, _ = self._cli(self.path, "--force-unsupported", "set-skill", "Fishing", "--level", "30")
            self.assertEqual(rc, 0)
        self.assertNotEqual(H.read_bytes(self.path), before)

    def test_cli_supported_save_writes_normally(self):
        rc, _, err = self._cli(self.path, "set-skill", "Fishing", "--level", "30")
        self.assertEqual((rc, err), (0, ""))


class WorldGuardTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "World.sav")
        mock.patch.object(dw_spud, "_game_is_running", return_value=False).start()
        mock.patch.object(dw_spud, "_snapshot_saves", return_value="SNAP").start()
        self.addCleanup(mock.patch.stopall)

    def write(self, data):
        with open(self.path, "wb") as f:
            f.write(data)

    def test_known_engine_version(self):
        self.write(build_world())
        w = dw_spud.WorldFile(self.path)
        self.assertEqual(w.engine_versions(), [dw_spud.KNOWN_ENGINE_VERSION])
        self.assertIsNone(w.unsupported_reason())
        self.assertEqual(compat.world_problems(w, None), [])

    def test_newer_engine_version_refuses_to_save(self):
        data = build_world()
        self.assertIn(VER, data)
        self.write(data.replace(VER, NEWER_VER))
        w = dw_spud.WorldFile(self.path)            # still readable
        self.assertIn("1018", w.unsupported_reason())
        self.assertEqual(len(compat.world_problems(w, None)), 1)
        self.assertEqual(len(compat.world_problems(w, "1.0.3.0")), 2)
        w.remove_defeated_boss("ai_boss_imaru")
        before = H.read_bytes(self.path)
        with self.assertRaises(RuntimeError):
            w.save()
        self.assertEqual(H.read_bytes(self.path), before)
        self.assertTrue(w.save(allow_unsupported=True)["written"])

    def test_newer_engine_version_refuses_save_as(self):
        # The experimental local copy writes through save_as(): same version guard as save().
        self.write(build_world().replace(VER, NEWER_VER))
        w = dw_spud.WorldFile(self.path)
        dest = os.path.join(self._tmp.name, "Copy.sav")
        with self.assertRaises(RuntimeError):
            w.save_as(dest)
        self.assertFalse(os.path.exists(dest))
        self.assertEqual(w.save_as(dest, allow_unsupported=True)["path"], os.path.abspath(dest))

    def test_older_engine_version_is_not_flagged(self):
        self.write(build_world().replace(VER, b"\x0a\x02\x00\x00\xf0\x03\x00\x00"))
        self.assertIsNone(dw_spud.WorldFile(self.path).unsupported_reason())

    def test_either_number_higher_is_flagged(self):
        # UE4 higher, UE5 lower.
        self.write(build_world().replace(VER, b"\x0b\x02\x00\x00\xf0\x03\x00\x00"))
        self.assertIn("523/1008", dw_spud.WorldFile(self.path).unsupported_reason())
        # UE4 lower, UE5 higher (a lexicographic tuple comparison would miss this one).
        self.write(build_world().replace(VER, b"\x09\x02\x00\x00\xfa\x03\x00\x00"))
        self.assertIn("521/1018", dw_spud.WorldFile(self.path).unsupported_reason())


try:
    import tkinter as tk
    from tkinter import messagebox
except ImportError:  # pragma: no cover
    tk = None


@unittest.skipIf(tk is None, "tkinter not available")
class GuiGuardTests(H.TempSaveCase):
    def setUp(self):
        super().setUp()
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest("no display: %s" % e)
        self.tk.withdraw()
        self.addCleanup(self._destroy)
        self.shown, self.answer = [], True
        for name in ("showinfo", "showerror", "showwarning"):
            p = mock.patch.object(messagebox, name, side_effect=lambda t, m, **k: self.shown.append(m))
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(messagebox, "askyesno", side_effect=lambda t, m, **k: self.answer)
        p.start()
        self.addCleanup(p.stop)
        self.worlds = os.path.join(self.dir, "SaveGames")
        os.makedirs(self.worlds)
        for p in (mock.patch.object(dw_spud, "WORLD_SAVE_DIR", self.worlds),
                  mock.patch.object(dw_save, "snapshot_game_saves", return_value="SNAP")):
            p.start()
            self.addCleanup(p.stop)

    def _destroy(self):
        try:
            self.tk.destroy()
        except tk.TclError:
            pass

    def test_context_read_only_and_override(self):
        from dragonwilds_save_editor.gui.context import AppContext
        ctx = AppContext(self.tk)
        ctx.game = self.game
        v83 = os.path.join(self.dir, "old.json")
        shutil.copyfile(H.SAMPLE_V83, v83)
        ctx.load(v83)
        self.assertTrue(ctx.save_read_only)
        ctx.save.set_skill("Fishing", level=30)
        ctx.mark_dirty("Fishing")
        before = H.read_bytes(v83)
        with self.assertRaises(RuntimeError):
            ctx.write()
        self.assertEqual(H.read_bytes(v83), before)
        ctx.allow_unsupported_editing()
        self.assertFalse(ctx.save_read_only)
        ctx.write()
        self.assertNotEqual(H.read_bytes(v83), before)
        ctx.load(self.path)                           # a supported save: no problems
        self.assertEqual(ctx.save_problems, [])
        # The override covers only the acknowledged problem: Version 87 needs a new confirmation,
        # the same v83 problem does not.
        v87 = with_version(H.SAMPLE_SAVE, os.path.join(self.dir, "v87.json"), 87)
        ctx.load(v87)
        self.assertTrue(ctx.save_read_only)
        self.assertFalse(ctx.allow_unsupported)
        with self.assertRaises(RuntimeError):
            ctx.write()
        ctx.load(v83)
        self.assertFalse(ctx.save_read_only)
        # A newer installed game is a new problem too, even for the acknowledged v83 save.
        with mock.patch.object(compat, "_installed", "1.0.3.0"):
            ctx.load(v83)
        self.assertTrue(ctx.save_read_only)
        ctx.allow_unsupported_editing()
        self.assertFalse(ctx.save_read_only)
        self.assertTrue(ctx.allow_unsupported)
        ctx.allow_unsupported = False                 # the setter clears every acknowledgement
        self.assertTrue(ctx.save_read_only)

    def test_app_banner_disables_save_until_override(self):
        from dragonwilds_save_editor.gui.app import App
        v87 = with_version(H.SAMPLE_SAVE, os.path.join(self.dir, "v87.json"), 87)
        world = os.path.join(self.worlds, "World.sav")
        with open(world, "wb") as f:
            f.write(build_world().replace(VER, NEWER_VER))
        app = App(self.tk)
        self.assertFalse(app.ro_frame.winfo_manager())          # nothing open: no banner
        app.open_path(self.path)
        self.assertFalse(app.ro_frame.winfo_manager())          # supported save: no banner
        self.assertTrue(app.btn_save.instate(["!disabled"]))
        app.open_path(v87)
        self.assertTrue(app.ro_frame.winfo_manager())
        self.assertIn("READ-ONLY: saving the character save is turned off", app.ro_var.get())
        self.assertIn("Character save: This character save is Version 87", app.ro_var.get())
        self.assertTrue(app.btn_save.instate(["disabled"]))
        menu, idx = app._save_menu
        self.assertEqual(str(menu.entrycget(idx, "state")), "disabled")
        app.ctx.save.set_skill("Fishing", level=30)
        app.ctx.mark_dirty("Fishing")
        before = H.read_bytes(v87)
        self.assertIsNone(app.on_save())                        # Ctrl+S still refuses
        self.assertIn("read-only", self.shown[-1])
        self.assertEqual(H.read_bytes(v87), before)
        # The world with newer level data is read-only too; the World tab's Save is disabled.
        self.assertTrue(app.open_world_path(world))
        self.assertTrue(app.ctx.world_read_only)
        self.assertTrue(app.btn_world_save.instate(["disabled"]))
        self.assertIn("the character save and the world save", app.ro_var.get())
        self.assertIn("World save: This world save has level data", app.ro_var.get())
        app.ctx.world.remove_defeated_boss("ai_boss_imaru")
        app.ctx.mark_world_dirty("removed Imaru")
        self.assertTrue(app.tabs["World"].btn_save.instate(["disabled"]))
        self.assertIsNone(app.on_save_world())
        # Declining the override changes nothing; accepting enables saving for the session.
        self.answer = False
        self.assertFalse(app.on_allow_unsupported())
        self.assertTrue(app.btn_save.instate(["disabled"]))
        self.answer = True
        self.assertTrue(app.on_allow_unsupported())
        self.assertIn("saving allowed anyway", app.ro_var.get())
        self.assertEqual(app.btn_allow.cget("text"), "Allow saving anyway...")
        self.assertTrue(app.btn_save.instate(["!disabled"]))
        self.assertTrue(app.btn_world_save.instate(["!disabled"]))
        self.assertTrue(app.tabs["World"].btn_save.instate(["!disabled"]))
        self.assertTrue(app.on_save())
        self.assertNotEqual(H.read_bytes(v87), before)
        self.assertTrue(app.on_save_world()["written"])
        app.root.destroy()


if __name__ == "__main__":
    unittest.main()
