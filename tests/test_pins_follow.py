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
  4. bump order (PR 673): a vendoring step moves bytes in a bundled skill and
     in a helper the Skill 86 pack needs AFTER the status snapshot taken at the
     top of --bump. --bump must still leave bundle-digests and pack-manifest
     matching the tree it wrote, and its own check must exit clean; --mint
     must leave --check at 0. Real repo files in a temp copy, PINS_ONBOARDING
     read only, no network.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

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
    bump_order_rule()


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


def _git(onb, *args):
    return subprocess.run(["git", "-C", onb, *args], capture_output=True, text=True)


def _copy_onboarding(onb, onb_src, nine):
    """Small onboarding checkout from a real one (read only) plus this repo's
    vendored helper trees, so every helper pin equals its onboarding source."""
    os.makedirs(onb, exist_ok=True)
    for rel in ("51-signature-presentation",
                os.path.join("23-ai-workforce-blueprint", "templates", "role-library", "presentations"),
                os.path.join("universal-sops", "presentation-design-system"),
                os.path.join("universal-sops", "presentation-image-library"),
                os.path.join("universal-sops", "presentation-slide-craft")):
        shutil.copytree(os.path.join(onb_src, rel), os.path.join(onb, rel), symlinks=False,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for rel in (os.path.join("scripts", "sync_presentations_to_999.py"),
                os.path.join("23-ai-workforce-blueprint", "skill-department-map.json")):
        dst = os.path.join(onb, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(onb_src, rel), dst)
    with open(os.path.join(nine, "installer-registration", "helper-dependencies.json"), encoding="utf-8") as handle:
        manifest = json.load(handle)
    helpers = os.path.join(nine, "installer-registration", "helpers")
    for helper in manifest["helpers"]:
        base = os.path.join(helpers, helper["name"])
        if helper.get("kind") == "files":
            for entry in helper.get("files") or []:
                rel = entry["sourcePath"].split("openclaw-onboarding/", 1)[-1]
                dst = os.path.join(onb, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(os.path.join(base, entry["path"]), dst)
        else:
            rel = helper["sourcePath"].split("openclaw-onboarding/", 1)[-1]
            shutil.copytree(base, os.path.join(onb, rel), symlinks=False,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def bump_order_rule():
    """PR 673: --bump revendors after its snapshot, so bundle-digests and the
    Skill 86 pack manifest were left stale and --mint pinned the stale digest."""
    onb_src = os.environ.get("PINS_ONBOARDING")
    if not onb_src or not os.path.isdir(onb_src):
        print("SKIP bump order rule (set PINS_ONBOARDING to an onboarding checkout)")
        return
    tmp = tempfile.mkdtemp(prefix="pins-follow-order-")
    try:
        nine = os.path.join(tmp, "999")
        # CI checks the onboarding repository out INSIDE this workspace
        # (PINS_ONBOARDING=openclaw-onboarding): never copy it into the temp tree.
        inside = os.path.relpath(os.path.realpath(onb_src), os.path.realpath(ROOT))
        nested = [inside.split(os.sep)[0]] if not inside.startswith("..") else []

        def _skip(directory, names):
            out = [n for n in names if n in (".git", "__pycache__") or n.endswith(".pyc")]
            if nested and os.path.realpath(directory) == os.path.realpath(ROOT):
                out += [n for n in names if n in nested]
            return out

        shutil.copytree(ROOT, nine, symlinks=True, ignore=_skip)
        onb = os.path.join(tmp, "onboarding")
        _copy_onboarding(onb, onb_src, nine)
        ident = ("-c", "user.name=test", "-c", "user.email=test@example.invalid")
        for args in (("init", "-q"), ("add", "-A"), (*ident, "commit", "-q", "-m", "onboarding baseline")):
            done = _git(onb, *args)
            assert done.returncode == 0, done.stderr
        head1 = _git(onb, "rev-parse", "HEAD").stdout.strip()
        assert re.fullmatch(r"[0-9a-f]{40}", head1), head1

        script = os.path.join(nine, "scripts", "pins-follow.py")

        def run9(*args):
            return subprocess.run([sys.executable, "-I", "-B", script, *args],
                                  capture_output=True, text=True, cwd=nine)

        # Baseline: the presentations vendored from this onboarding commit, then
        # the tree's own records. The checkout is then moved by one byte of
        # shared-utils, which both helper-deps and the presentation sync carry.
        sync = subprocess.run([sys.executable, "-I", os.path.join(onb, "scripts", "sync_presentations_to_999.py"),
                               "--onb-root", onb, "--nine-root", nine, "--source-commit", head1],
                              capture_output=True, text=True)
        assert sync.returncode == 0, sync.stdout + sync.stderr
        write = subprocess.run([sys.executable, "-I", "-B", os.path.join(nine, "installer-registration",
                                                                          "bundle_adapter.py"),
                                "--root", nine, "--write-digests"], capture_output=True, text=True)
        assert write.returncode == 0, write.stdout + write.stderr
        base_pin = run9("--mint", "--commit", "0" * 40)
        assert base_pin.returncode == 0, base_pin.stdout + base_pin.stderr
        before = run9("--check", "--onboarding", onb, "--ref", "HEAD")
        assert "KIND bundle-digests status=current" in before.stdout, before.stdout
        assert "KIND presentation-vendoring status=current" in before.stdout, before.stdout

        victim = os.path.join(onb, "shared-utils", "kie_prompt_enforcer.py")
        assert os.path.isfile(victim), victim
        with open(victim, "ab") as handle:
            handle.write(b"\n# onboarding moved shared-utils\n")
        for args in (("add", "-A"), (*ident, "commit", "-q", "-m", "onboarding moved shared-utils")):
            done = _git(onb, *args)
            assert done.returncode == 0, done.stderr
        moved = run9("--check", "--onboarding", onb, "--ref", "HEAD")
        assert moved.returncode == 10 and "KIND helper-deps status=behind" in moved.stdout, moved.stdout

        bumped = run9("--bump", "--onboarding", onb, "--ref", "HEAD")
        assert bumped.returncode == 0, "bump must end clean:\n" + bumped.stdout + bumped.stderr
        pack = subprocess.run([sys.executable, "-I", "-B", os.path.join(
            nine, ".claude", "skills", "ultimate-funnel-ai", "standalone", "pack.py"), "check"],
            capture_output=True, text=True)
        assert pack.returncode == 0, "bump left the Skill 86 pack manifest stale:\n" + pack.stdout
        after = run9("--check", "--onboarding", onb, "--ref", "HEAD")
        for kind in ("bundle-digests", "bundled-components", "helper-deps",
                     "presentation-vendoring", "department-map"):
            assert f"KIND {kind} status=current" in after.stdout, after.stdout
        minted = run9("--mint", "--commit", "1" * 40)
        assert minted.returncode == 0, minted.stdout + minted.stderr
        final = run9("--check", "--onboarding", onb, "--ref", "HEAD")
        assert final.returncode == 0 and "RESULT current" in final.stdout, final.stdout
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS bump order: vendoring, pack manifest and digests land current; --bump exits clean")


if __name__ == "__main__":
    main()
