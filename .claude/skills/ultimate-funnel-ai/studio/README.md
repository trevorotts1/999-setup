# F122 — the claude-nine door for Funnel Studio

This folder tells claude-nine how to reach the Funnel Studio app (N1). It maps three
sentences to the app's signed interface calls, sent through Command Center's local
forwarder (F120) when Command Center is on this machine. It changes nothing in the rest
of Skill 86: with the app off, phase one's 999 skill behaves exactly as before.

## The one instruction file

Use this file when the person in claude-nine asks one of the mapped sentences below.
Each sentence makes **exactly one** interface call through Command Center's forwarder,
carrying the **original request key** for that request:

| The person says | One call | What happens |
| --- | --- | --- |
| "open my funnel app" | `owner_link` | The app returns the owner's one-use, ten-minute link. Hand the link to the owner as it is; do not shorten, rewrite or paste it anywhere else. |
| "let me drive" | `owner_link` | Same call as above: hand the returned link to the owner so they can drive. |
| "have the app build that page" | `start_chat` | Hand the work to the app with the person's own words and the page in hand (`page_ref`, or `null`). The app's agent does the job. Never also run that job in this session and never start it a second time. |
| "what did the app finish?" | `read_chat` (or `read_events` when no chat is in hand) | Read the chat's state, latest words, cards and waiting question, or the app's events, and say what the app finished. |

"Have the app build that page" continues the chat in hand when there is one (`chat_id`),
otherwise `chat_id` is `null` and the app starts one. "What did the app finish?" uses
`read_chat` with that chat's id; with no chat in hand it uses `read_events` with
`after: null`.

## Through Command Center's forwarder

The app's doors are reached only through Command Center's local forwarder at
`POST <Command Center address>/api/funnel-studio/door`, with the box's own bearer token
in the `Authorization` header. Command Center signs the call with its pairing key
(F117) and passes it on; the company comes from that pairing, never from this call.

- The Command Center address comes from `UFA_COMMAND_CENTER_URL` (or `--command-center-url`).
- The box's own token is read by name from `MC_API_TOKEN` (or `--token-env` names another
  variable). Its value is never printed, stored or included in an error message.
- A redirect is never followed, so the token reaches no other address. The answer is then
  `state: "refused"` with `failure_code: "redirect_refused"`; say its `message` as it is.
- Every call body has `version: 1`, `call`, `request_key`, `door: "claude-nine"` and its
  call's own fields. Never add `company_id`; never call the app directly; never add a key.
- A mapped sentence makes one call. Keep the `request_key` the person's request was given;
  never replace it on a retry. No call can decide an approval.

Run it from the repository root:

```bash
python3 .claude/skills/ultimate-funnel-ai/studio/door.py route \
  --sentence "have the app build that page" \
  --request-key req-2026-12-23-1 \
  --words "Build the page for the evening class." \
  --page-ref page-1

python3 .claude/skills/ultimate-funnel-ai/studio/door.py route \
  --sentence "what did the app finish?" --request-key req-2026-12-23-2
```

The command prints one JSON answer. `state: "done"` carries the app's answer (and the
owner's `link` for `owner_link`). `state: "app_off"` carries the exact sentence below.

## After a lost connection

Hand the work to the app and read the result. If the connection drops after a call was
sent, or Command Center says the app's answer did not arrive, **do not send it again** and do not run the job locally:

1. The door reads status once: `read_chat` when a chat is in hand, otherwise `read_events`.
2. Say what the status read shows. If the status read also fails, say the app cannot be
   reached right now and that the work is saved there; read status again later.
3. Never resend the write in this session, and never start the job a second time. A
   repeated call with the same request key returns the first answer instead of sending again.

## When there is no Command Center, or the app is off

A machine with no Command Center pairs once with its own one-time code (made for that
company in the app's admin and entered once on that machine). Until it is paired, or
while the app is off for this company, make no forwarder call and say exactly:

> The app is not turned on for you yet. I can do it here.

Then do the work in chat with the rest of phase one's 999 skill, unchanged: the paired
adapter (`paired/paired_adapter.py`), the owner commands (`owner/`) and the schedule
commands (`schedule/`) behave exactly as before.

## Boundaries

- Never read or write a folder of OpenClaw or any other installation; this folder opens
  no file at all and reads only the two named environment settings.
- Never write a secret value anywhere: no key, token or link value in a file, a log or a
  result except the owner's link returned once to hand to the owner.
- Never run an engine command, build a page or start a job locally for a mapped request.
- This folder changes no bundle count, no digest and no release pin; it adds no
  registration, version marker or changelog line.
