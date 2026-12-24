---
name: ultimate-funnel-ai
description: >
  Runs an Ultimate Funnel AI campaign from Claude Code or Claude-Nine in paired
  mode. The paired campaign engine is reached only by an explicitly selected
  https address; every request is authenticated with a credential reference
  from the approved local credential store. Submits one scoped action with the
  caller's original request key and expected revision, reads run status after a
  disconnect, reopens a run by id, and sends step, card and named events that
  carry the origin door claude-nine so the same cards move on the Command Center
  board as "Run from: claude-nine". Never writes campaign records locally,
  never reads another install's secrets or folders, and never becomes a
  standalone writer when the connection is lost. Installed in 999 this skill
  has two ways to work: Paired with OpenClaw, and By itself (no OpenClaw)
  through standalone/GUIDE.md and standalone/cli.py.
  Also use when the person says
  "open my funnel app", "let me drive", "have the app build that page" or
  "what did the app finish?".
metadata:
  version: "1.0.0"
  priority: HIGH
---

# Ultimate Funnel AI - Skill 86 (999)

Skill 86 runs a client's advertising-to-sale campaign as one record, in one of two ways: paired
with OpenClaw, or by itself with no OpenClaw. The sections below cover the first way.

## Paired with OpenClaw

In **paired mode** the campaign engine runs on the paired service and remains the only writer;
this folder in 999 is a scoped client for that service (F56). Claude Code and Claude-Nine use the
same command schema, the same transport adapter and the same operations. Nothing here switches to
a local engine when the service is unreachable.

## By itself (no OpenClaw)

When claude-nine works alone, with 9Router and no OpenClaw, the engine and the pack are in
`standalone/` (F57). `standalone/GUIDE.md` is the guide and `standalone/PARITY.md` the honest
table of the three ways of working. Run these from the skill folder:

```bash
python3 standalone/cli.py start --client-id client-a --run-id run-a --location-id location-a \
  --location-name "Example Company" --offer "Evening class" --timezone America/New_York --currency USD
python3 standalone/cli.py say --client-id client-a --run-id run-a "let me drive"
python3 standalone/cli.py do --client-id client-a --run-id run-a --action approval.ask --inputs '{"request":{"kind":"publish","action":"page.publish","object":{"kind":"page","id":"run-a:main:A","revision":1},"plan":"Publish the page.","audience":"People who clicked the ad","amount":null,"expires_at":"2030-01-01T00:00:00Z","undo":"The page goes back to a draft."}}'
python3 standalone/cli.py show --client-id client-a --run-id run-a
python3 standalone/cli.py yes --approval-id APPROVAL_ID --expect FINGERPRINT
```

The last line is the person's yes: it is accepted only when the person types it in their own
Terminal window, outside the claude-nine session; `do` and `show` print the filled line. The data
folder is `$UFA_OWNER_DATA_DIR`, else the install's own folder (`owner/README.md`).

**Which one you are in.** This install is paired when `UFA_OWNER_MODE=paired` or `UFA_PAIRED=1` is
set, or `mode.json` in the install's data folder holds `{"mode": "paired"}`; that is what the code
checks, and `standalone/cli.py` then prints where approvals and the view are and exits 3, writing
nothing. Otherwise it is by itself. Never mix them: with an OpenClaw engine connected there is no
local writer, and the paired folder never becomes a fallback when the connection is lost.

## Files

| File | What it is |
| --- | --- |
| `SKILL.md` | This guide. |
| `paired/paired_adapter.py` | The adapter: pairing, status/reopen, command submission, event submission, CLI. |
| `paired/command_schema.json` | The one shared command and event schema, wire paths, version pin and origin rule. |
| `paired/registration.json` | Installation and registration metadata for Skill 86 paired mode. |
| `studio/README.md` | The Funnel Studio app. When the person says "open my funnel app", "let me drive", "have the app build that page" or "what did the app finish?", read this file first and follow it: it makes one call for that sentence through `studio/door.py`. |
| `tests/ultimate-funnel-ai/F56/` | Offline tests against a stand-in engine behind the address. |
| `standalone/` | claude-nine by itself: `GUIDE.md`, `PARITY.md`, `cli.py`, the pack and its manifest. |
| `owner/` | The person's yes and "show my campaign" (N02). |
| `schedule/` | Checks on a clock, only on the person's yes (N03). |

Installation metadata lives in `paired/registration.json`. Bundle registration entries in
`CONTROL/bundled-skills.txt`, `CONTROL/bundled-components.json` and
`installer-registration/helper-dependencies.json` belong to F58.

## Pairing

1. **Explicit address.** Pass one https address with no path, query or user info, for example
   `--address https://funnel-engine.example.test`. The address is an operator selection. It is
   never read from ad text, an offer, a page or a web page, and the adapter never discovers a
   local engine by path.
2. **Credential by reference.** The credential lives in the approved local credential store. The
   pairing record stores only its reference name, by default `UFA_PAIRED_ENGINE_TOKEN`, matching
   `^UFA_PAIRED_[A-Z0-9_]{1,60}$`. The value is never stored in the pairing file, printed in a
   report, written to a result or included in an error message. The adapter never reads another
   install's credentials, environment variables or folders.
3. **Explicit client selection.** Pass `--client-id` (and optionally `--workspace-id`,
   `--location-id`, `--binding-id`). The service answers with the client, workspace, location,
   binding and operator it allows for this credential. Any disagreement stops pairing with a
   `conflict` refusal before anything is saved or sent.
4. **Pinned version.** The wire protocol is `ufa-paired/1` and the pinned service version is
   `1.0.0` (`pinned_service_version` in `paired/command_schema.json`). A missing, older or newer
   version, or a changed response header, stops with `unsupported_version`.
5. **Local capability report.** `report()` lists the paired address, selection, credential
   reference name, whether the credential is present, the service capabilities and the adapter's
   own limits: `local_writer: false`, `model_routes: false`, `foreign_secret_access: false`.
   It never includes the credential value.

The pairing record written by `save_pairing(path)` holds only the address, selection, pinned
version, sanitized capabilities, pairing time and credential reference name. It is the one local
file this adapter can write, and only when the operator passes a path.

## Shared operations (Claude Code and Claude-Nine)

`paired/command_schema.json` is the single source of the operation names. Both runtimes call the
same CLI or the same `PairedAdapter` methods:

| Operation | Wire | Purpose |
| --- | --- | --- |
| `pair` | `GET /api/ufa/paired/v1/pairing` | Authenticate to the explicit address, check selection and version, return the capability report. |
| `capabilities` | local, or `GET .../pairing` with refresh | Local capability report; `--refresh` re-reads the service descriptor and refuses a changed selection or version. |
| `status` | `GET /api/funnel-runs/{run_id}` | Read the run's state, pending actions, events, mode, `app` and `open_path`. |
| `reopen` | `GET /api/funnel-runs/{run_id}` | Reopen a run by id from either runtime. Reads only; replays nothing. |
| `events` | `GET /api/funnel-runs/{run_id}?after=...` | Read stored events, optionally only those after an event id. |
| `reports` | `GET /api/funnel-runs/{run_id}/reports` | Read stored reports. |
| `submit` | `POST /api/funnel-runs/{run_id}/actions` | Submit one scoped action with the original request key, expected revision, operator identity and approval references. |
| `send_event` | `POST /api/funnel-runs/{run_id}/events` | Send one step, card or named event; the adapter sets origin door `claude-nine`. |

Examples (run from the repository root):

```bash
python3 .claude/skills/ultimate-funnel-ai/paired/paired_adapter.py pair \
  --address https://funnel-engine.example.test --client-id client-a \
  --workspace-id workspace-a --location-id location-a --config pairing.json

python3 .claude/skills/ultimate-funnel-ai/paired/paired_adapter.py capabilities --config pairing.json

python3 .claude/skills/ultimate-funnel-ai/paired/paired_adapter.py submit --config pairing.json \
  --run-id run-a --action page.change_text --request-key req-1 --expected-revision 1 \
  --inputs '{"page_key":"solo","version":"A","headline":"exact words"}'

python3 .claude/skills/ultimate-funnel-ai/paired/paired_adapter.py send_event --config pairing.json \
  --run-id run-a --event '{"event_id":"evt-1","event_type":"step","step":"page.words","state":"now","line":"working on the page, headline"}'

python3 .claude/skills/ultimate-funnel-ai/paired/paired_adapter.py reopen --config pairing.json --run-id run-a
```

Every wrong input is refused before a request is sent. All requests carry the paired scope
(client, workspace, location); GET requests place the scope in the query and POST bodies carry it
in their records. Responses that name another scope are refused as `conflict` and nothing from
them is used.

## What one action binds

`submit_action` builds a command in the frozen command contract and `submit_command` validates
it against `command_schema.json` before sending:

- **Original request key, never replaced.** The caller's `request_key` goes on the wire
  unchanged. The command id is derived deterministically from the pairing scope and that request
  key, so a retry of the same request keeps both. The adapter never generates a new key on retry.
- **Expected revision.** `expected_revision` is passed unchanged; the service refuses a stale
  one with `stale_revision` and the adapter returns that refusal with `retry: after_fresh_diff`.
- **Operator identity.** `principal` is bound to `{"kind": "agent", "id": <paired operator_id>}`.
  A caller cannot pass a different principal or claim an owner identity.
- **Approval references.** `approval_refs` are exactly the caller's list of opaque approval ids.
  The adapter never creates, widens, reorders or infers one, and a model route or prompt-supplied
  field cannot add any. Anything inside `inputs` stays inside `inputs`; it never changes the
  command scope, principal, target or approval references.
- **No extra fields.** The command envelope allows only the frozen command fields. Unknown
  fields such as a model route, a grant, an authority or an approval flag are refused as
  `invalid_input` before the transport is called. No model provider or model route is read or
  called anywhere in the adapter.
- **Service capability gate.** The action must be in the service-declared `actions` list for this
  client; otherwise it is refused locally as `unsupported`.
- **Returned binding.** A successful or pending answer returns `run_id`, `evidence`,
  `observed_state`, `expiry`, `next_supported_action`, and the command's `request_key`, `state`
  and `retry`. The service owns the writer lease, approval checks and the published campaign.

Voice, typed input and buttons all address this same operation with the same command schema; the
recorded `source_channel` never changes what happens. Campaign, offer, branding and page ids come
from the run and inputs, never from a CLI session.

## Events and the board

Every event `send_event` sends is validated against the frozen step, card and named event shapes
and always carries:

```json
"origin": {"door": "claude-nine"}
```

- A step event carries its `step`, `state` (`waiting`, `now`, `done`, `failed`) and one plain
  `line`; when it reports a queued command it carries `command_id` and `command_outcome` together.
- A card event carries the stored `record`, title, state, pictures, content and next actions; a
  page card also carries its stored `html_file` and revised `record.revision`.
- A named event is `mode`, `run`, `routing`, `alert`, `recommendation`, `numbers`, `check_in` or a
  later named type; `mode` and `run` bodies are checked against the frozen shapes.
- Events missing scope get the pairing scope; events naming another client, workspace, location
  or run are refused as `conflict`. An event naming another origin door is refused as
  `invalid_input`; the adapter never sends any door other than `claude-nine`.
- Fields outside the frozen event schemas, including a work-order field or a department field,
  are refused.

Because every event carries origin door `claude-nine`, the same cards move on the Command Center
board with the line **"Run from: claude-nine"**. For a claude-nine run no work order is posted:
the engine's stage rule allows a work order only for an agent step in `do_it_for_me` through the
`chat` or `schedule` door. This adapter has no work-order operation and never calls a work-order
or task-ingest address.

## Disconnect, reconnect and no fallback writer

- **No local fallback writer.** The paired service is the only writer. There is no local writer:
  with an OpenClaw engine connected this folder writes nothing, whatever happens. The adapter
  cannot write campaign records, events, commands, grants or queues to disk. When the service is
  unreachable it says so and exits; it never switches to a standalone engine or another
  installation's data.
- **Write with a lost answer.** If the connection drops after a write was sent, the result is
  `state: "unknown"`, `failure_code: "unknown_outcome"`, `retry: "after_reconcile"`,
  `next_supported_action: "status"`. The write is **not** sent again automatically. The caller
  reads status first.
- **No answer at all.** If the service cannot be reached before a write, the result is
  `state: "failed"`, `failure_code: "unavailable"`, `retry: "same_request"`; nothing is written
  locally and nothing is auto-retried.
- **Last known state and time.** `status`, `reopen` and `events` remember the last successful
  read in memory, keyed by the full client/workspace/location scope plus run id. After a
  disconnect they return `state: "unavailable"`, `last_known: true`, `last_known_state`,
  `last_known_at`, and the cached fields only. A missing last known state stays `null`; it is
  never shown as zero, done or current. Reconnecting calls `status` or `reopen` and reads the
  fresh state; nothing is replayed.
- **Either runtime reopens a run.** `reopen --run-id` is a status read, so Claude Code and
  Claude-Nine can reopen the same run from the same pairing. No session id is part of the run or
  the command.
- **Command Center unavailable.** The service keeps durable evidence and answers event writes
  with `state: "queued_projection"`, `queued: true`; the adapter records the event's origin and
  says the projection is queued rather than claiming the board moved. Read-only operations stay
  available.
- **Approval service missing.** When the service capability report says `approval_service:
  "missing"`, every submit for an action in `approval_required_actions` is refused locally with
  `missing_prerequisite` before any request is sent. Read-only operations remain available.
- **Scope changes.** A selection conflict at pairing, on a capability refresh or in a command or
  event stops with `conflict`. Changing the selection requires pairing again with the service's
  own allowed client; pending previews or writes from the old selection are never reused.

## Failure states

| State | Failure code | Meaning | Retry |
| --- | --- | --- | --- |
| `refused` | `invalid_input`, `unsupported`, `unsupported_version`, `not_authorized`, `stale_revision`, `conflict`, `missing_prerequisite` | Checked and refused; nothing acted on. | `never`, `after_fresh_diff` or `after_owner` |
| `failed` | `unavailable`, `provider_refused` | Service could not act or answered unusably. | `same_request` or `after_reconcile` |
| `unknown` | `unknown_outcome` | A write may have reached the service. Read status first. | `after_reconcile` |
| `unavailable` | `unavailable` | A read could not reach the service; `last_known_state` and `last_known_at` are shown. | Reconnect with `status` |

## Security boundaries

- No secret value in code, results, logs, pairing files or tests. Only the credential reference
  name appears; the value is resolved by name from the process settings at request time.
- Only the paired address is contacted. There is no engine path lookup, no local engine import,
  no database file, no subprocess and no other host.
- The adapter reads no folder of another installation and accepts no server address from ad,
  offer, page or web text.
- Nothing here is live-tested by the build; the feature's tests run offline against a stand-in
  engine behind the address with no engine files on the machine and no real connection.
