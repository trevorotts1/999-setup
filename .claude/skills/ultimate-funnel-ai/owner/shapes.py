"""The frozen shapes this piece writes and reads, checked before anything is written.

Field names, patterns and enums are the accepted ones of F01's contracts (`common.json` and
`shapes.json`): `approval_request`, `approval`, `publish_gate` and `grant`, plus the small
fields they share. Nothing here adds, renames or relaxes a field.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

# ---- common.json --------------------------------------------------------------------------------
ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$")
# An id that may also name a file on every system and pass Skill 6's approval_ref rule.
FILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
TIME_RE = re.compile(
    r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z$")
LINE_RE = re.compile(r"^[^\r\n]{1,300}$")
PLAN_RE = re.compile(r"^[^\r\n]{1,2500}$")  # shapes.json approval_request: the whole words of what is approved
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
ACTION_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# shapes.json enums used here.
APPROVAL_KINDS = ("plan_build", "paid_asset_budget", "publish", "automation_write",
                  "traffic_routing", "paid_launch", "report_delivery")
OBJECT_KINDS = ("campaign", "offer", "audience_plan", "destination", "page", "code_block", "form",
                "field", "tag", "workflow", "ad_set", "creative", "picture", "quiz", "question",
                "report", "experiment", "decision", "approval", "release", "binding", "budget",
                "funnel", "contact_record", "job")
APPROVAL_STATUSES = ("pending", "approved", "changes_requested", "revoked", "superseded", "expired")
DECIDED_IN = ("chat", "command_center", "terminal", "app")

# The exact keys of the frozen shapes.
APPROVAL_REQUEST_KEYS = ("kind", "action", "object", "plan", "audience", "amount", "expires_at", "undo")
APPROVAL_KEYS = ("approval_id", "client_id", "location_id", "run_id", "request", "status",
                 "decided_by", "decided_at", "decided_in")
PUBLISH_GATE_KEYS = ("approval_ref", "store_folder")
GRANT_KEYS = ("grant_id", "approval_id", "client_id", "location_id", "kind", "actor", "action",
              "object", "amount", "expires_at", "recovery")

# actions.json covered_by: the larger action whose yes also covers this smaller step.
COVERED_BY = {
    "page.publish": ("page.restore",),
    "convert_flow.split_step": ("split.start", "split.finish"),
    "records.write": ("form.prerequisites",),
}

# The frozen secret rules (records.py): a secret never goes into a record.
SECRET_NAME = re.compile(
    r"(?i)^(token|(.*_)?(password|passwd|secret|api_?key|access_token|refresh_token|auth_token|"
    r"bearer_token|private_key|authorization|cookie))$")
SECRET_VALUE = re.compile(
    r"^\s*(?i:bearer)\s+\S|\b(sk|pk|rk)[-_][A-Za-z0-9_-]{20,}|\bpit-[0-9a-f]{8}-|"
    r"\bgh[opsur]_[A-Za-z0-9]{20,}|\bxox[abprs]-\S{8,}|\beyJ[\w-]{10,}\.[\w-]{10,}\.|-----BEGIN [A-Z ]*KEY")


class Refusal(Exception):
    """Something was refused and nothing was written. `code` is a Result failure_code."""
    code = "invalid_input"

    def __init__(self, message):
        super().__init__(str(message))


class NoClient(Refusal):
    """A read or a write that names no client."""
    code = "implicit_default_account"


class NotAuthorized(Refusal):
    """No owner's yes covers this action at this moment."""
    code = "not_authorized"


class SteppedAside(Exception):
    """Paired mode: Command Center holds approvals and the view, so this piece does nothing here."""

    def __init__(self, line):
        self.line = str(line)
        super().__init__(self.line)


def canonical(value):
    """One text for one value: sorted keys, no spaces, no NaN."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def names_client(client_id):
    """Every read and every write names its client: a blank one raises NoClient."""
    if not isinstance(client_id, str) or not client_id.strip():
        raise NoClient("no client is named")
    if not ID_RE.match(client_id):
        raise Refusal("client_id is not a valid id")
    return client_id


def _parseable_time(text):
    if not isinstance(text, str) or not TIME_RE.match(text):
        return False
    try:
        datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return True


def _secret_at(value, where=""):
    """The first secret-looking string in a value, by its place only (the value is never echoed)."""
    if isinstance(value, dict):
        for key, item in value.items():
            inside = f"{where}.{key}" if where else str(key)
            if SECRET_NAME.match(str(key)) and item is not None:
                return inside
            found = _secret_at(item, inside)
            if found:
                return found
    elif isinstance(value, list):
        for i, item in enumerate(value):
            found = _secret_at(item, f"{where}[{i}]")
            if found:
                return found
    elif isinstance(value, str) and SECRET_VALUE.search(value):
        return where or "value"
    return None


def _raise(shape, problems):
    if problems:
        raise Refusal(f"{shape}: " + "; ".join(problems))


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def check_object_ref(value, where="object"):
    """The frozen `object_ref` shape. Returns its problems (empty when valid)."""
    if not isinstance(value, dict):
        return [f"{where} must be an object"]
    why = []
    extra = sorted(set(value) - {"kind", "id", "revision"})
    if extra:
        why.append(f"{where} has fields it may not have: {', '.join(extra)}")
    if value.get("kind") not in OBJECT_KINDS:
        why.append(f"{where}.kind is not one of the object kinds")
    if not isinstance(value.get("id"), str) or not ID_RE.match(value["id"]):
        why.append(f"{where}.id is not a valid id")
    if "revision" in value and (not _is_int(value["revision"]) or value["revision"] < 1):
        why.append(f"{where}.revision must be a whole number of 1 or more")
    return why


def check_money(value, where="amount"):
    """The frozen `money` shape. Returns its problems (empty when valid)."""
    if not isinstance(value, dict):
        return [f"{where} must be an object of amount_minor and currency"]
    why = []
    extra = sorted(set(value) - {"amount_minor", "currency"})
    if extra:
        why.append(f"{where} has fields it may not have: {', '.join(extra)}")
    if not _is_int(value.get("amount_minor")) or value["amount_minor"] < 0:
        why.append(f"{where}.amount_minor must be a whole number of 0 or more")
    if not isinstance(value.get("currency"), str) or not CURRENCY_RE.match(value["currency"]):
        why.append(f"{where}.currency must be three capital letters")
    return why


def check_approval_request(value):
    """Check one `approval_request` shape. Raises Refusal; returns the value."""
    why = []
    if not isinstance(value, dict):
        _raise("approval_request", ["must be an object"])
    extra = sorted(set(value) - set(APPROVAL_REQUEST_KEYS))
    missing = [key for key in APPROVAL_REQUEST_KEYS if key not in value]
    if extra:
        why.append("has fields it may not have: " + ", ".join(extra))
    if missing:
        why.append("is missing: " + ", ".join(missing))
    if value.get("kind") not in APPROVAL_KINDS:
        why.append("kind is not one of the owner approval kinds")
    if not isinstance(value.get("action"), str) or not ACTION_RE.match(value["action"]):
        why.append("action is not an action name")
    why += check_object_ref(value.get("object"))
    if not isinstance(value.get("plan"), str) or not PLAN_RE.match(value["plan"]):
        why.append("plan must be one plain line of 1 to 2500 characters")
    for field in ("audience", "undo"):
        if not isinstance(value.get(field), str) or not LINE_RE.match(value[field]):
            why.append(f"{field} must be one plain line of 1 to 300 characters")
    if value.get("amount") is not None:
        why += check_money(value.get("amount"))
    if not _parseable_time(value.get("expires_at")):
        why.append("expires_at must be a UTC time written 2026-12-22T14:30:00Z")
    if not why:
        where = _secret_at(value)
        if where:
            why.append(f"a secret never goes into an approval record ({where} looks like one); name where it is kept")
    _raise("approval_request", why)
    return value


def _check_decider(value):
    if value is None:
        return []
    if not isinstance(value, dict) or set(value) != {"kind", "id"}:
        return ["decided_by must be null or an object of kind and id"]
    why = []
    if value.get("kind") != "owner":
        why.append("decided_by.kind must be owner")
    if not isinstance(value.get("id"), str) or not ID_RE.match(value["id"]):
        why.append("decided_by.id is not a valid id")
    return why


def check_approval(value):
    """Check one `approval` shape. Raises Refusal; returns the value."""
    why = []
    if not isinstance(value, dict):
        _raise("approval", ["must be an object"])
    extra = sorted(set(value) - set(APPROVAL_KEYS))
    missing = [key for key in APPROVAL_KEYS if key not in value]
    if extra:
        why.append("has fields it may not have: " + ", ".join(extra))
    if missing:
        why.append("is missing: " + ", ".join(missing))
    for field in ("approval_id", "client_id", "location_id", "run_id"):
        if not isinstance(value.get(field), str) or not ID_RE.match(value[field]):
            why.append(f"{field} is not a valid id")
    if "request" in value:
        if isinstance(value["request"], dict):
            try:
                check_approval_request(value["request"])
            except Refusal as exc:
                why.append(str(exc))
        else:
            why.append("request is not an approval_request")
    if value.get("status") not in APPROVAL_STATUSES:
        why.append("status is not one of the approval states")
    why += _check_decider(value.get("decided_by"))
    if value.get("decided_at") is not None and not _parseable_time(value["decided_at"]):
        why.append("decided_at must be null or a UTC time written 2026-12-22T14:30:00Z")
    if value.get("decided_in") not in (None, *DECIDED_IN):
        why.append("decided_in must be null or one of chat, command_center, terminal, app")
    if value.get("status") == "approved":
        if not isinstance(value.get("decided_by"), dict):
            why.append("an approved record names the owner who decided it")
        if not isinstance(value.get("decided_at"), str):
            why.append("an approved record carries the time it was decided")
    _raise("approval", why)
    return value


def check_publish_gate(value):
    """Check one `publish_gate` shape. Raises Refusal; returns the value."""
    why = []
    if not isinstance(value, dict):
        _raise("publish_gate", ["must be an object"])
    extra = sorted(set(value) - set(PUBLISH_GATE_KEYS))
    missing = [key for key in PUBLISH_GATE_KEYS if key not in value]
    if extra:
        why.append("has fields it may not have: " + ", ".join(extra))
    if missing:
        why.append("is missing: " + ", ".join(missing))
    if not isinstance(value.get("approval_ref"), str) or not ID_RE.match(value["approval_ref"]):
        why.append("approval_ref is not a valid id")
    if not isinstance(value.get("store_folder"), str) or not value["store_folder"]:
        why.append("store_folder must be a plain folder name")
    _raise("publish_gate", why)
    return value


def check_grant(value):
    """Check one `grant` shape. Raises Refusal; returns the value."""
    why = []
    if not isinstance(value, dict):
        _raise("grant", ["must be an object"])
    extra = sorted(set(value) - set(GRANT_KEYS))
    missing = [key for key in GRANT_KEYS if key not in value]
    if extra:
        why.append("has fields it may not have: " + ", ".join(extra))
    if missing:
        why.append("is missing: " + ", ".join(missing))
    for field in ("grant_id", "approval_id", "client_id", "location_id", "actor"):
        if not isinstance(value.get(field), str) or not ID_RE.match(value[field]):
            why.append(f"{field} is not a valid id")
    if value.get("kind") not in APPROVAL_KINDS:
        why.append("kind is not one of the owner approval kinds")
    if not isinstance(value.get("action"), str) or not ACTION_RE.match(value["action"]):
        why.append("action is not an action name")
    why += check_object_ref(value.get("object"))
    if value.get("amount") is not None:
        why += check_money(value.get("amount"))
    if not _parseable_time(value.get("expires_at")):
        why.append("expires_at must be a UTC time written 2026-12-22T14:30:00Z")
    if not isinstance(value.get("recovery"), str) or not LINE_RE.match(value["recovery"]):
        why.append("recovery must be one plain line")
    _raise("grant", why)
    return value


def approved_as(action):
    """The actions an owner's yes may name for this one to go ahead: itself, and any it is a step of."""
    return (action, *COVERED_BY.get(action, ()))
