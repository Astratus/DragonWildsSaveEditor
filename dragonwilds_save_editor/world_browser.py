"""Advanced world browser: every object and property of a world save, with types (library part).

This is the GUI-free logic behind the World tab's "Advanced browser". It works on a parsed
``spud.WorldFile`` and never writes a file: edits go through ``WorldFile.set_raw_property``
and stay in memory until the app's world Save (``WorldFile.save``: backups, snapshot,
game-running check, verify by re-parse).

* Browsing is read-only for everyone. The GUI allows edits only when the app-wide experimental
  toggle (Options > Enable experimental world edits) is on.
* Only types this module can encode safely are editable: scalars (types 0-9), vector/rotator
  (20/21, same float width as before), GUID (23), string/name (30/31) and arrays of
  scalars, strings, names or GUIDs (0x1000 | t). Strings, names and arrays may change size;
  spud rebuilds the PROP offsets and every ancestor length for any non-component value.
  Everything else (Transform, Text, CustomStruct, Record, Component) stays read-only, and so
  does any value holding NaN or infinity.
* String properties holding embedded JSON (inventories, station/weather/event data) are
  read-only here; a free-text edit could easily break the game's JSON.
* World-side quest state (switches, levers, seals, doors, altars, world events, buried/quest
  chests, WorldProgressManager, ...), ownership fields and the lodestone registry are flagged by
  ``sensitivity()``; the GUI shows a specific warning and asks for a second confirmation.
"""

from __future__ import annotations

import json
import math
import re
import struct

from . import spud as dw_spud

ARRAY_FLAG = dw_spud.ARRAY_FLAG
_SCALAR_FMT = dw_spud._SCALAR_FMT
_INT_TYPES = frozenset(range(8))
_FLOAT_TYPES = frozenset((8, 9))
_VECTOR_TYPES = frozenset((20, 21))
_STRING_TYPES = frozenset((30, 31))
GUID_TYPE = 23
PATH_SEP = "|"

# ---------------------------------------------------------------------------
# Sensitive objects and properties
# ---------------------------------------------------------------------------
# (category, regex on the short class name of the object or of one of its components).
# First match wins.
_SENSITIVE_RULES = (
    ("world progress (WorldProgressManager)", re.compile(r"WorldProgressManager", re.I)),
    ("world event", re.compile(r"WorldEvent", re.I)),
    ("lodestone registry", re.compile(r"GameplayObjectRegistry|Lodestone", re.I)),
    ("seal", re.compile(r"seal", re.I)),
    ("altar", re.compile(r"altar", re.I)),
    ("door / gate / barrier", re.compile(r"door|gate|barrier", re.I)),
    ("switch / lever / trigger", re.compile(r"switch|lever|trigger", re.I)),
    ("quest statue / puzzle", re.compile(r"statue|puzzle", re.I)),
    ("quest object", re.compile(r"quest", re.I)),
    ("buried / quest chest", re.compile(r"BuriedChest|BuriedLever", re.I)),
)
_SWITCH_PATH = re.compile(r"(^|/)SwitchState(/|$)")
_CHEST_STATE = re.compile(r"(^|/)(ChestState|bRespawnDisabled|RespawnTimer\w*)$")
_OWNER_LEAF = re.compile(r"^(Owning|Owner|Claiming)")

DESYNC_WARNING = (
    "QUEST DESYNC WARNING. This object is a {category} ({cls}).\n\n"
    "Its state is world-side quest state, while the matching quest progress is kept in each "
    "character's save. That is why the editor has no dedicated editing for switches, levers, "
    "seals, doors, altars and world events (see docs/SCOPE.md): changing one here can desync the "
    "world from your quests. A door or seal can end up open without the quest step that opens it "
    "(a forward jump: for example flipping the Imaru spawn trigger skips the lair door step), a "
    "boss or world event can stop firing or fire again, and a quest can soft-lock. What the game "
    "does with the new value is unknown and untested.\n\n"
    "Every character that plays in this world is affected.")
OWNERSHIP_WARNING = (
    "OWNERSHIP WARNING. {path} on {cls} is an ownership / claim field.\n\n"
    "Changing who owns or claimed something is known to break things: another tool's world-mode "
    "change broke ownership, leaving locked chests and protection totems unusable. Every player "
    "of this world is affected, and the in-game effect of this edit is unknown.")
REGISTRY_WARNING = (
    "LODESTONE REGISTRY WARNING. {path} on {cls} is part of the world's fast-travel registry.\n\n"
    "Editing it by hand can unlock fast travel past quest gates (a forward jump) or leave the "
    "registry pointing at stones that don't exist. The Lodestones tab is the supported way to "
    "change the four fixed world lodestones.")
SECOND_CONFIRM = (
    "Second confirmation.\n\nReally change {what} on the {category} {label}?\n\n"
    "You can undo it only by restoring a backup (the app snapshots all saves before writing).")


def _short(class_name):
    return class_name.rsplit(".", 1)[-1].rsplit("/", 1)[-1]


def _building_piece(obj):
    """True if obj is a player-built piece (a non-empty BuildingPieceID)."""
    p = obj.prop("BuildingPieceID")
    if p is None:
        return False
    v = p.value
    if isinstance(v, str):
        return bool(v.strip()) and set(v) != {"0"}
    if isinstance(v, (int, float)):
        return v != 0
    return any(p.raw)


def _object_category(obj):
    props = obj.properties()
    names = [obj.short_class] + [_short(p.component.class_name) for p in props if p.component is not None]
    for cat, rx in _SENSITIVE_RULES:
        if any(rx.search(n) for n in names):
            return cat
    if any(_SWITCH_PATH.search(p.path) for p in props):
        return "switch / lever / trigger"
    if any(_CHEST_STATE.search(p.path) for p in props):
        return "buried / quest chest"
    return None


def sensitivity(obj, prop_path=None):
    """{'category', 'warning'} if editing obj (or its property prop_path) needs the extra
    warning and a second confirmation, else None.

    Object level: world-side quest state (by object or component class, SwitchState paths,
    chest state). Player-built pieces (non-empty BuildingPieceID) are exempt unless the class
    itself is world progress, events or the lodestone registry. Property level: ownership /
    claim fields (Owning*, Owner*, Claiming*) and lodestone paths."""
    if prop_path is not None:
        leaf = prop_path.rsplit("/", 1)[-1]
        if _OWNER_LEAF.match(leaf):
            return {"category": "ownership",
                    "warning": OWNERSHIP_WARNING.format(path=prop_path, cls=obj.short_class)}
        if "lodestone" in prop_path.lower():
            return {"category": "lodestone registry",
                    "warning": REGISTRY_WARNING.format(path=prop_path, cls=obj.short_class)}
    cat = _object_category(obj)
    if cat is None:
        return None
    if cat == "lodestone registry":
        return {"category": cat, "warning": REGISTRY_WARNING.format(path=prop_path or "this object",
                                                                    cls=obj.short_class)}
    if _building_piece(obj) and cat not in ("world progress (WorldProgressManager)", "world event"):
        return None
    return {"category": cat, "warning": DESYNC_WARNING.format(category=cat, cls=obj.short_class)}


def second_confirmation_text(obj, prop_path, category):
    return SECOND_CONFIRM.format(what=prop_path, category=category, label=obj.label)


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------
def is_editable_type(t):
    """True for the SPUD storage types this module can encode safely."""
    if t & ARRAY_FLAG:
        et = t & ~ARRAY_FLAG
        return et in _SCALAR_FMT or et in _STRING_TYPES or et == GUID_TYPE
    return t in _SCALAR_FMT or t in _VECTOR_TYPES or t == GUID_TYPE or t in _STRING_TYPES


def is_embedded_json(prop):
    """True if prop is a string whose value is a JSON object or array."""
    if prop.type not in _STRING_TYPES:
        return False
    v = prop.value
    if not isinstance(v, str) or v.lstrip()[:1] not in ("{", "["):
        return False
    try:
        json.loads(v)
    except ValueError:
        return False
    return True


def _non_finite(v):
    if isinstance(v, float):
        return not math.isfinite(v)
    if isinstance(v, list):
        return any(_non_finite(x) for x in v)
    return False


def read_only_reason(prop):
    """Why prop can't be edited in the browser, or None if it can."""
    if prop.type == 40:
        return "component (its own properties are listed below it)"
    if not is_editable_type(prop.type):
        return "%s values are not editable here" % prop.type_name
    v, ok = dw_spud.decode_value(prop.type, prop.raw)
    if not ok:
        return "the stored bytes do not decode as %s" % prop.type_name
    if _non_finite(v):
        return "it holds a non-finite number (NaN or infinity), which can't be shown and re-entered exactly"
    if is_embedded_json(prop):
        return ("embedded JSON (not editable as free text; weather and world-event data can be edited "
                "in the Stations / weather / events view, station data is view-only)")
    return None


def is_editable(prop):
    return read_only_reason(prop) is None


def _num_text(v):
    return repr(float(v)) if isinstance(v, float) else str(v)


def edit_text(prop):
    """The value as text in the format parse_value() accepts (None for non-editable)."""
    if not is_editable(prop):
        return None
    v = prop.value
    t = prop.type
    if t in _SCALAR_FMT:
        return _num_text(v)
    if t in _VECTOR_TYPES:
        return ", ".join(_num_text(x) for x in v)
    if t == GUID_TYPE or t in _STRING_TYPES:
        return v
    return json.dumps(v)   # arrays


def display_value(prop, max_len=200):
    """Short display text for the tree: decoded value, or 'N bytes' for read-only types."""
    if prop.type == 40:
        return prop.value or "(none)"
    if is_editable_type(prop.type):
        v, ok = dw_spud.decode_value(prop.type, prop.raw)
        if ok:
            if prop.type in _STRING_TYPES:
                text = repr(v)
                if is_embedded_json(prop):
                    text = "JSON, %d chars: %s" % (len(v), text)
            elif prop.type & ARRAY_FLAG:
                text = json.dumps(v)
            elif prop.type in _VECTOR_TYPES:
                text = ", ".join(_num_text(x) for x in v)
            else:
                text = _num_text(v)
            return text if len(text) <= max_len else text[:max_len] + "..."
    text = "%d bytes" % len(prop.raw)
    if prop.type == 32:
        v, ok = dw_spud.decode_value(32, prop.raw)
        if ok:
            text += ": %r" % v
    return text


def type_hint(prop):
    """Short help for the edit dialog."""
    t = prop.type
    if t in _INT_TYPES:
        lo, hi = _int_range(t)
        return "%s: a whole number from %d to %d" % (prop.type_name, lo, hi)
    if t in _FLOAT_TYPES:
        return "%s: a finite number" % prop.type_name
    if t in _VECTOR_TYPES:
        return "%s: three finite numbers separated by commas" % prop.type_name
    if t == GUID_TYPE:
        return "Guid: 32 hexadecimal digits"
    if t in _STRING_TYPES:
        return "%s: any text (the size may change)" % prop.type_name
    if t & ARRAY_FLAG:
        return ("%s: a JSON list, e.g. [1, 2] or [\"a\"] (at most 65535 elements; the size may change)"
                % prop.type_name)
    return prop.type_name


def _int_range(t):
    bits = struct.calcsize(_SCALAR_FMT[t]) * 8
    if t >= 4:   # signed 4-7
        return -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    return 0, (1 << bits) - 1


def _pack_int(t, v):
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError("needs a whole number")
    lo, hi = _int_range(t)
    if not lo <= v <= hi:
        raise ValueError("%s is out of range for %s (%d to %d)"
                         % (v if abs(v) < 10 ** 30 else "the number", dw_spud.type_name(t), lo, hi))
    return struct.pack(_SCALAR_FMT[t], v)


def _pack_float(t, v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("needs a number")
    try:
        v = float(v)
    except OverflowError:
        raise ValueError("the number is too large") from None
    if not math.isfinite(v):
        raise ValueError("needs a finite number")
    try:
        return struct.pack(_SCALAR_FMT[t], v)
    except (struct.error, OverflowError):
        raise ValueError("%r does not fit a %s" % (v, dw_spud.type_name(t))) from None


def _parse_int_text(text):
    s = text.strip()
    if not re.fullmatch(r"[+-]?\d{1,40}", s):
        raise ValueError("%r is not a whole number" % text[:60])
    return int(s)


def _parse_float_text(text):
    try:
        v = float(text.strip())
    except (ValueError, OverflowError):
        raise ValueError("%r is not a number" % text[:60]) from None
    if not math.isfinite(v):
        raise ValueError("needs a finite number")
    return v


def _pack_guid(text):
    s = re.sub(r"[\s{}-]", "", str(text))
    if not re.fullmatch(r"[0-9A-Fa-f]{32}", s):
        raise ValueError("%r is not a GUID (32 hexadecimal digits)" % str(text)[:60])
    return struct.pack("<4I", *(int(s[i:i + 8], 16) for i in range(0, 32, 8)))


def _pack_string(v):
    if not isinstance(v, str):
        raise ValueError("needs text")
    if "\x00" in v:
        raise ValueError("text must not contain NUL characters")
    return dw_spud.encode_fstring(v)


def encode_value(prop, text):
    """Encode text as prop's type, always going through the encoder (no 'unchanged' shortcut).
    Raises ValueError on bad input. Fixed-size types keep their size (vectors keep their width)."""
    reason = read_only_reason(prop)
    if reason:
        raise ValueError("%s is read-only: %s" % (prop.path, reason))
    t = prop.type
    if t in _INT_TYPES:
        new = _pack_int(t, _parse_int_text(text))
    elif t in _FLOAT_TYPES:
        new = _pack_float(t, _parse_float_text(text))
    elif t in _VECTOR_TYPES:
        parts = [x for x in re.split(r"[,\s]+", text.strip().strip("[]()")) if x]
        if len(parts) != 3:
            raise ValueError("a %s needs exactly three numbers" % prop.type_name)
        vals = [_parse_float_text(x) for x in parts]
        fmt = "<3d" if len(prop.raw) == 24 else "<3f"
        try:
            new = struct.pack(fmt, *vals)
        except (struct.error, OverflowError):
            raise ValueError("a value does not fit a 32-bit float") from None
    elif t == GUID_TYPE:
        new = _pack_guid(text)
    elif t in _STRING_TYPES:
        new = _pack_string(text)
    else:   # arrays
        try:
            items = json.loads(text, parse_constant=_no_constant)
        except (ValueError, RecursionError) as e:
            raise ValueError("not a JSON list: %s" % e) from None
        if not isinstance(items, list):
            raise ValueError("needs a JSON list, e.g. [1, 2]")
        if len(items) > 0xFFFF:
            raise ValueError("at most 65535 elements")
        et = t & ~ARRAY_FLAG
        if et in _INT_TYPES:
            body = [_pack_int(et, x) for x in items]
        elif et in _FLOAT_TYPES:
            body = [_pack_float(et, x) for x in items]
        elif et == GUID_TYPE:
            body = [_pack_guid(x) if isinstance(x, str) else _bad_guid(x) for x in items]
        else:
            body = [_pack_string(x) for x in items]
        new = struct.pack("<H", len(items)) + b"".join(body)
    fixed = not (t & ARRAY_FLAG) and t not in _STRING_TYPES
    if fixed and len(new) != len(prop.raw):
        raise ValueError("internal error: %s would change size" % prop.type_name)
    if not dw_spud.decode_value(t, new)[1]:
        raise ValueError("internal error: the new bytes are not a valid %s" % prop.type_name)
    return new


def parse_value(prop, text):
    """Type-checked new value bytes for prop from text. Raises ValueError on bad input.

    Text equal to edit_text(prop) returns the current bytes exactly (so an unchanged string
    keeps its original 8-bit/UTF-16 form); anything else goes through encode_value()."""
    reason = read_only_reason(prop)
    if reason:
        raise ValueError("%s is read-only: %s" % (prop.path, reason))
    if text == edit_text(prop):
        return prop.raw
    return encode_value(prop, text)


def _bad_guid(x):
    raise ValueError("%r is not a GUID string" % (x,))


def _no_constant(name):
    raise ValueError("%s is not allowed" % name)


def check_unique(obj, prop):
    """Raise ValueError if obj.prop(prop.path) does not resolve to prop (duplicate paths:
    an edit by path would hit a different property)."""
    if obj.prop(prop.path) is not prop or sum(1 for p in obj.properties() if p.path == prop.path) != 1:
        raise ValueError("%s has more than one property at %r; it can't be edited safely by path"
                         % (obj.key, prop.path))


def apply_edit(world, obj, prop_path, text):
    """Parse text for obj's property and set it in memory. Returns a dict with old/new display
    text, changed (bool) and sensitivity. Raises ValueError / KeyError on bad input."""
    if isinstance(obj, str):
        o = world.object_by_key(obj)
        if o is None:
            raise KeyError("no object %r" % obj)
        obj = o
    prop = obj.prop(prop_path)
    if prop is None:
        raise KeyError("%s has no property %r" % (obj.key, prop_path))
    check_unique(obj, prop)
    old = display_value(prop)
    new = parse_value(prop, text)
    changed = world.set_raw_property(obj, prop_path, new)
    return {"old": old, "new": display_value(prop), "changed": changed,
            "sensitive": sensitivity(obj, prop_path)}


# ---------------------------------------------------------------------------
# Paths and search
# ---------------------------------------------------------------------------
def object_kind(obj):
    if obj.level.is_global:
        return "global"
    return "spawned" if obj.kind == "SPWN" else "placed"


def property_path(obj, prop=None):
    """'<level>|<object name or GUID>[|<property path>]', the text Copy path puts on the clipboard."""
    path = prop if isinstance(prop, str) else (prop.path if prop is not None else None)
    return obj.key if path is None else obj.key + PATH_SEP + path


def resolve_path(world, path):
    """Inverse of property_path: (object, property or None). KeyError if not found or ambiguous."""
    parts = path.split(PATH_SEP, 2)
    if len(parts) < 2:
        raise KeyError("not an object path: %r" % path)
    obj = world.object_by_key(parts[0] + PATH_SEP + parts[1])
    if obj is None:
        raise KeyError("no object %s" % PATH_SEP.join(parts[:2]))
    if len(parts) == 2:
        return obj, None
    hits = [p for p in obj.properties() if p.path == parts[2]]
    if not hits:
        raise KeyError("%s has no property %r" % (obj.key, parts[2]))
    if len(hits) > 1:
        raise KeyError("%s has %d properties at %r (ambiguous)" % (obj.key, len(hits), parts[2]))
    return obj, hits[0]


SEARCH_FIELDS = ("any", "class", "name", "property")


def search(world, text, field="any"):
    """Objects matching text (case-insensitive substring) in their class, name/GUID and/or
    property paths. Returns [(object, [matching property paths])] in file order; the path list
    is empty when only the class or name matched."""
    if field not in SEARCH_FIELDS:
        raise ValueError("field must be one of %s" % ", ".join(SEARCH_FIELDS))
    q = (text or "").strip().lower()
    out = []
    for o in world.all_objects():
        if not q:
            out.append((o, []))
            continue
        hit = False
        if field in ("any", "class") and q in o.class_name.lower():
            hit = True
        if field in ("any", "name") and q in (o.label or "").lower():
            hit = True
        paths = []
        if field in ("any", "property"):
            paths = [p.path for p in o.properties() if q in p.path.lower()]
        if hit or paths:
            out.append((o, paths))
    return out


def level_summary(world):
    """[(level, placed objects, spawned objects)] in file order (the global level first)."""
    rows = []
    for lv in world.levels:
        placed = [o for o in lv.objects if o.kind == "NOBJ"]
        spawned = [o for o in lv.objects if o.kind == "SPWN"]
        rows.append((lv, placed, spawned))
    return rows
