"""N02: "show my campaign" for claude-nine by itself.

One command prints the campaign in plain words from stored records only: each stage and its
state, what is waiting on the person, every page with its two versions and address inside
Convert & Flow, every test with its numbers and where each number came from, and the last
check. It writes the same facts to one plain page file under the install's own data folder
with no script and nothing loaded from outside. A missing count reads "not counted", never 0.
"""
from __future__ import annotations

import copy
import html
import re
from pathlib import Path

from owner import local, shapes
from owner.approvals import OwnerApprovals, money_text, object_text

STAGES = ("plan", "ads", "pictures", "pages", "follow-up")

# The contract kinds this view reads; anything else a store holds is left alone.
ID_FIELDS = {
    "campaign": "run_id", "destination": "destination_id", "release": "release_id",
    "binding": "binding_id", "command": "command_id", "result": "command_id",
    "creative": "creative_id", "assignment_outcome": "record_id", "experiment": "experiment_id",
    "report": "report_id", "step_event": "event_id", "card_event": "event_id",
    "named_event": "event_id", "decision": "decision_id", "job": "job_id",
}
REVISIONED = {"campaign", "destination", "release", "binding", "creative", "experiment", "report",
              "page_revision", "offer", "recommendation", "alert"}


def _record_id(kind, record):
    if kind in ID_FIELDS:
        return record.get(ID_FIELDS[kind])
    return record.get("record_id")


class FileRecords:
    """The owner view's read model of stored records, with F04's read calls.

    It reads two plain files under the install's own data folder:
      stored/records.json   [{"kind": kind, "record": record}, ...]  all revisions, oldest first
      stored/events.json    [event, ...]                             in the order stored
    `put` and `emit` let the local tools and tests fill it; F57 may pass F04's store instead.
    """

    def __init__(self, folder=None):
        self.folder = Path(folder) if folder else local.data_dir() / "stored"

    @property
    def _records_path(self):
        return self.folder / "records.json"

    @property
    def _events_path(self):
        return self.folder / "events.json"

    def _items(self):
        data = local.read_json(self._records_path, [])
        return data if isinstance(data, list) else []

    def _events_list(self):
        data = local.read_json(self._events_path, [])
        return data if isinstance(data, list) else []

    def _store_kind(self, kind, record):
        if kind in ID_FIELDS:
            return kind, ID_FIELDS[kind]
        if isinstance(record, dict) and "record_id" in record:
            if record.get("kind") == kind:
                return kind, "record_id"
            if kind == "stored_record" and record.get("kind") and record["kind"] not in ID_FIELDS:
                return record["kind"], "record_id"
        raise shapes.Refusal(f"{kind!r} is not a record kind this view can hold")

    def put(self, kind, record):
        """Store one record (the next revision of a revisioned kind, or a once-only record)."""
        if not isinstance(record, dict):
            raise shapes.Refusal("a record must be an object")
        shapes.names_client(record.get("client_id"))
        store_kind, id_field = self._store_kind(kind, record)
        record_id = record.get(id_field)
        if not isinstance(record_id, str) or not shapes.ID_RE.match(record_id):
            raise shapes.Refusal(f"{kind}: {id_field} is not a valid id")
        items = self._items()
        mine = [(i, item["record"]) for i, item in enumerate(items)
                if item.get("kind") == store_kind and item["record"].get(id_field) == record_id]
        revision = record.get("revision")
        if store_kind in REVISIONED:
            if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
                raise shapes.Refusal(f"{kind}: revision must be a whole number of 1 or more")
            latest = max((old.get("revision", 0) for _, old in mine), default=0)
            if revision not in (latest, latest + 1):
                raise shapes.Refusal(f"{kind}: revision {revision} is not the next revision")
        elif revision is not None and not isinstance(revision, int):
            raise shapes.Refusal(f"{kind}: revision must be a whole number")
        for _, old in mine:
            if old.get("revision") == revision:
                if shapes.canonical(old) == shapes.canonical(record):
                    return record
                raise shapes.Refusal(f"{kind}: {record_id} already holds different content at this revision")
        items.append({"kind": store_kind, "record": copy.deepcopy(record)})
        local.atomic_write_json(self._records_path, items)
        return record

    def emit(self, event):
        """Store one event once by its event_id; changed content under the same id is a conflict."""
        if not isinstance(event, dict) or not event.get("event_id"):
            raise shapes.Refusal("an event needs an event_id")
        shapes.names_client(event.get("client_id"))
        events = self._events_list()
        for old in events:
            if old.get("event_id") == event["event_id"]:
                if shapes.canonical(old) == shapes.canonical(event):
                    return event
                raise shapes.Refusal("an event with this id already holds different content")
        events.append(copy.deepcopy(event))
        local.atomic_write_json(self._events_path, events)
        return event

    def find(self, client_id, kind, *, run_id=None):
        shapes.names_client(client_id)
        chosen, order = {}, []
        for item in self._items():
            if item.get("kind") != kind:
                continue
            record = item.get("record") or {}
            if record.get("client_id") != client_id:
                continue
            if run_id is not None and record.get("run_id") != run_id:
                continue
            record_id = _record_id(kind, record)
            revision = record.get("revision")
            revision = revision if isinstance(revision, int) and not isinstance(revision, bool) else 0
            if record_id not in chosen:
                order.append(record_id)
                chosen[record_id] = (revision, record)
            elif revision >= chosen[record_id][0]:
                chosen[record_id] = (revision, record)
        return [copy.deepcopy(chosen[record_id][1]) for record_id in order]

    def get(self, client_id, kind, record_id, *, revision=None):
        shapes.names_client(client_id)
        best = None
        for item in self._items():
            if item.get("kind") != kind:
                continue
            record = item.get("record") or {}
            if record.get("client_id") != client_id or _record_id(kind, record) != record_id:
                continue
            if revision is not None and record.get("revision") != revision:
                continue
            if best is None or (record.get("revision") or 0) >= (best.get("revision") or 0):
                best = record
        return copy.deepcopy(best) if best is not None else None

    def events(self, client_id, run_id, *, after=None):
        shapes.names_client(client_id)
        mine = [copy.deepcopy(e) for e in self._events_list()
                if e.get("client_id") == client_id and e.get("run_id") == run_id]
        if after is not None:
            for index, event in enumerate(mine):
                if event.get("event_id") == after:
                    return mine[index + 1:]
            return []
        return mine


# ---- reading the stored records -----------------------------------------------------------------
def _find(records, client_id, kind, run_id):
    found = records.find(client_id, kind, run_id=run_id) or []
    return [r for r in found if r.get("client_id") == client_id and r.get("run_id") == run_id]


def _run_events(records, client_id, run_id):
    if not hasattr(records, "events"):
        return []
    return [e for e in (records.events(client_id, run_id) or [])
            if e.get("client_id") == client_id and e.get("run_id") == run_id]


def _latest_by(items, key):
    chosen = {}
    for item in items:
        name = key(item)
        chosen[name] = item
    return chosen


def _latest_revision(items, key):
    chosen = {}
    for item in items:
        name = key(item)
        revision = item.get("revision") or 0
        if name not in chosen or revision >= (chosen[name].get("revision") or 0):
            chosen[name] = item
    return chosen


def _stage_events(step_events):
    """The latest stored step event of each stage (K03 puts stage and stage_state on it)."""
    ordered = sorted(enumerate(step_events), key=lambda pair: ((pair[1].get("occurred_at") or ""), pair[0]))
    latest = {}
    for _, event in ordered:
        stage = event.get("stage")
        if stage in STAGES:
            latest[stage] = event
    return latest


def _numbers_for_test(experiment, decision, split_record):
    """The test's numbers and where each number came from. None is 'not counted', never 0."""
    metric = experiment.get("outcome", {}).get("metric")
    test = {
        "experiment_id": experiment["experiment_id"],
        "page_key": experiment.get("route", {}).get("page_key"),
        "state": experiment.get("state"),
        "hypothesis": experiment.get("hypothesis"),
        "metric": metric,
        "versions": {"A": experiment.get("baseline"), "B": experiment.get("challenger")},
        "numbers_kind": "missing",
        "numbers": [{"version": "A"}, {"version": "B"}],
        "source": "not counted",
        "read_at": None,
        "verdict": None,
        "winner": None,
        "difference_points": None,
        "evidence": None,
        "cutoff": None,
        "decided_at": None,
    }
    if decision is not None:
        test.update(verdict=decision.get("verdict"), evidence=decision.get("evidence"),
                    cutoff=decision.get("cutoff"), decided_at=decision.get("decided_at"),
                    metric=decision.get("metric") or metric)
        verdict_numbers = decision.get("number_verdict")
        if isinstance(verdict_numbers, dict):
            numbers = []
            for side, version in (("a", "A"), ("b", "B")):
                part = verdict_numbers.get(side) or {}
                numbers.append({"version": version, "visitors": part.get("visitors"),
                                "outcomes": part.get("outcomes"), "rate": part.get("rate")})
            test.update(numbers_kind="decision", numbers=numbers,
                        winner=verdict_numbers.get("winner"),
                        difference_points=verdict_numbers.get("difference_points"),
                        source=(f"decision record {decision['decision_id']} "
                                f"(evidence: {decision.get('evidence')}, cutoff {decision.get('cutoff')})"))
        else:
            test["source"] = "not counted"
        return test
    if split_record is not None:
        body = split_record.get("body") or {}
        source_kind = body.get("source") or "not_counted"
        read_at = body.get("read_at")
        found = {}
        for entry in body.get("numbers") or []:
            if isinstance(entry, dict) and entry.get("version") in ("A", "B"):
                found[entry["version"]] = entry
        numbers = [{"version": version, "visits": found.get(version, {}).get("visits"),
                    "sign_ups": found.get(version, {}).get("sign_ups")} for version in ("A", "B")]
        if source_kind == "convert_and_flow":
            source = f"Convert & Flow's own count (read {read_at})"
        elif source_kind == "given_by_owner":
            source = f"given by the owner (read {read_at})"
        else:
            source = "not counted"
        test.update(numbers_kind="split" if found else "missing", numbers=numbers,
                    source=source, read_at=read_at)
    return test


def collect_campaign(records, client_id, run_id, *, approvals=None):
    """The facts of one campaign, from stored records only."""
    shapes.names_client(client_id)
    if not isinstance(run_id, str) or not shapes.ID_RE.match(run_id):
        raise shapes.Refusal("run_id must be an id")
    campaign = records.get(client_id, "campaign", run_id)
    if campaign is not None and (campaign.get("client_id") != client_id or campaign.get("run_id") != run_id):
        campaign = None
    campaign_view = None
    if campaign is not None:
        campaign_view = {key: campaign.get(key) for key in (
            "run_id", "offer_name", "goal", "build_state", "provider_delivery_state",
            "experiment_state", "working_mode", "visitor_temperature")}
    step_events = [e for e in _run_events(records, client_id, run_id) if e.get("event_type") == "step"]
    card_events = [e for e in _run_events(records, client_id, run_id) if e.get("event_type") == "card"]
    named_events = [e for e in _run_events(records, client_id, run_id) if e.get("event_type") not in ("step", "card", None)]

    latest_stage = _stage_events(step_events)
    stages = []
    for stage in STAGES:
        event = latest_stage.get(stage)
        stages.append({
            "stage": stage,
            "state": event.get("stage_state") if event else None,
            "step": event.get("step") if event else None,
            "line": event.get("line") if event else None,
            "occurred_at": event.get("occurred_at") if event else None,
            "approval_id": event.get("approval_id") if event else None,
        })

    waiting = []
    if approvals is not None and hasattr(approvals, "pending"):
        for item in approvals.pending(client_id, run_id):
            request = item["approval"]["request"]
            waiting.append({
                "what": "approval", "approval_id": item["approval"]["approval_id"],
                "line": request["plan"], "kind": request["kind"], "action": request["action"],
                "object": request["object"], "amount": request["amount"],
                "expires_at": request["expires_at"], "answer_command": item["answer_command"],
            })
    for stage in STAGES:
        event = latest_stage.get(stage)
        if event and event.get("stage_state") == "waiting_on_owner":
            waiting.append({"what": "stage", "stage": stage, "line": event.get("line") or "",
                            "approval_id": event.get("approval_id")})
    cards = {}
    for event in card_events:
        record = event.get("record") or {}
        cards[(record.get("kind"), record.get("id"))] = event
    for (kind, record_id), event in cards.items():
        if event.get("state") == "waiting_on_owner":
            waiting.append({"what": "card", "title": event.get("title") or "A card",
                            "kind": kind, "id": record_id})

    destinations = sorted(_latest_revision(
        _find(records, client_id, "destination", run_id), lambda d: d["destination_id"]).values(),
        key=lambda d: d.get("destination_id", ""))
    page_revisions = _latest_revision(
        _find(records, client_id, "page_revision", run_id),
        lambda r: ((r.get("body") or {}).get("page_key"), (r.get("body") or {}).get("version")))
    pages = []
    destination_rows = []
    for destination in destinations:
        destination_rows.append({
            "destination_id": destination.get("destination_id"),
            "promise_id": destination.get("promise_id"),
            "target": destination.get("target"),
            "default_page_key": destination.get("default_page_key"),
            "page_count": len(destination.get("pages") or []),
        })
        for page in destination.get("pages") or []:
            page_key = page.get("page_key")
            rules = page.get("rules") or {}
            versions = {}
            for version in ("A", "B"):
                listed = next((v for v in (page.get("versions") or []) if v.get("version") == version), None)
                stored = page_revisions.get((page_key, version))
                if listed is None and stored is None:
                    versions[version] = None
                    continue
                body = (stored or {}).get("body") or {}
                versions[version] = {
                    "version": version,
                    "page_id": listed.get("page_id") if listed else None,
                    "revision": listed.get("revision") if listed else None,
                    "stored_revision": stored.get("revision") if stored else None,
                    "html_file": body.get("html_file"),
                }
            pages.append({
                "destination_id": destination.get("destination_id"),
                "promise_id": destination.get("promise_id"),
                "page_key": page_key,
                "address": page.get("address"),
                "state": page.get("state"),
                "audience_tag": rules.get("audience_tag"),
                "versions": versions,
            })
    seen_pages = {page["page_key"] for page in pages}
    for page_key in sorted({key[0] for key in page_revisions if key[0] not in seen_pages}):
        versions = {}
        for version in ("A", "B"):
            stored = page_revisions.get((page_key, version))
            if stored is None:
                versions[version] = None
                continue
            versions[version] = {
                "version": version, "page_id": None, "revision": None,
                "stored_revision": stored.get("revision"),
                "html_file": ((stored.get("body") or {}).get("html_file")),
            }
        pages.append({
            "destination_id": None, "promise_id": None, "page_key": page_key,
            "address": None, "state": None, "audience_tag": None, "versions": versions,
        })

    experiments = sorted(_latest_revision(
        _find(records, client_id, "experiment", run_id), lambda e: e["experiment_id"]).values(),
        key=lambda e: e.get("experiment_id", ""))
    decisions = _latest_by(_find(records, client_id, "decision", run_id),
                           lambda d: d.get("experiment_id"))
    split_records = _latest_revision(
        _find(records, client_id, "test_numbers", run_id),
        lambda r: (r.get("body") or {}).get("experiment_id"))
    tests = [_numbers_for_test(experiment,
                               decisions.get(experiment["experiment_id"]),
                               split_records.get(experiment["experiment_id"]))
             for experiment in experiments]

    checks = []
    for event in step_events:
        if event.get("step") == "health.check":
            checks.append((event.get("occurred_at") or "", {
                "at": event.get("occurred_at"), "kind": "health.check",
                "line": event.get("line") or "Checked the live pages.",
                "state": event.get("state"), "next_due_at": None}))
    for event in named_events:
        if event.get("event_type") == "check_in":
            body = event.get("body") or {}
            checks.append((event.get("occurred_at") or "", {
                "at": event.get("occurred_at"), "kind": "check_in",
                "line": f"Check-in from {body.get('worker')}.",
                "state": None, "next_due_at": body.get("next_due_at")}))
    checks.sort(key=lambda pair: pair[0])
    last_check = checks[-1][1] if checks else None

    return {
        "client_id": client_id,
        "run_id": run_id,
        "campaign": campaign_view,
        "stages": stages,
        "waiting_on_you": waiting,
        "destinations": destination_rows,
        "pages": pages,
        "tests": tests,
        "last_check": last_check,
    }


# ---- plain words --------------------------------------------------------------------------------
def _rate_text(rate):
    if rate is None:
        return None
    try:
        return f"{float(rate) * 100:.1f}%"
    except (TypeError, ValueError):
        return str(rate)


def _waiting_line(item):
    if item["what"] == "approval":
        return (f"Your yes: {item['line']} ({item['kind']} {item['action']} on "
                f"{object_text(item['object'])}, approval {item['approval_id']}, holds until "
                f"{item['expires_at']})")
    if item["what"] == "stage":
        note = f" (approval {item['approval_id']})" if item.get("approval_id") else ""
        return f"Stage {item['stage']} is waiting on you: {item['line']}{note}"
    return f"Card waiting for you: {item['title']}"


def _count(value, noun):
    if value is None:
        return "not counted"
    return f"{value} {noun}".strip()


def _test_facts(test):
    """The same test lines for the text and the page file."""
    lines = []
    if test["numbers_kind"] == "decision":
        for entry in test["numbers"]:
            fields = [_count(entry.get("visitors"), "visitors"), _count(entry.get("outcomes"), "outcomes")]
            rate = _rate_text(entry.get("rate"))
            fields.append(f"rate {rate}" if rate is not None else "rate not counted")
            lines.append(f"Version {entry['version']}: " + ", ".join(fields))
    else:
        for entry in test["numbers"]:
            visits = "not counted" if entry.get("visits") is None else f"{entry['visits']}"
            sign_ups = "not counted" if entry.get("sign_ups") is None else f"{entry['sign_ups']}"
            lines.append(f"Version {entry['version']}: visits {visits}, sign-ups {sign_ups}")
    return lines


def _page_version_line(version, entry):
    if entry is None:
        return f"Version {version}: not made yet"
    page_id = entry.get("page_id") or "not set yet"
    revision = "not recorded" if entry.get("revision") is None else entry["revision"]
    stored = "not stored" if entry.get("stored_revision") is None else entry["stored_revision"]
    line = f"Version {version}: page id {page_id}, revision {revision}, stored revision {stored}"
    if entry.get("html_file"):
        line += f", file {entry['html_file']}"
    return line


def _page_lines(page):
    tag = f" (audience tag {page['audience_tag']})" if page.get("audience_tag") else ""
    lines = [f"Page {page['page_key']} — {page.get('state') or 'state not recorded'}{tag}",
             f"Address: {page.get('address') or 'address not set yet'}"]
    lines += [_page_version_line(version, page["versions"].get(version)) for version in ("A", "B")]
    return lines


def _campaign_line(campaign):
    if not campaign:
        return None
    return (f"Build: {campaign.get('build_state')} | Ad delivery: {campaign.get('provider_delivery_state')} | "
            f"Experiment: {campaign.get('experiment_state')} | Working mode: {campaign.get('working_mode')}")


def render_text(facts):
    """The command's plain words."""
    out = [f"Campaign {facts['run_id']} — client {facts['client_id']}"]
    campaign = facts["campaign"]
    if campaign:
        out.append(_campaign_line(campaign))
        if campaign.get("goal"):
            out.append(f"Goal: {campaign['goal']}")
        if campaign.get("offer_name"):
            out.append(f"Offer: {campaign['offer_name']}")
    else:
        out.append("No campaign record is stored for this run yet.")

    out += ["", "Stages"]
    for stage in facts["stages"]:
        state = stage["state"] or "not started"
        line = f"  {stage['stage']}: {state}"
        if stage.get("line"):
            line += f" — {stage['line']}"
        if stage.get("occurred_at"):
            line += f" ({stage['occurred_at']})"
        out.append(line)

    out += ["", "What is waiting on you"]
    if not facts["waiting_on_you"]:
        out.append("  Nothing is waiting on you.")
    for item in facts["waiting_on_you"]:
        out.append("  - " + _waiting_line(item))
        if item.get("answer_command"):
            out.append("    Answer line: " + item["answer_command"])

    out += ["", "Pages"]
    if not facts["destinations"] and not facts["pages"]:
        out.append("  No pages are stored yet.")
    for destination in facts["destinations"]:
        if not destination.get("page_count"):
            target = destination.get("target") or {}
            out.append(f"  Destination {destination['destination_id']} (promise {destination['promise_id']}) "
                       f"points to {target.get('kind')} {target.get('ref')}.")
    for page in facts["pages"]:
        lines = _page_lines(page)
        out.append("  " + lines[0])
        for line in lines[1:]:
            out.append("    " + line)

    out += ["", "Tests"]
    if not facts["tests"]:
        out.append("  No tests are stored yet.")
    for test in facts["tests"]:
        out.append(f"  Test {test['experiment_id']} on page {test['page_key']} — {test['state']} "
                   f"(metric {test['metric']})")
        if test.get("hypothesis"):
            out.append(f"    Hypothesis: {test['hypothesis']}")
        for line in _test_facts(test):
            out.append("    " + line)
        out.append(f"    Source: {test['source']}")
        if test.get("verdict"):
            verdict = test["verdict"]
            if test.get("winner"):
                verdict += f", winner {test['winner']}"
            out.append(f"    Verdict: {verdict}")

    out += ["", "Last check"]
    check = facts["last_check"]
    if check is None:
        out.append("  No check has run yet.")
    else:
        line = f"  {check['at']} — {check['line']}"
        if check.get("next_due_at"):
            line += f" (next due {check['next_due_at']})"
        out.append(line)
    out.append("")
    out.append("Read from stored records only.")
    return "\n".join(out)


# ---- the plain page file -------------------------------------------------------------------------
def _esc(value):
    return html.escape("" if value is None else str(value), quote=True)


STYLE = """body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;margin:0;background:#f6f7f9;color:#1c2430;line-height:1.45}
main{max-width:860px;margin:0 auto;padding:24px 16px 48px}
h1{font-size:1.5rem;margin:0 0 4px}
h2{font-size:1.15rem;margin:28px 0 8px;border-bottom:1px solid #d9dee5;padding-bottom:4px}
p,li{font-size:0.98rem}
table{border-collapse:collapse;width:100%;margin:8px 0}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #e3e7ec;vertical-align:top}
th{font-weight:600}
.muted{color:#5a6572}
.line{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:0.86rem;word-break:break-all}
"""


def _table(headers, rows):
    out = ["<table>", "<thead><tr>" + "".join(f"<th>{_esc(h)}</th>" for h in headers) + "</tr></thead>", "<tbody>"]
    for row in rows:
        out.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>")
    out += ["</tbody>", "</table>"]
    return out


def render_html(facts):
    """The same facts as one plain page: no script, nothing loaded from outside."""
    out = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Campaign {_esc(facts['run_id'])}</title>",
        f"<style>{STYLE}</style>",
        "</head>",
        "<body>",
        "<main>",
        f"<h1>Campaign {_esc(facts['run_id'])}</h1>",
        f'<p class="muted">Client {_esc(facts["client_id"])}</p>',
    ]
    campaign = facts["campaign"]
    if campaign:
        out.append(f"<p>{_esc(_campaign_line(campaign))}</p>")
        extra = []
        if campaign.get("goal"):
            extra.append(f"<p>Goal: {_esc(campaign['goal'])}</p>")
        if campaign.get("offer_name"):
            extra.append(f"<p>Offer: {_esc(campaign['offer_name'])}</p>")
        out += extra
    else:
        out.append("<p>No campaign record is stored for this run yet.</p>")

    out.append("<h2>Stages</h2>")
    out += _table(["Stage", "State", "What it says", "When"], [
        [_esc(s["stage"]), _esc(s["state"] or "not started"), _esc(s.get("line") or ""), _esc(s.get("occurred_at") or "")]
        for s in facts["stages"]])

    out.append("<h2>What is waiting on you</h2>")
    if not facts["waiting_on_you"]:
        out.append("<p>Nothing is waiting on you.</p>")
    else:
        out.append("<ul>")
        for item in facts["waiting_on_you"]:
            cell = _esc(_waiting_line(item))
            if item.get("answer_command"):
                cell += f'<br><span class="line">{_esc(item["answer_command"])}</span>'
            out.append(f"<li>{cell}</li>")
        out.append("</ul>")

    out.append("<h2>Pages</h2>")
    if not facts["destinations"] and not facts["pages"]:
        out.append("<p>No pages are stored yet.</p>")
    for destination in facts["destinations"]:
        if not destination.get("page_count"):
            target = destination.get("target") or {}
            out.append(f"<p>Destination {_esc(destination['destination_id'])} (promise "
                       f"{_esc(destination['promise_id'])}) points to {_esc(target.get('kind'))} "
                       f"{_esc(target.get('ref'))}.</p>")
    for page in facts["pages"]:
        lines = _page_lines(page)
        out.append(f"<h3>{_esc(lines[0])}</h3>")
        out.append("<ul>")
        for line in lines[1:]:
            out.append(f"<li>{_esc(line)}</li>")
        out.append("</ul>")

    out.append("<h2>Tests</h2>")
    if not facts["tests"]:
        out.append("<p>No tests are stored yet.</p>")
    for test in facts["tests"]:
        out.append(f"<h3>Test {_esc(test['experiment_id'])} on page {_esc(test['page_key'])}</h3>")
        out.append(f"<p>State: {_esc(test['state'])}. Metric: {_esc(test['metric'])}.</p>")
        if test.get("hypothesis"):
            out.append(f"<p>Hypothesis: {_esc(test['hypothesis'])}</p>")
        out.append("<ul>" + "".join(f"<li>{_esc(line)}</li>" for line in _test_facts(test)) + "</ul>")
        out.append(f"<p>Source: {_esc(test['source'])}</p>")
        if test.get("verdict"):
            verdict = test["verdict"]
            if test.get("winner"):
                verdict += f", winner {test['winner']}"
            out.append(f"<p>Verdict: {_esc(verdict)}</p>")

    out.append("<h2>Last check</h2>")
    check = facts["last_check"]
    if check is None:
        out.append("<p>No check has run yet.</p>")
    else:
        line = f"{check['at']} — {check['line']}"
        if check.get("next_due_at"):
            line += f" (next due {check['next_due_at']})"
        out.append(f"<p>{_esc(line)}</p>")

    out.append('<p class="muted">Read from stored records only.</p>')
    out += ["</main>", "</body>", "</html>", ""]
    return "\n".join(out)


def _safe_run_name(run_id):
    return re.sub(r"[^A-Za-z0-9_-]", "_", run_id)


def page_file_path(data_dir, run_id):
    """Where the plain page file is written: the install's own data folder, one file per run."""
    return local.data_dir(data_dir) / f"campaign-view-{_safe_run_name(run_id)}.html"


def show_campaign(records, client_id, run_id, *, approvals=None, data_dir=None, now=local.utcnow):
    """Print the campaign and write the same facts to one plain page file under the data folder."""
    settings = local.paired(data_dir)
    if settings is not None:
        raise shapes.SteppedAside(local.stepped_aside_line(settings))
    approvals = approvals if approvals is not None else OwnerApprovals(data_dir, now=now)
    facts = collect_campaign(records, client_id, run_id, approvals=approvals)
    text = render_text(facts)
    page_html = render_html(facts)
    path = page_file_path(data_dir, run_id)
    local.atomic_write_text(path, page_html)
    return {"status": "shown", "text": text, "html": page_html, "page_file": str(path), "facts": facts}
