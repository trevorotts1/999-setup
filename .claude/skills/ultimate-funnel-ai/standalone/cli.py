#!/usr/bin/env python3
"""claude-nine by itself: one campaign on this machine, by chat.

  cli.py start  --client-id C --location-id L --location-name NAME --offer NAME --timezone TZ --currency CUR
                                         start a campaign, or say which one is already there
  cli.py say    --client-id C --run-id R "let me drive"
                                         one of the fixed phrases, or "show my campaign"
  cli.py do     --client-id C --run-id R --action page.build --inputs '{...}' [--approval ID]
                                         one step of the engine
  cli.py show   --client-id C --run-id R show my campaign, here and as one plain page
  cli.py trace  [--client-id C]          what this machine has, and what stays a plan
  cli.py yes | take-back ...             the person's own yes (owner/cli.py), from their own terminal
  cli.py checks ask | register | status | remove | take-back ...
                                         checks on a clock (schedule/cli.py), only on the person's yes

Exit codes: 0 done; 2 usage; 3 stepped aside, because this install works with Command Center; 4 refused or not
done, and the line says why.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

if __package__ in (None, ""):
    sys.path[0] = str(Path(__file__).resolve().parent.parent)

from standalone.nine_host import NO_APP, NO_BOARD  # noqa: E402
from standalone.trace import trace  # noqa: E402
from standalone.wiring import compose  # noqa: E402
from owner import cli as owner_cli, local, shapes  # noqa: E402
from owner.approvals import question_lines  # noqa: E402
from owner.show import show_campaign  # noqa: E402
from schedule import cli as schedule_cli  # noqa: E402
from ufa.campaign.commands import doors  # noqa: E402
from ufa.campaign.commands.dispatcher import target_of  # noqa: E402
from ufa.core.contracts import records, tables  # noqa: E402
from ufa.core.contracts.interfaces import Refusal  # noqa: E402

TICK = Path(__file__).resolve().parent / "tick.py"
SHOW = ("show my campaign", "where do things stand")


def start(engine, args):
    """One campaign and the one account it belongs to. An open campaign for the same offer is taken up again."""
    store, client = engine.store, args.client_id
    for campaign in store.find(client, "campaign"):
        if campaign["location_id"] == args.location_id and campaign.get("offer_name") == args.offer:
            print(f"This campaign is already here: {campaign['run_id']}. We go on with it.")
            return campaign["run_id"]
    scope = {"client_id": client, "workspace_id": args.workspace_id, "location_id": args.location_id}
    accounts = store.find(client, "binding")
    if accounts and accounts[0]["location_id"] != args.location_id:
        raise Refusal("this client is already connected to another Convert & Flow account; nothing was started")
    run_id = args.run_id or f"run-{uuid.uuid4().hex[:8]}"
    campaign = records.new("campaign", **scope, run_id=run_id, revision=1, offer_revision=1, build_state="draft",
                           provider_delivery_state="absent", experiment_state="none", working_mode="do_it_for_me",
                           offer_name=args.offer, origin={"door": "claude-nine"}, **({"goal": args.goal} if args.goal else {}))
    with store.transaction(client):
        if not accounts:
            store.put("binding", records.new(
                "binding", **scope, binding_id=f"binding-{args.location_id}", revision=1, location_name=args.location_name,
                brand_id=client, ad_workspace_id=None, ad_account_id=None, channel=None, domain=args.domain, page_id=None,
                dataset_id=None, permitted_operations=sorted(tables.actions()), identity_ref="this-machine",
                last_confirmed_at=records.time_text(engine.now()), timezone=args.timezone, currency=args.currency))
        store.put("campaign", campaign)
    print(f"Started: {args.offer}. Its name here is {run_id}.")
    return run_id


def command(engine, args, **what):
    accounts = engine.store.find(args.client_id, "binding")
    if len(accounts) != 1:
        raise Refusal("start the campaign first; no account is connected for this client")
    return doors.command_for(
        engine.store, args.client_id, args.run_id, binding_id=accounts[0]["binding_id"], source_channel="chat",
        principal={"kind": "agent", "id": "claude-nine"}, request_key=args.request_key or f"chat-{uuid.uuid4().hex}",
        origin={"door": "claude-nine"}, **what)


def carry_out(engine, args, asked):
    result = engine.dispatcher.submit(asked)
    if asked["inputs"].get("working_mode") == "drive_it_myself" or asked["action"] == "campaign.open_workspace":
        engine.host.say_once(args.client_id, NO_APP)
    if asked["action"] == "campaign.open_workspace":
        show(engine, args)
    else:
        print(result["message"])
    if result["state"] != "done" and result["recovery_action"]:
        print(result["recovery_action"])
    for waiting in engine.approvals.pending(args.client_id, args.run_id):
        approval = waiting["approval"]
        if approval["approval_id"] == result["details"].get("approval_id"):
            print("\n".join(question_lines(args.client_id, approval["location_id"], args.run_id, approval["request"])))
            print("Nothing happens until you say yes. Paste this line into a separate Terminal window:")
            print(waiting["answer_command"])
    if result.get("next_actions"):
        print("Next: " + "; ".join(offer["label"] for offer in result["next_actions"]) + ".")
    return 0 if result["state"] == "done" else 4


def show(engine, args):
    shown = show_campaign(engine.store, args.client_id, args.run_id, approvals=engine.approvals,
                          data_dir=args.data_dir, now=engine.now)
    print(shown["text"] + "\n\nPage file: " + shown["page_file"])
    return 0


def _run(args):
    settings = local.paired(args.data_dir)
    if settings is not None:
        raise shapes.SteppedAside(local.stepped_aside_line(settings))
    engine = compose(args.data_dir)
    if args.command == "trace":
        for found in trace(engine, args.client_id):
            print(f"{found['trace']}: {found['what']}: {'yes' if found['there'] else 'no'}. {found['detail']}")
        return 0
    code = 0
    if args.command == "start":
        args.run_id = start(engine, args)
    elif args.command == "show" or (args.command == "say" and " ".join(args.words.lower().replace("'", "").split()) in SHOW):
        code = show(engine, args)
    elif args.command == "say":
        asked = command(engine, args, said=args.words)
        if asked is None:
            print("That is not one of the fixed phrases. Work out which step is meant and use `do`.", file=sys.stderr)
            return 2
        code = carry_out(engine, args, asked)
    else:
        code = carry_out(engine, args, command(
            engine, args, action=args.action, inputs=args.inputs, target=target_of(args.action, args.run_id, args.inputs),
            seen_revision=args.seen_revision, approval_refs=args.approval))
    engine.host.say_once(args.client_id, NO_BOARD)
    for text in engine.host.unread(args.client_id):
        print(text)
    return code


def _parser():
    parser = argparse.ArgumentParser(description="One campaign on this machine, by chat (claude-nine by itself).")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, *, run=True, client=True):
        found = sub.add_parser(name)
        found.add_argument("--client-id", required=client)
        found.add_argument("--run-id", required=run)
        found.add_argument("--request-key", default=None, help="the same key twice is the same request, done once")
        found.add_argument("--data-dir", default=None, help="the install's own data folder (default: its own place)")
        return found

    new = add("start", run=False)
    for name in ("location-id", "location-name", "offer", "timezone", "currency"):
        new.add_argument(f"--{name}", required=True)
    new.add_argument("--workspace-id", default="this-machine")
    new.add_argument("--goal", default=None)
    new.add_argument("--domain", default=None)
    add("say").add_argument("words")
    step = add("do")
    step.add_argument("--action", required=True)
    step.add_argument("--inputs", type=json.loads, default={})
    step.add_argument("--approval", action="append", default=[], help="the id of a yes the person has given")
    step.add_argument("--seen-revision", type=int, default=None, help="the version the person was looking at")
    add("show")
    add("trace", run=False, client=False)
    return parser


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["yes"], ["take-back"]):
        return owner_cli.main(argv)
    if argv[:1] == ["checks"]:
        if argv[1:2] == ["register"]:
            if os.environ.get(local.DATA_ENV) or "--data-dir" in argv:
                print("refused: a scheduled check only knows this install's own data folder, so nothing was registered",
                      file=sys.stderr)
                return 4
            argv += ["--tick-script", str(TICK)]
        return schedule_cli.main(argv[1:])
    try:
        return _run(_parser().parse_args(argv))
    except shapes.SteppedAside as aside:
        print(aside.line)
        return 3
    except (Refusal, shapes.Refusal, records.ContractError) as why:
        print(f"refused: {why}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
