"""Station, weather and world-event data embedded as JSON in world-save properties (library part).

Some world objects keep their state as a JSON document inside a SPUD String property, written by
the game's Unreal JSON writer (tabs, CRLF, %.17g floats), the same style as the character save:

* weather: ``BP_WeatherActor_C`` ``WeathersJSONData`` (per region: type, day count, remaining time);
* world events: ``BP_WorldEventManager_C`` ``DefinitionsJSONData`` (per event: trigger states and times);
* stations: ``BP_Station_*`` objects (``ProcessingStation/CustomSaveData``,
  ``ComposterComponent/CustomSaveData`` and their ``*/JsonInventory`` strings). VIEW-ONLY: a
  station keeps the same inventory in several places and counts here bypass stack caps.

Reading uses save.ue_loads (numbers keep their exact text) and writing save.ue_dumps, so an
unedited document is reproduced byte for byte. Edits must keep the document's shape: the same
keys in the same order, the same list lengths, and the same JSON type at every string, boolean,
null, object and list. Number leaves may change between whole and fractional numbers, but must be
finite and within +-1e15. Strings in the game's ``Enum::Value`` form (e.g. ``EWeatherType::Sunny``)
must keep that form and prefix, and ``TriggerTime`` timespans the ``+d.hh:mm:ss.fff`` form.
Changed numbers are written in the game's own format; unchanged ones keep their original text.
Nothing is written to disk here: apply_edit() changes the in-memory spud.WorldFile, and the
world Save writes it.
"""

from __future__ import annotations

import json
import math
import re

from . import save as dw_save
from . import spud as dw_spud

KIND_STATION = "station"
KIND_WEATHER = "weather"
KIND_EVENT = "world event"
KINDS = (KIND_WEATHER, KIND_EVENT, KIND_STATION)
_LABEL_KEYS = ("EventName", "WeatherName", "TriggerName", "Name", "ItemData")
MAX_NUMBER = 1e15
STATION_READ_ONLY = (
    "Station data is view-only. A station keeps the same inventory in up to three places (its "
    "ResourcesInventory / FuelInventory, ProcessingStation/Resources / Fuel and the copy inside "
    "CustomSaveData), so editing one copy leaves them disagreeing, and item counts typed here would "
    "bypass the game's stack-size caps.")
_ENUM = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)::([A-Za-z_][A-Za-z0-9_]*)$")
_TIMESPAN = re.compile(r"^[+-]\d{1,9}\.\d{2}:\d{2}:\d{2}\.\d{3}$")
_TIMESPAN_LIMITS = re.compile(r"\.(\d{2}):(\d{2}):(\d{2})\.")


def object_kind(obj):
    """The embedded-JSON kind of a world object (by class), or None."""
    sc = obj.short_class
    if "WeatherActor" in sc:
        return KIND_WEATHER
    if "WorldEventManager" in sc:
        return KIND_EVENT
    if sc.startswith("BP_Station_"):
        return KIND_STATION
    return None


def _json_text(prop):
    if prop.type not in (30, 31):
        return None
    v = prop.value
    if not isinstance(v, str) or v.lstrip()[:1] not in ("{", "["):
        return None
    return v


class Entry:
    """One JSON-valued property of a station, weather or world-event object."""

    def __init__(self, kind, obj, prop):
        self.kind = kind
        self.obj = obj
        self.prop = prop

    @property
    def path(self):
        return self.obj.key + "|" + self.prop.path

    @property
    def label(self):
        return "%s %s" % (self.obj.short_class, self.prop.path)

    @property
    def text(self):
        return self.prop.value

    @property
    def read_only_reason(self):
        """Why this entry can't be edited, or None."""
        if self.kind == KIND_STATION:
            return STATION_READ_ONLY
        if self.obj.prop(self.prop.path) is not self.prop or \
                sum(1 for p in self.obj.properties() if p.path == self.prop.path) != 1:
            return "the object has more than one property at %s; it can't be edited safely" % self.prop.path
        return None

    @property
    def editable(self):
        return self.read_only_reason is None

    def load(self):
        return loads(self.text)

    def __repr__(self):
        return "<Entry %s %s>" % (self.kind, self.path)


def find_entries(world):
    """All weather, world-event and station JSON properties, weather and events first."""
    out = []
    for o in world.all_objects():
        kind = object_kind(o)
        if kind is None:
            continue
        for p in o.properties():
            text = _json_text(p)
            if text is None:
                continue
            try:
                loads(text)
            except ValueError:
                continue
            out.append(Entry(kind, o, p))
    out.sort(key=lambda e: KINDS.index(e.kind))
    return out


def _no_constant(name):
    raise ValueError("%s is not valid JSON here" % name)


def loads(text):
    """Parse like the character save does (numbers remember their text); NaN/Infinity refused."""
    try:
        return json.loads(text, parse_float=dw_save.RawFloat, parse_int=dw_save.RawInt,
                          parse_constant=_no_constant)
    except RecursionError:
        raise ValueError("nested too deeply") from None


def dumps(data, original_text):
    """Serialise in the game's format, with the original's line ending and trailing newlines."""
    nl = "\r\n" if "\r\n" in original_text else "\n"
    body = original_text.rstrip("\r\n")
    return dw_save.ue_dumps(data, nl) + original_text[len(body):]


def _kind(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "list"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def _where(path):
    return "$" + "".join("[%d]" % p if isinstance(p, int) else ".%s" % p for p in path)


def _check_number(new, path):
    """A changed number: finite and within +-MAX_NUMBER. Returns the plain value to write."""
    if isinstance(new, int):
        if abs(new) > MAX_NUMBER:
            raise ValueError("%s: %s is out of range (at most %g in size)"
                             % (_where(path), "the number" if abs(new) > 10 ** 30 else int(new), MAX_NUMBER))
        return int(new)
    try:
        f = float(new)
    except OverflowError:
        raise ValueError("%s: the number is out of range" % _where(path)) from None
    if not math.isfinite(f) or abs(f) > MAX_NUMBER:
        raise ValueError("%s: needs a finite number of at most %g in size" % (_where(path), MAX_NUMBER))
    return f


def _check_string(old, new, path):
    m = _ENUM.match(old)
    if m:
        n = _ENUM.match(new)
        if not n or n.group(1) != m.group(1):
            raise ValueError("%s: must stay a %s::Value name (letters, digits, _), not %r"
                             % (_where(path), m.group(1), new[:80]))
    if path and path[-1] == "TriggerTime" and _TIMESPAN.match(old):
        lim = _TIMESPAN_LIMITS.search(new) if _TIMESPAN.match(new) else None
        if not lim or int(lim.group(1)) > 23 or int(lim.group(2)) > 59 or int(lim.group(3)) > 59:
            raise ValueError("%s: must be a timespan like +3.01:02:03.004 (days.hh:mm:ss.fff), not %r"
                             % (_where(path), new[:80]))
    return new


def merge(old, new, path=()):
    """Check that new has old's shape and return what to write: unchanged leaves are old's own
    objects (exact number text kept), changed numbers become plain numbers (game format).
    Raises ValueError naming the first problem."""
    ko, kn = _kind(old), _kind(new)
    if ko != kn:
        raise ValueError("%s: was a %s, now a %s" % (_where(path), ko, kn))
    if ko == "object":
        if list(old) != list(new):
            missing = [k for k in old if k not in new]
            extra = [k for k in new if k not in old]
            if missing or extra:
                raise ValueError("%s: keys must stay the same (missing: %s; new: %s)"
                                 % (_where(path), ", ".join(missing) or "-", ", ".join(extra) or "-"))
            raise ValueError("%s: keys must stay in the same order" % _where(path))
        return {k: merge(old[k], new[k], path + (k,)) for k in old}
    if ko == "list":
        if len(old) != len(new):
            raise ValueError("%s: the list must keep its %d element(s), not %d"
                             % (_where(path), len(old), len(new)))
        return [merge(a, b, path + (i,)) for i, (a, b) in enumerate(zip(old, new))]
    if ko == "number":
        if isinstance(old, int) == isinstance(new, int):
            try:
                if (int(new) == int(old)) if isinstance(old, int) else (float(new) == float(old)):
                    return old
            except OverflowError:
                pass
        return _check_number(new, path)
    if ko == "string" and new != old:
        return _check_string(old, new, path)
    return old if new == old else new


def validate(entry_or_text, new_text):
    """Parse new_text and check it against the original. Returns the text that would be
    stored (game formatting). Raises ValueError with a readable message."""
    old_text = entry_or_text.text if isinstance(entry_or_text, Entry) else entry_or_text
    try:
        new = loads(new_text)
    except ValueError as e:
        raise ValueError("not valid JSON: %s" % e) from None
    merged = merge(loads(old_text), new)
    out = dumps(merged, old_text)
    if "\x00" in out:
        raise ValueError("text must not contain NUL characters")
    return out


def apply_edit(world, entry, new_text):
    """Validate new_text and store it in memory. Returns True if the value changed.
    Raises ValueError for read-only entries (stations) and invalid text."""
    reason = entry.read_only_reason
    if reason:
        raise ValueError(reason)
    out = validate(entry, new_text)
    if out == entry.text:
        return False
    return world.set_raw_property(entry.obj, entry.prop.path, dw_spud.encode_fstring(out))


def is_world_event(entry):
    return entry.kind == KIND_EVENT




# ---------------------------------------------------------------------------
# Structured view helpers
# ---------------------------------------------------------------------------
def node_label(key, value):
    """Tree label for a JSON node: the key, plus a name field for list items that have one."""
    if isinstance(value, dict):
        for k in _LABEL_KEYS:
            if isinstance(value.get(k), str):
                return "%s: %s" % (key, value[k])
    return str(key)


def leaf_text(value):
    if isinstance(value, dict):
        return "{%d}" % len(value)
    if isinstance(value, list):
        return "[%d]" % len(value)
    return dw_save._ue_scalar(value)


def summary(entry, data=None):
    """Short (name, details) rows describing a weather, event or station document."""
    data = entry.load() if data is None else data
    rows = []
    if entry.kind == KIND_WEATHER:
        for d in data.get("Definitions", []) if isinstance(data, dict) else []:
            w = d.get("WeatherData") or {}
            rows.append((d.get("WeatherName", "?"), "%s, day %s, %s s left" % (
                str(w.get("TYPE", "?")).replace("EWeatherType::", ""), w.get("DAY_COUNT", "?"),
                leaf_text(w.get("REMAINING_TIME")) if "REMAINING_TIME" in w else "?")))
    elif entry.kind == KIND_EVENT:
        for d in data.get("Definitions", []) if isinstance(data, dict) else []:
            trig = (d.get("EventData") or {}).get("Triggers") or []
            rows.append((d.get("EventName", "?"), "; ".join(
                "%s=%s @%s" % (t.get("TriggerName", "?"), leaf_text((t.get("TriggerData") or {}).get("CurrentValue")),
                               (t.get("TriggerData") or {}).get("TriggerTime", "?")) for t in trig)))
    else:
        if isinstance(data, dict):
            for k, v in data.items():
                rows.append((k, leaf_text(v)))
    return rows
