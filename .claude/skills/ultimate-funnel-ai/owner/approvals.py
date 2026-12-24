"""N02: the person's own yes, for claude-nine by itself.

Standing alone there is no Command Center. The person at the keyboard is the owner, but a
model must never be able to give the yes for them. One exact question is stored as one pending
`approval` record (the frozen F01 shape, the same format F53's bridge reads). The yes is given
only by the person, at their own terminal; it is tied to that exact question, used once,
expires, and can be taken back. Nothing acts on a pending request. `read` answers F03's own
check at the moment of action, and `copy_for_publish_gate` copies a decided yes into the store
format Skill 6's publish gate reads; the bridge only ever copies a decided yes.

Files under the install's own data folder (see local.data_dir):
  approvals/<approval_id>.json       the frozen `approval` shape
  approvals/meta/<approval_id>.json  the exact-question fingerprint and local facts
  approvals/decide/<approval_id>     written once when the person answers
  approvals/used/<approval_id>       written once when the yes is used
  publish-approvals/<approval_ref>.json  the copy Skill 6's publish gate reads
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import shlex
import sys
from pathlib import Path

from owner import local, shapes


class RealTerminal:
    """The person's own terminal: input must be a terminal, never a pipe or a tool call."""

    def __init__(self, stream_in=None, stream_out=None):
        self.inp = stream_in if stream_in is not None else sys.stdin
        self.out = stream_out if stream_out is not None else sys.stdout

    @property
    def is_tty(self):
        try:
            return bool(self.inp.isatty())
        except Exception:
            return False

    def answer(self, question):
        self.out.write(question)
        self.out.flush()
        return self.inp.readline()


def _file_id(value):
    return isinstance(value, str) and bool(shapes.FILE_ID_RE.match(value))


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fingerprint(approval):
    """The exact question, as one digest: every field of the request and whose question it is."""
    body = {key: approval[key] for key in ("approval_id", "client_id", "location_id", "run_id", "request")}
    return _sha256(shapes.canonical(body))


def _request_digest(client_id, location_id, run_id, request):
    return _sha256(shapes.canonical({
        "client_id": client_id, "location_id": location_id, "run_id": run_id, "request": request}))


def money_text(amount):
    if amount is None:
        return "No money is spent."
    return f"{amount['currency']} {amount['amount_minor'] / 100:.2f}"


def object_text(obj):
    text = f"{obj['kind']} {obj['id']}"
    if "revision" in obj:
        text += f" (revision {obj['revision']})"
    return text


def question_lines(client_id, location_id, run_id, request):
    """The one exact question, in plain words: what, which object, which location, how much, until when."""
    lines = [
        f"What will happen: {request['plan']}",
        f"Action: {request['action']}",
        f"Object: {object_text(request['object'])}",
        f"Convert & Flow location: {location_id} (campaign {run_id}, client {client_id})",
        f"Audience: {request['audience']}",
        f"Money: {money_text(request['amount'])}",
        f"The yes holds until: {request['expires_at']}",
        f"If this goes wrong: {request['undo']}",
    ]
    # A character nobody can see could hide or change words on the terminal, so it is written out as its code.
    return ["".join(c if c.isprintable() else f"\\u{ord(c):04x}" for c in line) for line in lines]


def terminal_command(approval_id, fingerprint, data_dir=None):
    """The one line the skill prints for the person to paste into a separate Terminal window."""
    cli = Path(__file__).resolve().with_name("cli.py")
    python = sys.executable or "python3"
    parts = [python, str(cli), "yes", "--approval-id", approval_id, "--expect", fingerprint]
    if data_dir:
        parts += ["--data-dir", str(data_dir)]
    return " ".join(shlex.quote(part) for part in parts)


class OwnerApprovals:
    """The local approvals object for claude-nine by itself (the frozen Approvals interface)."""

    module = "approvals"

    def __init__(self, data_dir=None, *, now=local.utcnow, owner_id=None, terminal=None):
        self._explicit_dir = str(data_dir) if data_dir else None
        self.folder = local.data_dir(data_dir)
        self.now = now
        self.owner_id = owner_id or local.owner_id()
        self.terminal = terminal

    # ---- where things are -------------------------------------------------------------------------
    @property
    def approvals_dir(self):
        return self.folder / "approvals"

    @property
    def meta_dir(self):
        return self.approvals_dir / "meta"

    @property
    def decide_dir(self):
        return self.approvals_dir / "decide"

    @property
    def used_dir(self):
        return self.approvals_dir / "used"

    @property
    def publish_dir(self):
        return self.folder / "publish-approvals"

    def _approval_path(self, approval_id):
        return self.approvals_dir / f"{approval_id}.json"

    def _meta_path(self, approval_id):
        return self.meta_dir / f"{approval_id}.json"

    def _at(self):
        return local.time_text(self.now())

    def _step_aside(self):
        settings = local.paired(self._explicit_dir)
        if settings is not None:
            raise shapes.SteppedAside(local.stepped_aside_line(settings))

    # ---- one yes, stored --------------------------------------------------------------------------
    def _load(self, approval_id, client_id=None):
        """(approval, meta) when this client's record exists and is intact; (None, None) when absent."""
        if not _file_id(approval_id):
            return None, None
        path = self._approval_path(approval_id)
        if not path.is_file():
            return None, None
        approval = local.read_json(path)
        if approval is None:
            raise shapes.Refusal(f"stored approval {approval_id} is not readable JSON")
        try:
            shapes.check_approval(approval)
        except shapes.Refusal as exc:
            raise shapes.Refusal(f"stored approval {approval_id} is not valid: {exc}") from None
        if approval["approval_id"] != approval_id:
            raise shapes.Refusal("the stored approval answers to another id")
        if client_id is not None and approval["client_id"] != client_id:
            return None, None
        meta = local.read_json(self._meta_path(approval_id))
        if not isinstance(meta, dict):
            raise shapes.Refusal("the stored approval has no question record beside it; ask again")
        if meta.get("fingerprint") != _fingerprint(approval):
            raise shapes.Refusal(
                "the action has changed since it was asked; nothing was written. Ask again for a fresh line.")
        return approval, meta

    def _effective(self, approval):
        """The approval as it stands now: revoked, expired and already-used are never approved."""
        out = copy.deepcopy(approval)
        if out["status"] == "approved":
            # A yes with no record of the person's answer is not a yes.
            marker = local.read_json(self.decide_dir / out["approval_id"])
            if not isinstance(marker, dict) or marker.get("decided_at") != out["decided_at"]:
                out.update(status="pending", decided_by=None, decided_at=None, decided_in=None)
        status = out["status"]
        expired = out["request"]["expires_at"] <= self._at()
        if status == "approved":
            if expired:
                out["status"] = "expired"
            elif (self.used_dir / out["approval_id"]).exists():
                out["status"] = "superseded"
        elif status == "pending" and expired:
            out["status"] = "expired"
        shapes.check_approval(out)
        return out

    def _write(self, approval, meta):
        approval = shapes.check_approval(approval)
        local.atomic_write_json(self._meta_path(approval["approval_id"]), meta)
        local.atomic_write_json(self._approval_path(approval["approval_id"]), approval)
        return approval

    def _claim_once(self, folder, name, content):
        """Create a marker exactly once; False when it was already there."""
        folder.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(str(folder / name), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(content, handle, sort_keys=True)
        return True

    # ---- asking -----------------------------------------------------------------------------------
    def ask(self, client_id, location_id, run_id, request):
        """Write one pending request naming the exact action, object, location, amount and expiry."""
        self._step_aside()
        shapes.names_client(client_id)
        for name, value in (("location_id", location_id), ("run_id", run_id)):
            if not isinstance(value, str) or not shapes.ID_RE.match(value):
                raise shapes.Refusal(f"{name} must be an id")
        shapes.check_approval_request(request)
        at = self._at()
        if request["expires_at"] <= at:
            raise shapes.Refusal("expires_at has already passed; ask for a future time")
        request = copy.deepcopy(request)
        digest = _request_digest(client_id, location_id, run_id, request)
        for approval_id, approval, meta in self._all():
            if (approval["client_id"] == client_id and meta.get("request_digest") == digest
                    and self._effective(approval)["status"] == "pending"):
                return self._asked(approval, meta, reused=True)
        base = "appr-" + _sha256(digest)[:24]
        approval_id, suffix = base, 1
        while self._approval_path(approval_id).exists():
            suffix += 1
            approval_id = f"{base}-{suffix}"
        approval = shapes.check_approval({
            "approval_id": approval_id, "client_id": client_id, "location_id": location_id,
            "run_id": run_id, "request": request, "status": "pending",
            "decided_by": None, "decided_at": None, "decided_in": None})
        meta = {"fingerprint": _fingerprint(approval), "request_digest": digest, "created_at": at,
                "requested_by": "skill", "publish_copies": []}
        self._write(approval, meta)
        return self._asked(approval, meta, reused=False)

    def _asked(self, approval, meta, *, reused):
        fingerprint = meta["fingerprint"]
        command = terminal_command(approval["approval_id"], fingerprint, self._explicit_dir)
        lines = question_lines(approval["client_id"], approval["location_id"], approval["run_id"],
                               approval["request"])
        lines += [
            "Nothing happens until you say yes.",
            "To say yes, paste this line into a separate Terminal window, outside the claude-nine session:",
            command,
        ]
        return {
            "approval_id": approval["approval_id"], "status": "pending", "reused": reused,
            "fingerprint": fingerprint, "terminal_command": command,
            "message": "\n".join(lines), "request": approval["request"],
        }

    def _all(self):
        """Every stored approval of this install, oldest id first: (id, approval, meta)."""
        if not self.approvals_dir.is_dir():
            return []
        rows = []
        for path in sorted(self.approvals_dir.glob("*.json")):
            approval_id = path.stem
            try:
                approval, meta = self._load(approval_id)
            except shapes.Refusal:
                continue
            if approval is not None:
                rows.append((approval_id, approval, meta))
        return rows

    def pending(self, client_id, run_id=None):
        """The pending requests waiting on the person for this client (and run), with their answer lines."""
        shapes.names_client(client_id)
        out = []
        for approval_id, approval, meta in self._all():
            if approval["client_id"] != client_id:
                continue
            if run_id is not None and approval["run_id"] != run_id:
                continue
            view = self._effective(approval)
            if view["status"] != "pending":
                continue
            out.append({
                "approval": view, "fingerprint": meta["fingerprint"],
                "answer_command": terminal_command(approval_id, meta["fingerprint"], self._explicit_dir),
            })
        return out

    # ---- reading (the frozen Approvals interface) ---------------------------------------------------
    def read(self, client_id, approval_id):
        """The `approval` shape as it stands now, or None when this client has no such approval."""
        shapes.names_client(client_id)
        approval, _ = self._load(approval_id, client_id)
        if approval is None:
            return None
        return self._effective(approval)

    # ---- the person answers -------------------------------------------------------------------------
    def decide(self, approval_id, expect, *, client_id=None, terminal=None):
        """Take the person's yes from their own terminal; refuse and write nothing otherwise."""
        self._step_aside()
        if client_id is not None:
            shapes.names_client(client_id)
        if not _file_id(approval_id):
            raise shapes.Refusal("approval_id is not a valid id")
        approval, meta = self._load(approval_id, client_id)
        if approval is None:
            raise shapes.Refusal("there is no such request for this client")
        fingerprint = _fingerprint(approval)
        if not isinstance(expect, str) or not hmac.compare_digest(fingerprint, expect.strip()):
            raise shapes.Refusal(
                "the action has changed since it was asked; the line does not match this request and "
                "nothing was written. Ask again for a fresh line.")
        view = self._effective(approval)
        if view["status"] != "pending":
            raise shapes.Refusal(f"this request is {view['status']}, not waiting for a yes; nothing was written")
        terminal = terminal if terminal is not None else (self.terminal or RealTerminal())
        # A program inside a claude-nine session can open a pseudo-terminal, so is_tty alone is not enough.
        if (os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_CODE_ENTRYPOINT")
                or not getattr(terminal, "is_tty", False)):
            raise shapes.Refusal(
                "a yes is accepted only from the person's own terminal: no terminal here, so nothing was "
                "written. Paste the line into a separate Terminal window, outside the claude-nine session.")
        lines = question_lines(approval["client_id"], approval["location_id"], approval["run_id"],
                               approval["request"])
        question = ("You are the owner. Say yes only to this exact action:\n  " + "\n  ".join(lines)
                    + "\nType yes to approve, or anything else to refuse: ")
        answer = terminal.answer(question)
        if not isinstance(answer, str) or answer.strip().lower() != "yes":
            raise shapes.Refusal("the owner did not say yes; nothing was written")
        at = self._at()
        if not self._claim_once(self.decide_dir, approval_id, {"decided_at": at, "decided_in": "terminal"}):
            raise shapes.Refusal("this request was already decided; nothing was written")
        approved = copy.deepcopy(approval)
        approved.update(status="approved", decided_by={"kind": "owner", "id": self.owner_id},
                        decided_at=at, decided_in="terminal")
        self._write(approved, meta)
        return approved

    # ---- taking the yes back ------------------------------------------------------------------------
    def revoke(self, approval_id, *, client_id=None, reason=None):
        """Take a pending request or a yes back; a copy already made stops authorizing at once."""
        self._step_aside()
        if client_id is not None:
            shapes.names_client(client_id)
        if not _file_id(approval_id):
            raise shapes.Refusal("approval_id is not a valid id")
        approval, meta = self._load(approval_id, client_id)
        if approval is None:
            raise shapes.Refusal("there is no such request for this client")
        if approval["status"] == "revoked":
            return self._effective(approval)
        if (self.used_dir / approval_id).exists():
            raise shapes.Refusal("this yes was already used; taking it back cannot undo what was done")
        revoked = copy.deepcopy(approval)
        revoked["status"] = "revoked"
        at = self._at()
        meta = dict(meta, revoked_at=at)
        if reason:
            meta["revoked_reason"] = str(reason)[:300]
        self._write(revoked, meta)
        self._update_copies(revoked["approval_id"], meta, revoked=True)
        return self._effective(revoked)

    def _update_copies(self, approval_id, meta, *, revoked=False, used_at=None):
        """Keep every copy Skill 6's gate reads in step with the approval it was copied from."""
        changed = False
        for raw in meta.get("publish_copies") or []:
            path = Path(raw)
            record = local.read_json(path)
            if not isinstance(record, dict) or record.get("approval_id") != approval_id:
                continue
            if revoked:
                record["revoked"] = True
            if used_at:
                record["used_at"] = used_at
            local.atomic_write_json(path, record)
            changed = True
        return changed

    # ---- using the yes once -------------------------------------------------------------------------
    def consume(self, client_id, approval_id, *, command=None):
        """Record the one use of a decided yes. The second call refuses; a copy stops authorizing."""
        self._step_aside()
        shapes.names_client(client_id)
        approval, meta = self._load(approval_id, client_id)
        if approval is None:
            raise shapes.NotAuthorized("there is no such approval for this client")
        view = self._effective(approval)
        if view["status"] != "approved":
            if view["status"] == "superseded":
                raise shapes.NotAuthorized("this yes was already used")
            raise shapes.NotAuthorized(f"the approval is {view['status']}, so it cannot be used")
        at = self._at()
        use = {"used_at": at, "approval_id": approval_id}
        if command is not None:
            use["action"] = command.get("action")
        if not self._claim_once(self.used_dir, approval_id, use):
            raise shapes.NotAuthorized("this yes was already used")
        self._update_copies(approval_id, meta, revoked=True, used_at=at)
        return {"approval_id": approval_id, "used_at": at, "status": "used"}

    # ---- checking again at the moment of action (F03's rules, over read) ----------------------------
    def check(self, command, kind, object_ref, *, amount=None):
        """The grant for this command to do this to this object now, or NotAuthorized.

        The same rules F03's Authority.check applies to `read()`: approved, owner-decided, same
        client, location, run, kind, action (or the action it is a step of), exact object and
        revision, unexpired, and an amount the yes covers. It does not consume; `consume` does.
        """
        self._step_aside()
        if not isinstance(command, dict):
            raise shapes.NotAuthorized("no command was given")
        shapes.names_client(command.get("client_id"))
        problems = []
        if kind not in shapes.APPROVAL_KINDS:
            problems.append(f"{kind!r} is not a kind of owner approval")
        problems += shapes.check_object_ref(object_ref, "object")
        if amount is not None:
            problems += shapes.check_money(amount, "amount")
        action = command.get("action")
        if not isinstance(action, str) or not shapes.ACTION_RE.match(action):
            problems.append("the command names no action")
        if problems:
            raise shapes.NotAuthorized("; ".join(problems))
        refs = command.get("approval_refs")
        if not isinstance(refs, list) or not refs:
            raise shapes.NotAuthorized("the command names no owner approval")
        at = self._at()
        reasons = []
        for approval_id in refs:
            if not isinstance(approval_id, str) or not approval_id:
                reasons.append("an approval reference is not the id of an approval")
                continue
            approval = self.read(command["client_id"], approval_id)
            why = self._against(approval, approval_id, command, action, kind, object_ref, amount, at)
            if not why:
                return self._grant(approval, command, action, kind, object_ref, amount)
            reasons.append(f"{approval_id}: " + "; ".join(why))
        raise shapes.NotAuthorized("; ".join(reasons))

    def _against(self, approval, approval_id, command, action, kind, object_ref, amount, at):
        if approval is None:
            return ["there is no such approval for this client"]
        request, reasons = approval["request"], []
        if approval["approval_id"] != approval_id:
            reasons.append("it does not answer to the approval reference it was read by")
        if approval["client_id"] != command["client_id"]:
            reasons.append("it belongs to another client")
        if approval["status"] != "approved":
            reasons.append(f"the approval is {approval['status']}")
        decider = approval["decided_by"]
        if not isinstance(decider, dict) or decider.get("kind") != "owner" or not decider.get("id"):
            reasons.append("the owner did not decide it")
        if (approval["location_id"], approval["run_id"]) != (command.get("location_id"), command.get("run_id")):
            reasons.append("it is for another location or campaign")
        if request["kind"] != kind:
            reasons.append("it is for another kind of approval")
        if request["action"] not in shapes.approved_as(action):
            reasons.append("it is for another action")
        if request["object"] != object_ref:
            reasons.append("it is for another version or another thing")
        if request["expires_at"] <= at:
            reasons.append("it has run out")
        limit = request["amount"]
        if (amount is None) != (limit is None) or (
                amount is not None and (amount["currency"] != limit["currency"]
                                        or amount["amount_minor"] > limit["amount_minor"])):
            reasons.append("it does not cover this amount")
        return reasons

    def _grant(self, approval, command, action, kind, object_ref, amount):
        request = approval["request"]
        name = f"grant:{approval['approval_id']}"
        grant_id = name if len(name) <= 128 else "grant:" + _sha256(approval["approval_id"])[:32]
        return shapes.check_grant({
            "grant_id": grant_id, "approval_id": approval["approval_id"],
            "client_id": command["client_id"], "location_id": command["location_id"], "kind": kind,
            "actor": approval["decided_by"]["id"], "action": action, "object": dict(object_ref),
            "amount": dict(amount) if amount is not None else None,
            "expires_at": request["expires_at"], "recovery": request["undo"],
        })

    # ---- the copy Skill 6's publish gate and Skill 44 read (the frozen Approvals interface) ---------
    def copy_for_publish_gate(self, client_id, run_id, approval_id, page_ids):
        """Copy a decided `publish` yes into the store format Skill 6's gate reads; never create one."""
        self._step_aside()
        shapes.names_client(client_id)
        if not isinstance(run_id, str) or not shapes.ID_RE.match(run_id):
            raise shapes.Refusal("run_id must be an id")
        pages = list(page_ids or [])
        if not pages or any(not isinstance(page, str) or not shapes.ID_RE.match(page) for page in pages):
            raise shapes.NotAuthorized("the publish gate copy needs the page ids it covers")
        approval, meta = self._load(approval_id, client_id)
        if approval is None:
            raise shapes.NotAuthorized("there is no such approval for this client")
        view = self._effective(approval)
        request = view["request"]
        if view["status"] != "approved":
            raise shapes.NotAuthorized(f"only a decided yes can be copied; this one is {view['status']}")
        if approval["run_id"] != run_id:
            raise shapes.NotAuthorized("this approval is for another campaign")
        if request["kind"] != "publish" or request["action"] not in shapes.approved_as("page.publish"):
            raise shapes.NotAuthorized("this approval is not a publish approval for a page")
        approval_ref = approval["approval_id"]
        if not shapes.FILE_ID_RE.match(approval_ref):
            raise shapes.NotAuthorized("this approval id cannot name a publish gate file")
        record = {
            "approval_ref": approval_ref,
            "approval_id": approval_ref,
            "kind": "publish",
            "action": request["action"],
            "object_key": request["object"]["id"],
            "plan_sha256": meta["fingerprint"],
            "approver": approval["decided_by"]["id"],
            "expires_at": request["expires_at"],
            "revoked": False,
            "location_id": approval["location_id"],
            "page_ids": pages,
            "allowed_write_target": "approved_live_publication",
            "test_only": False,
            "verification_class": "local_terminal_owner_typed",
        }
        path = self.publish_dir / f"{approval_ref}.json"
        local.atomic_write_json(path, record)
        copies = list(meta.get("publish_copies") or [])
        if str(path) not in copies:
            copies.append(str(path))
            meta = dict(meta, publish_copies=copies)
            local.atomic_write_json(self._meta_path(approval_id), meta)
        return shapes.check_publish_gate({"approval_ref": approval_ref, "store_folder": str(self.publish_dir)})
