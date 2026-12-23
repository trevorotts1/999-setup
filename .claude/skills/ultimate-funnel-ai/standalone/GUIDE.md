# claude-nine by itself

This is claude-nine working alone on this machine, with 9Router and no Command Center. It is a full way to
use the product, not a lesser one. The paired mode is a different folder; this pack never switches to it.

## What is here

| Part | Where |
| --- | --- |
| The engine, pinned from Skill 86 at the commit in `pack-manifest.json` | `engine/86-ultimate-funnel-ai/` |
| The host of this machine: skills, data folder, 9Router, worker sessions | `nine_host.py` |
| The pack's own engine composition with its real modules, the one dispatcher and the scheduler | `wiring.py` |
| The person's yes, the campaign view and the campaign's plain page | `../owner/` (N02) |
| Checks on a clock, only on the person's yes | `../schedule/` and `tick.py` (N03) |
| The `caf` command | `installer-registration/caf/install_caf.py` (N01), run by `pack.py install` |
| Ads, their SOPs and the picture helpers | `../48-facebook-ad-generator/` and `helpers/45-design-intelligence-library/` |
| The honest parity table | `PARITY.md` |
| What this machine has right now, and what stays a plan | `python3 standalone/cli.py trace` |

## Install

From the 999 checkout: `python3 .claude/skills/ultimate-funnel-ai/standalone/pack.py check`, then
`pack.py install --config-root <claude-nine config folder>`. `pack-manifest.json` lists every file of the
pack with its digest; one file that does not match is refused and nothing is copied. A skill already there
that differs is kept, never overwritten. Run the commands below from the installed `ultimate-funnel-ai` folder.

## One campaign, by chat

Every one of the composition's 70 commands is live here: the same list OpenClaw answers, checked by
`tests/ultimate-funnel-ai/F57/test_parity_commands.py`.

```bash
python3 standalone/cli.py start --client-id client-a --location-id location-a --location-name "Example Company" \
  --offer "Evening class" --timezone America/New_York --currency USD
python3 standalone/cli.py say --client-id client-a --run-id run-a "let me drive"
python3 standalone/cli.py do --client-id client-a --run-id run-a --action page.build --inputs '{"page_key":"main","version":"A"}'
python3 standalone/cli.py say --client-id client-a --run-id run-a "show my campaign"
python3 standalone/cli.py trace --client-id client-a
```

- "let me drive" sets the mode on the campaign, the same command as in paired mode, and one message asks what
  is left: "The app is not turned on for you yet. I can do it here." The owner then drives by chat, one step at
  a time.
- "show my campaign" prints the campaign and writes one plain page file under the install's data folder.
- A message that keeps something for the person (a finished report, a due check that found something) is said
  in the output of the next command.

## The person's yes

Nothing is published, spent, sent or switched on without the person's yes. `approval.ask` (or `do`) prints
one exact question and one line to paste into a separate Terminal window; the yes is accepted only there,
never from a tool call or from a model, is tied to that one action, is used once and has an end time. Take it
back with `cli.py take-back --approval-id ID`. It guards against mistakes; it is not proof against a model
that writes files. Fields, tags and workflows in Convert & Flow are set up by hand when claude-nine stands
alone: Skill 44's write gate only reads a yes that comes from a service this machine cannot forge.

## Checks on a clock

`cli.py checks ask`, then the person gives the yes, then `cli.py checks register`. `register` writes the job
file of this machine's scheduler and prints the one line to paste to start it; nothing is started by code, and
checks run only while the machine is on. `cli.py checks status` and `cli.py checks remove` show and take away
the job. Each run is `tick.py --client ID`: the engine's own scheduler with no model. On a machine with no
supported scheduler the answer is "checks run when you ask".

## The board, the app and the gaps

There is no Command Center here, so there is no board and no app screen. The first time anything runs, the
skill says once: "There is no board here. Say 'show my campaign' to see where things stand." It never
promises a card, a board or an approval in Command Center. `PARITY.md` is the table of what is the same, what
is different and what is not there.

What stays a plan, and why (each is a refusal or a written plan, never a made-up success):

- **Live steps need their skill and settings.** A step whose skill is not installed, or whose settings are
  missing, is refused by name: `trace` lists both.
- **A picture is a plan until the helpers and the key are there.** Skills 45, 66 and 74 and `KIE_API_KEY`
  must be present; without them `picture.make` is refused before anything is reserved or charged.
- **Ads.** Skill 48 writes the batch and the brief. No ad system is connected here, so the person places the
  ads; nothing is launched from this machine.
- **A report is kept, not sent.** There is no e-mail sender; the weekly report is written to a page under the
  run folder and said in chat. `report.send` refuses.
- **A scheduled check is checked again at the moment it runs.** A yes that ran out, was taken back or was
  used does nothing.
- **No department agents.** There are no work orders; claude-nine or the person does each step.
- **No OpenClaw folder is read, and no browser extension is assumed.** Browser work uses the Agent Browser
  through Skill 6 and Skill 71's own session registry; the six conditions `trace` prints are the ones this
  build was accepted on: path roots, secret resolution, session cleanup, seam receipts, local grants and the
  plan-only gaps. A live page write still needs Skill 6's four seams to pass and a receipt for the current
  files; without it Skill 6 refuses and says so.
