"""compat: is this save, and this installed game, what the editor was made for? (stdlib only)

The editor targets RuneScape: Dragonwilds build 1.0.2.x and character save ``Version`` 86.
When a save or the installed game looks different, the GUI opens it read-only (with a per-session
"allow saving anyway" override) and ``dwsave`` refuses to write unless ``--force-unsupported``
is given. A game update may change the save format, and saving with wrong assumptions could
damage the file.

Checks:

* Character save ``Version`` not in SUPPORTED_SAVE_VERSIONS.
* World save level data written by a newer engine version than the editor has seen
  (spud.WorldFile.unsupported_reason()).
* Installed game newer than TARGET_GAME_SERIES (1.0.2.x). This is deliberately a constant of
  its own, not the bundled catalog's game_version: rebuilding the catalog does not mean the save
  format was checked. The game is found automatically (Steam libraries, the game's logs, common
  folders, as in gamedata/install.py), but only on local fixed drives: UNC paths, network and
  removable drives are skipped. The first readable installation wins. Its ProjectVersion is read
  from the pak's DefaultGame.ini. Offline and read-only; any failure means "unknown", which
  never warns. The result is cached for the session (restart the editor after updating the game).
"""

import os
import re

SUPPORTED_SAVE_VERSIONS = (86,)
SUPPORTED_SAVE_BUILDS = "1.0.1 and 1.0.2.x"     # the game builds that write Version 86
# The game build series the editor (save format, data, checkpoints) was made for. Compared on
# its parts only: any 1.0.2.x is the target, 1.0.3 or 1.1 is newer. Move it only once saves from
# a newer build have been checked (docs/RELEASING.md).
TARGET_GAME_SERIES = "1.0.2"

_UNSET = object()
_installed = _UNSET     # cached installed_game_version(); tests set it to None


class UnsupportedVersionError(RuntimeError):
    """A write was refused because the save (or the installed game) is not a supported version."""


def parse_version(text):
    """Leading dotted numbers of a version string: '1.0.2.2' -> (1, 0, 2, 2),
    'v1.0.3' and '1.0.3-hotfix' -> (1, 0, 3). None if there are none."""
    m = re.match(r"\s*[vV]?(\d+(?:\.\d+)*)", str(text)) if text is not None else None
    return tuple(int(p) for p in m.group(1).split(".")) if m else None


def target_game_version():
    """The target game build series, e.g. '1.0.2' (TARGET_GAME_SERIES)."""
    return TARGET_GAME_SERIES


def build_is_newer(installed, target=None):
    """True if `installed` is newer than the target series (compared on the series' parts, so
    1.0.2.5 is not newer than 1.0.2, but 1.0.3.0 is). False if either is unknown."""
    a, b = parse_version(installed), parse_version(target or TARGET_GAME_SERIES)
    if not a or not b:
        return False
    n = len(b)
    return (a + (0,) * n)[:n] > b


# --- installed game (automatic, local fixed drives only) --------------------------------------

def _drive_is_fixed(path):
    """False for UNC paths and for network, removable or optical drives; True off Windows."""
    p = str(path)
    if p.startswith(("\\\\", "//")):
        return False
    if os.name != "nt":
        return True
    drive = os.path.splitdrive(os.path.abspath(p))[0]
    if not drive or drive.startswith(("\\\\", "//")):
        return False
    try:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 3   # DRIVE_FIXED
    except (AttributeError, OSError):
        return False


def _candidate_folders(steam_roots=None, log_dir=None, drives=None, is_local=_drive_is_fixed):
    """Candidate install folders. is_local filters every Steam root and library, the log folder,
    log-derived roots and drives BEFORE they are touched, so the automatic check never accesses
    network or removable drives."""
    from .gamedata import install
    for fn in (lambda: install.steam_candidates(steam_roots, path_filter=is_local),
               lambda: install.log_candidates(log_dir, path_filter=is_local),
               lambda: install.common_candidates(drives, path_filter=is_local)):
        try:
            folders = fn()
        except Exception:
            continue
        for folder in folders:
            yield folder


def detect_installed_game_version(is_local=None, **search):
    """ProjectVersion of the first readable installation on a local fixed drive, or None.
    Never raises. `search` (steam_roots, log_dir, drives) and `is_local` are for tests."""
    is_local = is_local or _drive_is_fixed
    try:
        from .gamedata import game, install
        for folder in _candidate_folders(is_local=is_local, **search):
            try:
                if not is_local(folder):
                    continue      # never reach out to network or removable drives
                paks = install.paks_dir_of(folder)
                version = game.read_game_version(paks) if paks else None
            except Exception:     # one odd folder or pak never ends the search
                continue
            if version and parse_version(version):
                return version
    except Exception:
        pass
    return None


def installed_game_version(refresh=False):
    """detect_installed_game_version(), run lazily (first file opened) and cached for the session."""
    global _installed
    if refresh or _installed is _UNSET:
        _installed = detect_installed_game_version()
    return _installed


# --- problems -----------------------------------------------------------------------------------

def save_version_problem(root):
    """Why a character save's Version is not supported (one sentence or two), or None."""
    v = root.get("Version") if isinstance(root, dict) else None
    if v in SUPPORTED_SAVE_VERSIONS and not isinstance(v, bool):
        return None
    want = ", ".join(str(x) for x in SUPPORTED_SAVE_VERSIONS)
    return ("This character save is Version %s, but the editor was made for Version %s (written by "
            "game builds %s). It may store things differently, so saving could damage it."
            % ("(missing)" if v is None else v, want, SUPPORTED_SAVE_BUILDS))


def game_build_problem(installed=_UNSET):
    """Why the installed game build is a concern, or None (also None if no game was found)."""
    if installed is _UNSET:
        installed = installed_game_version()
    if not build_is_newer(installed):
        return None
    return ("The installed game is version %s, newer than the build the editor was made for "
            "(%s.x). A game update may have changed the save format." % (installed, TARGET_GAME_SERIES))


def character_problems(root, installed=_UNSET):
    """[reason, ...] for opening a character save read-only; [] if it looks supported."""
    return [p for p in (save_version_problem(root), game_build_problem(installed)) if p]


def world_problems(world, installed=_UNSET):
    """[reason, ...] for opening a world save read-only; [] if it looks supported."""
    try:
        own = world.unsupported_reason()
    except Exception:
        own = None
    return [p for p in (own, game_build_problem(installed)) if p]
