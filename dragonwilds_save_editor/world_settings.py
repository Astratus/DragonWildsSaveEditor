"""World settings (EXPERIMENTAL): name, password, crossplay, clock, difficulty mode and the
custom difficulty values of a Dragonwilds world save.

Works on a parsed ``spud.WorldFile`` IN MEMORY; ``WorldFile.save()`` writes (backup, snapshot,
verify). Clean-room: worked out from the SPUD spec and read-only probes of real saves (see
docs/research/world_settings.md). Where each setting lives:

========================  ==========================================  =================================
Setting                   INFO/CINF header table (load screen)        Global object ``DomPersistence``
                                                                      (``WorldSaveSettings/...``)
========================  ==========================================  =================================
World name                ``WorldName`` FString                       ``WorldName`` String
Password                  ``SessionPasswd`` FString                   -
Crossplay                 ``CrossplayEnabled`` u32 0/1                -
Difficulty mode           ``SurvivalDifficulty`` u32                  ``SurvivalDifficulty`` UInt16
Hardcore state            ``HardcoreState`` u32                       ``HardcoreState`` UInt16
Custom difficulty values  one ``Difficulty.<...>`` key each, 4 bytes  ``CustomDifficultySettings``
                                                                      TMap<GameplayTag, 4 bytes>
========================  ==========================================  =================================

The in-game clock is ``StoredTime`` (float) on the L_World ``BP_InGameTimeActor_C``.

Rules:
* Every setter edits BOTH copies where a setting has two, so they stay consistent; an edit
  whose value equals the current one changes nothing (byte-exact no-op round trip).
* Keys and map entries are never added or removed, and the difficulty MODE is read-only:
  switching Standard <-> Custom is not supported (it is reported to break ownership).
  Custom values can only be edited in a world that is already Custom.
* Setters raise ``SettingsError`` (a ValueError) for an invalid value and return a list of
  warning strings (e.g. "range unknown"). They never include the password in a message.
"""

from __future__ import annotations

import math
import struct

from . import spud as dw_spud

__all__ = [
    "SettingsError", "ReadOnlyError", "WorldSettings", "CustomSetting", "MODE_LABELS",
    "CUSTOM_MODE", "MINUTES_PER_DAY", "mode_display", "map_kind", "validate_world_name", "validate_password",
    "validate_custom_value", "mode_label",
]

PERSISTENCE_CLASS = "/Script/Dominion.PersistenceSubsystem"
TIME_ACTOR_SUFFIX = "BP_InGameTimeActor_C"
WSS = "WorldSaveSettings/"
CUSTOM_PREFIX = "Difficulty."

# SurvivalDifficulty codes. 0 is what both reference (standard) worlds hold; 3 for Custom is
# inferred from third-party prose (not observed in a real save). Anything else is unknown.
MODE_LABELS = {0: "Standard", 3: "Custom"}
INFERRED_MODES = frozenset({3})   # codes whose label is inferred, not observed
CUSTOM_MODE = 3

# StoredTime: inferred to count in-game minutes from midnight of day 0 (1440 per day): in
# every reference save floor(StoredTime / 1440) equals the weather's DAY_COUNT.
MINUTES_PER_DAY = 1440
CLOCK_WARNINGS = (
    "How StoredTime maps to the in-game clock is inferred (minutes since midnight of day 0), "
    "not confirmed in game.",
    "The time can only move forward. Whether chest respawn timers or world-event timestamps "
    "react badly to a changed clock is unknown.",
)

NAME_MAX = 64           # not a known game limit: a conservative cap
PASSWORD_MAX = 64       # not a known game limit: a conservative cap
_BAD_NAME_CHARS = set('\\/:*?"<>|')
_FLOAT_LIMIT = 1.0e9    # sanity cap for custom values (their real ranges are unknown)


class SettingsError(ValueError):
    """An invalid value, or a setting this world doesn't have."""


class ReadOnlyError(SettingsError):
    """The setting exists but may not be edited (e.g. custom values of a Standard world)."""


def mode_label(code):
    if code is None:
        return "Unknown"
    return MODE_LABELS.get(code, "Unknown (%d)" % code)


def mode_display(code):
    """UI text: e.g. 'Standard (code 0)', 'Custom (code 3, inferred)', 'Unknown'."""
    if code is None:
        return "Unknown"
    return "%s (code %d%s)" % (MODE_LABELS.get(code, "Unknown"), code,
                               ", inferred" if code in INFERRED_MODES else "")


# --------------------------------------------------------------------------
# Validation (pure functions; also used by the GUI before editing)
# --------------------------------------------------------------------------
def validate_world_name(name):
    """-> (clean name, warnings). Raises SettingsError."""
    if not isinstance(name, str):
        raise SettingsError("the world name must be text")
    name = name.strip()
    if not name:
        raise SettingsError("the world name cannot be empty")
    if len(name) > NAME_MAX:
        raise SettingsError("the world name is longer than %d characters" % NAME_MAX)
    if any(ord(c) < 32 or c in _BAD_NAME_CHARS for c in name):
        raise SettingsError('the world name cannot contain control characters or \\ / : * ? " < > |')
    return name, ["The world's file name and WorldSlotName are not changed. Whether the game "
                  "needs the name to match the file name is unknown; if the world disappears "
                  "from the in-game list, restore the backup."]


def validate_password(password):
    """-> (password, warnings). Empty = no password. Raises SettingsError (never echoes it)."""
    if not isinstance(password, str):
        raise SettingsError("the password must be text")
    if len(password) > PASSWORD_MAX:
        raise SettingsError("the password is longer than %d characters" % PASSWORD_MAX)
    if any(ord(c) < 32 or ord(c) > 126 for c in password):
        raise SettingsError("the password may only contain printable ASCII characters")
    return password, []


def _parse_number(value):
    if isinstance(value, bool):
        raise SettingsError("expected a number")
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        text = value.strip()
        try:
            return int(text)
        except ValueError:
            try:
                return float(text)
            except ValueError:
                raise SettingsError("%r is not a number" % value) from None
    raise SettingsError("expected a number")


def validate_custom_value(kind, value):
    """-> (packed 4 bytes, python value, warnings) for a custom difficulty value of the
    given kind ('float' or 'int'). Ranges are unknown, so only the type is enforced."""
    v = _parse_number(value)
    warnings = ["The valid range of this setting is unknown; only the value type (%s) is checked."
                % ("32-bit float" if kind == "float" else "32-bit integer")]
    if kind == "int":
        if isinstance(v, float):
            if not v.is_integer():
                raise SettingsError("this setting holds whole numbers")
            v = int(v)
        if not -2 ** 31 <= v < 2 ** 31:
            raise SettingsError("the value does not fit a 32-bit integer")
        raw = struct.pack("<i", v)
    else:
        v = float(v)
        if not math.isfinite(v):
            raise SettingsError("the value must be a finite number")
        if abs(v) > _FLOAT_LIMIT:
            raise SettingsError("the value is implausibly large")
        raw = struct.pack("<f", v)
        v = struct.unpack("<f", raw)[0]
    if v < 0:
        warnings.append("Negative values are unusual for difficulty settings.")
    return raw, v, warnings


def _int_only(raw):
    """True if 4 non-zero bytes only make sense as an integer (their float reading is
    NaN/inf or a tiny denormal, e.g. 01 00 00 00)."""
    f = struct.unpack("<f", raw)[0]
    return not (math.isfinite(f) and abs(f) >= 1e-30)


def map_kind(raws):
    """Infer ONE storage type for all custom values of a world (the map holds a single value
    type): 'int' if any non-zero value only makes sense as an integer, else 'float' if any
    value is non-zero, else 'unknown' (all zero: the type can't be told). Always inferred."""
    nonzero = [bytes(r) for r in raws if r is not None and len(r) == 4 and bytes(r) != b"\0\0\0\0"]
    if any(_int_only(r) for r in nonzero):
        return "int"
    return "float" if nonzero else "unknown"


def _decode4(kind, raw):
    return struct.unpack("<i" if kind == "int" else "<f", raw)[0]


class CustomSetting:
    """One custom difficulty value, as found in its two copies. ``kind`` is the world-wide
    inferred type ('float', 'int', 'unknown' = all values zero, 'bad' = not 4 bytes)."""

    __slots__ = ("tag", "kind", "value", "cinf_raw", "wss_raw")

    def __init__(self, tag, cinf_raw, wss_raw, kind):
        self.tag = tag
        self.cinf_raw = None if cinf_raw is None else bytes(cinf_raw)
        self.wss_raw = None if wss_raw is None else bytes(wss_raw)
        ref = self.wss_raw if self.wss_raw is not None else self.cinf_raw
        if ref is None or len(ref) != 4 or any(r is not None and len(r) != 4
                                                for r in (self.cinf_raw, self.wss_raw)):
            self.kind, self.value = "bad", None
        else:
            self.kind = kind
            self.value = _decode4(kind, ref)

    @property
    def kind_label(self):
        """UI text for the inferred type."""
        return {"float": "float?", "int": "int?", "unknown": "unknown (all zero)",
                "bad": "unexpected size"}[self.kind]

    @property
    def consistent(self):
        return self.cinf_raw is not None and self.cinf_raw == self.wss_raw

    @property
    def copies(self):
        return [n for n, r in (("header", self.cinf_raw), ("WorldSaveSettings", self.wss_raw)) if r is not None]

    @property
    def short_name(self):
        return self.tag[len(CUSTOM_PREFIX):] if self.tag.startswith(CUSTOM_PREFIX) else self.tag

    def __repr__(self):
        return "<CustomSetting %s=%r %s>" % (self.tag, self.value, "ok" if self.consistent else "MISMATCH")


# --------------------------------------------------------------------------
# The settings of one world
# --------------------------------------------------------------------------
class WorldSettings:
    """Typed view/edit of one WorldFile's settings. Cheap to create; holds no state of its
    own, so make a new one after the WorldFile is reloaded."""

    def __init__(self, world):
        self.world = world

    # ---- locating the copies ---------------------------------------------------
    def _cinf(self):
        try:
            return self.world.custom_info()
        except (dw_spud.FormatError, struct.error):
            return {}

    def persistence(self):
        """The global object holding WorldSaveSettings, or None."""
        for lv in self.world.levels:
            if lv.is_global:
                for o in lv.objects:
                    if o.class_name == PERSISTENCE_CLASS or o.prop(WSS + "WorldName") is not None:
                        return o
        return None

    def _wss(self, name):
        o = self.persistence()
        return (o, o.prop(WSS + name)) if o is not None and o.prop(WSS + name) is not None else (o, None)

    def time_actor(self):
        lv = self.world.level("L_World")
        objs = lv.objects if lv is not None else self.world.all_objects()
        for o in objs:
            if o.class_name.endswith("." + TIME_ACTOR_SUFFIX) and o.prop("StoredTime") is not None:
                return o
        return None

    # ---- readers ------------------------------------------------------------------
    @staticmethod
    def _fstr(raw):
        if raw is None:
            return None
        try:
            v, q = dw_spud.read_fstring(bytes(raw), 0)
        except dw_spud.FormatError:
            return None
        return v if q == len(raw) else None

    @staticmethod
    def _uint(raw):
        if raw is None or len(raw) not in (1, 2, 4):
            return None
        return int.from_bytes(bytes(raw), "little")

    def name_copies(self):
        """{'header': str|None, 'settings': str|None}."""
        _o, p = self._wss("WorldName")
        return {"header": self._fstr(self._cinf().get("WorldName")),
                "settings": p.value if p is not None and isinstance(p.value, str) else None}

    def name(self):
        c = self.name_copies()
        return c["settings"] if c["settings"] is not None else c["header"]

    def slot_name(self):
        _o, p = self._wss("WorldSlotName")
        return p.value if p is not None else None

    def has_password(self):
        return "SessionPasswd" in self._cinf()

    def password(self):
        """The session password ('' = none), or None if the world has no password field."""
        return self._fstr(self._cinf().get("SessionPasswd"))

    def crossplay(self):
        """True/False, or None if absent or not 0/1."""
        v = self._uint(self._cinf().get("CrossplayEnabled"))
        return None if v not in (0, 1) else bool(v)

    def mode_copies(self):
        _o, p = self._wss("SurvivalDifficulty")
        return {"header": self._uint(self._cinf().get("SurvivalDifficulty")),
                "settings": p.value if p is not None else None}

    def mode(self):
        """(code, label). The settings copy wins if the two disagree (see mode_consistent)."""
        c = self.mode_copies()
        code = c["settings"] if c["settings"] is not None else c["header"]
        return code, mode_label(code)

    def mode_consistent(self):
        c = self.mode_copies()
        return None in c.values() or c["header"] == c["settings"]

    def hardcore_state(self):
        _o, p = self._wss("HardcoreState")
        if p is not None:
            return p.value
        return self._uint(self._cinf().get("HardcoreState"))

    def is_custom(self):
        c = self.mode_copies()
        vals = [v for v in c.values() if v is not None]
        return bool(vals) and all(v == CUSTOM_MODE for v in vals)

    def _custom_map(self):
        """(object, property, prefix, entries) of WorldSaveSettings/CustomDifficultySettings."""
        o, p = self._wss("CustomDifficultySettings")
        if p is None:
            return o, None, None, []
        prefix, entries = dw_spud.decode_tag_map(p.raw)
        return o, p, prefix, entries

    def custom_settings(self):
        """[CustomSetting] in the WorldSaveSettings map's order, then header-only keys."""
        cinf = self._cinf()
        try:
            _o, _p, _pre, entries = self._custom_map()
        except dw_spud.FormatError:
            entries = []
        pairs, seen = [], set()
        for e in entries:
            pairs.append((e["tag"], cinf.get(e["tag"]), e["value"]))
            seen.add(e["tag"])
        for k, v in cinf.items():
            if k.startswith(CUSTOM_PREFIX) and k not in seen:
                pairs.append((k, v, None))
        kind = map_kind([r for _t, a, b in pairs for r in (a, b)])
        return [CustomSetting(t, a, b, kind) for t, a, b in pairs]

    def custom_setting(self, tag):
        for s in self.custom_settings():
            if s.tag == tag or s.short_name == tag:
                return s
        return None

    def custom_read_only_reason(self):
        """Why custom values can't be edited in this world, or None if they can."""
        code, label = self.mode()
        if not self.is_custom():
            return ("This world's difficulty mode is %s. Custom difficulty values can only be "
                    "edited in a world that is already Custom; switching the mode is not "
                    "supported (it is reported to break ownership of chests and totems)." % label)
        return None

    def stored_time(self):
        o = self.time_actor()
        if o is None:
            return None
        v = o.prop("StoredTime").value
        return v if isinstance(v, float) and math.isfinite(v) and v >= 0 else None

    def clock(self):
        """(day, hour, minute) from StoredTime (inferred units), or None."""
        t = self.stored_time()
        if t is None:
            return None
        day, rest = divmod(t, MINUTES_PER_DAY)
        total = int(rest)          # truncate to whole minutes
        return int(day), total // 60, total % 60

    def summary(self):
        """Plain dict for display or JSON. The password is never included, only whether
        one is set."""
        pw = self.password()
        code, label = self.mode()
        return {
            "name": self.name(), "name_copies": self.name_copies(), "slot_name": self.slot_name(),
            "password_set": bool(pw) if pw is not None else None,
            "crossplay": self.crossplay(), "clock": self.clock(), "stored_time": self.stored_time(),
            "mode": code, "mode_label": label, "mode_consistent": self.mode_consistent(),
            "hardcore_state": self.hardcore_state(), "custom_editable": self.custom_read_only_reason() is None,
            "mode_display": mode_display(code),
            "custom": [{"tag": s.tag, "kind": s.kind, "value": s.value, "consistent": s.consistent,
                        "copies": s.copies} for s in self.custom_settings()],
        }

    # ---- setters ------------------------------------------------------------------------
    def _check_cinf(self):
        """Raise SettingsError unless the header table can be edited (checked BEFORE any
        write, so a two-copy edit never stops half way)."""
        try:
            cinf = self.world._cinf_chunk()
            ok = cinf is not None and (
                dw_spud.WorldFile.encode_custom_info(self.world.custom_info()) == bytes(cinf.data))
        except (dw_spud.FormatError, struct.error):
            ok = False
        if not ok:
            raise SettingsError("this world's header table can't be edited safely")

    def set_name(self, name):
        """Rename the world (header WorldName + WorldSaveSettings/WorldName). Returns warnings."""
        name, warnings = validate_world_name(name)
        cinf = self._cinf()
        o, p = self._wss("WorldName")
        if "WorldName" not in cinf and p is None:
            raise SettingsError("this world has no WorldName field")
        raw = dw_spud.encode_fstring(name)
        do_cinf = "WorldName" in cinf and self._fstr(cinf["WorldName"]) != name
        do_wss = p is not None and p.value != name
        # Validate both writes before making either, so the copies can't end up diverged. A
        # header table that exists but doesn't decode refuses the rename (it would only reach
        # one copy).
        if (do_cinf or do_wss) and self.world._cinf_chunk() is not None:
            self._check_cinf()
        if do_wss and not dw_spud.decode_value(p.type, raw)[1]:
            raise SettingsError("WorldSaveSettings/WorldName has an unexpected type")
        if do_cinf:
            self.world.set_custom_info("WorldName", raw)
        if do_wss:
            self.world.set_raw_property(o, p.path, raw)
        return warnings

    def set_password(self, password):
        """Set the session password ('' removes it). Returns warnings. Never logs it."""
        password, warnings = validate_password(password)
        cinf = self._cinf()
        if "SessionPasswd" not in cinf:
            raise SettingsError("this world has no SessionPasswd field")
        if self._fstr(cinf["SessionPasswd"]) != password:
            self.world.set_custom_info("SessionPasswd", dw_spud.encode_fstring(password))
        return warnings

    def set_crossplay(self, enabled):
        if not isinstance(enabled, bool):
            raise SettingsError("crossplay must be on or off")
        cinf = self._cinf()
        raw = cinf.get("CrossplayEnabled")
        if raw is None:
            raise SettingsError("this world has no CrossplayEnabled field")
        if len(raw) != 4:
            raise SettingsError("CrossplayEnabled has an unexpected size (%d bytes)" % len(raw))
        if self._uint(raw) not in (0, 1):
            raise SettingsError("CrossplayEnabled holds an unexpected value (%d); not overwriting it"
                                % self._uint(raw))
        self.world.set_custom_info("CrossplayEnabled", struct.pack("<I", int(enabled)))
        return []

    def set_clock(self, hour, minute):
        """Move the time of day FORWARD on the current in-game day (the day count is kept, so
        the weather's DAY_COUNT stays consistent). Moving it back is refused: chest respawn
        timers and world-event timestamps could end up in the future. Returns warnings."""
        for v, hi, what in ((hour, 23, "hour"), (minute, 59, "minute")):
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= hi:
                raise SettingsError("the %s must be a whole number from 0 to %d" % (what, hi))
        o = self.time_actor()
        t = self.stored_time()
        if o is None or t is None:
            raise SettingsError("this world has no readable in-game clock (StoredTime)")
        day, cur_h, cur_m = self.clock()
        warnings = list(CLOCK_WARNINGS)
        if (cur_h, cur_m) == (hour, minute):
            return warnings
        if (hour, minute) < (cur_h, cur_m):
            raise SettingsError("the time of day can only be moved forward (now %02d:%02d); moving "
                                "it back could put respawn timers and world events in the future"
                                % (cur_h, cur_m))
        new = float(day * MINUTES_PER_DAY + hour * 60 + minute)
        raw = struct.pack("<f", new)
        if struct.unpack("<f", raw)[0] != new:
            raise SettingsError("the new time cannot be stored exactly")
        self.world.set_raw_property(o, "StoredTime", raw)
        return warnings

    def set_custom(self, tag, value):
        """Set one custom difficulty value in both copies. Only in an already-Custom world.
        Returns warnings."""
        reason = self.custom_read_only_reason()
        if reason:
            raise ReadOnlyError(reason)
        s = self.custom_setting(tag)
        if s is None:
            raise SettingsError("this world has no custom setting %r (settings are never added)" % tag)
        if s.kind == "bad":
            raise ReadOnlyError("%s has an unexpected size; it is read-only" % s.tag)
        if s.kind == "unknown":
            raise ReadOnlyError("Every custom value in this world is 0, so whether they are stored "
                                "as floats or integers can't be told; they are read-only.")
        if s.cinf_raw is None or s.wss_raw is None:
            raise ReadOnlyError("%s is only stored in the %s; it is read-only so the two copies "
                                "can't drift apart" % (s.tag, " and ".join(s.copies)))
        raw, _v, warnings = validate_custom_value(s.kind, value)
        warnings.insert(0, "The value type (%s) is inferred from the other values in this world."
                        % s.kind)
        if not s.consistent:
            warnings.append("The two copies of %s disagreed; both now hold the new value." % s.tag)
        o, p, prefix, entries = self._custom_map()
        if s.cinf_raw != raw:
            self._check_cinf()
        if s.cinf_raw != raw:
            self.world.set_custom_info(s.tag, raw)
        if s.wss_raw != raw:
            for e in entries:
                if e["tag"] == s.tag:
                    e["value"] = raw
            self.world.set_raw_property(o, p.path, dw_spud.encode_tag_map(prefix, entries))
        return warnings
