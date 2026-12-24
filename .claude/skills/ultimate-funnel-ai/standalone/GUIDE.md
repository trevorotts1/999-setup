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

Every one of the composition's 75 commands is live here: the same list OpenClaw answers, checked by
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
- `do` prints a `Details:` line, one JSON object, when the step hands something on: the id of a plan, the brief a
  page is made from, the question that is asked next.
- A step that is about something other than the campaign or a page is told so with `--target-file`, a JSON file.
  `finish.end` and `finish.promote` are about one test: `{"kind": "experiment", "id": "<the test's id>"}`, the same id
  as in the inputs. `snapshot.plan` is about the account: `{"kind": "binding", "id": "binding-<location id>"}`, the
  account `cli.py start` made. `snapshot.install` is about the plan: `{"kind": "binding", "id": "<plan_id>"}`, from the
  `Details:` line of `snapshot.plan`.
- A message that keeps something for the person (a finished report, a due check that found something) is said
  in the output of the next command.

## The person's yes

Nothing is published, spent, sent or switched on without the person's yes. `approval.ask` (or `do`) prints
one exact question and one line to paste into a separate Terminal window; the yes is accepted only there,
never from a tool call or from a model, is tied to that one action, is used once and has an end time. Take it
back with `cli.py take-back --approval-id ID`. It guards against mistakes; it is not proof against a model
that writes files. Fields, tags and workflows in Convert & Flow are set up by hand when claude-nine stands
alone: Skill 44's write gate only reads a yes that comes from a service this machine cannot forge.

Some things only the person may decide: `offer.answer`, `audiences.decide`, `ads.choose`, `test.give_numbers` and `recipe.keep`.
The engine answers that it waits for the owner, and nothing is saved yet: `do` prints the exact words, whole, also when
they are long (up to 2,500 characters), the line to paste and the approval's id. After the yes, send the same command with the
same inputs again and add `--approval ID` (leave out `--request-key`, or give a new one). Other words need a new yes.
One decision at a time: each saved answer makes a new version of the offer, and a yes is for one version.

## A test, from its split to its end

`pages.plan` plans one test for each group. Install version A with `page.install`. On the person's yes `page.publish`
gives the exact clicks; the person makes them in Convert & Flow, `page.publish` is sent again and reads the page live, and
`destination.save` records it as published. Then `split.start`, on the person's yes, puts version B
beside it and splits the visitors evenly. Nothing here reads the visits: the person reads the two lines of the Stats tab,
and `test.give_numbers` keeps them on their yes. `finish.end` closes the test to new visitors, `test.decide` gives the
answer, and `finish.promote` finishes a test that keeps version A, first with the steps the person does by hand and then,
with `"operator_confirmed": true`, by reading the live page. When version B is ahead, `test.decide` answers "wait" here:
it also checks the quality of the sign-ups, which are not counted while the form's fields are made by hand.

`page.unlock` lifts the lock that a `page.restore` which did not verify leaves on
a page: read the live page and settle it first. Two commands are refused here, because what
they stand on is not here: `follow_up.review` needs a follow-up the engine drafted, and follow-ups are made by hand;
`full_funnel.mark` needs a whole funnel the CEO agent started, and there is no such agent.

## Handing over records to be counted

Nothing here reads sign-ups, payments, bookings or attendance out of Convert & Flow by itself. Put the records in a
JSON file, one kind to a file, and hand it over:

```bash
python3 standalone/cli.py count --client-id client-a --run-id run-a --kind payment --file payments.json
```

The file is a list of records, or one record. Each record carries the id it has in the account it came from, and that
id decides whether it is new:

| `--kind` | The record's own id | What else it carries |
| --- | --- | --- |
| `sign_up` | `source_record_id` | `form_id`, `page_key`, `version`, `contact_id`, `channel`, `state`, `environment`, `occurred_at` |
| `payment` | `event_id` | `source`, `event_type`, `transaction_id`, `contact_id`, `status`, `amount`, `environment`, `occurred_at` |
| `booking` | `booking_record_id` | `event_id`, `contact_id`, `calendar_id`, `booking_source`, `occurred_at`, and for an event not known yet `event` (`title`, `starts_at`, `zone`, `owner_id`) |
| `attendance` | `source_record_id` | `booking_record_id`, `attendance_source`, `status`, `occurred_at` |

One payment: `{"event_id": "event-1", "source": "stripe", "event_type": "payment", "transaction_id": "transaction-1",
"contact_id": "contact-a", "status": "succeeded", "amount": {"amount_minor": 9700, "currency": "USD"},
"environment": "live", "occurred_at": "2026-01-05T09:10:00Z"}`.

The same record handed over twice counts once, so a file may be handed over again. The client and the campaign come
from the command; a record that names another one is refused. A record without its own id is refused by that field's
name, and the other records of the file are still counted. Never make up an id or a record.

What the engine already holds decides what it can count. A payment needs nothing before it. A sign-up is taken only
from a form that `form.build` made for this campaign, and that step waits for `form.prerequisites`, which is done by
hand here; until then a sign-up is refused, and nothing is counted. The first booking of an
event brings the event with it, and an attendance needs its booking counted first.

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
