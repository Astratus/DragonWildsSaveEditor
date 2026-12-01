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

import ntpath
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
def world_brief(world):
    """Small, cacheable summary of a world for find_account / suggest_player_ids:
    {"owner_id": str or None, "characters": known_characters(world)}."""
    return {"owner_id": world_owner(world)["owner_id"], "characters": known_characters(world)}


def _brief(w):
    """w is a WorldFile or an existing world_brief dict; None if it can't be decoded."""
    if isinstance(w, dict):
        return w
    try:
        return world_brief(w)
    except (ValueError, LookupError, struct.error):   # FormatError is a ValueError
        return None


def find_account(char_guid, worlds):
    """Account string ("RedpointEOS:...") recorded for char_guid in any of `worlds`
    (WorldFile objects or world_brief dicts), else None."""
    g = normalize_guid(char_guid)
    for w in worlds:
        b = _brief(w)
        for c in (b or {}).get("characters", ()):
            if c["guid"] == g and c["account"]:
                return c["account"]
    return None


def suggest_player_ids(worlds):
    """Distinct world-owner IDs of the given (local) worlds (WorldFile objects or world_brief
    dicts), most common first."""
    counts = {}
    for w in worlds:
        b = _brief(w)
        oid = b.get("owner_id") if b else None
        if oid:
            counts[oid] = counts.get(oid, 0) + 1
    return sorted(counts, key=lambda k: (-counts[k], k))


def slot_name_for(path):
    """World slot name for a .sav path: the file name without .sav."""
    # ntpath splits on both "\\" and "/", so a Windows path gives the same name on Linux.
    base = ntpath.basename(path)
    return base[:-4] if base.lower().endswith(".sav") else base


_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} | \
    {"LPT%d" % i for i in range(1, 10)}


def check_slot_name(name):
    """A usable world file stem: strips spaces and a typed ".sav", rejects characters Windows
    does not allow, a trailing dot and reserved device names (CON, NUL, COM1, ...)."""
    name = (name or "").strip()
    if name.lower().endswith(".sav"):
        name = name[:-4].rstrip()
    if (not name or any(c in _BAD_NAME_CHARS or ord(c) < 32 for c in name) or name.endswith(".")
            or name.split(".")[0].strip().upper() in _RESERVED_NAMES):
        raise ValueError("%r is not a usable world file name" % name)
    return name


def _patch_tag_value(raw, tag, new_value):
    """raw with one tagged property's value replaced (its size field rewritten)."""
    if tag["flags"] & 0x03:
        raise dw_spud.FormatError("tag %r has an array index/GUID; not patched" % tag["name"])
    size_pos = tag["start"] - 5
    return (raw[:size_pos] + struct.pack("<I", len(new_value)) + raw[size_pos + 4:tag["start"]] +
            new_value + raw[tag["end"]:])


def _patch_bed_claim(raw, index, tgt, tgt_account, tgt_name):
    """Beds record bytes with element `index` claimed by tgt. Non-empty account/name fields
    get the new values."""
    props = _tagged_array(raw)[index]
    inner = _inner_guid_tag(props, "ClaimingCharacterGuid")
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
    _tagged_array(raw)   # must still decode exactly
    return raw


def plan_transfer(world, src, tgt):
    """What moving previous owner `src`'s objects to character `tgt` would write (nothing is
    changed). One personal chest and one bed claim per character are enforced: they move only
    when src has exactly one and tgt has none; otherwise they are skipped, and a skipped
    personal chest is skipped whole (its OwnershipComponent too).

    -> {"containers": [(obj, guid_path, account_path or None)], "personal": [obj],
        "beds": [(registry obj, element index, has_account, has_name)], "skipped": [str],
        "needs_account": int, "needs_name": int}  (needs_* count fields that will be written)"""
    src, tgt = normalize_guid(src), normalize_guid(tgt)
    plan = {"containers": [], "personal": [], "beds": [], "skipped": [], "needs_account": 0, "needs_name": 0}
    personal_theirs, personal_mine = [], 0
    for o in world.all_objects():
        pg = o.prop(PERSONAL_GUID)
        if pg is not None and pg.type == 23:
            if pg.value == src:
                personal_theirs.append(o)
            elif pg.value == tgt:
                personal_mine += 1
    skip_keys = set()
    if personal_theirs:
        if personal_mine or len(personal_theirs) > 1:
            why = ("the chosen character already has one" if personal_mine else
                   "the previous owner has %d and a character can only take one" % len(personal_theirs))
            plan["skipped"].append("%d personal chest(s) of the previous owner: %s" % (len(personal_theirs), why))
            skip_keys = {o.key for o in personal_theirs}
        else:
            o = personal_theirs[0]
            plan["personal"].append(o)
            pa, pn = o.prop(PERSONAL_ACCOUNT), o.prop(PERSONAL_NAME)
            if pa is not None and pa.value:
                plan["needs_account"] += 1
            if pn is not None and pn.value:
                plan["needs_name"] += 1
    for o in world.all_objects():
        if o.key in skip_keys:
            continue
        for p in o.properties():
            if p.path.endswith(OWNING_GUID_SUFFIX) and p.type == 23 and p.value == src:
                acct = o.prop(p.path[:-len(OWNING_GUID_SUFFIX)] + OWNING_PLAYER_SUFFIX)
                acct_path = acct.path if acct is not None and acct.value else None
                if acct_path:
                    plan["needs_account"] += 1
                plan["containers"].append((o, p.path, acct_path))
    claims = _bed_claims(world)
    theirs = [c for c in claims if c[2] == src]
    mine = [c for c in claims if c[2] == tgt]
    if theirs:
        if mine or len(theirs) > 1:
            why = ("the chosen character already claims a bed" if mine else
                   "the previous owner has %d and a character can only take one" % len(theirs))
            plan["skipped"].append("%d bed claim(s) of the previous owner: %s" % (len(theirs), why))
        else:
            o, i, _g, acct, name = theirs[0]
            plan["beds"].append((o, i, bool(acct), bool(name)))
            plan["needs_account"] += bool(acct)
            plan["needs_name"] += bool(name)
    return plan


def _missing_fields(world, ps, world_name, slot_name):
    """Fields apply_local must write that this world lacks."""
    need = list(OWNER_SETTINGS) + [WS + "WorldSaveGuid"]
    if world_name:
        need.append(WS + "WorldName")
    if slot_name:
        need.append(WS + "WorldSlotName")
    missing = [p for p in need if ps.prop(p) is None]
    keys = list(OWNER_CINF) + ["GUID_" + c for c in "ABCD"] + (["WorldName"] if world_name else [])
    ci = world.custom_info()
    missing += ["INFO/CINF " + k for k in keys if k not in ci]
    return missing


def apply_local(world, player_id, char_guid, char_name="", previous_owner=None, account=None,
                world_name=None, slot_name=None, world_guid=None, clear_password=True,
                local_privacy=True):
    """Make `world` (in memory) a local world owned by player_id / character char_guid.

    * The four world-owner fields are set to player_id.
    * The world gets world_guid (default: a fresh random GUID) in WorldSaveSettings and
      INFO/CINF GUID_A..D, so it can sit next to the original; world_name / slot_name rename it.
    * INFO/CINF SessionPrivacy -> 0 (local_privacy) and SessionPasswd -> "" (clear_password).
    * If previous_owner (a character GUID) is given and differs from char_guid, its objects move
      to char_guid as planned by plan_transfer(): containers (OwningCharacterGuid and any
      non-empty OwningPlayerId), one personal chest and one bed claim. `account` (the chosen
      character's account string) and char_name are required when such a field is written.
    Everything is checked BEFORE anything is changed: a missing expected field (owner fields,
    world GUID, CINF GUID_A..D / WorldName) or a missing account/name raises ValueError. At
    the end the owner fields must agree and both world GUID copies must match.
    Visitor records (display names, saved positions, cached characters, dropped items) are
    never changed. Returns {"changes", "skipped", "notes", "difficulty_issues", "world_guid"}.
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
    if slot_name:
        slot_name = check_slot_name(slot_name)
    missing = _missing_fields(world, ps, world_name, slot_name)
    if missing:
        raise ValueError("this world lacks fields the copy must write, so it is not converted: %s"
                         % ", ".join(missing))
    plan = plan_transfer(world, src, tgt) if src and src != tgt else None
    if plan is not None:
        if plan["needs_account"] and not account:
            raise ValueError("%d field(s) of the previous owner's objects hold an account string, and the "
                             "chosen character's account string was not found in any local world; nothing "
                             "was converted (play the world with that character once, or leave the "
                             "objects with their owner)" % plan["needs_account"])
        if plan["needs_name"] and not (char_name or "").strip():
            raise ValueError("the chosen character's name is needed for %d field(s)" % plan["needs_name"])
    changes, skipped, notes = [], [], []
    ci = world.custom_info()

    # ---- world owner
    for path in OWNER_SETTINGS:
        if world.set_raw_property(ps, path, dw_spud.encode_fstring(player_id)):
            changes.append("%s -> %s" % (path, player_id))
    for k in OWNER_CINF:
        if world.set_custom_info(k, dw_spud.encode_fstring(player_id)):
            changes.append("INFO/CINF %s -> %s" % (k, player_id))

    # ---- identity of the new world
    g = normalize_guid(world_guid) if world_guid else new_guid()
    gb = guid_bytes(g)
    world.set_raw_property(ps, WS + "WorldSaveGuid", gb)
    for i, c in enumerate("ABCD"):
        world.set_custom_info("GUID_" + c, gb[4 * i:4 * i + 4])
    changes.append("World GUID -> %s" % g)
    if world_name:
        world.set_raw_property(ps, WS + "WorldName", dw_spud.encode_fstring(world_name))
        world.set_custom_info("WorldName", dw_spud.encode_fstring(world_name))
        changes.append("World name -> %s" % world_name)
    if slot_name and world.set_raw_property(ps, WS + "WorldSlotName", dw_spud.encode_fstring(slot_name)):
        changes.append("World slot name -> %s" % slot_name)

    # ---- session (CINF only; a world without these keys is left as it is and noted)
    if local_privacy:
        if "SessionPrivacy" in ci:
            if world.set_custom_info("SessionPrivacy", struct.pack("<I", LOCAL_SESSION_PRIVACY)):
                changes.append("INFO/CINF SessionPrivacy -> %d" % LOCAL_SESSION_PRIVACY)
        else:
            notes.append("This world has no SessionPrivacy field; left as it is.")
    if clear_password:
        if "SessionPasswd" in ci:
            if world.set_custom_info("SessionPasswd", dw_spud.encode_fstring("")):
                changes.append("Session password cleared")
        else:
            notes.append("This world has no SessionPasswd field; left as it is.")

    # ---- objects of the previous owner
    if plan is not None:
        skipped.extend(plan["skipped"])
        for o, gpath, apath in plan["containers"]:
            world.set_raw_property(o, gpath, guid_bytes(tgt))
            if apath:
                world.set_raw_property(o, apath, dw_spud.encode_fstring(account))
        if plan["containers"]:
            changes.append("%d container(s) moved to the chosen character" % len(plan["containers"]))
        for o in plan["personal"]:
            world.set_raw_property(o, PERSONAL_GUID, guid_bytes(tgt))
            pa, pn = o.prop(PERSONAL_ACCOUNT), o.prop(PERSONAL_NAME)
            if pa is not None and pa.value:
                world.set_raw_property(o, PERSONAL_ACCOUNT, dw_spud.encode_fstring(account))
            if pn is not None and pn.value:
                world.set_raw_property(o, PERSONAL_NAME, dw_spud.encode_fstring(char_name.strip()))
        if plan["personal"]:
            changes.append("%d personal chest moved to the chosen character" % len(plan["personal"]))
        for o, i, _a, _n in plan["beds"]:
            raw = _patch_bed_claim(bytes(o.prop("Beds").raw), i, tgt, account, (char_name or "").strip())
            world.set_raw_property(o, "Beds", raw)
            changes.append("1 bed claim moved to the chosen character")
        if not (plan["containers"] or plan["personal"] or plan["beds"]):
            notes.append("Nothing of the previous owner was moved.")

    # ---- final consistency checks (raise rather than write a half-converted world)
    own = world_owner(world)
    if not own["consistent"] or own["owner_id"] != player_id:
        raise dw_spud.FormatError("the world-owner fields do not agree after the conversion: %s"
                                  % own["fields"])
    ident = world_identity(world)
    if ident["guid"] != g or ident["cinf_guid"] != g:
        raise dw_spud.FormatError("the two copies of the world GUID do not match after the conversion")

    issues = []
    try:
        issues = difficulty_info(world)["issues"]
    except (ValueError, LookupError):
        issues = ["the difficulty fields could not be read"]
    if issues:
        notes.append("WARNING: this world's difficulty fields look damaged (%s). The copy keeps them as "
                     "they are; chests and other owner-bound features may not work in it." % "; ".join(issues))
    notes.append("Not changed: the list of characters who visited, saved positions, cached guest "
                 "characters, dropped items and chest-name history.")
    if any(c["guid"] == tgt for c in _safe_cached(world)):
        notes.append("The chosen character is also cached in this world as a guest; that copy is left "
                     "as it is.")
    return {"changes": changes, "skipped": skipped, "notes": notes, "difficulty_issues": issues,
            "world_guid": g}


def _safe_cached(world):
    try:
        return world.cached_characters()
    except dw_spud.FormatError:
        return []


def make_local_copy(src_path, dest_path, player_id, char_guid, char_name="", previous_owner=None,
                    account=None, world_name=None, clear_password=True, force=False,
                    allow_unsupported=False):
    """Read src_path, apply_local() in memory, write a NEW file dest_path (refuses if it exists).
    The slot name is dest_path's file name. Like WorldFile.save(), refuses a world whose level
    data is newer than the editor knows unless allow_unsupported=True.
    Returns apply_local's report plus "path"."""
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
    res = w.save_as(dest_path, force=force, allow_unsupported=allow_unsupported)
    rep["path"] = res["path"]
    rep["size"] = res["size"]
    return rep
