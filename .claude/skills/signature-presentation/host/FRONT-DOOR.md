# The front door: what a session does with a run

For claude-nine and plain Claude Code. `presentation-999` below is
`bin/presentation-999` in this skill folder. The builder is one program that runs in the
background. This session starts it, shows how it is going, and shows its questions. That
is all it does.

## Start it, or carry on with it

    presentation-999 --start --run-dir <RUN_DIR>

It works on a run that was started here, in OpenClaw, or anywhere else. Finished work is
never made twice. If the builder is already running, nothing new is started.

**Never write slides, prompts, copy or the speech yourself, and never start helper agents
to write them.** The builder makes each piece with one direct call to the writer, many at
once. Helper agents are only for a few judgment jobs.

## Show the person how it is going

    presentation-999 --status --run-dir <RUN_DIR>

Run it when the session starts, each time the person writes, and after every answer. It
gives JSON:

- **`progress`**: one line. Show it word for word.
- **`questions`**: every open question. For each one, call the question box tool,
  `AskUserQuestion`, with the object of the same name. When that object is `null`, or the
  tool is not there, show the `print` words instead: they end with "Type A, B or C."
- **`newest_error`**: show `message` once, word for word, when its `t` is new. It says
  what happened, what to do and what is safe. Add no codes and no file paths.

## The interview answers

Run the interview in this Claude Code session through the same command:
`presentation-999 --interview --run-dir <RUN_DIR> --next`, then
`presentation-999 --interview --run-dir <RUN_DIR> --answer <ID> "<text>"` for
each question, then `--complete`. The person answers by typing in this chat or
by picking in the `AskUserQuestion` box; pass the person's own words (for a
pick, the label the person picked) as `<text>`. For a pick, put the exact
`prompt` text that `--next` printed for that question, unchanged, in the
box's `question` field: a pick counts only for the interview question whose
prompt the box carried. A typed message counts whole for one question, all
its lines included, nothing cut off. It counts for several questions only
where every line reads `name: answer` with the question's own id, label or
prompt, and then each question gets its own named line; plain or numbered
lines are never separate answers. A multi-choice question may be answered
with one choice per line. If a message does not count, ask the person to
answer this one question by itself, or pick it in the box.

The command reads the person's own message from this session's Claude Code
record — a message the person typed, or the person's pick in the question
box — and writes that message, with the record's own message id and time, to
`<RUN_DIR>/working/interview/inbound_messages.jsonl`. It hands that id to the
intake driver, so the finished interview is proven from the person's messages,
never from the helper vouching for itself. The same requester id is kept for
the whole run, also when the person comes back in a new session.
`--owner-msg-id` is no longer needed: if one is passed and this session's
record does not hold it, the command ignores it and says so in plain words.
An answer whose whole text — the person's whole message, a whole
separated part of it, or a pick from a box that asked that question — is
not in this session's record is refused and nothing is saved. Words
inside a sentence never prove a choice.

Outside a Claude Code session (no session record at hand, for example a plain
terminal): the interview runs as it did before, but it cannot be finished
there, because there is no record of the person's own messages to prove the
answers with. `--complete` will refuse the unproven answers.

## Save the answer

    presentation-999 --decide --run-dir <RUN_DIR> --id <id> --unit <unit> --choice <letter>

Use the letter the person picked, or the words the person typed. Never answer for the
person, and never pick "publish" or a money question on your own. The first answer wins.
If the person already answered somewhere else, this prints "Already answered: B." Show
that line and go on. A box that is still open on the screen can be left alone.

## When nobody is typing

The builder sends a notice on this computer when a question opens: "Your deck needs you.
Tap to answer." The link in it opens the question with its pictures and takes the answer
with no session open. Its address comes from `PRESENTATION_DECISION_BASE_URL` (or
`PRESENTATION_PAGE_BASE`). A computer with no desktop shows no notice; the card and the
next `--status` do.

While the builder is running, `--status` shows the question but no page link. The link
arrives in the notice the builder sends when the question opens, and nowhere else, so
keep that notice. When the builder is not running, `--status` sends the notice itself
and shows the link.

## What keeps a run going

The first time a run starts, the skill starts a small helper beside the builder. The two
check on each other every 60 seconds. If the builder stops, the helper starts it again
within 60 seconds, and the run goes on from the same spot. Finished work is never made
twice.

The skill also sets up this computer's own timer for a restart: launchd on a Mac, a
systemd user timer or a crontab line on Linux. On a Mac it is written to your Launch
Agents folder and begins working at your next login. After a restart the timer brings the
helper back, and the helper brings the builder back. On a computer with no timer, the
helper still brings the builder back while the computer is on.

If the builder keeps stopping before it finishes anything, after three stops in a row it
waits 10 minutes between starts and asks you one question: "I keep having to restart and
I am not getting further." The first time it finishes a piece, the question closes by
itself.

## Who does the writing

- **claude-nine:** the local router at `ANTHROPIC_BASE_URL`. The builder asks it for a
  DeepSeek Direct model first and an OpenRouter model second. No key is looked for.
  `presentation-999 --models` shows the picks from the router's live list, for free.
  The second pick is an OpenRouter model even when the router lists an Ollama flash
  model first. `openrouter_is_second` says whether that held.
- **Plain Claude Code:** `DEEPSEEK_API_KEY` first, then `OPENROUTER_API_KEY`. Each one is
  taken from the session (put it in the `env` part of `~/.claude/settings.json`), or from
  the person's own `API docs.md`. With neither, the build still starts and asks one
  question about it.

## Written down for the next person who works on this

- **The question box.** Its exact name is `AskUserQuestion`: read on 24 December 2026 in
  the Claude Code tools page and in the installed build 2.1.355. Its shape is from the
  Agent SDK page "Handle approvals and user input": `questions`, each with `question`,
  `header` (12 letters at most), `multiSelect` and two to four `options` with a `label`
  and a `description`. Helper agents cannot use it. Not tried yet in a live session.
- **Where plain Claude Code keeps a writer key.** We found no setting made for it. The
  `env` part of `settings.json` is the place. The settings page says it sets variables
  "for every session and its subprocesses", so the builder gets them.
- **How this copy is made.** By `scripts/sync_presentations_to_999.py` in
  `openclaw-onboarding`, never by hand. `VENDORED.md` has the source commit. Only these
  are 999's own: `host/`, `bin/presentation-999`, `tests/`, and the front door lines in
  `SKILL.md`.
- **How the tests here run.** `python3 -m pytest .claude/skills/signature-presentation/tests`
  from the top of the repository. No GitHub check runs them yet.
