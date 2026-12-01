"""Filesystem locations used by the editor (stdlib only).

* resource_path(*parts)  - read-only files shipped inside the package
                           (dragonwilds_save_editor/data/*.json, ...). Works from a source
                           checkout, an installed wheel and a PyInstaller build (the bundle
                           keeps the same dragonwilds_save_editor/data layout under
                           sys._MEIPASS).
* user_data_dir()        - per-user writable folder for snapshots, logs and settings:
                           %LOCALAPPDATA%\\DragonwildsSaveEditor (created on demand).
* game_saved_dir()       - the game's save root, selected by --saved-dir or
                           DWSAVE_SAVED_DIR, else %LOCALAPPDATA%\\RSDragonwilds\\Saved.

Editor data derives from LOCALAPPDATA, with a home-directory fallback on systems
that do not set it. Selecting a game save root does not move editor data.
"""

import argparse
import os
import sys
from contextlib import contextmanager
from contextvars import ContextVar

APP_DIR_NAME = "DragonwildsSaveEditor"
GAME_DIR_NAME = "RSDragonwilds"

PACKAGE_NAME = "dragonwilds_save_editor"
_PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
_SAVED_DIR = ContextVar("saved_dir", default=None)


def base_dir():
    """Folder holding the package's read-only resources (the package directory itself)."""
    if getattr(sys, "frozen", False):
        # PyInstaller: the spec copies the package's data/ to <bundle>/dragonwilds_save_editor/data.
        bundle = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
        return os.path.join(bundle, PACKAGE_NAME)
    return _PACKAGE_DIR


def resource_path(*parts):
    """Absolute path of a bundled read-only file, e.g. resource_path("data", "items.json")."""
    return os.path.join(base_dir(), *parts)


def _local_appdata():
    path = os.environ.get("LOCALAPPDATA")
    if path:
        return path
    if os.name == "nt":
        return os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def user_data_dir(*parts):
    """%LOCALAPPDATA%\\DragonwildsSaveEditor[\\parts...], created if missing."""
    path = os.path.join(_local_appdata(), APP_DIR_NAME, *parts)
    os.makedirs(path, exist_ok=True)
    return path


def game_saved_dir():
    """Configured game save root (may not exist; never created here)."""
    return _SAVED_DIR.get() or default_game_saved_dir()


def default_game_saved_dir():
    """Environment/platform save root, independent of a command-line invocation."""
    override = os.environ.get("DWSAVE_SAVED_DIR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(_local_appdata(), GAME_DIR_NAME, "Saved")


def _saved_dir_argument(value):
    if not value:
        raise argparse.ArgumentTypeError("save folder must not be empty")
    return value


def add_saved_dir_argument(parser, suppress=False):
    parser.add_argument("--saved-dir", metavar="FOLDER",
                        type=_saved_dir_argument,
                        default=argparse.SUPPRESS if suppress else None,
                        help="game Saved root (overrides DWSAVE_SAVED_DIR; contains "
                             "SaveCharacters, SaveGames and SpudCache)")


@contextmanager
def saved_dir_override(folder):
    """Select a save root for this invocation without changing the process environment."""
    if folder is not None:
        if not folder:
            raise ValueError("save folder must not be empty")
        folder = os.path.abspath(os.path.expanduser(folder))
    token = _SAVED_DIR.set(folder) if folder is not None else None
    try:
        yield
    finally:
        if token is not None:
            _SAVED_DIR.reset(token)
