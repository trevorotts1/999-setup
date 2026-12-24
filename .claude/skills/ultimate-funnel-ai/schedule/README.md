# N03 — Scheduled checks on the person's yes (claude-nine by itself)

Standing alone there is no Command Center job to run the product schedule. This folder fills that seam,
and only on the person's yes. In paired mode (Command Center present) nothing here takes over: every
command steps aside and says the schedule is run by Command Center's job (F52).

**The honest limit.** Never promise a time from a machine that may be switched off. A registered job
runs only while the machine is on and only while the person's yes is current; with no schedule, or on a
machine with no supported scheduler (Windows until Trevor says otherwise, decision 51), every report says
**"checks run when you ask"** and no time is promised.

## What one yes does

The person's yes is N02's record (`owner/`), one exact question answered at the person's own terminal.
For scheduled checks the question's object id names the times, `schedule:15m:0700:mon:0900`:

| Part | Meaning | F50 default |
| --- | --- | --- |
| `15m` | health-check cadence, minutes 1 to 59 | 15 |
| `0700` | local time of the daily import | 07:00 |
| `mon` | weekday of the weekly report | mon |
| `0900` | local time of the weekly report | 09:00 |

The question is `kind: automation_write`, `action: schedule.register`, `object: {kind: job, id: <that id>}`.
`register` refuses unless the approval is **approved** now (not pending, revoked, expired or used) and its
object id parses to the times; there is no way to register times the person did not see.

## Commands

Run from the repository root with `python3`:

```
python3 .claude/skills/ultimate-funnel-ai/schedule/cli.py ask \
  --client-id client-a --location-id location-a --run-id run-a \
  --expires-at 2027-01-01T00:00:00Z

python3 .claude/skills/ultimate-funnel-ai/owner/cli.py yes --approval-id <id> --expect <fingerprint>

python3 .claude/skills/ultimate-funnel-ai/schedule/cli.py register \
  --client-id client-a --approval-id <id> --tick-script <path to F50 tick.py>

python3 .claude/skills/ultimate-funnel-ai/schedule/cli.py status --client-id client-a

python3 .claude/skills/ultimate-funnel-ai/schedule/cli.py remove --client-id client-a

python3 .claude/skills/ultimate-funnel-ai/schedule/cli.py take-back \
  --client-id client-a --approval-id <id>
```

`ask` prints N02's message and the one line to paste into a separate Terminal window, outside the
claude-nine session. `register` writes one job with the machine's own scheduler; `remove` takes away
exactly what was registered; taking the yes back (through `take-back`, or N02's `take-back` followed by
any `status`, `run` or `report`) removes the job. Exit codes: `0` done; `1` the tick failed; `2` usage;
`3` stepped aside (paired mode); `4` refused, nothing written.

**A registered job is not started yet.** `register` only writes the job, which starts at the next login.
Its result line, and the `start_line` key of `core.register`, give the one line the person pastes into
their own terminal to start it now; `remove` and `take-back` give the matching line (`stop_line`) that
stops a job that has started. This code never runs any of these lines:

| | Start it now | Stop it |
| --- | --- | --- |
| Mac | `launchctl bootstrap gui/$(id -u) <plist path>` | `launchctl bootout gui/$(id -u)/<label>` |
| Linux | `systemctl --user daemon-reload && systemctl --user enable --now <timer name>` | `systemctl --user disable --now <timer name>` |

A plist path with a space in it is quoted. Until the first run is recorded, `status` says "registered, not
started yet".

`cli.py run --client-id client-a` (and `schedule.runner.run_once`) is the scheduled wake. It calls F50's
tick (`ufa/operations/scheduler/tick.py --client <client_id>`, no model) under F04's one-writer lease
(`leases.take_lease` / `give_back`, lease shape `{client_id, name, holder, epoch, until}`, name
`ufa-schedule-runner`), records its time and result in the install's own state, and catches up a missed
window **once**: many missed windows become one tick, the window marker moves to the present, and the
same window is never replayed. A local file lease (`LocalLeases`, same rules as F04's store) is used when
no F04 store is passed; F57 can pass the real store.

The tick script is named by `--tick-script`, the `UFA_TICK_SCRIPT` setting, or the registered settings;
F57 packages the engine and sets it. Nothing here is a model call.

## Where the job and its files live

- Data folder: N02's install folder, `$UFA_OWNER_DATA_DIR`, else the install's own folder
  (`Library/Application Support/BlackCEO/999/ultimate-funnel-ai` on a Mac,
  `${XDG_DATA_HOME:-~/.local/share}/999/ultimate-funnel-ai` on Linux).
- `schedule/registered.json`: one record for each client's registered job — approval, times, files with
  their SHA-256, and the run times and missed-window counts recorded by each run.
- **Mac (launchd):** `Library/LaunchAgents/com.blackceo.ultimate-funnel-ai.checks.<client>.plist`, built as
  text with `plistlib` and parsed as a plist by the tests; `StartInterval` is the approved cadence, and
  `RunAtLoad` is false.
- **Linux (systemd user timer):** `~/.config/systemd/user/ufa-checks-<client>.service` and `.timer` plus the
  `timers.target.wants/<timer>` link; `OnCalendar` is the approved cadence and `Persistent=true`.
- Nothing is loaded, enabled or started by this code or by its tests: registration is the written job
  file and removing it unlinks exactly the recorded files (their SHA-256 must still match). Starting and
  stopping the job is the person's own pasted line.

The job text is checked before anything is written: no secret value and no OpenClaw path may appear in
it, and a job that would name either is refused and nothing is written.

## The rows, and where they live

| Row | Where |
| --- | --- |
| N03-A1 no job without a current yes naming the times; take-back removes it | `core.register` checks the N02 approval status and `_yes_times`; `core.take_back`; `report`/`run_once` reconcile a revoked or expired yes and remove the job |
| N03-A2 launch agent on a Mac, user timer on Linux, built as text and parsed with a scratch home; nothing loaded or started | `jobs.job_files`, `jobs.scheduler_for`; tests parse the plist (`plistlib`) and the timer/service (`configparser`) under a scratch home |
| N03-A3 tick with no model under the one-writer lease, run time recorded, missed window caught up once | `runner.run_once`, `runner.LocalLeases`, `runner._window`; tests run a stand-in tick script under a scratch home |
| N03-A4 "checks run when you ask" with no schedule or no supported scheduler; no promised time | `core.report`, `runner.run_once`, `jobs.unsupported_line`, `ASK_LINE` |
| N03-A5 no secret or OpenClaw path in the job file; remove takes away exactly what was registered | `jobs.text_problems`, `jobs.check_job_text`, `core.remove`, `core._unlink_record` |

Tests: `tests/ultimate-funnel-ai/N03/test_*.py`, one file for each row (`python3 -m unittest discover
-s tests/ultimate-funnel-ai/N03 -p "test_*.py" -v` from the repository root, or through `ufa_offline.sh`).
