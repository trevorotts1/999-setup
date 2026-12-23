#!/usr/bin/env python3
"""N03 command line: scheduled checks on the person's yes, for claude-nine by itself.

  cli.py ask --client-id C --location-id L --run-id R --expires-at TIME [times flags]
      write the N02 question whose object id names the times and print the paste line for the yes
  cli.py register --client-id C --approval-id A
      register one job with this machine's scheduler, only on the person's current yes
  cli.py status --client-id C
      say where the schedule stands; with none or no supported scheduler: checks run when you ask
  cli.py remove --client-id C
      take away exactly what was registered
  cli.py take-back --client-id C --approval-id A
      the person takes the yes back (through N02) and its job is removed
  cli.py run --client-id C
      one scheduled wake: call F50's tick with no model under the one-writer lease, record the time

Exit codes: 0 done (or nothing to do); 1 the tick failed; 2 usage; 3 stepped aside (paired mode);
4 refused, nothing written.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from owner import shapes  # noqa: E402
from schedule import core, runner  # noqa: E402

EXIT_OK, EXIT_TICK_FAILED, EXIT_USAGE, EXIT_STEPPED_ASIDE, EXIT_REFUSED = 0, 1, 2, 3, 4


def _add_common(parser):
    parser.add_argument("--data-dir", default=None, help="the install's own data folder (default: its own place)")


def _build_parser():
    parser = argparse.ArgumentParser(description="Scheduled checks on the person's yes (claude-nine by itself).")
    sub = parser.add_subparsers(dest="command", required=True)

    ask = sub.add_parser("ask", help="ask the person one exact yes for scheduled checks, naming the times")
    ask.add_argument("--client-id", required=True)
    ask.add_argument("--location-id", required=True)
    ask.add_argument("--run-id", required=True)
    ask.add_argument("--expires-at", required=True)
    ask.add_argument("--health-check-minutes", type=int, default=15)
    ask.add_argument("--import-time", default="07:00")
    ask.add_argument("--report-weekday", default="mon")
    ask.add_argument("--report-time", default="09:00")
    _add_common(ask)

    reg = sub.add_parser("register", help="register one job with the machine's own scheduler")
    reg.add_argument("--client-id", required=True)
    reg.add_argument("--approval-id", required=True)
    reg.add_argument("--home", default=None, help="the home folder to write the job file under")
    reg.add_argument("--platform", default=None, help="override the platform (darwin, linux); tests only")
    reg.add_argument("--tick-script", default=None)
    reg.add_argument("--python", default=None)
    _add_common(reg)

    status = sub.add_parser("status", help="say where the schedule stands")
    status.add_argument("--client-id", required=True)
    status.add_argument("--platform", default=None)
    _add_common(status)

    rem = sub.add_parser("remove", help="take away exactly what was registered")
    rem.add_argument("--client-id", required=True)
    _add_common(rem)

    back = sub.add_parser("take-back", help="take the person's yes back and remove its job")
    back.add_argument("--client-id", required=True)
    back.add_argument("--approval-id", required=True)
    back.add_argument("--reason", default=None)
    _add_common(back)

    run = sub.add_parser("run", help="one scheduled wake: call the tick under the lease and record the time")
    run.add_argument("--client-id", required=True)
    run.add_argument("--platform", default=None)
    run.add_argument("--tick-script", default=None)
    run.add_argument("--python", default=None)
    run.add_argument("--timeout-seconds", type=int, default=300)
    _add_common(run)
    return parser


def _run(args):
    if args.command == "ask":
        times = {"health_check_minutes": args.health_check_minutes, "import_time": args.import_time,
                 "report_weekday": args.report_weekday, "report_time": args.report_time}
        asked = core.ask(args.client_id, args.location_id, args.run_id, expires_at=args.expires_at,
                         times=times, data_dir=args.data_dir)
        print(asked["message"])
        return EXIT_OK
    if args.command == "register":
        result = core.register(args.client_id, args.approval_id, home=args.home, data_dir=args.data_dir,
                               platform_name=args.platform, tick_script=args.tick_script, python=args.python)
        print(result["line"])
        return EXIT_OK
    if args.command == "status":
        result = core.report(args.client_id, data_dir=args.data_dir, platform_name=args.platform)
        print(result["line"])
        return EXIT_OK
    if args.command == "remove":
        result = core.remove(args.client_id, data_dir=args.data_dir)
        print(result["line"])
        return EXIT_OK
    if args.command == "take-back":
        result = core.take_back(args.client_id, args.approval_id, data_dir=args.data_dir, reason=args.reason)
        print(result["line"])
        return EXIT_OK
    if args.command == "run":
        result = runner.run_once(args.client_id, data_dir=args.data_dir, platform_name=args.platform,
                                 tick_script=args.tick_script, python=args.python,
                                 timeout_seconds=args.timeout_seconds)
        print(result["line"])
        if result.get("ran") and result.get("result") != "ok":
            return EXIT_TICK_FAILED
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
