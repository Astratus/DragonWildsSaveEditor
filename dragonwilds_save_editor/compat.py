"""compat: is this save, and this installed game, what the editor was made for? (stdlib only)

The editor targets RuneScape: Dragonwilds build 1.0.2.x and character save ``Version`` 86.
When a save or the installed game looks different, the GUI opens it read-only (with a per-session
"allow editing anyway" override) and ``dwsave`` refuses to write unless ``--force-unsupported``
is given. A game update may change the save format, and saving with wrong assumptions could
damage the file.

Checks:

* Character save ``Version`` not in SUPPORTED_SAVE_VERSIONS.
* World save level data written by a newer engine version than the editor has seen
  (spud.WorldFile.unsupported_reason()).
* Installed game newer than the 1.0.2.x series the bundled data was made from (its
  ``game_version``, e.g. "1.0.2.2"). The game is found the same way as for
  Help > Update item catalog (gamedata/install.py), and its ProjectVersion is read from the
  pak's DefaultGame.ini. Offline and read-only; any failure means "unknown", which never
  warns. The result is cached for the session.
"""

from . import catalog

SUPPORTED_SAVE_VERSIONS = (86,)
DEFAULT_TARGET_GAME_VERSION = "1.0.2.2"
# Builds are compared on the first three parts: 1.0.2.x counts as the target series.
SERIES_PARTS = 3

_UNSET = object()
_installed = _UNSET     # cached installed_game_version(); tests set it to None


class UnsupportedVersionError(RuntimeError):
    """A write was refused because the save (or the installed game) is not a supported version."""


def parse_version(text):
    """'1.0.2.2' -> (1, 0, 2, 2); None if it isn't dotted numbers."""
    try:
        parts = tuple(int(p) for p in str(text).strip().split("."))
    except (TypeError, ValueError):
        return None
    return parts or None


def target_game_version():
    """The game build the bundled data was made from (bundled catalog build info), e.g. '1.0.2.2'."""
    try:
        info = catalog.bundled_status() or {}
    except Exception:
        info = {}
    v = info.get("game_version")
    return v if parse_version(v) else DEFAULT_TARGET_GAME_VERSION


def build_is_newer(installed, target=None):
    """True if `installed` belongs to a newer series than `target` (first three parts compared,
    so 1.0.2.5 is not newer than 1.0.2.2, but 1.0.3.0 is). False if either is unknown."""
    a, b = parse_version(installed), parse_version(target or target_game_version())
    if not a or not b:
        return False
    n = SERIES_PARTS
    pad = lambda v: (v + (0,) * n)[:n]   # noqa: E731
    return pad(a) > pad(b)


def detect_installed_game_version(**search):
    """ProjectVersion of the first detected installation, or None (not found, unreadable, ...).
    Never raises. `search` is passed to install.candidates() (tests)."""
    try:
        from .gamedata import game, install
        for root, _how in install.candidates(**search):
            paks = install.paks_dir_of(root)
            if paks:
                v = game.read_game_version(paks)
                if v:
                    return v
    except Exception:
        pass
    return None


def installed_game_version(refresh=False):
    """detect_installed_game_version(), cached for the session."""
    global _installed
    if refresh or _installed is _UNSET:
        _installed = detect_installed_game_version()
    return _installed


def save_version_problem(root):
    """Why a character save's Version is not supported (one sentence or two), or None."""
    v = root.get("Version") if isinstance(root, dict) else None
    if v in SUPPORTED_SAVE_VERSIONS and not isinstance(v, bool):
        return None
    want = ", ".join(str(x) for x in SUPPORTED_SAVE_VERSIONS)
    return ("This character save is Version %s, but the editor was made for Version %s (game build "
            "%s.x). It may store things differently, so saving could damage it."
            % ("(missing)" if v is None else v, want, _series(target_game_version())))


def game_build_problem(installed=_UNSET):
    """Why the installed game build is a concern, or None (also None if no game was found)."""
    if installed is _UNSET:
        installed = installed_game_version()
    target = target_game_version()
    if not build_is_newer(installed, target):
        return None
    return ("The installed game is version %s, newer than the build the editor was made for (%s.x, "
            "data from %s). A game update may have changed the save format."
            % (installed, _series(target), target))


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


def _series(version):
    v = parse_version(version)
    return ".".join(str(x) for x in v[:SERIES_PARTS]) if v else str(version)
