---
name: drama-studio
description: >
  Drama Studio connects this computer to the client's Drama Studio, prints the
  client's personal link, and starts a drama order that is waiting. Type
  /drama-studio and it shows the link, checks for an order, and starts the run.
  The client answers the questions on the phone and taps Lock it in; the order
  then waits at the studio, and /drama-studio picks it up. Nothing in this skill
  starts by itself: no watcher, no start-up check, no desktop notice and no
  timer, so a new session prints nothing. Pairing is one command, studio.py pair
  ABCD-2345; it prints the studio link, stores a per-machine key on this computer
  alone, and never prints that key. The key lives in ~/.drama-studio/machine.key,
  folder permission 700 and file permission 600, and it is never written into any
  settings file. studio.py link prints and opens the personal link; studio.py
  link --new makes a new one and the old link stops working at once.
  studio_check.py --order asks the studio once and answers in one line: the
  waiting order and its title, no order, or not paired yet. studio_bridge.py poll
  claims one waiting order, replays the client's answers into a run folder, and
  prints the next factory command; factory.py of the sibling
  drama-song-ad-factory skill then drives the stages and the approvals. Every
  approval is asked in the chat, with the thing to approve attached. The whole
  thing ships as a skills-folder plugin: its hooks/hooks.json holds no hook, the
  script permissions live in this skill's allowed-tools, and nothing is written
  to any settings.json. The skill root and the protected state are separate: the
  root is ${CLAUDE_PLUGIN_ROOT}, the state is ~/.drama-studio, and the two never
  mix. The background run, which works with nobody present, stays off until
  Trevor approves that client by name.
allowed-tools: Read, "Bash(python3 ${CLAUDE_PLUGIN_ROOT}/studio.py *)", "Bash(python3 ${CLAUDE_PLUGIN_ROOT}/studio_check.py *)", "Bash(python3 ${CLAUDE_PLUGIN_ROOT}/studio_bridge.py *)", "Bash(python3 ${CLAUDE_PLUGIN_ROOT}/../drama-song-ad-factory/scripts/core/intake_preflight/factory.py *)"
---

# Drama Studio

The Claude Code and claude-nine half of the drama studio: pairing, the client's
personal link, the order check and the run start. Nothing here starts by itself.

On Windows use `py` everywhere `python3` appears below.

## When you are invoked

The argument after `/drama-studio` picks the action. There is no other entry point
and there is never a status report unless the client asks for one.

### `/drama-studio` (no argument)

1. **Print the personal link and open it.** Run
   `python3 ${CLAUDE_PLUGIN_ROOT}/studio.py link` — it mints a link when the
   computer has none, prints `Your Drama Studio link: <url>` and opens it in the
   browser. The link is the client's own; opening it on this computer shows the
   page as the phone would (a QR code the client can scan). If it refuses with
   `AF-DS-PAIR-FAILED … pair this computer first`, this computer has never been
   paired: stop and run **`/drama-studio pair CODE`** below (step 2 would only
   say the same thing more quietly).
2. **Check for a waiting order.** Run
   `python3 ${CLAUDE_PLUGIN_ROOT}/studio_check.py --order` — a fresh check, no
   cache. It prints `ORDER <id> "<title>"`, `NO-ORDER`, or `NOT-PAIRED … pair it
   first` with exit status 3 when this computer has no studio address at all —
   in that case go to **`/drama-studio pair CODE`** below, do not report "no
   order waiting".
3. **An order waits → start it** (same as `start`, below).
4. **No order waits → one line, then offer the questions:** "Tap **Order a new
   video** on your studio page — or answer the questions here." (This is only how
   an order is started. Approvals never need the studio page; see **Approvals
   happen in the chat** below.) If the client
   chooses to answer here, run
   `python3 ${CLAUDE_PLUGIN_ROOT}/../drama-song-ad-factory/scripts/core/intake_preflight/factory.py card --step`
   one question at a time in the terminal, exactly as a Telegram client would
   answer, and lock the order in the same way. The sibling skill's
   `QUICKSTART.md` covers the rest of that talk: saving each reply, answering
   "status", and passing on an error message word for word.

### Approvals happen in the chat

This is binding for every client. Whenever the video work asks the client to
approve something (the script, the songs, the pictures, the characters, the
final video), the ask goes to the client in the chat they are already talking to
the agent in, in the same message as the thing to approve:

- Pictures are shown in the chat as pictures, never only a link or a file path.
- Songs and the script (or any document) are attached as files.
- A video is sent as a link the client can tap and watch right there.

An ask with nothing attached, or one that sends the client to the studio page or
the Command Center, is a defect. The studio page only mirrors what was sent in
the chat. The client never has to open it to approve, and if the page is down or
was never set up, the chat approval still works. When the client says "approved",
"yes" or "keep number 2", that is the answer; record it and go on. Turning
on the background run below is an operator setting, not an approval gate for the client.

### `/drama-studio link`

Print and open the personal link (`studio.py link`). No new link is made when one
exists.

### `/drama-studio link new`

Make a new link (`studio.py link --new`), print and open it. The old link stops
working immediately. Only do this when the client asks for a new link.

### `/drama-studio start`

1. `python3 ${CLAUDE_PLUGIN_ROOT}/studio_bridge.py poll --skill-root ${CLAUDE_PLUGIN_ROOT}/../drama-song-ad-factory --runs <runs-dir>`
   — checks in, claims one waiting order, replays the client's answers into the
   run folder one at a time with `factory.py card --step`, and prints one JSON
   line with the order id, the run folder and the next command. There is no such
   line when no order waits, when another run holds the order, or when an answer
   needs a second look from the client.
2. Run the printed next command and continue the normal skill-75 stage loop with
   `factory.py next` until the first approval stop (script, song pick or
   storyboard). Every approval goes to the client right here in the chat, with
   the thing to approve attached: pictures shown in the chat, songs and the
   script as files, the video as a link they can tap and watch. The studio page
   also shows it, but the client never has to go there. The client's reply in the
   chat is the answer, and it is final.

### `/drama-studio pair CODE`

One code, one time. The operator issues it and the client hands it over (the
install guide calls this the pairing code: four and four, `ABCD-2345`, no
look-alike characters). Ask the client to paste it straight from wherever they
received it.

1. `python3 ${CLAUDE_PLUGIN_ROOT}/studio.py pair <CODE>` — burns the one-time
   code, stores the machine key (600) in `~/.drama-studio/`, never prints it.
   **No `--studio` flag is needed.** The command finds the studio address on its
   own, in this order: `--studio URL` if given, then `DRAMA_STUDIO_URL`, then
   the address already stored in `~/.drama-studio/studio.url`, and finally this
   distribution's own address, `https://studio.zerohumanworkforce.com`. That
   last one is why the plain command above works on a computer that was never
   paired during install. It writes the address it used back to `studio.url`.
2. Then show the link: the pair step mints one when the computer has none and
   prints it; open it the same way as `link`.
3. **If it refuses.** Read the refusal — it is the whole instruction:
   - `AF-DS-PAIR-SHAPE` — the code is not four and four. Read it back to the
     client character by character; ask for it again.
   - `AF-DS-PAIR-FAILED` with a code name or an error type — the code was
     already burned, expired or never existed, or the studio could not be
     reached. Run the command again once; if it still refuses, ask the operator
     for a fresh code.
   - `AF-DS-PAIR-FAILED … this build carries no studio address` — only a build
     with no default address can say this. Ask the operator for the studio
     address and run the command once more with `--studio URL`, or set
     `DRAMA_STUDIO_URL` for this session. **Never invent an address**, and
     never hand the client an exit code as an answer: tell them in words that
     the pairing needs one more piece from the operator.
4. The code is consumed by this one call and is never printed back. Pairing this
   computer a second time needs a fresh code and writes a fresh key over the one
   already here, so only do it on the client's say-so.

The background runner is described under Reference; nothing in this procedure
asks the client to run it.

## Commands

```bash
# this skill — the root is the folder holding this file
python3 "${CLAUDE_PLUGIN_ROOT}/studio.py" pair ABCD-2345              # burn a one-time code, then show the link
python3 "${CLAUDE_PLUGIN_ROOT}/studio.py" pair ABCD-2345 --studio URL # same, naming the studio address explicitly (rare)
python3 "${CLAUDE_PLUGIN_ROOT}/studio.py" link                        # print and open the personal link
python3 "${CLAUDE_PLUGIN_ROOT}/studio.py" link --new                  # make a new link (old one stops working)
python3 "${CLAUDE_PLUGIN_ROOT}/studio_check.py" --order               # fresh order check: ORDER <id> "<title>" | NO-ORDER | NOT-PAIRED (exit 3)
python3 "${CLAUDE_PLUGIN_ROOT}/studio_check.py" --print-root          # print the skill root, refuse a wrong one
python3 "${CLAUDE_PLUGIN_ROOT}/studio_bridge.py" poll --skill-root "${CLAUDE_PLUGIN_ROOT}/../drama-song-ad-factory" --runs <runs-dir>   # claim one order, replay the answers
# the sibling skill — the drama factory that runs the stages
python3 "${CLAUDE_PLUGIN_ROOT}/../drama-song-ad-factory/scripts/core/intake_preflight/factory.py" card --step
python3 "${CLAUDE_PLUGIN_ROOT}/../drama-song-ad-factory/scripts/core/intake_preflight/factory.py" next --run-dir <run folder>
```

Windows: replace `python3` with `py`.

---

# Reference

For anyone changing these scripts. Running `/drama-studio` never needs it.

## What is in this folder

| File | What it does |
| --- | --- |
| `studio.py` | `pair` and `link` |
| `studio_check.py` | `--order`, the fresh order check |
| `studio_bridge.py`, `studio_claim.py` | `poll`: claims a waiting order and replays the client's answers. The list of claimed orders is `studio.db` in the state folder |
| `approvals_bridge.py` | copies an approval to the studio page and reads the answer given there |
| `option3_runner.py` | the background run, **off** (below) |
| `heartbeat.py` | `uninstall` takes the old desktop-notice timer off a computer, `status` says whether it is there |
| `hooks/hooks.json` | holds no hook (below) |
| `.claude-plugin/plugin.json` | makes the folder a plugin |
| `prove/` | the checks (below) |

It is a skill folder of small Python scripts, not a product: no framework, no
bundler, no scheduler, no dashboard.

## Nothing starts by itself

- **No start-up check.** `hooks/hooks.json` stays, with no hook in it, because the
  skills refresh copies files over an installed copy and deletes none: the empty
  file is what switches the old hook off there.
- **No watcher.** There is no `monitors/` folder.
- **No desktop notice and no timer.** `studio_check.py --desktop` is refused.
- **An old Mac install is cleaned.** Each update by the 999 repository's
  `scripts/auto-update-mac.sh` removes the old `monitors/` folder, stops its
  watchers and takes the old timers off. The client's orders, key and run folders stay.

A waiting order is picked up by `/drama-studio`. On a computer that also has the
sibling skill's order bridge on a timer, that timer can pick it up first. The
sibling skill's engine has a silent keep-alive too, and it is off until Trevor says
go. Both are in `../drama-song-ad-factory/timer-artifacts/README.md`.

`studio_check.py` still holds two checks that run only when someone types them.
`/drama-studio` uses neither:

- `--hook` reads a session's start-up JSON on stdin and prints one line per
  waiting order per session. It answers `source` `startup` alone and is silent,
  with exit status 0, on a resume, a clear and every error. It takes ten seconds
  at most, three of them for the network, and stays off the network when the last
  check was less than sixty seconds ago.
- `--watch --every 120` looks for an order every 120 seconds and prints one line
  per order, on a computer that is set to watch; on any other it does nothing.
  `--claim r_123` marks an order as picked up, so it is not printed again. If the
  host does not honour this skill's allowed-tools, the watch says so and stops.

## What it talks to

| Route | Caller here | Request | Response it reads |
| --- | --- | --- | --- |
| `POST /api/studio/pair` | `studio.py pair` | `{ code, computer_name, os, tools }` | `{ ok, client_id, key }` — the key appears once |
| `POST /api/studio/link` | `studio.py link` | `{ rotate }` | `{ link }` |
| `POST /api/studio/checkin` | `studio_check.py` | `{ orders: true }` | `{ line }` — `DRAMA_ORDER r_123 "Spring Sale"` or `null` |

`studio_bridge.py` lists its own routes at the top of the file. A refusal is always
`{ ok: false, code, message }`. The key travels in the `x-ds-key` header, never in a
query string.

## State, root and allowed-tools

| Piece | Where | Who sets it |
| --- | --- | --- |
| Skill root | `${CLAUDE_PLUGIN_ROOT}` (the folder holding this file) | the plugin loader; `--print-root` refuses a wrong one with `AF-DS-ROOT` |
| Protected state | `~/.drama-studio/` (folder 700) | this skill; `machine.key`, `studio.url`, `client.url` and `state.json`, 600 each, and `studio.db` |
| allowed-tools | the frontmatter above | the script permissions (`studio.py`, `studio_check.py`, `studio_bridge.py`, the sibling `factory.py`) plus `Read` — nothing else |

The root and the state are different folders on purpose: the root is code, the state
is the client's. The key is in the state and never in a settings file.

## Checks

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/prove/prove_plugin_behaviour.py"   # pairing, the start-up check, this page
python3 "${CLAUDE_PLUGIN_ROOT}/prove/prove_option2_monitor.py"    # nothing starts by itself; the typed watch
python3 "${CLAUDE_PLUGIN_ROOT}/prove/prove_option3_runner.py"     # the background run
python3 "${CLAUDE_PLUGIN_ROOT}/prove/prove_heartbeat.py"          # the old timer can only be removed
python3 "${CLAUDE_PLUGIN_ROOT}/prove/prove_user_agent.py"         # the User-Agent the studio accepts
#   exit 0 = every check passed and every planted-bad control was caught
#   exit 2 = a named check failed, or a planted-bad control stayed green (vacuous)
#   exit 3 = the prover could not run
python3 "${CLAUDE_PLUGIN_ROOT}/prove/test_ds_u02a.py"             # the words a client can read
```

They run the real scripts in a temporary folder against fakes. They install, load
and enable nothing, and reach no real studio.

## The background run, off

It starts with nobody present, so it is the highest-risk mode. `option3_runner.py`
does **nothing** until Trevor has approved that one client **by name** and the approval
is in `~/.drama-studio/option3-approval.json`. Until then `check` exits 0 silently: no
order lookup, no lock, no child process, no spend.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/option3_runner.py" status      # off, or the approved client, cap and root
python3 "${CLAUDE_PLUGIN_ROOT}/option3_runner.py" plan        # print the one command it would run (refused while off)
python3 "${CLAUDE_PLUGIN_ROOT}/option3_runner.py" check       # look for an order and run it; silent while off
python3 "${CLAUDE_PLUGIN_ROOT}/option3_runner.py" print-job   # a launchd job as text; installs nothing
```

An approved run has five safeguards, each proven by its own check: the **scoped command**
(exactly two script allow-rules plus `Read`, `--permission-mode dontAsk`,
`--permission-prompts none`, never the bare flag and never the bypass mode), the **lock**
(`~/.drama-studio/option3.lock.json`, one run at a time, a stale lock reclaimed), the
**per-run cap** (`--max-budget-usd` from the approval; there is no default cap), the
**log receipt** (`~/.drama-studio/option3-runs/`, never the machine key) and the
**selected root** (the child runs in the approved root with
`DRAMA_STUDIO_SELECTED_ROOT` exported and no `CLAUDE_CONFIG_DIR` override).

It **installs nothing, loads nothing and writes no approval**. A job made from
`print-job` does not last on a Mac: the update takes it off with the other old timers.

## Deliberate limits

- **No settings write, ever.** The script permissions are the allowed-tools above.
- **No version in `plugin.json`.** The number is in `VERSION`, and the release writes it.
