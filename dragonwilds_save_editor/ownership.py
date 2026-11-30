"""World ownership (EXPERIMENTAL): who owns a world save and its objects, a server-to-local
copy, and read-only detection of the difficulty mode.

Stdlib only; works on dragonwilds_save_editor.spud.WorldFile objects, no GUI. The research
behind every field used here is in docs/research/world_ownership.md. Short version:

* World owner (account level, the "player ID" shown in the game's settings):
  INFO/CINF ``WorldOwnerId`` and ``WorldNameOwner``, and the global PersistenceSubsystem's
  ``WorldSaveSettings/PlayerOwnerGuid/GuidData`` and ``WorldSaveSettings/OwnerName``.
  All four hold the same string in every local world seen.
* Object owners (character level, the 32-hex ``meta_data.char_guid`` of a character save):
  ``OwnershipComponent/OwningCharacterGuid/InnerGuid`` (+ ``OwningPlayerId``) on chests and
  crates, ``OwnerCharacterGuid/InnerGuid`` + ``OwnerAccountGuidStr`` +
  ``OwnerCharacterDisplayName`` on personal chests, and ``ClaimingCharacterGuid`` +
  ``ClaimingAccountGuidStr`` in L_World's GameplayObjectRegistry ``Beds`` list.
* Who has been in the world: BP_GameState's ``DisplayNameComponent/OriginalCharacterNames``
  (account string, character GUID, character name). Read only here.

make_local_copy() never edits a file in place: it re-reads the source, applies the edits in
memory and writes a NEW .sav through WorldFile.save_as() (verified, exclusive create).
"""

from __future__ import annotations

import os
import re
import struct

from . import spud as dw_spud

PERSISTENCE_CLASS = "/Script/Dominion.PersistenceSubsystem"
GAME_STATE_SHORT = "BP_GameState_C"
REGISTRY_SHORT = "GameplayObjectRegistry"

WS = "WorldSaveSettings/"
OWNER_SETTINGS = (WS + "PlayerOwnerGuid/GuidData", WS + "OwnerName")
OWNER_CINF = ("WorldOwnerId", "WorldNameOwner")
OWNING_GUID_SUFFIX = "OwningCharacterGuid/InnerGuid"
OWNING_PLAYER_SUFFIX = "OwningPlayerId"
PERSONAL_GUID = "OwnerCharacterGuid/InnerGuid"
PERSONAL_ACCOUNT = "OwnerAccountGuidStr"
PERSONAL_NAME = "OwnerCharacterDisplayName"
ZERO_GUID = "0" * 32

# Session privacy value seen in every local world examined (see the research note).
LOCAL_SESSION_PRIVACY = 0

_GUID_RE = re.compile(r"^[0-9A-Fa-f]{32}$")
_BAD_NAME_CHARS = set('<>:"/\\|?*')


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def normalize_guid(s):
    """'2aa9...' (32 hex digits, optional dashes/braces) -> upper-case 32 hex. ValueError otherwise."""
    t = str(s or "").strip().strip("{}").replace("-", "")
    if not _GUID_RE.match(t):
        raise ValueError("%r is not a 32-digit hex GUID" % s)
    return t.upper()


def guid_bytes(s):
    """Inverse of spud's GUID text form: 4 little-endian u32s, each printed as %08X."""
    g = normalize_guid(s)
    return struct.pack("<4I", *(int(g[i:i + 8], 16) for i in range(0, 32, 8)))


def new_guid():
    """A fresh random world GUID in spud's text form."""
    return dw_spud._guid_str(os.urandom(16))


def _fstr(raw):
    """FString value of raw bytes, or None if raw is not exactly one FString."""
    try:
        v, p = dw_spud.read_fstring(raw, 0)
    except dw_spud.FormatError:
        return None
    return v if p == len(raw) else None


def _u(raw, fmt):
    try:
        return struct.unpack(fmt, raw)[0]
    except (struct.error, TypeError):
        return None


def persistence_object(world):
    """The global PersistenceSubsystem object (holds WorldSaveSettings), or None."""
    for lv in world.levels:
        if lv.is_global:
            for o in lv.objects:
                if o.class_name == PERSISTENCE_CLASS or o.prop(WS + "WorldName") is not None:
                    return o
    return None


def _objects(world, short_class):
    return [o for o in world.all_objects() if o.short_class == short_class]


def _tagged_array(raw):
    """TArray of tagged structs (u32 count + elements, each ending in 'None').
    -> [list of tagged props per element]. FormatError if anything is left over."""
    n = dw_spud._u32(raw, 0)
    pos = 4
    out = []
    for _ in range(n):
        props, pos = dw_spud.decode_tagged_props(raw, pos)
        out.append(props)
    if pos != len(raw):
        raise dw_spud.FormatError("tagged array has %d trailing bytes" % (len(raw) - pos))
    return out


def _tag(props, name):
    for t in props:
        if t["name"] == name:
            return t
    return None


def _inner_guid_tag(props, name):
    """The InnerGuid tag inside struct `name` (a DomCharacterGuid), or None."""
    t = _tag(props, name)
    if t is None or not isinstance(t["value"], list):
        return None
    inner = _tag(t["value"], "InnerGuid")
    if inner is None or inner["end"] - inner["start"] != 16:
        return None
    return inner


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------
def world_owner(world):
    """The four world-owner fields.

    -> {"fields": [(location, value or None)], "values": sorted distinct non-None values,
        "consistent": all four present and equal, "owner_id": that value or None}"""
    fields = []
    ci = world.custom_info()
    for k in OWNER_CINF:
        fields.append(("INFO/CINF " + k, _fstr(ci[k]) if k in ci else None))
    ps = persistence_object(world)
    for path in OWNER_SETTINGS:
        p = ps.prop(path) if ps is not None else None
        fields.append((path, p.value if p is not None and isinstance(p.value, str) else None))
    vals = sorted({v for _k, v in fields if v is not None})
    consistent = len(vals) == 1 and all(v is not None for _k, v in fields)
    return {"fields": fields, "values": vals, "consistent": consistent,
            "owner_id": vals[0] if consistent else None}


def session_info(world):
    """{"privacy": int|None, "has_password": bool|None, "crossplay": int|None} from INFO/CINF."""
    ci = world.custom_info()
    pw = _fstr(ci["SessionPasswd"]) if "SessionPasswd" in ci else None
    return {"privacy": _u(ci.get("SessionPrivacy"), "<I"),
            "has_password": None if pw is None else bool(pw),
            "crossplay": _u(ci.get("CrossplayEnabled"), "<I")}


def world_identity(world):
    """{"guid", "cinf_guid", "name", "slot_name"} (None where missing)."""
    ps = persistence_object(world)
    ci = world.custom_info()

    def sv(path):
        p = ps.prop(path) if ps is not None else None
        return p.value if p is not None else None
    parts = [ci.get("GUID_" + c) for c in "ABCD"]
    cinf_guid = dw_spud._guid_str(b"".join(parts)) if all(x is not None and len(x) == 4 for x in parts) else None
    return {"guid": sv(WS + "WorldSaveGuid"), "cinf_guid": cinf_guid,
            "name": sv(WS + "WorldName"), "slot_name": sv(WS + "WorldSlotName")}


def known_characters(world):
    """Characters the world has seen (BP_GameState DisplayNameComponent/OriginalCharacterNames):
    [{"guid", "name", "account"}], first entry per GUID kept. [] if the record is missing."""
    out, seen = [], set()
    for o in _objects(world, GAME_STATE_SHORT):
        p = o.prop("DisplayNameComponent/OriginalCharacterNames")
        if p is None or p.type != 64:
            continue
        for props in _tagged_array(p.raw):
            inner = _inner_guid_tag(props, "CharacterGuid")
            if inner is None:
                continue
            g = inner["value"]
            if g in seen:
                continue
            seen.add(g)
            acct, name = _tag(props, "AccountGuidSaveStr"), _tag(props, "CharacterName")
            out.append({"guid": g, "name": name["value"] if name else None,
                        "account": acct["value"] if acct else None})
    return out


def _bed_claims(world):
    """[(registry object, element index, guid, account, name)] from GameplayObjectRegistry.Beds."""
    out = []
    for o in _objects(world, REGISTRY_SHORT):
        p = o.prop("Beds")
        if p is None or p.type != 64:
            continue
        for i, props in enumerate(_tagged_array(p.raw)):
            inner = _inner_guid_tag(props, "ClaimingCharacterGuid")
            acct, name = _tag(props, "ClaimingAccountGuidStr"), _tag(props, "ClaimingCharName")
            out.append((o, i, inner["value"] if inner else None,
                        acct["value"] if acct else None, name["value"] if name else None))
    return out


def owned_objects(world):
    """Every ownership record found: [{"kind", "key", "class", "guid", "account", "private"}].

    kind: "container" (OwnershipComponent), "personal chest", "bed claim"."""
    out = []
    for o in world.all_objects():
        for p in o.properties():
            if p.path.endswith(OWNING_GUID_SUFFIX) and p.type == 23:
                base = p.path[:-len(OWNING_GUID_SUFFIX)]
                acct = o.prop(base + OWNING_PLAYER_SUFFIX)
                priv = o.prop(base + "bIsPrivatelyOwned")
                out.append({"kind": "container", "key": o.key, "class": o.short_class, "guid": p.value,
                            "account": acct.value if acct is not None else None,
                            "private": priv.value if priv is not None else None})
        pg = o.prop(PERSONAL_GUID)
        if pg is not None and pg.type == 23:
            pa = o.prop(PERSONAL_ACCOUNT)
            out.append({"kind": "personal chest", "key": o.key, "class": o.short_class, "guid": pg.value,
                        "account": pa.value if pa is not None else None, "private": None})
    for o, i, g, acct, _name in _bed_claims(world):
        out.append({"kind": "bed claim", "key": "%s#%d" % (o.key, i), "class": "Beds", "guid": g,
                    "account": acct, "private": None})
    return out


def ownership_summary(world):
    """Everything the GUI shows: owner fields, session, identity, characters with counts."""
    chars = {c["guid"]: dict(c, containers=0, personal=0, beds=0) for c in known_characters(world)}
    kinds = {"container": "containers", "personal chest": "personal", "bed claim": "beds"}
    for r in owned_objects(world):
        g = r["guid"]
        if g is None or g == ZERO_GUID:
            continue
        if g not in chars:
            chars[g] = {"guid": g, "name": None, "account": r["account"], "containers": 0,
                        "personal": 0, "beds": 0}
        chars[g][kinds[r["kind"]]] += 1
    return {"owner": world_owner(world), "session": session_info(world),
            "identity": world_identity(world), "characters": list(chars.values())}


# --------------------------------------------------------------------------
# Difficulty mode (READ-ONLY; see docs/research/world_ownership.md)
# --------------------------------------------------------------------------
def difficulty_info(world):
    """Read-only view of the difficulty fields and their consistency.

    -> {"survival_difficulty", "cinf_survival_difficulty", "hardcore", "cinf_hardcore",
        "custom_settings": [(tag, int, float)] or None, "custom_error": str or None,
        "keys_to_remove": int or None, "cinf_custom": {key: int}, "issues": [str]}

    Which SurvivalDifficulty value means Standard or Custom is NOT confirmed, so no label is
    given. "issues" lists structural inconsistencies, e.g. the signature of an older tool's
    2-byte mode flip (a non-zero first u32 in CustomDifficultySettings)."""
    ps = persistence_object(world)
    ci = world.custom_info()

    def sv(path):
        p = ps.prop(path) if ps is not None else None
        return p
    out = {"survival_difficulty": None, "cinf_survival_difficulty": _u(ci.get("SurvivalDifficulty"), "<I"),
           "hardcore": None, "cinf_hardcore": _u(ci.get("HardcoreState"), "<I"),
           "custom_settings": None, "custom_error": None, "keys_to_remove": None,
           "cinf_custom": {}, "issues": []}
    issues = out["issues"]
    p = sv(WS + "SurvivalDifficulty")
    if p is not None:
        out["survival_difficulty"] = p.value
    p = sv(WS + "HardcoreState")
    if p is not None:
        out["hardcore"] = p.value
    for k, v in ci.items():
        if k.startswith("Difficulty."):
            out["cinf_custom"][k] = _u(v, "<i")
    rec = sv(WS + "CustomDifficultySettings")
    if rec is None:
        issues.append("WorldSaveSettings has no CustomDifficultySettings record")
    else:
        raw = rec.raw
        out["keys_to_remove"] = _u(raw[:4], "<I") if len(raw) >= 4 else None
        try:
            _prefix, ents = dw_spud.decode_tag_map(raw)
            out["custom_settings"] = [(e["tag"], e["int"], e["float"]) for e in ents]
        except dw_spud.FormatError as e:
            out["custom_error"] = str(e)
            if out["keys_to_remove"]:
                issues.append("CustomDifficultySettings starts with %d (a map's keys-to-remove count; 0 in "
                              "every game-written world seen). This is the signature of the old 2-byte "
                              "Standard/Custom flip, which is known to break ownership." % out["keys_to_remove"])
            else:
                issues.append("CustomDifficultySettings could not be decoded: %s" % e)
    sd, csd = out["survival_difficulty"], out["cinf_survival_difficulty"]
    if sd is not None and csd is not None and sd != csd:
        issues.append("SurvivalDifficulty differs: WorldSaveSettings %s, INFO/CINF %s" % (sd, csd))
    hc, chc = out["hardcore"], out["cinf_hardcore"]
    if hc is not None and chc is not None and hc != chc:
        issues.append("HardcoreState differs: WorldSaveSettings %s, INFO/CINF %s" % (hc, chc))
    if out["custom_settings"] is not None:
        rec_tags = {t: i for t, i, _f in out["custom_settings"]}
        if set(rec_tags) != set(out["cinf_custom"]):
            issues.append("custom difficulty keys differ between WorldSaveSettings (%d) and INFO/CINF (%d)"
                          % (len(rec_tags), len(out["cinf_custom"])))
        else:
            diff = [t for t in rec_tags if rec_tags[t] != out["cinf_custom"][t]]
            if diff:
                issues.append("custom difficulty values differ between WorldSaveSettings and INFO/CINF: %s"
                              % ", ".join(sorted(diff)))
    return out


# --------------------------------------------------------------------------
# Server-to-local copy
# --------------------------------------------------------------------------
def find_account(char_guid, worlds):
    """Account string ("RedpointEOS:...") recorded for char_guid in any of `worlds`
    (WorldFile objects), else None."""
    g = normalize_guid(char_guid)
    for w in worlds:
        try:
            chars = known_characters(w)
        except dw_spud.FormatError:
            continue
        for c in chars:
            if c["guid"] == g and c["account"]:
                return c["account"]
    return None


def suggest_player_ids(worlds):
    """Distinct world-owner IDs of the given (local) worlds, most common first."""
    counts = {}
    for w in worlds:
        try:
            oid = world_owner(w)["owner_id"]
        except Exception:
            continue
        if oid:
            counts[oid] = counts.get(oid, 0) + 1
    return sorted(counts, key=lambda k: (-counts[k], k))


def slot_name_for(path):
    """World slot name for a .sav path: the file name without .sav."""
    base = os.path.basename(path)
    return base[:-4] if base.lower().endswith(".sav") else base


def check_slot_name(name):
    name = (name or "").strip()
    if not name or any(c in _BAD_NAME_CHARS or ord(c) < 32 for c in name) or name.endswith("."):
        raise ValueError("%r is not a usable world file name" % name)
    return name


def _set_str(world, obj, path, value, report, what):
    p = obj.prop(path)
    if p is None:
        return False
    if world.set_raw_property(obj, path, dw_spud.encode_fstring(value)):
        report.append(what)
        return True
    return False


def _set_cinf(world, key, raw, report, what):
    if key not in world.custom_info():
        return False
    if world.set_custom_info(key, raw):
        report.append(what)
        return True
    return False


def _patch_tag_value(raw, tag, new_value):
    """raw with one tagged property's value replaced (its size field rewritten)."""
    if tag["flags"] & 0x03:
        raise dw_spud.FormatError("tag %r has an array index/GUID; not patched" % tag["name"])
    size_pos = tag["start"] - 5
    return (raw[:size_pos] + struct.pack("<I", len(new_value)) + raw[size_pos + 4:tag["start"]] +
            new_value + raw[tag["end"]:])


def _transfer_beds(world, src, tgt, tgt_account, tgt_name, report, skipped):
    claims = _bed_claims(world)
    if any(g == tgt for _o, _i, g, _a, _n in claims):
        n = sum(1 for _o, _i, g, _a, _n in claims if g == src)
        if n:
            skipped.append("%d bed claim(s) of the previous owner: the chosen character already claims a bed"
                           % n)
        return
    for o in {id(c[0]): c[0] for c in claims}.values():
        p = o.prop("Beds")
        raw = bytes(p.raw)
        patched = 0
        # Re-decode after each patch so positions always match the current bytes.
        while True:
            hit = None
            for props in _tagged_array(raw):
                inner = _inner_guid_tag(props, "ClaimingCharacterGuid")
                if inner is not None and inner["value"] == src:
                    hit = (props, inner)
                    break
            if hit is None:
                break
            props, inner = hit
            edits = [(inner, guid_bytes(tgt))]
            acct = _tag(props, "ClaimingAccountGuidStr")
            if acct is not None and acct["value"]:
                edits.append((acct, dw_spud.encode_fstring(tgt_account)))
            name = _tag(props, "ClaimingCharName")
            if name is not None and name["value"]:
                edits.append((name, dw_spud.encode_fstring(tgt_name)))
            for t, val in sorted(edits, key=lambda e: -e[0]["start"]):   # back to front
                if t is inner:
                    raw = raw[:t["start"]] + val + raw[t["end"]:]
                else:
                    raw = _patch_tag_value(raw, t, val)
            patched += 1
        if patched:
            _tagged_array(raw)   # must still decode exactly
            world.set_raw_property(o, "Beds", raw)
            report.append("%d bed claim(s) moved to the chosen character" % patched)


def apply_local(world, player_id, char_guid, char_name="", previous_owner=None, account=None,
                world_name=None, slot_name=None, world_guid=None, clear_password=True,
                local_privacy=True):
    """Make `world` (in memory) a local world owned by player_id / character char_guid.

    * The four world-owner fields are set to player_id.
    * The world gets world_guid (default: a fresh random GUID) in WorldSaveSettings and
      INFO/CINF GUID_A..D, so it can sit next to the original; world_name / slot_name rename it.
    * INFO/CINF SessionPrivacy -> 0 (local_privacy) and SessionPasswd -> "" (clear_password).
    * If previous_owner (a character GUID) is given and differs from char_guid, the objects it
      owns move to char_guid: container OwningCharacterGuid (and OwningPlayerId when it holds
      the previous owner's account), personal chests and bed claims. Personal chests / bed
      claims are skipped if the chosen character already has one. `account` (the chosen
      character's account string) is needed when an account field has to be rewritten.
    Visitor records (display names, saved positions, cached characters, dropped items) are
    never changed. Returns {"changes": [...], "skipped": [...], "notes": [...]}.
    """
    player_id = (player_id or "").strip()
    if not player_id:
        raise ValueError("a player ID is required")
    tgt = normalize_guid(char_guid)
    if tgt == ZERO_GUID:
        raise ValueError("the character GUID is empty")
    src = normalize_guid(previous_owner) if previous_owner else None
    ps = persistence_object(world)
    if ps is None:
        raise LookupError("this world has no WorldSaveSettings (PersistenceSubsystem)")
    changes, skipped, notes = [], [], []

    # ---- world owner
    for path in OWNER_SETTINGS:
        _set_str(world, ps, path, player_id, changes, "%s -> %s" % (path, player_id))
    for k in OWNER_CINF:
        _set_cinf(world, k, dw_spud.encode_fstring(player_id), changes, "INFO/CINF %s -> %s" % (k, player_id))

    # ---- identity of the new world
    g = normalize_guid(world_guid) if world_guid else new_guid()
    gb = guid_bytes(g)
    if world.set_raw_property(ps, WS + "WorldSaveGuid", gb):
        changes.append("World GUID -> %s" % g)
    for i, c in enumerate("ABCD"):
        _set_cinf(world, "GUID_" + c, gb[4 * i:4 * i + 4], [], "")
    if world_name:
        _set_str(world, ps, WS + "WorldName", world_name, changes, "World name -> %s" % world_name)
        _set_cinf(world, "WorldName", dw_spud.encode_fstring(world_name), [], "")
    if slot_name:
        _set_str(world, ps, WS + "WorldSlotName", check_slot_name(slot_name), changes,
                 "World slot name -> %s" % slot_name)

    # ---- session
    if local_privacy:
        _set_cinf(world, "SessionPrivacy", struct.pack("<I", LOCAL_SESSION_PRIVACY), changes,
                  "INFO/CINF SessionPrivacy -> %d" % LOCAL_SESSION_PRIVACY)
    if clear_password:
        _set_cinf(world, "SessionPasswd", dw_spud.encode_fstring(""), changes, "Session password cleared")

    # ---- objects of the previous owner
    if src and src != tgt:
        src_account = find_account(src, [world])
        recs = owned_objects(world)
        needs_account = [r for r in recs if r["guid"] == src and
                         (r["kind"] != "container" or (r["account"] and r["account"] == src_account))]
        if needs_account and not account:
            raise ValueError("the chosen character's account string is needed to move %d object(s); it was "
                             "not found in any local world" % len(needs_account))
        moved = 0
        for o in world.all_objects():
            for p in o.properties():
                if p.path.endswith(OWNING_GUID_SUFFIX) and p.type == 23 and p.value == src:
                    world.set_raw_property(o, p.path, guid_bytes(tgt))
                    moved += 1
                    acct = o.prop(p.path[:-len(OWNING_GUID_SUFFIX)] + OWNING_PLAYER_SUFFIX)
                    if acct is not None and acct.value and acct.value == src_account:
                        world.set_raw_property(o, acct.path, dw_spud.encode_fstring(account))
        if moved:
            changes.append("%d container(s) moved to the chosen character" % moved)
        personal = [r for r in recs if r["kind"] == "personal chest"]
        mine = [r for r in personal if r["guid"] == tgt]
        theirs = [r for r in personal if r["guid"] == src]
        if theirs and mine:
            skipped.append("%d personal chest(s) of the previous owner: the chosen character already has one"
                           % len(theirs))
        elif theirs:
            for r in theirs:
                o = world.object_by_key(r["key"])
                world.set_raw_property(o, PERSONAL_GUID, guid_bytes(tgt))
                if o.prop(PERSONAL_ACCOUNT) is not None:
                    world.set_raw_property(o, PERSONAL_ACCOUNT, dw_spud.encode_fstring(account))
                if o.prop(PERSONAL_NAME) is not None and char_name:
                    world.set_raw_property(o, PERSONAL_NAME, dw_spud.encode_fstring(char_name))
            changes.append("%d personal chest(s) moved to the chosen character" % len(theirs))
        _transfer_beds(world, src, tgt, account, char_name, changes, skipped)
        if not (moved or theirs):
            notes.append("The previous owner owned no containers or personal chests.")
    notes.append("Not changed: the list of characters who visited, saved positions, cached guest "
                 "characters, dropped items and chest-name history.")
    if any(c["guid"] == tgt for c in _safe_cached(world)):
        notes.append("The chosen character is also cached in this world as a guest; that copy is left "
                     "as it is.")
    return {"changes": changes, "skipped": skipped, "notes": notes, "world_guid": g}


def _safe_cached(world):
    try:
        return world.cached_characters()
    except dw_spud.FormatError:
        return []


def make_local_copy(src_path, dest_path, player_id, char_guid, char_name="", previous_owner=None,
                    account=None, world_name=None, clear_password=True, force=False):
    """Read src_path, apply_local() in memory, write a NEW file dest_path (refuses if it exists).
    The slot name is dest_path's file name. Returns apply_local's report plus "path"."""
    if os.path.exists(dest_path):
        raise FileExistsError("%s already exists; pick a new file name." % dest_path)
    if os.path.normcase(os.path.abspath(src_path)) == os.path.normcase(os.path.abspath(dest_path)):
        raise ValueError("the copy must be a different file")
    with open(src_path, "rb") as f:
        data = f.read()
    w = dw_spud.WorldFile.from_bytes(data)
    rep = apply_local(w, player_id, char_guid, char_name=char_name, previous_owner=previous_owner,
                      account=account, world_name=world_name, slot_name=slot_name_for(dest_path),
                      clear_password=clear_password)
    res = w.save_as(dest_path, force=force)
    rep["path"] = res["path"]
    rep["size"] = res["size"]
    return rep
