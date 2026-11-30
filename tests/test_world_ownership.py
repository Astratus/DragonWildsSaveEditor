"""Tests for world ownership (dragonwilds_save_editor/ownership.py), spud's CINF editing and
save_as(), the app-wide experimental flag and the World tab's Ownership view.

A SYNTHETIC "server" world is built in memory (build_owned_world) with the same field layout
as real worlds: the four world-owner fields, CINF GUID/session keys, chests with an
OwnershipComponent, a personal chest, a GameplayObjectRegistry Beds list and the GameState's
OriginalCharacterNames. All names, IDs and account strings are made up. Real-world tests run
only when DW_TEST_WORLD names world saves; they only work on temporary copies.
"""

import hashlib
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

from dragonwilds_save_editor import ownership as O  # noqa: E402
from dragonwilds_save_editor import spud as S  # noqa: E402

try:
    from .test_spud import CORA, FS, VER, chunk, meta, prop_block, strtab, tagged
except ImportError:  # discovered as a top-level module
    from test_spud import CORA, FS, VER, chunk, meta, prop_block, strtab, tagged

try:
    import tkinter as tk
    from tkinter import messagebox
except ImportError:  # pragma: no cover
    tk = None

HOST = "11111111222222223333333344444444"      # the old host's character
GUEST = "AAAAAAAABBBBBBBBCCCCCCCCDDDDDDDD"     # the character that takes the world home
OTHER = "99999999888888887777777766666666"
HOST_ACCT = "RedpointEOS:host0000,STEAM:1"
GUEST_ACCT = "RedpointEOS:guest000,STEAM:2"
OTHER_ACCT = "RedpointEOS:other000,STEAM:3"
SERVER_ID = "DedicatedServer#0001"
WORLD_GUID = "0102030405060708090A0B0C0D0E0F10"

DCG = ("StructProperty", [("DomCharacterGuid", [("/Script/Dominion", [])])])
GUIDT = ("StructProperty", [("Guid", [("/Script/CoreUObject", [])])])
STR = ("StrProperty", [])


def gb(g):
    return O.guid_bytes(g)


def char_guid_struct(name, g):
    inner = tagged("InnerGuid", GUIDT, gb(g), 0x08) + FS("None")
    return tagged(name, DCG, inner)


def name_entry(acct, g, name):
    return tagged("AccountGuidSaveStr", STR, FS(acct)) + char_guid_struct("CharacterGuid", g) + \
        tagged("CharacterName", STR, FS(name)) + FS("None")


def bed_entry(g, acct, ident):
    return char_guid_struct("ClaimingCharacterGuid", g) + tagged("ClaimingAccountGuidStr", STR, FS(acct)) + \
        tagged("ClaimingCharName", STR, FS("")) + tagged("Identifier", GUIDT, gb(ident), 0x08) + FS("None")


def tag_key(tag):
    return tagged("TagName", ("NameProperty", []), FS(tag)) + FS("None")


def build_owned_world(owner=SERVER_ID, beds=((HOST, HOST_ACCT), (OTHER, OTHER_ACCT)),
                      custom=b"\0\0\0\0\0\0\0\0", cinf_extra=(), personal_owner=HOST):
    keys = ["VERSION", "GUID_A", "GUID_B", "GUID_C", "GUID_D", "WorldName", "SurvivalDifficulty",
            "HardcoreState"] + [k for k, _v in cinf_extra] + \
        ["SessionPrivacy", "SessionPasswd", "WorldOwnerId", "WorldNameOwner"]
    g = gb(WORLD_GUID)
    vals = [struct.pack("<I", 9), g[0:4], g[4:8], g[8:12], g[12:16], FS("Server World"),
            struct.pack("<I", 0), struct.pack("<I", 1)] + [v for _k, v in cinf_extra] + \
        [struct.pack("<I", 2), FS("secret"), FS(owner), FS(owner)]
    info_hdr = b"\x08\x00" + VER + b"\0\0\0\0" + b"\xff" + b"\0\0\0\0" + FS("2026-11-25T00:00:00.000Z")
    info = chunk(b"INFO", info_hdr + chunk(b"CINF", strtab(keys) + prop_block(vals)))
    # ---- GLOB: PersistenceSubsystem with WorldSaveSettings
    gclasses = [O.PERSISTENCE_CLASS]
    gprops = ["WorldSaveSettings", "WorldSaveGuid", "WorldName", "WorldSlotName", "SurvivalDifficulty",
              "HardcoreState", "CustomDifficultySettings", "WorldSaveSettings/PlayerOwnerGuid", "GuidData",
              "OwnerName"]
    W = "WorldSaveSettings"
    gmeta = meta(gclasses, gprops, {gclasses[0]: [
        ("WorldSaveGuid", W, 23), ("WorldName", W, 30), ("WorldSlotName", W, 30),
        ("SurvivalDifficulty", W, 1), ("HardcoreState", W, 1), ("CustomDifficultySettings", W, 64),
        ("GuidData", "WorldSaveSettings/PlayerOwnerGuid", 30), ("OwnerName", W, 30)]})
    gobj = chunk(b"NOBJ", struct.pack("<I", 0) + FS("DomPersistence") + b"\0\0\0\0" + VER + chunk(
        b"PROP", prop_block([g, FS("Server World"), FS("Server World"), struct.pack("<H", 0),
                             struct.pack("<H", 1), custom, FS(owner), FS(owner)])))
    glai = chunk(b"GLAI", chunk(b"LVNI", strtab(["L_World"])) + FS("Actor_1") + struct.pack("<I", 0))
    glob = chunk(b"GLOB", FS("L_World") + gmeta + chunk(b"GOBS", gobj) + glai)
    # ---- L_World
    classes = ["/Game/BP_GameState.BP_GameState_C", "/Script/Dominion.GameplayObjectRegistry",
               "/Game/BP_Chest.BP_BaseBuilding_Chest_C", "/Script/Dominion.OwnershipComponent",
               "/Game/BP_Personal.BP_BaseBuilding_PersonalChest_C", "/Script/Dominion.DisplayNameComponent"]
    props = ["DisplayNameComponent", "OriginalCharacterNames", "Beds", "OwnershipComponent", "OwningPlayerId",
             "OwningCharacterGuid", "InnerGuid", "bIsPrivatelyOwned", "OwnerCharacterGuid",
             "OwnerAccountGuidStr", "OwnerCharacterDisplayName", "bCanBeDamaged"]
    defs = {
        classes[0]: [("DisplayNameComponent", None, 40), ("bCanBeDamaged", None, 0)],
        classes[1]: [("Beds", None, 64)],
        classes[2]: [("OwnershipComponent", None, 40), ("bCanBeDamaged", None, 0)],
        classes[3]: [("OwningPlayerId", None, 30), ("InnerGuid", "OwningCharacterGuid", 23),
                     ("bIsPrivatelyOwned", None, 0)],
        classes[4]: [("InnerGuid", "OwnerCharacterGuid", 23), ("OwnerAccountGuidStr", None, 30),
                     ("OwnerCharacterDisplayName", None, 30), ("bCanBeDamaged", None, 0)],
        classes[5]: [("OriginalCharacterNames", None, 64)],
    }
    m = meta(classes, props, defs)
    names = struct.pack("<I", 3) + name_entry(HOST_ACCT, HOST, "HostHero") + \
        name_entry(GUEST_ACCT, GUEST, "GuestHero") + name_entry(OTHER_ACCT, OTHER, "Other")
    dn = struct.pack("<I", 5) + prop_block([names])
    gs = chunk(b"NOBJ", struct.pack("<I", 0) + FS("BP_GameState_C_1") + b"\0\0\0\0" + VER + CORA +
               chunk(b"PROP", prop_block([dn, b"\x01"])))
    bed_rec = struct.pack("<I", len(beds)) + b"".join(
        bed_entry(gg, a, "%032X" % (i + 1)) for i, (gg, a) in enumerate(beds))
    reg = chunk(b"NOBJ", struct.pack("<I", 1) + FS("GameplayObjectRegistry_1") + b"\0\0\0\0" + VER + CORA +
                chunk(b"PROP", prop_block([bed_rec])))

    def chest(i, owner_guid, acct=""):
        comp = struct.pack("<I", 3) + prop_block([FS(acct), gb(owner_guid), b"\x01"])
        hdr = struct.pack("<I", 2) + bytes([i]) * 16 + bytes(48) + b"\x01" + VER + struct.pack("<I", 0)
        return chunk(b"SPWN", hdr + CORA + chunk(b"PROP", prop_block([comp, b"\x01"])))
    personal_hdr = struct.pack("<I", 4) + b"\x77" * 16 + bytes(48) + b"\x01" + VER + struct.pack("<I", 0)
    personal = chunk(b"SPWN", personal_hdr + CORA + chunk(b"PROP", prop_block(
        [gb(personal_owner), FS(HOST_ACCT if personal_owner == HOST else GUEST_ACCT), FS("HostHero"), b"\x01"])))
    sats = chest(1, HOST) + chest(2, HOST, HOST_ACCT) + chest(3, OTHER) + personal
    levl = chunk(b"LEVL", FS("L_World") + VER + m + chunk(b"LATS", gs + reg) + chunk(b"SATS", sats) +
                 chunk(b"DATS", b""))
    return chunk(b"SAVE", info + glob + chunk(b"LVLS", levl))


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class ReadTests(unittest.TestCase):
    def setUp(self):
        self.w = S.WorldFile.from_bytes(build_owned_world())

    def test_round_trip(self):
        raw = build_owned_world()
        self.assertEqual(S.WorldFile.validate_bytes(raw).to_bytes(), raw)

    def test_owner_and_session(self):
        o = O.world_owner(self.w)
        self.assertTrue(o["consistent"])
        self.assertEqual(o["owner_id"], SERVER_ID)
        self.assertEqual(len(o["fields"]), 4)
        self.assertEqual(O.session_info(self.w), {"privacy": 2, "has_password": True, "crossplay": None})
        ident = O.world_identity(self.w)
        self.assertEqual((ident["guid"], ident["cinf_guid"]), (WORLD_GUID, WORLD_GUID))

    def test_inconsistent_owner(self):
        w = self.w
        w.set_custom_info("WorldOwnerId", FS("Someone#1"))
        o = O.world_owner(w)
        self.assertFalse(o["consistent"])
        self.assertIsNone(o["owner_id"])
        self.assertEqual(o["values"], ["DedicatedServer#0001", "Someone#1"])

    def test_characters_and_objects(self):
        chars = {c["guid"]: c for c in O.ownership_summary(self.w)["characters"]}
        self.assertEqual(chars[HOST]["name"], "HostHero")
        self.assertEqual((chars[HOST]["containers"], chars[HOST]["personal"], chars[HOST]["beds"]), (2, 1, 1))
        self.assertEqual((chars[OTHER]["containers"], chars[OTHER]["beds"]), (1, 1))
        self.assertEqual(chars[GUEST]["account"], GUEST_ACCT)
        self.assertEqual(O.find_account(GUEST.lower(), [self.w]), GUEST_ACCT)
        self.assertIsNone(O.find_account("F" * 32, [self.w]))

    def test_guid_helpers(self):
        self.assertEqual(S._guid_str(O.guid_bytes(HOST)), HOST)
        self.assertEqual(O.normalize_guid("{%s}" % HOST.lower()), HOST)
        with self.assertRaises(ValueError):
            O.normalize_guid("xyz")
        self.assertRegex(O.new_guid(), r"^[0-9A-F]{32}$")
        self.assertEqual(O.slot_name_for(r"C:\x\My World.sav"), "My World")
        for bad in ("", "a/b", "a:b", "x."):
            with self.assertRaises(ValueError):
                O.check_slot_name(bad)


class DifficultyTests(unittest.TestCase):
    def test_standard_world_has_no_issues(self):
        d = O.difficulty_info(S.WorldFile.from_bytes(build_owned_world()))
        self.assertEqual((d["survival_difficulty"], d["cinf_survival_difficulty"]), (0, 0))
        self.assertEqual(d["custom_settings"], [])
        self.assertEqual(d["issues"], [])

    def test_custom_entries_mirrored(self):
        tag = "Difficulty.Environment.FriendlyFire"
        rec = b"\0\0\0\0" + struct.pack("<I", 1) + tag_key(tag) + struct.pack("<i", 1)
        d = O.difficulty_info(S.WorldFile.from_bytes(
            build_owned_world(custom=rec, cinf_extra=[(tag, struct.pack("<i", 1))])))
        self.assertEqual(d["custom_settings"], [(tag, 1, d["custom_settings"][0][2])])
        self.assertEqual(d["issues"], [])
        d = O.difficulty_info(S.WorldFile.from_bytes(
            build_owned_world(custom=rec, cinf_extra=[(tag, struct.pack("<i", 0))])))
        self.assertTrue(any("values differ" in i for i in d["issues"]))
        d = O.difficulty_info(S.WorldFile.from_bytes(build_owned_world(custom=rec)))
        self.assertTrue(any("keys differ" in i for i in d["issues"]))

    def test_flip_signature_detected(self):
        """The old 2-byte flip sets the first byte of an empty record: keys-to-remove = 1."""
        d = O.difficulty_info(S.WorldFile.from_bytes(build_owned_world(custom=b"\x01\0\0\0\0\0\0\0")))
        self.assertIsNone(d["custom_settings"])
        self.assertEqual(d["keys_to_remove"], 1)
        self.assertTrue(any("2-byte" in i for i in d["issues"]))

    def test_no_write_path(self):
        self.assertFalse([n for n in dir(O) if "flip" in n.lower() or "set_mode" in n.lower()
                          or "set_difficulty" in n.lower()])


class CinfAndSaveAsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.src = os.path.join(self.dir, "Server World.sav")
        with open(self.src, "wb") as f:
            f.write(build_owned_world())
        p = mock.patch.object(S, "_game_is_running", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def test_set_custom_info_size_change_verifies(self):
        w = S.WorldFile(self.src)
        self.assertTrue(w.set_custom_info("WorldOwnerId", FS("A much longer owner id#9999")))
        self.assertFalse(w.set_custom_info("WorldOwnerId", FS("A much longer owner id#9999")))
        self.assertTrue(w.dirty)
        w2 = S.WorldFile.validate_bytes(w.to_bytes())
        w._verify_new(w2)
        self.assertEqual(O._fstr(w2.custom_info()["WorldOwnerId"]), "A much longer owner id#9999")
        self.assertEqual(O._fstr(w2.custom_info()["WorldNameOwner"]), SERVER_ID)
        with self.assertRaises(KeyError):
            w.set_custom_info("NoSuchKey", b"")

    def test_verify_catches_wrong_cinf(self):
        w = S.WorldFile(self.src)
        w.set_custom_info("WorldOwnerId", FS("X"))
        other = S.WorldFile.from_bytes(build_owned_world())
        other.set_custom_info("WorldOwnerId", FS("Y"))
        with self.assertRaises(S.FormatError):
            w._verify_new(S.WorldFile.validate_bytes(other.to_bytes()))
        bad = S.WorldFile.from_bytes(build_owned_world())   # CINF edit missing in output
        with self.assertRaises(S.FormatError):
            w._verify_new(bad)

    def test_save_as_never_overwrites(self):
        before = _sha(self.src)
        w = S.WorldFile(self.src)
        w.set_custom_info("SessionPrivacy", struct.pack("<I", 0))
        dest = os.path.join(self.dir, "copy.sav")
        res = w.save_as(dest)
        self.assertEqual(res["path"], os.path.abspath(dest))
        self.assertEqual(_sha(self.src), before)
        self.assertTrue(w.dirty)   # the opened world keeps its pending edits
        self.assertEqual(S.WorldFile(dest).custom_info()["SessionPrivacy"], b"\0\0\0\0")
        with self.assertRaises(FileExistsError):
            w.save_as(dest)
        with self.assertRaises(FileExistsError):
            w.save_as(self.src)
        self.assertEqual(_sha(self.src), before)
        with mock.patch.object(S, "_game_is_running", return_value=True):
            with self.assertRaises(RuntimeError):
                w.save_as(os.path.join(self.dir, "c2.sav"))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "c2.sav")))

    def test_save_as_removes_bad_output(self):
        w = S.WorldFile(self.src)
        w.set_custom_info("SessionPrivacy", struct.pack("<I", 0))
        dest = os.path.join(self.dir, "bad.sav")
        calls = []
        real = w._verify_new

        def flaky(new):
            calls.append(1)
            if len(calls) == 2:   # the read-back check
                raise S.FormatError("simulated")
            return real(new)
        with mock.patch.object(w, "_verify_new", side_effect=flaky):
            with self.assertRaises(S.FormatError):
                w.save_as(dest)
        self.assertFalse(os.path.exists(dest))


class MakeLocalTests(CinfAndSaveAsTests):
    def make(self, name="Home.sav", **kw):
        dest = os.path.join(self.dir, name)
        args = dict(player_id="Me#1234", char_guid=GUEST, char_name="GuestHero")
        args.update(kw)
        return dest, O.make_local_copy(self.src, dest, **args)

    def test_owner_only(self):
        before = _sha(self.src)
        dest, rep = self.make(account=GUEST_ACCT)
        self.assertEqual(_sha(self.src), before)
        w = S.WorldFile(dest)
        o = O.world_owner(w)
        self.assertTrue(o["consistent"])
        self.assertEqual(o["owner_id"], "Me#1234")
        ident = O.world_identity(w)
        self.assertNotEqual(ident["guid"], WORLD_GUID)
        self.assertEqual(ident["guid"], ident["cinf_guid"])
        self.assertEqual(ident["guid"], rep["world_guid"])
        self.assertEqual(ident["slot_name"], "Home")
        self.assertEqual(O.session_info(w), {"privacy": 0, "has_password": False, "crossplay": None})
        # objects untouched without a previous owner
        orig = S.WorldFile(self.src)
        self.assertEqual(O.owned_objects(w), O.owned_objects(orig))
        self.assertEqual(O.known_characters(w), O.known_characters(orig))

    def test_take_over_host_objects(self):
        dest, rep = self.make(previous_owner=HOST, account=GUEST_ACCT, world_name="Home world")
        w = S.WorldFile(dest)
        recs = O.owned_objects(w)
        self.assertFalse([r for r in recs if r["guid"] == HOST])
        conts = [r for r in recs if r["kind"] == "container"]
        self.assertEqual(sorted(r["guid"] for r in conts), sorted([GUEST, GUEST, OTHER]))
        self.assertEqual(sorted(r["account"] for r in conts), ["", "", GUEST_ACCT])   # OwningPlayerId moved too
        pc = [r for r in recs if r["kind"] == "personal chest"][0]
        self.assertEqual((pc["guid"], pc["account"]), (GUEST, GUEST_ACCT))
        self.assertEqual(w.object_by_key(pc["key"]).prop("OwnerCharacterDisplayName").value, "GuestHero")
        beds = [r for r in recs if r["kind"] == "bed claim"]
        self.assertEqual([(r["guid"], r["account"]) for r in beds], [(GUEST, GUEST_ACCT), (OTHER, OTHER_ACCT)])
        self.assertEqual(O.world_identity(w)["name"], "Home world")
        self.assertEqual(O._fstr(w.custom_info()["WorldName"]), "Home world")
        self.assertEqual(rep["skipped"], [])
        # visitor records untouched
        self.assertEqual(O.known_characters(w), O.known_characters(S.WorldFile(self.src)))
        self.assertEqual(O.difficulty_info(w)["issues"], [])

    def test_existing_bed_and_personal_chest_are_not_doubled(self):
        with open(self.src, "wb") as f:
            f.write(build_owned_world(beds=((HOST, HOST_ACCT), (GUEST, GUEST_ACCT)), personal_owner=GUEST))
        dest, rep = self.make(previous_owner=HOST, account=GUEST_ACCT)
        w = S.WorldFile(dest)
        beds = [r["guid"] for r in O.owned_objects(w) if r["kind"] == "bed claim"]
        self.assertEqual(beds, [HOST, GUEST])
        self.assertEqual(len(rep["skipped"]), 1)

    def test_refusals(self):
        with self.assertRaises(ValueError):      # account needed for the personal chest / bed
            self.make(previous_owner=HOST)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "Home.sav")))
        with self.assertRaises(ValueError):
            self.make(player_id="  ")
        with self.assertRaises(ValueError):
            self.make(char_guid="0" * 32)
        with self.assertRaises(FileExistsError):
            O.make_local_copy(self.src, self.src, "Me#1", GUEST)
        with self.assertRaises(ValueError):
            self.make(name="bad|name.sav")

    def test_same_character_is_noop_for_objects(self):
        dest, rep = self.make(char_guid=HOST, previous_owner=HOST, account=HOST_ACCT)
        self.assertEqual(O.owned_objects(S.WorldFile(dest)), O.owned_objects(S.WorldFile(self.src)))

    def test_suggest_player_ids(self):
        ws = [S.WorldFile.from_bytes(build_owned_world(owner=o)) for o in ("Me#1", "Me#1", "Friend#2")]
        self.assertEqual(O.suggest_player_ids(ws), ["Me#1", "Friend#2"])


@unittest.skipUnless(H.test_worlds(), "set DW_TEST_WORLD to world .sav file(s) to run real-world tests")
class RealWorldOwnershipTests(unittest.TestCase):
    """On temporary copies of real worlds: reading never fails, CINF edits and a local copy
    re-parse, and only the expected fields change."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        p = mock.patch.object(S, "_game_is_running", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def test_each_world(self):
        for src in H.test_worlds():
            with self.subTest(world=os.path.basename(src)):
                h = _sha(src)
                path = os.path.join(self._tmp.name, "w%d.sav" % len(os.listdir(self._tmp.name)))
                shutil.copyfile(src, path)
                w = S.WorldFile(path)
                s = O.ownership_summary(w)
                O.difficulty_info(w)
                if O.persistence_object(w) is None or not s["characters"]:
                    continue
                c = s["characters"][0]
                dest = path[:-4] + " local.sav"
                rep = O.make_local_copy(path, dest, "Test#0000", c["guid"], c["name"] or "",
                                        account=c["account"])
                w2 = S.WorldFile(dest)
                self.assertEqual(O.world_owner(w2)["owner_id"], "Test#0000")
                self.assertEqual(O.owned_objects(w2), O.owned_objects(w))
                self.assertEqual(w2.object_count(), w.object_count())
                self.assertTrue(rep["changes"])
                self.assertEqual(_sha(src), h)


@unittest.skipIf(tk is None, "tkinter not available")
class GuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:  # pragma: no cover
            self.skipTest("no display: %s" % e)
        self.tk.withdraw()
        self.addCleanup(self._destroy)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = os.path.join(self._tmp.name, "SaveGames")
        os.makedirs(self.dir)
        self.src = os.path.join(self.dir, "Server World.sav")
        with open(self.src, "wb") as f:
            f.write(build_owned_world())
        from dragonwilds_save_editor import save as dw_save
        for p in (mock.patch.object(S, "WORLD_SAVE_DIR", self.dir),
                  mock.patch.object(S, "_game_is_running", return_value=False),
                  mock.patch.object(dw_save, "game_is_running", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def _destroy(self):
        try:
            self.tk.destroy()
        except tk.TclError:
            pass

    def test_context_flag_defaults_off(self):
        from dragonwilds_save_editor.gui import context as C
        ctx = C.AppContext(self.tk)
        self.assertIsInstance(ctx.experimental_enabled, tk.BooleanVar)
        self.assertFalse(ctx.experimental_enabled.get())
        self.assertFalse(C.AppContext(None).experimental_enabled.get())

    def test_world_tab_ownership(self):
        from dragonwilds_save_editor.gui import context as C
        from dragonwilds_save_editor.gui import world_tab as WT
        ctx = C.AppContext(self.tk)
        ctx.world_folder = self.dir
        tab = WT.WorldTab(self.tk, ctx)
        ctx.load_world(self.src)
        text = tab.owner_text.get("1.0", "end")
        self.assertIn(SERVER_ID, text)
        self.assertEqual(len(tab.owner_tree.get_children()), 3)
        self.assertIn("disabled", tab.btn_local.state())
        with mock.patch.object(messagebox, "showinfo") as info:
            self.assertIsNone(tab.make_local_copy(player_id="Me#1", confirm=False))
            info.assert_called()   # gated by the experimental flag
        ctx.experimental_enabled.set(True)
        ctx.refresh_world()
        self.assertNotIn("disabled", tab.btn_local.state())
        with mock.patch.object(messagebox, "showinfo"):
            self.assertIsNone(tab.make_local_copy(player_id="Me#1", confirm=False))   # no character open

        class _Save:
            root = {"meta_data": {"char_guid": GUEST, "char_name": "GuestHero"}}
            path = "x.json"
        ctx.save = _Save()
        before = _sha(self.src)
        rep = tab.make_local_copy(player_id="Me#1", previous_owner=HOST, confirm=False)
        self.assertTrue(os.path.isfile(rep["path"]))
        self.assertEqual(os.path.basename(rep["path"]), "Server World (local).sav")
        self.assertEqual(_sha(self.src), before)
        self.assertEqual(ctx.world_path, self.src)   # focus stays on the original
        w = S.WorldFile(rep["path"])
        self.assertEqual(O.world_owner(w)["owner_id"], "Me#1")
        self.assertEqual(O.world_identity(w)["name"], "Server World (local)")
        rep2 = tab.make_local_copy(player_id="Me#1", confirm=False)
        self.assertEqual(os.path.basename(rep2["path"]), "Server World (local) 2.sav")

    def test_app_options_menu(self):
        from dragonwilds_save_editor.gui import app as A
        a = A.App(self.tk)
        self.assertFalse(a.ctx.experimental_enabled.get())
        a.ctx.experimental_enabled.set(True)
        with mock.patch.object(messagebox, "askyesno", return_value=False) as ask:
            self.assertFalse(a.on_toggle_experimental())
            ask.assert_called_once()
        a.ctx.experimental_enabled.set(True)
        with mock.patch.object(messagebox, "askyesno", return_value=True):
            self.assertTrue(a.on_toggle_experimental())
        a.ctx.experimental_enabled.set(False)
        with mock.patch.object(messagebox, "askyesno") as ask:
            self.assertFalse(a.on_toggle_experimental())
            ask.assert_not_called()


if __name__ == "__main__":
    unittest.main()
