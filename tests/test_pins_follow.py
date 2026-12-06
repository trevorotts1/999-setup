#!/usr/bin/env python3
"""pins-follow discriminates: a newer stamp makes it say `behind`, not `current`.

Run: python3 -I tests/test_pins_follow.py

The mutation is one line of .claude/skills/kiss/VERSION, restored in finally.
No network: without --onboarding the helper kind reports undetermined, which is
the documented non-pass and does not affect the release-pin assertion.

Two claims:
  1. every pin-kind table row exists and ENGINE-PIN is stated as excluded;
  2. bumping a shipped stamp flips release-pin / bundle-digests /
     bundled-components to `behind` and the check exits 10 (behind), then
     restoring it returns 0 (current).
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "pins-follow.py")
STAMP = os.path.join(ROOT, ".claude", "skills", "kiss", "VERSION")


def run(*args):
    return subprocess.run([sys.executable, "-I", "-B", SCRIPT, *args],
                          capture_output=True, text=True, cwd=ROOT)


def main():
    table = run("--table")
    assert table.returncode == 0, table.stderr
    for kind in ("release-pin", "bundle-digests", "bundled-components", "helper-deps",
                 "vercel", "sf-prover-pin", "canonical-renderer-pin", "engine-pin",
                 "council-vendoring", "dist02-source", "root-stamps"):
        assert re.search(r"\|\s*\d+\s*\|\s*`%s`" % re.escape(kind), table.stdout), kind
    engine = [ln for ln in table.stdout.splitlines() if "`engine-pin`" in ln][0]
    assert "EXCLUDED" in engine and "#4074" in engine, engine

    pristine = run("--check")
    # Without an onboarding checkout the helper kind is undetermined (exit 2,
    # documented as NOT a pass); that must not mask the content kinds.
    assert pristine.returncode in (0, 2), "pristine tree must not be behind:\n" + pristine.stdout
    for kind in ("release-pin", "bundle-digests", "bundled-components"):
        assert f"KIND {kind} status=current" in pristine.stdout, kind

    original = open(STAMP, encoding="utf-8").read()
    try:
        with open(STAMP, "w", encoding="utf-8") as handle:
            handle.write("9.9.9\n")
        behind = run("--check")
    finally:
        with open(STAMP, "w", encoding="utf-8") as handle:
            handle.write(original)

    assert behind.returncode == 10, "a newer stamp must exit 10, got %d:\n%s" % (
        behind.returncode, behind.stdout)
    for kind in ("release-pin", "bundle-digests", "bundled-components"):
        assert f"KIND {kind} status=behind" in behind.stdout, kind
    assert "kiss 1.0.0 -> 9.9.9" in behind.stdout, behind.stdout
    assert run("--check").returncode in (0, 2), "restored tree must not be behind"
    print("PASS pins-follow discriminates (behind on a newer stamp, current when restored)")


if __name__ == "__main__":
    main()
