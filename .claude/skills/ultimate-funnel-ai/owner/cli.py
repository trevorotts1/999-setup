#!/usr/bin/env python3
"""N02 command line: the person's yes, and "show my campaign", for claude-nine by itself.

  cli.py ask ...                    write one pending request and print the one line to paste
  cli.py yes --approval-id ID --expect FINGERPRINT
                                    read the person's answer from their own terminal
  cli.py take-back --approval-id ID take a pending request or a yes back
  cli.py copy-publish-gate ...      copy a decided yes where Skill 6's publish gate reads it
  cli.py show --client-id C --run-id R
                                    print the campaign and write one plain page file

Exit codes: 0 done; 2 usage; 3 stepped aside (paired mode: approvals and view are in Command
Center); 4 refused and nothing written.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from owner import local, shapes
from owner.approvals import OwnerApprovals
from owner.show import FileRecords, show_campaign

EXIT_OK, EXIT_USAGE, EXIT_STEPPED_ASIDE, EXIT_REFUSED = 0, 2, 3, 4


def _add_data_dir(parser):
    parser.add_argument("--data-dir", default=None, help="the install's own data folder (default: its own place)")


def _build_parser():
    parser = argparse.ArgumentParser(description="The person's yes and show my campaign (claude-nine by itself).")
    sub = parser.add_subparsers(dest="command", required=True)

    ask = sub.add_parser("ask", help="ask the owner one exact yes/no question")
    ask.add_argument("--client-id", required=True)
    ask.add_argument("--location-id", required=True)
    ask.add_argument("--run-id", required=True)
    ask.add_argument("--kind", required=True)
    ask.add_argument("--action", required=True)
    ask.add_argument("--object-kind", required=True)
    ask.add_argument("--object-id", required=True)
    ask.add_argument("--object-revision", type=int, default=None)
    ask.add_argument("--plan", required=True)
    ask.add_argument("--audience", required=True)
    ask.add_argument("--undo", required=True)
    ask.add_argument("--amount-minor", type=int, default=None)
    ask.add_argument("--currency", default="USD")
    ask.add_argument("--expires-at", required=True)
    _add_data_dir(ask)

    yes = sub.add_parser("yes", help="give the yes at the person's own terminal")
    yes.add_argument("--approval-id", required=True)
    yes.add_argument("--expect", required=True, help="the fingerprint printed with the question")
    yes.add_argument("--client-id", default=None)
    _add_data_dir(yes)

    back = sub.add_parser("take-back", help="take a pending request or a yes back")
    back.add_argument("--approval-id", required=True)
    back.add_argument("--client-id", default=None)
    back.add_argument("--reason", default=None)
    _add_data_dir(back)

    copy = sub.add_parser("copy-publish-gate", help="copy a decided publish yes for Skill 6's gate")
    copy.add_argument("--client-id", required=True)
    copy.add_argument("--run-id", required=True)
    copy.add_argument("--approval-id", required=True)
    copy.add_argument("--page-id", action="append", default=[], required=True)
    _add_data_dir(copy)

    show = sub.add_parser("show", help="show my campaign from stored records and write the plain page file")
    show.add_argument("--client-id", required=True)
    show.add_argument("--run-id", required=True)
    show.add_argument("--records-dir", default=None, help="where the stored records and events live")
    _add_data_dir(show)
    return parser


def _run(args):
    if args.command == "ask":
        obj = {"kind": args.object_kind, "id": args.object_id}
        if args.object_revision is not None:
            obj["revision"] = args.object_revision
        amount = None
        if args.amount_minor is not None:
            amount = {"amount_minor": args.amount_minor, "currency": args.currency}
        request = {
            "kind": args.kind, "action": args.action, "object": obj, "plan": args.plan,
            "audience": args.audience, "amount": amount, "expires_at": args.expires_at,
            "undo": args.undo,
        }
        result = OwnerApprovals(args.data_dir).ask(args.client_id, args.location_id, args.run_id, request)
        print(result["message"])
        return EXIT_OK
    if args.command == "yes":
        approved = OwnerApprovals(args.data_dir).decide(args.approval_id, args.expect, client_id=args.client_id)
        print(f"Approved {approved['approval_id']}. The yes is tied to this exact action and can be used once.")
        return EXIT_OK
    if args.command == "take-back":
        revoked = OwnerApprovals(args.data_dir).revoke(args.approval_id, client_id=args.client_id, reason=args.reason)
        print(f"Taken back: approval {revoked['approval_id']} is {revoked['status']} and nothing may use it.")
        return EXIT_OK
    if args.command == "copy-publish-gate":
        gate = OwnerApprovals(args.data_dir).copy_for_publish_gate(
            args.client_id, args.run_id, args.approval_id, args.page_id)
        print(json.dumps(gate, indent=2, sort_keys=True))
        return EXIT_OK
    if args.command == "show":
        folder = Path(args.records_dir) if args.records_dir else local.data_dir(args.data_dir) / "stored"
        result = show_campaign(FileRecords(folder), args.client_id, args.run_id,
                               approvals=OwnerApprovals(args.data_dir), data_dir=args.data_dir)
        print(result["text"])
        print()
        print("Page file: " + result["page_file"])
        return EXIT_OK
    raise shapes.Refusal("no command was given")


def main(argv=None):
    args = _build_parser().parse_args(argv)
    try:
        return _run(args)
    except shapes.SteppedAside as exc:
        print(exc.line)
        return EXIT_STEPPED_ASIDE
    except shapes.Refusal as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
