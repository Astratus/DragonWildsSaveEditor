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
The game names character saves ``<CharacterName>#<N>.json``. The ``#<N>`` suffix tells apart
characters with the same name (inferred from real save folders; the game's own rule for
picking N is not known). New files made here use the smallest N >= 1 for which no file
``<CharacterName>#<N>.json*`` exists yet (companions included, compared case-insensitively).

Next to each save the game keeps ``<file>.backup`` and ``<file>.<N>.verbackup``; the editor
keeps ``<file>.<stamp>.pyedit.bak``. These "companion" files travel with the save: a rename
renames them too, a delete moves them away too, so the game never finds a stray copy of a
character whose main file is gone (it might restore a character from it).

Character identity (meta_data.char_guid)
----------------------------------------
* Rename keeps the GUID: it is the same character, so worlds that know it (cached guest
  states, ownership of chests or totems, which is inferred to be keyed by the character)
  keep recognising it.
* Duplicate gives the copy a NEW random GUID (32 uppercase hex digits, generated the way
  tests/make_fixture.py does) and new item-instance GUIDs. Two files with one GUID would
  claim to be the same character, and the game and its worlds have no way to tell them
  apart (world saves cache characters by GUID), so a shared GUID is assumed to collide.
  The copy is therefore a new character to every world: it may not own what the original
  built. This is an inference; the game's behaviour with duplicate GUIDs is untested.
* Import keeps the file's GUID. If a character with that GUID already exists, the import
  is refused unless the caller asks to replace it (backed up first) or to import it as a
  copy with a new GUID (like a duplicate).
The original file's char_guid is never changed by any operation here.

Safety (every operation that writes into the character folder)
----------------------------------------------------------------
1. Refuses while the game is running (GameRunningError) unless force=True.
2. Snapshots all character and world saves first (save.snapshot_game_saves, label
   ``pre-<operation>``) into %LOCALAPPDATA%\\DragonwildsSaveEditor\\backups.
3. Writes new content to a temporary file, reads it back, checks it parses and round-trips
   byte for byte, then moves it into place and re-checks the bytes on disk.
4. Never hard-deletes a save: delete moves the files to
   ``<backups>/deleted-character_<stamp>/SaveCharacters/`` (each copy verified before the
   original is removed).
5. Never overwrites an existing character file unless asked, and then backs it up first.
"""

import argparse
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
from datetime import datetime

from . import save as dw_save

# Save Versions this editor has been tested against (fixtures in tests/fixtures/).
SUPPORTED_VERSIONS = (83, 86)

# Conservative character-name rule (the game's own limits are not documented): the classic
# RuneScape display-name rule, i.e. 1-12 characters, letters, digits, spaces, hyphens and
# underscores, starting and ending with a letter or digit, no double spaces. It never contains
# '#', which separates the name from the number in the file name.
NAME_MAX_LEN = 12
_NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9 _-]*[A-Za-z0-9])?$")
# Characters that cannot appear in a file stem (Windows rules, plus '#').
_BAD_FILE_CHARS = set('<>:"/\\|?*#')
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} | \
    {"LPT%d" % i for i in range(1, 10)}
_FILE_RE = re.compile(r"^(?P<stem>.*?)(?:#(?P<n>\d+))?\.json$", re.IGNORECASE)
_COMPANION_RE = re.compile(r"^(?:\.backup|\.\d+\.verbackup|\.\d{8}-\d{6}(?:-\d+)?\.pyedit\.bak)$",
                           re.IGNORECASE)
_HEX_GUID_RE = re.compile(r"^[0-9A-Fa-f]{32}$")

DELETED_LABEL = "deleted-character"


class GameRunningError(RuntimeError):
    """The game appears to be running; pass force=True to write anyway."""


class CharacterExistsError(RuntimeError):
    """An import would collide with an existing character (same GUID). ``existing`` is its path."""

    def __init__(self, msg, existing):
        super().__init__(msg)
        self.existing = existing


# --------------------------------------------------------------------------
# Locations and names
# --------------------------------------------------------------------------

def characters_dir():
    """The game's SaveCharacters folder (read at call time, so tests can patch save.GAME_SAVED_DIR)."""
    return os.path.join(dw_save.GAME_SAVED_DIR, "SaveCharacters")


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


def _file_stem(name):
    """The name as used in a file name. Existing in-game names are not re-validated against the
    strict rule, only checked to be usable in a file name; raises ValueError otherwise."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("The character has no name; give it one.")
    if name != name.strip() or name.endswith(".") or any(c in _BAD_FILE_CHARS or ord(c) < 32 for c in name):
        raise ValueError("The character name %r cannot be used in a file name; give it a new name." % name)
    if name.upper() in _WIN_RESERVED or len(name) > 100:
        raise ValueError("The character name %r cannot be used in a file name; give it a new name." % name)
    return name


def parse_file_name(path):
    """(stem, N or None) of a character file name such as 'MyCharacter#2.json'."""
    m = _FILE_RE.match(os.path.basename(path))
    if not m:
        return os.path.splitext(os.path.basename(path))[0], None
    return m.group("stem"), (int(m.group("n")) if m.group("n") else None)


def next_free_path(folder, name, ignore=()):
    """<folder>/<name>#<N>.json for the smallest N >= 1 not used by any file (save or companion).
    Paths in ``ignore`` (e.g. the file being renamed) don't count as taken."""
    stem = _file_stem(name)
    try:
        taken = {n.lower() for n in os.listdir(folder)}
    except OSError:
        taken = set()
    skip = {os.path.basename(p).lower() for p in ignore}
    n = 1
    while True:
        base = "%s#%d.json" % (stem, n)
        low = base.lower()
        if not any((t == low or t.startswith(low + ".")) and t not in skip for t in taken):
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
# Writing helpers
# --------------------------------------------------------------------------

def _same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _check_game(force):
    if not force and dw_save.game_is_running():
        raise GameRunningError("Dragonwilds appears to be running. Close it first.")


def _has_files(folder):
    try:
        return any(os.path.isfile(os.path.join(folder, n)) for n in os.listdir(folder))
    except OSError:
        return False


def snapshot(folder, label):
    """Snapshot before a write. For the game layout (<Saved>/SaveCharacters) this is the usual
    full snapshot of SaveCharacters + SaveGames; for any other folder, a verified copy of that
    folder's files. Returns the snapshot folder, or None if there was nothing to copy."""
    folder = os.path.abspath(folder)
    parent = os.path.dirname(folder)
    if os.path.basename(folder).lower() == "savecharacters":
        if not (_has_files(folder) or _has_files(os.path.join(parent, "SaveGames"))):
            return None
        return dw_save.snapshot_game_saves(label, saved_dir=parent)
    if not _has_files(folder):
        return None
    dest = _unique_dir(dw_save.snapshot_root(), label)
    os.makedirs(os.path.join(dest, "SaveCharacters"))
    for n in os.listdir(folder):
        src = os.path.join(folder, n)
        if os.path.isfile(src):
            _copy_verified(src, os.path.join(dest, "SaveCharacters", n))
    return dest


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


def _copy_verified(src, dst):
    shutil.copy2(src, dst)
    if _read(src) != _read(dst):
        raise RuntimeError("The copy of %s does not match; stopping." % src)


def _verify_save_bytes(path, data):
    """The file at path holds exactly data, parses as a character save and round-trips."""
    on_disk = _read(path)
    if on_disk != data:
        raise RuntimeError("%s does not match what was written." % path)
    s = dw_save.SaveFile(path, _structure_only())
    _check_character(s.root)
    if s.to_bytes() != data:
        raise RuntimeError("%s does not round-trip byte for byte." % path)


def _write_verified(path, data, overwrite=False):
    """Write data via a temp file in the same folder, verify, move into place, verify again."""
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".dw_chars_", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        _verify_save_bytes(tmp, data)
        if not overwrite and os.path.exists(path):
            raise FileExistsError("%s already exists; not overwriting it." % path)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    _verify_save_bytes(path, data)
    return path


def _make_backup(path):
    """The editor's usual <file>.<stamp>.pyedit.bak next to the file (verified)."""
    return dw_save.SaveFile(path, _structure_only()).make_backup()


def _load(path):
    s = dw_save.SaveFile(path, _structure_only())
    _check_character(s.root)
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


def _existing_guids(folder, exclude=()):
    out = {}
    for info in list_characters(folder):
        if info.guid and not any(_same(info.path, e) for e in exclude):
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


def _move_out(paths, dest_dir):
    """Move files to dest_dir: copy, verify, then remove the original."""
    os.makedirs(dest_dir, exist_ok=True)
    moved = []
    for p in paths:
        dst = os.path.join(dest_dir, os.path.basename(p))
        _copy_verified(p, dst)
        moved.append(dst)
    for p in paths:
        os.remove(p)
    return moved


# --------------------------------------------------------------------------
# Operations
# --------------------------------------------------------------------------

def duplicate_character(path, new_name=None, force=False):
    """Copy a character to <name>#<N>.json in the same folder, with a NEW char_guid and new item
    GUIDs. new_name (validated) also changes the in-file name; default: the same name, so the
    copy gets the next #N. The original is not changed. Returns the new path."""
    _check_game(force)
    s = _load(path)
    folder = os.path.dirname(os.path.abspath(path))
    meta = s.root["meta_data"]
    if new_name is not None:
        meta["char_name"] = validate_name(new_name)
    target = next_free_path(folder, meta.get("char_name"))
    snapshot(folder, "pre-duplicate")
    _new_identity(s.root, folder)
    return _write_verified(target, s.to_bytes())


def rename_character(path, new_name, force=False):
    """Set the in-file name to new_name (validated) and rename the file (and its companions) to
    <new_name>#<N>.json. The char_guid is kept. Returns the new path."""
    new_name = validate_name(new_name)
    _check_game(force)
    s = _load(path)
    folder = os.path.dirname(os.path.abspath(path))
    old_name = s.root["meta_data"].get("char_name")
    stem, _ = parse_file_name(path)
    if old_name == new_name and stem == new_name:
        return path   # nothing to do
    snapshot(folder, "pre-rename")
    s.root["meta_data"]["char_name"] = new_name
    data = s.to_bytes()
    if stem.lower() == new_name.lower():
        # Same file name apart from letter case: rewrite in place (keeping its #N), then fix the case.
        _make_backup(path)
        _write_verified(path, data, overwrite=True)
        if stem == new_name:
            return path
        companions = companion_files(path)
        target = os.path.join(folder, new_name + os.path.basename(path)[len(stem):])
        _rename_with_companions(path, target, companions)
        return target
    companions = companion_files(path)
    target = next_free_path(folder, new_name)
    _write_verified(target, data)
    _rename_with_companions(None, target, companions, old_base=os.path.basename(path))
    os.remove(path)   # its old content is in the snapshot taken above
    return target


def _rename_with_companions(path, target, companions, old_base=None):
    """Rename path (if given) to target, and each companion <old_base><suffix> to <target><suffix>."""
    old_base = old_base or os.path.basename(path)
    folder = os.path.dirname(os.path.abspath(target))
    if path is not None:
        os.rename(path, target)
    for c in companions:
        dst = os.path.join(folder, os.path.basename(target) + os.path.basename(c)[len(old_base):])
        if _same(c, dst) and os.path.basename(c) == os.path.basename(dst):
            continue
        if not os.path.exists(dst) or _same(c, dst):
            os.rename(c, dst)


def delete_character(path, force=False, dest_root=None):
    """Move a character save and its companion files to
    <editor backups>/deleted-character_<stamp>/SaveCharacters/. Never hard-deletes.
    Returns that folder."""
    _check_game(force)
    if not os.path.isfile(path):
        raise FileNotFoundError("%s does not exist." % path)
    snapshot(os.path.dirname(os.path.abspath(path)), "pre-delete")
    return _retire(path, dest_root)


def _retire(path, dest_root=None):
    """Move path and its companions to <backups>/deleted-character_<stamp>/SaveCharacters/."""
    dest = os.path.join(_unique_dir(dest_root or dw_save.snapshot_root(), DELETED_LABEL), "SaveCharacters")
    _move_out([path] + companion_files(path), dest)
    return os.path.dirname(dest)


def export_character(path, dest, overwrite=False):
    """Copy a character save to dest, byte for byte (verified). Reading the game folder only;
    refuses to overwrite dest unless overwrite=True. Returns dest."""
    _load(path)   # must be a readable character save
    if _same(path, dest):
        raise ValueError("Pick a different file to export to.")
    if os.path.exists(dest) and not overwrite:
        raise FileExistsError("%s already exists." % dest)
    data = _read(path)
    folder = os.path.dirname(os.path.abspath(dest)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".dw_export_", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if _read(tmp) != data:
            raise RuntimeError("The exported copy does not match; nothing exported.")
        os.replace(tmp, dest)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    if _read(dest) != data:
        raise RuntimeError("The exported copy does not match.")
    return dest


class ImportResult:
    def __init__(self, path, replaced=None, backup=None, retired=None, new_guid=None):
        self.path = path            # the imported character's file
        self.replaced = replaced    # path of the character it replaced, if any
        self.backup = backup        # .pyedit.bak of the replaced file (replaced in place)
        self.retired = retired      # folder the replaced file was moved to (name changed)
        self.new_guid = new_guid    # set when imported as a copy with a new identity


def check_import(src, folder=None):
    """Validate an import source. Returns (SaveFile, existing path with the same GUID or None).
    Raises ValueError for anything that is not a supported character save."""
    folder = folder or characters_dir()
    try:
        s = dw_save.SaveFile(src, _structure_only())
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError("%s is not a valid character save: %s" % (os.path.basename(src), e))
    _check_character(s.root)
    version = s.root.get("Version")
    if isinstance(version, bool) or version not in SUPPORTED_VERSIONS:
        raise ValueError("Save Version %r is not supported (supported: %s)."
                         % (version, ", ".join(str(v) for v in SUPPORTED_VERSIONS)))
    guid = s.root["meta_data"].get("char_guid")
    if not isinstance(guid, str) or not _HEX_GUID_RE.match(guid):
        raise ValueError("The file has no valid character GUID (meta_data.char_guid).")
    if os.path.isdir(folder) and _same(os.path.dirname(os.path.abspath(src)), folder):
        raise ValueError("That file is already in the character folder.")
    existing = _existing_guids(folder).get(guid.upper()) if os.path.isdir(folder) else None
    return s, existing


def import_character(src, folder=None, new_name=None, replace=False, as_copy=False, force=False):
    """Import a character save file into the character folder.

    * Refuses unsupported save Versions and files that are not character saves (ValueError).
    * new_name (validated) renames it on the way in; otherwise its own name is used.
    * If a character with the same char_guid exists, raises CharacterExistsError unless
      replace=True (that file is backed up and replaced: in place if the names match, else the
      old file and its companions are moved to the backups folder) or as_copy=True (imported
      with a new char_guid and item GUIDs, like a duplicate).
    The new file never overwrites any other file: it gets the next free <name>#<N>.json.
    """
    folder = folder or characters_dir()
    if replace and as_copy:
        raise ValueError("Choose either replace or as_copy, not both.")
    _check_game(force)
    s, existing = check_import(src, folder)
    meta = s.root["meta_data"]
    if new_name is not None:
        meta["char_name"] = validate_name(new_name)
    name = meta.get("char_name")
    _file_stem(name)
    if existing and not (replace or as_copy):
        raise CharacterExistsError(
            "%s is the same character (same GUID) as %s." % (os.path.basename(src), os.path.basename(existing)),
            existing)
    os.makedirs(folder, exist_ok=True)
    snapshot(folder, "pre-import")
    result = ImportResult(None)
    if existing and as_copy:
        result.new_guid = _new_identity(s.root, folder)
        existing = None
    data = s.to_bytes()
    if existing:   # replace
        result.replaced = existing
        stem, _ = parse_file_name(existing)
        if stem.lower() == name.lower():
            result.backup = _make_backup(existing)
            result.path = _write_verified(existing, data, overwrite=True)
            return result
        result.retired = _retire(existing)
    result.path = _write_verified(next_free_path(folder, name), data)
    return result


# --------------------------------------------------------------------------
# CLI: dwsave chars ...
# --------------------------------------------------------------------------

def resolve(query, folder):
    """A path, a file name in folder, or a unique character name -> path (LookupError otherwise)."""
    for p in (query, os.path.join(folder, query), os.path.join(folder, query + ".json")):
        if os.path.isfile(p):
            return p
    hits = [i for i in list_characters(folder) if i.name and i.name.lower() == query.lower()]
    if len(hits) == 1:
        return hits[0].path
    if hits:
        raise LookupError("%d characters are called %r; use the file name: %s"
                          % (len(hits), query, ", ".join(i.file for i in hits)))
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
    p = duplicate_character(resolve(a.character, a.dir), new_name=a.name, force=a.force)
    print("Duplicated to %s (new character GUID)" % p)


def _cmd_rename(a):
    p = rename_character(resolve(a.character, a.dir), a.new_name, force=a.force)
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
                             force=a.force)
    except CharacterExistsError as e:
        print("Error: %s\nPass --replace to replace it (it is backed up first), or --as-copy to "
              "import it as a new character with a new GUID." % e, file=sys.stderr)
        return 2
    print("Imported to %s" % r.path)
    if r.backup:
        print("Replaced the existing file; previous version kept as %s" % os.path.basename(r.backup))
    if r.retired:
        print("Moved the replaced character %s to %s" % (os.path.basename(r.replaced), r.retired))
    if r.new_guid:
        print("Imported as a copy with a new character GUID.")


def build_parser():
    p = argparse.ArgumentParser(
        prog="dwsave chars", description="Manage character save files (list, duplicate, rename, "
        "delete, export, import). Every change refuses while the game runs and snapshots all saves first.")
    p.add_argument("--dir", default=None, help="character folder (default: the game's SaveCharacters)")
    p.add_argument("--force", action="store_true", help="write even if the game seems to be running")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list character saves").set_defaults(fn=_cmd_list)
    sp = sub.add_parser("duplicate", help="copy a character (new GUID)")
    sp.add_argument("character", help="file name, path or character name")
    sp.add_argument("--name", help="name for the copy (default: the same name, next #N)")
    sp.set_defaults(fn=_cmd_duplicate)
    sp = sub.add_parser("rename", help="rename a character (in-file name and file name)")
    sp.add_argument("character")
    sp.add_argument("new_name")
    sp.set_defaults(fn=_cmd_rename)
    sp = sub.add_parser("delete", help="move a character to the editor's backups folder")
    sp.add_argument("character")
    sp.add_argument("--yes", action="store_true", help="confirm the delete")
    sp.set_defaults(fn=_cmd_delete)
    sp = sub.add_parser("export", help="copy a character save to a file")
    sp.add_argument("character")
    sp.add_argument("dest")
    sp.add_argument("--overwrite", action="store_true", help="overwrite dest if it exists")
    sp.set_defaults(fn=_cmd_export)
    sp = sub.add_parser("import", help="import a character save file")
    sp.add_argument("file")
    sp.add_argument("--name", help="rename it on the way in")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--replace", action="store_true", help="replace the existing character with the same GUID")
    g.add_argument("--as-copy", action="store_true", help="import with a new GUID if it already exists")
    sp.set_defaults(fn=_cmd_import)
    return p


def main(argv=None):
    a = build_parser().parse_args(sys.argv[1:] if argv is None else list(argv))
    a.dir = a.dir or characters_dir()
    try:
        return a.fn(a) or 0
    except (LookupError, ValueError, RuntimeError, OSError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
