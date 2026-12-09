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
  3. the department map kind (23-c): a map that names a retired pick-up job is
     behind even when onboarding carries no checkout, and the same map with the
     name gone is not named by the retired-name check.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "pins-follow.py")
STAMP = os.path.join(ROOT, ".claude", "skills", "kiss", "VERSION")
DEPT_MAP = os.path.join(ROOT, "23-ai-workforce-blueprint", "skill-department-map.json")
DEPT_MAP_VENDORED = os.path.join(ROOT, "23-ai-workforce-blueprint", "VENDORED.md")
# The operator plumbing Trevor ordered gone (RR-E15a/E15d; orders N1 and N7).
RETIRED = ("rescue-poll.sh", "rescue-supervise.py", "rr_outbox",
           "rescue-rr-box-poll", "rescue-rangers-poll")


def retired_map_lines(path=DEPT_MAP):
    """Lines of the vendored map that name retired pick-up plumbing."""
    with open(path, encoding="utf-8") as handle:
        return [line for line in handle
                if any(name in line for name in RETIRED)]


def run(*args):
    return subprocess.run([sys.executable, "-I", "-B", SCRIPT, *args],
                          capture_output=True, text=True, cwd=ROOT)


def main():
    table = run("--table")
    assert table.returncode == 0, table.stderr
    for kind in ("release-pin", "bundle-digests", "bundled-components", "helper-deps",
                 "vercel", "sf-prover-pin", "canonical-renderer-pin", "engine-pin",
                 "council-vendoring", "dist02-source", "root-stamps", "department-map"):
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
    department_map_rule()
    presentation_bytes_rule()


def department_map_rule():
    """23-c: the vendored map names no retired pick-up job.

    Evidence form: count the map lines that name a retired name (1 on main,
    0 on the branch), and prove the pins-follow kind discriminates: one
    injected name must read behind with no onboarding checkout; the clean map
    must name nothing retired."""
    assert not retired_map_lines(), retired_map_lines()
    original = open(DEPT_MAP, encoding="utf-8").read()
    try:
        with open(DEPT_MAP, "w", encoding="utf-8") as handle:
            handle.write(original.rstrip().rstrip("}").rstrip()
                         + ',\n  {\n   "skill": "z-test", "slug": "%s"\n  }\n}\n' % RETIRED[0])
        behind = run("--check")
    finally:
        with open(DEPT_MAP, "w", encoding="utf-8") as handle:
            handle.write(original)
    assert "KIND department-map status=behind" in behind.stdout, behind.stdout
    assert "rescue-poll.sh" in behind.stdout, behind.stdout
    restored = run("--check")
    assert "retired pick-up plumbing" not in restored.stdout, restored.stdout
    print("PASS department-map: a retired pick-up name reads behind, the clean map reads current")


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
