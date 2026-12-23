# N02 — the person's yes and "show my campaign" (claude-nine by itself)

Standing alone there is no Command Center. The person at the keyboard is the owner; a model
must never be able to give the yes for them. This folder holds two small pieces that read the
same local record:

- **The yes.** One exact question is stored as one pending request (`approval_request` and
  `approval` shapes). It names what will happen, which object (with its revision), which
  Convert & Flow location, how much money if any, and until when the yes holds. It is approved
  only by the person typing `yes` at their own terminal: the command refuses with no terminal
  (a tool call, a pipe) and refuses when the question has changed since it was asked. A yes is
  tied to that exact question, used once, expires, and can be taken back.
- **Show my campaign.** One command prints each stage and its state, what is waiting on the
  person, every page with its two versions and address inside Convert & Flow, every test with
  its numbers and where each number came from, and the last check — from stored records only.
  It also writes the same facts to one plain page file under the install's own data folder,
  with no script and nothing loaded from outside. A missing count reads `not counted`, never 0.

It is weaker than a signed-in owner in Command Center, and the parity table says so. In claude-nine
by itself the yes is a guard against mistakes and is not proof against a model that writes files;
Command Center is the strong door.

## Commands

Run from the repository root with `python3`:

```
python3 .claude/skills/ultimate-funnel-ai/owner/cli.py ask \
  --client-id client-a --location-id location-a --run-id run-a \
  --kind publish --action page.publish \
  --object-kind page --object-id run-a:solo:A --object-revision 1 \
  --plan "Publish the page for solo owners." --audience "Solo owners who clicked the ad" \
  --expires-at 2027-01-01T00:00:00Z --undo "The page goes back to a draft."
```

Ask prints one line to paste into a **separate Terminal window, outside the claude-nine
session**:

```
python3 .claude/skills/ultimate-funnel-ai/owner/cli.py yes --approval-id <id> --expect <fingerprint>
```

`ask` also takes `--amount-minor` and `--currency` when money is spent. Other commands:

| Command | What it does |
| --- | --- |
| `cli.py yes --approval-id ID --expect FINGERPRINT` | reads the answer from the person's own terminal |
| `cli.py take-back --approval-id ID` | takes a pending request or a yes back; copies stop authorizing at once |
| `cli.py copy-publish-gate --client-id C --run-id R --approval-id ID --page-id P ...` | copies a decided publish yes into the record Skill 6's publish gate reads |
| `cli.py show --client-id C --run-id R` | prints the campaign and writes `campaign-view-<run>.html` |

Exit codes: `0` done; `2` usage; `3` stepped aside (paired mode); `4` refused, nothing written.

## The Python module

`owner.OwnerApprovals` implements the frozen `Approvals` interface that F03's own check uses:

- `read(client_id, approval_id)` — the `approval` shape as it stands now (revoked, expired and
  already-used are not approved), so `Authority.check` checks the yes again at the moment of
  action.
- `copy_for_publish_gate(client_id, run_id, approval_id, page_ids)` — a `publish_gate` shape
  and the copied record; never creates an approval.
- `ask`, `decide`, `revoke`, `consume`, `check`, `pending` for the local flow.

`owner.show_campaign(records, client_id, run_id, ...)` takes any reader with F04's read calls
(`find`, `get`, `events`). In claude-nine by itself, `standalone/cli.py show` passes the engine's
own store, `store.sqlite3` in the data folder (F57). `owner.FileRecords` reads the two plain
files `stored/records.json` and `stored/events.json` under the same data folder, which
`owner/cli.py show` reads; the engine does not write them.

## Where the files live

The data folder is the 999 install's own, never an OpenClaw or Command Center folder:

- `$UFA_OWNER_DATA_DIR`, else
- macOS `~/Library/Application Support/BlackCEO/999/ultimate-funnel-ai`
- Linux `${XDG_DATA_HOME:-~/.local/share}/999/ultimate-funnel-ai`
- Windows `%LOCALAPPDATA%/BlackCEO/999/ultimate-funnel-ai`

```
approvals/<approval_id>.json        the frozen `approval` shape
approvals/meta/<approval_id>.json   the exact-question fingerprint and local facts
approvals/decide/<approval_id>      written once when the person answers
approvals/used/<approval_id>        written once when the yes is used
publish-approvals/<approval_ref>.json  the copy Skill 6's publish gate reads
campaign-view-<run_id>.html         the plain page file (no script, no outside loads)
```

## Paired mode

When Command Center is present both commands step aside and say where approvals and the view
are, and nothing is recorded: set `UFA_OWNER_MODE=paired` (or `UFA_PAIRED=1`), or put
`mode.json` in the data folder:

```json
{"mode": "paired", "command_center_url": "https://cc.example.com"}
```
