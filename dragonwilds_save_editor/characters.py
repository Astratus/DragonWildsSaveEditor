"""characters - manage character save FILES: list, duplicate, rename, delete, export, import.

The edits in save.py change what is inside one character save. This module works on the
files in the game's ``SaveCharacters`` folder as a whole (stdlib only, no network):

    list_characters(folder)                      -> [CharacterInfo] (newest first)
    duplicate_character(path, new_name=None)     -> new path (new character GUID)
    rename_character(path, new_name)             -> new path (same character GUID)
    delete_character(path)                       -> folder the files were moved to
    export_character(path, dest)                 -> dest (a byte-exact copy)
    import_character(src, folder, ...)           -> ImportResult

Command line: ``dwsave chars list|duplicate|rename|delete|export|import`` (see main()).

File names
----------
The game names character saves ``<CharacterName>#<N>.json``; the ``#<N>`` suffix tells apart
characters with the same name. The game's own rule for picking N is not known. New files made
here use the smallest N >= 1 for which no file ``<CharacterName>#<N>.json*`` exists yet
(companions included, compared case-insensitively).

Next to each save the game keeps ``<file>.backup`` and ``<file>.<N>.verbackup``; the editor
keeps ``<file>.<stamp>.pyedit.bak``. These "companion" files travel with the save: a rename
renames them too, a delete moves them away too, so the game never finds a stray copy of a
character whose main file is gone (it might restore a character from it).

Character identity (meta_data.char_guid)
----------------------------------------
* Rename keeps the GUID: it is the same character, so worlds that know it should keep
  recognising it.
* Duplicate gives the copy a NEW random GUID (32 uppercase hex digits, generated the way
  tests/make_fixture.py does). This is an inference, untested in game: world saves cache
  characters by GUID (docs/research/world_save_survey.md, CachedCharacterStates) and claim
  objects for a character by GUID (docs/research/lodestones.md, Beds.ClaimingCharacterGuid),
  and another world editor reports that changing ownership-related data breaks chest and totem
  ownership; so two files sharing one GUID would probably be treated as one character. The copy
  is therefore a new player to every world and may not own what the original built.
  Item-instance GUIDs are regenerated too, also an inference: the format docs say a new item
  instance needs a fresh GUID and an existing one must never be reused.
  Everything else (worlds_playtime, Hardcore.AssociatedWorld, SaveCount, Backup, ...) is copied.
* Import keeps the file's GUID. If a character with that GUID already exists, the import
  is refused unless the caller asks to replace it (backed up first) or to import it as a
  copy with a new GUID (like a duplicate).
The original file's char_guid is never changed by any operation here.

Safety (every operation that writes into the character folder)
----------------------------------------------------------------
1. Works only inside a game-layout ``SaveCharacters`` folder (its sibling ``SaveGames`` is
   snapshotted too); anything else is refused, so no arbitrary folder is ever copied.
2. Refuses while the game is running (save.GameRunningError) unless force=True.
3. Refuses, unless allow_unsupported=True (dwsave: --force-unsupported; the app: its
   per-problem, per-session "Allow saving anyway"), when the save written, or the installed game, is not a
   version the editor supports (compat.UnsupportedVersionError). Delete and export only move or
   copy bytes and are not version-checked.
4. Snapshots all character and world saves first (save.snapshot_game_saves, label
   ``pre-<operation>``) into %LOCALAPPDATA%\\DragonwildsSaveEditor\\backups.
5. Writes through save.write_file_verified (temp file, read back and compared byte for byte,
   parsed as a character save, moved into place, compared again). A save is only rewritten
   (rename, duplicate, import with a new name or GUID) if it first round-trips byte for byte
   through the editor's reader and writer; a plain import is a byte copy.
6. Never hard-deletes a save: delete moves the files to
   ``<backups>/deleted-character_<stamp>/SaveCharacters/`` (each copy verified, companions
   removed first, the save itself last).
7. Never overwrites an existing character file unless asked, and then backs it up first.
"""

import argparse
import os
import re
import secrets
import shutil
import sys
import time
from datetime import datetime

from . import compat, paths
from . import save as dw_save

GameRunningError = dw_save.GameRunningError
UnsupportedVersionError = compat.UnsupportedVersionError

# Conservative character-name rule (the game's own limits are not documented): the classic
# RuneScape display-name rule, i.e. 1-12 characters, letters, digits, spaces, hyphens and
# underscores, starting and ending with a letter or digit, no double spaces. It never contains
# '#', which separates the name from the number in the file name.
NAME_MAX_LEN = 12
_NAME_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 _-]*[A-Za-z0-9])?")
# Characters that cannot appear in a file stem (Windows rules, plus '#'). Reserved device names
# such as CON are fine: the file is always "<name>#<N>.json", never "CON.json".
_BAD_FILE_CHARS = set('<>:"/\\|?*#')
_FILE_RE = re.compile(r"^(?P<stem>.*?)(?:#(?P<n>\d+))?\.json$", re.IGNORECASE)
_COMPANION_RE = re.compile(r"^(?:\.backup|\.\d+\.verbackup|\.\d{8}-\d{6}(?:-\d+)?\.pyedit\.bak)$",
                           re.IGNORECASE)
_HEX_GUID_RE = re.compile(r"^[0-9A-Fa-f]{32}$")

DELETED_LABEL = "deleted-character"

# dwsave chars exit codes: 0 done, 1 error or refused (also: delete without --yes),
# 2 usage error (argparse), 3 import stopped because the character (same GUID) already exists.
EXIT_EXISTS = 3


class CharacterExistsError(RuntimeError):
    """An import would collide with an existing character (same GUID). ``existing`` is its path."""

    def __init__(self, msg, existing):
        super().__init__(msg)
        self.existing = existing


# --------------------------------------------------------------------------
# Locations and names
# --------------------------------------------------------------------------

def characters_dir():
    """The configured game's SaveCharacters folder, resolved at call time."""
    return os.path.join(paths.game_saved_dir(), "SaveCharacters")


def validate_name(name):
    """Return the cleaned name, or raise ValueError saying what is wrong with it."""
    if not isinstance(name, str):
        raise ValueError("The name must be text.")
    name = name.strip()
    if not name:
        raise ValueError("The name is empty.")
    if len(name) > NAME_MAX_LEN:
        raise ValueError("The name is too long: at most %d characters." % NAME_MAX_LEN)
    if "  " in name:
        raise ValueError("The name must not contain two spaces in a row.")
    if not _NAME_RE.fullmatch(name):
        raise ValueError("Use only letters (A-Z), digits, spaces, hyphens and underscores, "
                         "starting and ending with a letter or digit.")
    return name


def file_stem(name):
    """The name as used in a file name. Existing in-game names are not re-validated against the
    strict rule, only checked to be usable in a file name; raises ValueError otherwise."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("The character has no name; give it one.")
    if name != name.strip() or name.endswith(".") or len(name) > 100 or \
            any(c in _BAD_FILE_CHARS or ord(c) < 32 for c in name):
        raise ValueError("The character name %r cannot be used in a file name; give it a new name." % name)
    return name


def parse_file_name(path):
    """(stem, N or None) of a character file name such as 'MyCharacter#2.json'."""
    m = _FILE_RE.match(os.path.basename(path))
    if not m:
        return os.path.splitext(os.path.basename(path))[0], None
    return m.group("stem"), (int(m.group("n")) if m.group("n") else None)


def next_free_path(folder, name):
    """<folder>/<name>#<N>.json for the smallest N >= 1 not used by any file (save or companion)."""
    stem = file_stem(name)
    try:
        taken = {n.lower() for n in os.listdir(folder)}
    except OSError:
        taken = set()
    n = 1
    while True:
        base = "%s#%d.json" % (stem, n)
        low = base.lower()
        if not any(t == low or t.startswith(low + ".") for t in taken):
            return os.path.join(folder, base)
        n += 1


def companion_files(path):
    """The game's .backup / .N.verbackup and the editor's .pyedit.bak files of one save."""
    folder = os.path.dirname(os.path.abspath(path))
    base = os.path.basename(path)
    out = []
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for n in names:
        if len(n) > len(base) and n[:len(base)].lower() == base.lower() and _COMPANION_RE.match(n[len(base):]):
            p = os.path.join(folder, n)
            if os.path.isfile(p):
                out.append(p)
    return sorted(out)


def new_char_guid():
    """A fresh character GUID: 32 uppercase hex digits (the format of meta_data.char_guid)."""
    return secrets.token_hex(16).upper()


def hardcore_note(root):
    """A warning for copying a hardcore character, or None."""
    hc = root.get("Hardcore") if isinstance(root, dict) else None
    if not (isinstance(hc, dict) and hc.get("IsHardcore")):
        return None
    return ("This is a HARDCORE character. The copy keeps its Hardcore.AssociatedWorld (%s), but that "
            "world doesn't know the copy's new GUID, so how the game treats it there is unknown."
            % hc.get("AssociatedWorld"))


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------

def _structure_only():
    return dw_save.GameData(items=[])


class CharacterInfo:
    """One row of list_characters(). ``error`` is set (and most fields None) if unreadable."""

    def __init__(self, path):
        self.path = path
        self.file = os.path.basename(path)
        st = os.stat(path)
        self.modified = st.st_mtime
        self.size = st.st_size
        self.name = self.guid = self.version = self.playtime = self.total_level = None
        self.hardcore = False
        self.error = None

    def as_dict(self):
        return {k: getattr(self, k) for k in ("path", "file", "name", "guid", "version", "modified",
                                              "playtime", "total_level", "hardcore", "error")}

    def __repr__(self):
        return "CharacterInfo(%r, name=%r)" % (self.file, self.name)


def _check_character(root):
    """Raise ValueError unless root looks like a character save."""
    if not isinstance(root, dict) or not isinstance(root.get("GameProgress"), dict) \
            or not isinstance(root.get("meta_data"), dict):
        raise ValueError("Not a character save (no meta_data / GameProgress).")


def total_level(root, game):
    """Sum of the levels of every known skill (a skill missing from the save counts as level 1)."""
    xp = {}
    for s in ((root.get("GameProgress", {}).get("Skills") or {}).get("Skills") or []):
        if isinstance(s, dict) and isinstance(s.get("Xp"), (int, float)):
            xp[s.get("Id")] = s["Xp"]
    return sum(game.level_for_xp(xp.get(sid, 0)) for sid in game.skills_by_id)


def read_info(path, game=None):
    game = game or _structure_only()
    info = CharacterInfo(path)
    try:
        s = dw_save.SaveFile(path, game)
        root = s.root
        _check_character(root)
    except Exception as e:  # unreadable or not a character: still listed
        info.error = str(e) or e.__class__.__name__
        return info
    meta = root["meta_data"]
    ch = root["GameProgress"].get("Character") or {}
    info.name = meta.get("char_name")
    info.guid = meta.get("char_guid")
    info.version = root.get("Version")
    pt = ch.get("Playtime_sim", ch.get("Playtime_wall"))
    info.playtime = float(pt) if isinstance(pt, (int, float)) else None
    info.total_level = total_level(root, game)
    info.hardcore = bool((root.get("Hardcore") or {}).get("IsHardcore"))
    return info


def list_characters(folder=None, game=None):
    """Every *.json in the character folder, newest first (unreadable files included, with .error)."""
    folder = folder or characters_dir()
    game = game or _structure_only()
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    out = []
    for n in names:
        p = os.path.join(folder, n)
        if n.lower().endswith(".json") and os.path.isfile(p):
            try:
                out.append(read_info(p, game))
            except OSError:
                continue
    out.sort(key=lambda i: i.modified, reverse=True)
    return out


def format_playtime(sec):
    if sec is None:
        return "-"
    sec = int(sec)
    return "%dh %02dm" % (sec // 3600, (sec % 3600) // 60)


# --------------------------------------------------------------------------
# Checks and writing helpers
# --------------------------------------------------------------------------

def _same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _inside(path, folder):
    return _same(os.path.dirname(os.path.abspath(path)), folder)


def check_folder(folder):
    """Refuse (ValueError) unless folder is a game-layout <Saved>/SaveCharacters folder."""
    if os.path.basename(os.path.normpath(os.path.abspath(folder))).lower() != "savecharacters":
        raise ValueError("%s is not a SaveCharacters folder. Character files are only changed inside "
                         "the game's layout (<Saved>\\SaveCharacters next to <Saved>\\SaveGames), so "
                         "all saves can be snapshotted first." % folder)
    return os.path.abspath(folder)


def check_version(root, allow_unsupported=False):
    """Raise compat.UnsupportedVersionError if root (or the installed game) is unsupported. The
    exception's ``problems`` lists compat's reasons, so a GUI can acknowledge them one by one."""
    if allow_unsupported:
        return
    problems = compat.character_problems(root)
    if problems:
        err = UnsupportedVersionError(
            " ".join(problems) + " Not written (dwsave: --force-unsupported writes anyway).")
        err.problems = list(problems)
        raise err


def _has_files(folder):
    try:
        return any(os.path.isfile(os.path.join(folder, n)) for n in os.listdir(folder))
    except OSError:
        return False


def snapshot(folder, label):
    """Full snapshot (save.snapshot_game_saves) of <Saved> = the parent of the SaveCharacters
    folder. Returns its path, or None if there are no saves at all to copy."""
    folder = check_folder(folder)
    saved = os.path.dirname(folder)
    if not (_has_files(folder) or _has_files(os.path.join(saved, "SaveGames"))):
        return None
    return dw_save.snapshot_game_saves(label, saved_dir=saved)


def _unique_dir(root, label):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(root, "%s_%s" % (label, stamp))
    n = 2
    while os.path.exists(dest):
        dest = os.path.join(root, "%s_%s-%d" % (label, stamp, n))
        n += 1
    return dest


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def _check_save_file(path):
    """Used as write_file_verified's check: the file parses as a character save."""
    _check_character(dw_save.SaveFile(path, _structure_only()).root)


def _write_verified(path, data, overwrite=False):
    return dw_save.write_file_verified(path, data, overwrite=overwrite, check=_check_save_file)


def _load(path):
    s = dw_save.SaveFile(path, _structure_only())
    _check_character(s.root)
    return s


def _load_for_rewrite(path):
    """Load a save that will be rewritten; refuse unless it round-trips byte for byte."""
    s = _load(path)
    if s.to_bytes() != _read(path):
        raise ValueError("%s is not in the exact format the game writes (it does not round-trip "
                         "byte for byte through the editor), so it is not rewritten." % os.path.basename(path))
    return s


def _regen_item_guids(node):
    """Give every item instance (a dict with GUID and ItemData) a fresh GUID, in place."""
    if isinstance(node, dict):
        if "GUID" in node and "ItemData" in node:
            node["GUID"] = dw_save.new_item_guid()
        for v in node.values():
            _regen_item_guids(v)
    elif isinstance(node, list):
        for v in node:
            _regen_item_guids(v)


def _existing_guids(folder):
    out = {}
    for info in list_characters(folder):
        if info.guid:
            out.setdefault(str(info.guid).upper(), info.path)
    return out


def _new_identity(root, folder):
    """Fresh char_guid (not used by any character in folder) and fresh item GUIDs, in place."""
    taken = _existing_guids(folder)
    guid = new_char_guid()
    while guid in taken:
        guid = new_char_guid()
    root["meta_data"]["char_guid"] = guid
    _regen_item_guids(root.get("GameProgress"))
    return guid


def _move_out(path, dest_dir):
    """Move a save and its companions to dest_dir: copy and verify all first, then remove the
    companions and the save itself last."""
    files = [path] + companion_files(path)
    os.makedirs(dest_dir, exist_ok=True)
    for p in files:
        dst = os.path.join(dest_dir, os.path.basename(p))
        shutil.copy2(p, dst)
        if _read(p) != _read(dst):
            raise RuntimeError("The copy of %s does not match; nothing was removed." % p)
    for p in files[1:] + files[:1]:
        os.remove(p)


def _retire(path, dest_root=None):
    """Move path and its companions to <backups>/deleted-character_<stamp>/SaveCharacters/."""
    dest = _unique_dir(dest_root or dw_save.snapshot_root(), DELETED_LABEL)
    _move_out(path, os.path.join(dest, "SaveCharacters"))
    return dest


# --------------------------------------------------------------------------
# Operations
# --------------------------------------------------------------------------

def duplicate_character(path, new_name=None, force=False, allow_unsupported=False):
    """Copy a character to <name>#<N>.json in the same folder, with a NEW char_guid and new item
    GUIDs. new_name (validated) also changes the in-file name; default: the same name, so the
    copy gets the next #N. The original is not changed. Returns the new path."""
    folder = check_folder(os.path.dirname(os.path.abspath(path)))
    if new_name is not None:
        new_name = validate_name(new_name)
    s = _load_for_rewrite(path)
    check_version(s.root, allow_unsupported)
    dw_save.check_game_closed(force)
    meta = s.root["meta_data"]
    if new_name is not None:
        meta["char_name"] = new_name
    target = next_free_path(folder, meta.get("char_name"))
    snapshot(folder, "pre-duplicate")
    _new_identity(s.root, folder)
    return _write_verified(target, s.to_bytes())


def rename_character(path, new_name, force=False, allow_unsupported=False):
    """Set the in-file name to new_name (validated) and rename the file (and its companions) to
    <new_name>#<N>.json. The char_guid is kept. A .pyedit.bak of the old content is left with the
    renamed companions. Returns the new path."""
    new_name = validate_name(new_name)
    folder = check_folder(os.path.dirname(os.path.abspath(path)))
    s = _load_for_rewrite(path)
    check_version(s.root, allow_unsupported)
    dw_save.check_game_closed(force)
    old_name = s.root["meta_data"].get("char_name")
    stem, _ = parse_file_name(path)
    if old_name == new_name and stem == new_name:
        return path   # nothing to do
    same_file = stem.lower() == new_name.lower()
    target = os.path.join(folder, new_name + os.path.basename(path)[len(stem):]) if same_file \
        else next_free_path(folder, new_name)
    snapshot(folder, "pre-rename")
    s.root["meta_data"]["char_name"] = new_name
    data = s.to_bytes()
    s.make_backup()   # <old file>.<stamp>.pyedit.bak; moves with the other companions
    if same_file:
        # Same file name apart from letter case: rewrite in place (keeping its #N), then fix the case.
        _write_verified(path, data, overwrite=True)
        if _same(path, target) and os.path.basename(path) == os.path.basename(target):
            return path
        _rename_all(path, target)
        return target
    companions = companion_files(path)
    _write_verified(target, data)
    done = []   # (from, to) companion renames, for rollback
    old_base, new_base = os.path.basename(path), os.path.basename(target)
    try:
        for c in companions:
            dst = os.path.join(folder, new_base + os.path.basename(c)[len(old_base):])
            if os.path.exists(dst):
                raise FileExistsError("%s already exists." % dst)
            os.rename(c, dst)
            done.append((c, dst))
        os.remove(path)
    except BaseException:
        # Roll back so there are never two files with the same GUID.
        for src, dst in reversed(done):
            try:
                os.rename(dst, src)
            except OSError:
                pass
        if os.path.exists(path) and os.path.exists(target):
            os.remove(target)
        raise
    return target


def _rename_all(path, target):
    """Case-only rename of a save and its companions (same folder)."""
    old_base, new_base = os.path.basename(path), os.path.basename(target)
    folder = os.path.dirname(os.path.abspath(path))
    companions = companion_files(path)
    os.rename(path, target)
    for c in companions:
        os.rename(c, os.path.join(folder, new_base + os.path.basename(c)[len(old_base):]))


def delete_character(path, force=False, dest_root=None):
    """Move a character save and its companion files to
    <editor backups>/deleted-character_<stamp>/SaveCharacters/. Never hard-deletes.
    Returns the deleted-character_<stamp> folder."""
    folder = check_folder(os.path.dirname(os.path.abspath(path)))
    if not os.path.isfile(path):
        raise FileNotFoundError("%s does not exist." % path)
    dw_save.check_game_closed(force)
    snapshot(folder, "pre-delete")
    return _retire(path, dest_root)


def export_character(path, dest, overwrite=False):
    """Copy a character save to dest, byte for byte (verified). Refuses destinations inside the
    character folder (use duplicate_character there) and an existing dest unless overwrite."""
    _load(path)   # must be a readable character save
    src_folder = os.path.dirname(os.path.abspath(path))
    if _inside(dest, src_folder) or _inside(dest, characters_dir()):
        raise ValueError("Export to a folder outside the character folder. To copy a character "
                         "inside it, use Duplicate.")
    if os.path.exists(dest) and not overwrite:
        raise FileExistsError("%s already exists." % dest)
    return dw_save.write_file_verified(dest, _read(path), overwrite=overwrite)


class ImportResult:
    def __init__(self, path, replaced=None, backup=None, retired=None, new_guid=None, hardcore=None):
        self.path = path            # the imported character's file
        self.replaced = replaced    # path of the character it replaced, if any
        self.backup = backup        # .pyedit.bak of the replaced file (replaced in place)
        self.retired = retired      # folder the replaced file was moved to (name changed)
        self.new_guid = new_guid    # set when imported as a copy with a new identity
        self.hardcore = hardcore    # hardcore_note() for a hardcore copy


def check_import(src, folder=None):
    """Validate an import source. Returns (SaveFile, existing path with the same GUID or None).
    Raises ValueError for anything that is not a character save. The Version is checked by
    import_character (UnsupportedVersionError), so callers can offer the override."""
    folder = folder or characters_dir()
    try:
        s = dw_save.SaveFile(src, _structure_only())
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError("%s is not a valid character save: %s" % (os.path.basename(src), e))
    _check_character(s.root)
    guid = s.root["meta_data"].get("char_guid")
    if not isinstance(guid, str) or not _HEX_GUID_RE.match(guid):
        raise ValueError("The file has no valid character GUID (meta_data.char_guid).")
    if _inside(src, folder):
        raise ValueError("That file is already in the character folder.")
    existing = _existing_guids(folder).get(guid.upper()) if os.path.isdir(folder) else None
    return s, existing


def import_character(src, folder=None, new_name=None, replace=False, as_copy=False, force=False,
                     allow_unsupported=False):
    """Import a character save file into the character folder.

    * Refuses files that are not character saves (ValueError) and unsupported save Versions
      (compat.UnsupportedVersionError) unless allow_unsupported.
    * new_name (validated) renames it on the way in; otherwise its own name is used.
    * If a character with the same char_guid exists, raises CharacterExistsError unless
      replace=True (that file is backed up and replaced: in place if the names match, else the
      new file is written first and then the old one and its companions are moved to the backups
      folder) or as_copy=True (imported with a new char_guid and item GUIDs, like a duplicate).
    * Without new_name or a new GUID the file is copied byte for byte; otherwise it is rewritten
      only if it round-trips byte for byte through the editor first.
    The new file never overwrites any other file: it gets the next free <name>#<N>.json.
    """
    folder = check_folder(folder or characters_dir())
    if replace and as_copy:
        raise ValueError("Choose either replace or as_copy, not both.")
    if new_name is not None:
        new_name = validate_name(new_name)
    s, existing = check_import(src, folder)
    check_version(s.root, allow_unsupported)
    dw_save.check_game_closed(force)
    name = new_name if new_name is not None else s.root["meta_data"].get("char_name")
    file_stem(name)
    if existing and not (replace or as_copy):
        raise CharacterExistsError(
            "%s is the same character (same GUID) as %s." % (os.path.basename(src), os.path.basename(existing)),
            existing)
    rewrite = new_name is not None or bool(existing and as_copy)
    if rewrite:
        s = _load_for_rewrite(src)
    os.makedirs(folder, exist_ok=True)
    snapshot(folder, "pre-import")
    result = ImportResult(None)
    if new_name is not None:
        s.root["meta_data"]["char_name"] = new_name
    if existing and as_copy:
        result.new_guid = _new_identity(s.root, folder)
        result.hardcore = hardcore_note(s.root)
        existing = None
    data = s.to_bytes() if rewrite else _read(src)
    if existing:   # replace
        result.replaced = existing
        stem, _ = parse_file_name(existing)
        if stem.lower() == name.lower():
            result.backup = dw_save.SaveFile(existing, _structure_only()).make_backup()
            result.path = _write_verified(existing, data, overwrite=True)
            return result
        # Different name: write the new file first, then retire the old one (undo on failure).
        result.path = _write_verified(next_free_path(folder, name), data)
        try:
            result.retired = _retire(existing)
        except BaseException:
            if os.path.exists(existing):
                os.remove(result.path)
            raise
        return result
    result.path = _write_verified(next_free_path(folder, name), data)
    return result


# --------------------------------------------------------------------------
# CLI: dwsave chars ...
# --------------------------------------------------------------------------

def resolve(query, folder, inside_only=True):
    """A file name in folder, a unique character name, or (inside_only=False, or a path that is
    in folder) a path -> path. LookupError otherwise. The folder is always searched first."""
    if not os.path.isabs(query):   # (joining an absolute path would just return it)
        for p in (os.path.join(folder, query), os.path.join(folder, query + ".json")):
            if os.path.isfile(p) and _inside(p, folder):
                return p
    hits = [i for i in list_characters(folder) if i.name and i.name.lower() == query.lower()]
    if len(hits) == 1:
        return hits[0].path
    if hits:
        raise LookupError("%d characters are called %r; use the file name: %s"
                          % (len(hits), query, ", ".join(i.file for i in hits)))
    if os.path.isfile(query):
        if not inside_only or _inside(query, folder):
            return query
        raise LookupError("%s is outside the character folder %s; only characters in that folder "
                          "can be changed." % (query, folder))
    raise LookupError("No character %r in %s." % (query, folder))


def _cmd_list(a):
    rows = list_characters(a.dir)
    if not rows:
        print("No character saves in %s" % a.dir)
        return 0
    print("%-28s %-14s %-19s %9s %6s  %s" % ("file", "name", "modified", "playtime", "total", "version"))
    for i in rows:
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(i.modified))
        if i.error:
            print("%-28s %-14s %-19s  unreadable: %s" % (i.file, "?", when, i.error))
            continue
        print("%-28s %-14s %-19s %9s %6s  %s%s" % (i.file, i.name, when, format_playtime(i.playtime),
                                                 i.total_level, i.version, "  HARDCORE" if i.hardcore else ""))
    return 0


def _cmd_duplicate(a):
    src = resolve(a.character, a.dir)
    p = duplicate_character(src, new_name=a.name, force=a.force, allow_unsupported=a.force_unsupported)
    print("Duplicated to %s (new character GUID)" % p)
    note = hardcore_note(_load(p).root)
    if note:
        print("Warning: %s" % note, file=sys.stderr)


def _cmd_rename(a):
    p = rename_character(resolve(a.character, a.dir), a.new_name, force=a.force,
                         allow_unsupported=a.force_unsupported)
    print("Renamed: %s" % p)


def _cmd_delete(a):
    path = resolve(a.character, a.dir)
    if not a.yes:
        print("This moves %s (and its backups) to the editor's backups folder.\n"
              "Run again with --yes to confirm." % os.path.basename(path))
        return 1
    dest = delete_character(path, force=a.force)
    print("Moved %s to %s" % (os.path.basename(path), dest))


def _cmd_export(a):
    p = export_character(resolve(a.character, a.dir), a.dest, overwrite=a.overwrite)
    print("Exported to %s" % p)


def _cmd_import(a):
    try:
        r = import_character(a.file, a.dir, new_name=a.name, replace=a.replace, as_copy=a.as_copy,
                             force=a.force, allow_unsupported=a.force_unsupported)
    except CharacterExistsError as e:
        print("Error: %s\nPass --replace to replace it (it is backed up first), or --as-copy to "
              "import it as a new character with a new GUID." % e, file=sys.stderr)
        return EXIT_EXISTS
    print("Imported to %s" % r.path)
    if r.backup:
        print("Replaced the existing file; previous version kept as %s" % os.path.basename(r.backup))
    if r.retired:
        print("Moved the replaced character %s to %s" % (os.path.basename(r.replaced), r.retired))
    if r.new_guid:
        print("Imported as a copy with a new character GUID.")
    if r.hardcore:
        print("Warning: %s" % r.hardcore, file=sys.stderr)


def _common_options(p, suppress):
    """Shared options, accepted before or after the subcommand."""
    kw = {"default": argparse.SUPPRESS} if suppress else {}
    paths.add_saved_dir_argument(p, suppress=suppress)
    p.add_argument("--dir", help="character folder (default: the game's SaveCharacters)",
                   **({"default": None} if not suppress else kw))
    p.add_argument("--force", action="store_true", help="write even if the game seems to be running", **kw)
    p.add_argument("--force-unsupported", action="store_true",
                   help="write even if the save Version is not supported or the installed game is newer "
                        "than the editor was made for (risky; keep a backup)", **kw)


def build_parser():
    p = argparse.ArgumentParser(
        prog="dwsave chars", description="Manage character save files (list, duplicate, rename, "
        "delete, export, import). Every change refuses while the game runs and snapshots all saves first.",
        epilog="Exit codes: 0 done, 1 error or refused, 2 usage error, 3 import stopped because the "
               "character already exists (use --replace or --as-copy).")
    _common_options(p, suppress=False)
    sub = p.add_subparsers(dest="cmd", required=True)

    def cmd(name, help_, fn):
        sp = sub.add_parser(name, help=help_)
        _common_options(sp, suppress=True)
        sp.set_defaults(fn=fn)
        return sp

    cmd("list", "list character saves", _cmd_list)
    sp = cmd("duplicate", "copy a character (new GUID)", _cmd_duplicate)
    sp.add_argument("character", help="file name or character name (in the character folder)")
    sp.add_argument("--name", help="name for the copy (default: the same name, next #N)")
    sp = cmd("rename", "rename a character (in-file name and file name)", _cmd_rename)
    sp.add_argument("character")
    sp.add_argument("new_name")
    sp = cmd("delete", "move a character to the editor's backups folder", _cmd_delete)
    sp.add_argument("character")
    sp.add_argument("--yes", action="store_true", help="confirm the delete")
    sp = cmd("export", "copy a character save to a file outside the character folder", _cmd_export)
    sp.add_argument("character")
    sp.add_argument("dest")
    sp.add_argument("--overwrite", action="store_true", help="overwrite dest if it exists")
    sp = cmd("import", "import a character save file", _cmd_import)
    sp.add_argument("file")
    sp.add_argument("--name", help="rename it on the way in")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--replace", action="store_true", help="replace the existing character with the same GUID")
    g.add_argument("--as-copy", action="store_true", help="import with a new GUID if it already exists")
    return p


def main(argv=None):
    a = build_parser().parse_args(sys.argv[1:] if argv is None else list(argv))
    with paths.saved_dir_override(a.saved_dir):
        return _run_command(a)


def _run_command(a):
    a.dir = a.dir or characters_dir()
    try:
        return a.fn(a) or 0
    except (LookupError, ValueError, RuntimeError, OSError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
