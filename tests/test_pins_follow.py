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
    presentation_bytes_rule()


def presentation_bytes_rule():
    """Set PINS_ONBOARDING to an Onboarding checkout (any commit whose vendored
    Presentations bytes equal this tree). A record-only commit move must read
    current; one changed vendored byte must read behind. Skipped without it."""
    onb = os.environ.get("PINS_ONBOARDING")
    if not onb:
        print("SKIP presentation-vendoring byte rule (set PINS_ONBOARDING to an onboarding checkout)")
        return
    vendored = os.path.join(ROOT, ".claude", "skills", "signature-presentation", "VENDORED.md")
    text = open(vendored, encoding="utf-8").read()
    fake = "0" * 40
    other = re.sub(r"(Source commit: `)[0-9a-f]{40}", r"\g<1>" + fake, text)
    assert other != text, "VENDORED.md has no Source commit line"
    victim = None
    for base, _dirs, files in os.walk(os.path.join(ROOT, ".claude", "skills", "signature-presentation")):
        for name in sorted(files):
            if name.endswith(".md") and name != "VENDORED.md":
                victim = os.path.join(base, name)
                break
        if victim:
            break
    assert victim, "no vendored file to mutate"
    original = open(victim, "rb").read()
    try:
        with open(vendored, "w", encoding="utf-8") as handle:
            handle.write(other)  # recorded commit differs from onboarding HEAD, bytes equal
        rec = run("--check", "--onboarding", onb, "--ref", "HEAD")
        assert "KIND presentation-vendoring status=current" in rec.stdout, rec.stdout
        with open(victim, "wb") as handle:
            handle.write(original + b"x")
        mut = run("--check", "--onboarding", onb, "--ref", "HEAD")
        assert "KIND presentation-vendoring status=behind" in mut.stdout, mut.stdout
        assert run("--presentation-bytes", "--onboarding", onb).returncode == 1
    finally:
        with open(victim, "wb") as handle:
            handle.write(original)
        with open(vendored, "w", encoding="utf-8") as handle:
            handle.write(text)
    print("PASS presentation-vendoring: record-only move is current, one changed byte is behind")


if __name__ == "__main__":
    main()
