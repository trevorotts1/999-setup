#!/usr/bin/env python3
"""Write tests/ultimate-funnel-ai/F57/onboarding_live_commands.json from an onboarding checkout.

The fixture names the onboarding commit and the live commands of its composed
Engine dispatcher (every name with a real handler), so the F57 parity test can
compare the pack's engine commit and its command list against the onboarding
source the pack was taken from.

Usage:
  python3 -I -B tools/onboarding_live_commands.py --onboarding DIR [--out FILE]
  python3 -I -B tools/onboarding_live_commands.py --onboarding DIR --check [--out FILE]

The commit is `git rev-parse HEAD` of the checkout; the command list is read
from `ufa.campaign.composition.Engine(OpenClawHost(<temporary folder>, settings={"OPENCLAW_ROOT": ...})).dispatcher`.
--check regenerates and compares without writing; exit 1 on any difference.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "tests" / "ultimate-funnel-ai" / "F57" / "onboarding_live_commands.json"
WHAT = "Live commands of openclaw-onboarding 86-ultimate-funnel-ai ufa.campaign.composition.Engine dispatcher"
MADE_FROM = ("openclaw-onboarding at `commit`: Engine(OpenClawHost(<temporary folder>, settings={}), now=...).dispatcher, "
             "every name with a real handler")


def build(onboarding: Path) -> dict:
    commit = subprocess.run(["git", "-C", str(onboarding), "rev-parse", "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    sys.path.insert(0, str(onboarding / "86-ultimate-funnel-ai"))
    from ufa.adapters.access.host import OpenClawHost  # noqa: E402
    from ufa.campaign.composition import Engine  # noqa: E402
    from ufa.core.contracts import tables  # noqa: E402

    with tempfile.TemporaryDirectory() as folder:
        # OPENCLAW_ROOT keeps the host's home inside the scratch folder, never ~/.openclaw.
        engine = Engine(OpenClawHost(folder, settings={"OPENCLAW_ROOT": str(Path(folder) / "openclaw-root")}))
        names = []
        for name in sorted(set(tables.actions()) | set(engine.dispatcher._handlers)):
            handler = engine.dispatcher._handlers.get(name)
            if handler is not None and getattr(handler, "__name__", "") != "_not_here":
                names.append(name)
    return {"what": WHAT, "made_from": MADE_FROM, "commit": commit, "count": len(names), "commands": names}


def dump(doc: dict) -> str:
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--onboarding", required=True, help="openclaw-onboarding checkout")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="fixture file (default: F57 fixture)")
    parser.add_argument("--check", action="store_true", help="compare without writing")
    args = parser.parse_args(argv)
    onboarding = Path(args.onboarding).resolve()
    out = Path(args.out).resolve()
    text = dump(build(onboarding))
    if args.check:
        current = out.read_text(encoding="utf-8") if out.is_file() else None
        if current != text:
            print(f"MISMATCH {out}: differs from onboarding {onboarding}")
            return 1
        print(f"OK {out} matches onboarding {onboarding}")
        return 0
    out.write_text(text, encoding="utf-8")
    doc = json.loads(text)
    print(f"WROTE {out}: commit {doc['commit'][:12]} count {doc['count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
