#!/usr/bin/env python3
"""U41: the 999 copy of Skill 75, and the bridge files in the drama-studio skill, match onboarding.

U41-A1  the skill's own parity test passes from both sides on a clean install, and a file-by-file compare
        of the two copies shows no difference outside what references/parity-contract.md lets this copy
        have for itself: OWN, ONLY_HERE and EDITS below, each with its reason

Two commands, for an onboarding checkout and a commit in it:
  copy     python3 .claude/skills/drama-song-ad-factory/tests/test_ds_u41.py --copy <checkout> <commit>
  compare  python3 .claude/skills/drama-song-ad-factory/tests/test_ds_u41.py --compare <checkout> <commit>
Exit 0 the two copies match, 1 they do not (every file is named), 2 it could not look and wrote nothing.
The copying is done by installer-registration/package_core.py, the tool this repository has for it.

The test holds this copy against the commit it was taken from. It finds onboarding in DS_ONBOARDING, or
in a folder openclaw-onboarding in or beside this repository. Without one it says so, and the planted
differences still run, on two small copies made here.
Run: DS_ONBOARDING=<checkout> python3 -m pytest .claude/skills/drama-song-ad-factory/tests/test_ds_u41.py
"""
# --- s75 test isolation: the one shared entry (tests/s75_isolation.py) ---
import importlib.util as _s75u, os as _s75o
_s75p = _s75o.path.abspath(__file__)
while _s75p != _s75o.path.dirname(_s75p) and not _s75o.path.isfile(_s75o.path.join(_s75p, "tests", "s75_isolation.py")):
    _s75p = _s75o.path.dirname(_s75p)
_s75f = _s75o.path.join(_s75p, "tests", "s75_isolation.py")
if _s75o.path.isfile(_s75f):
    _s75s = _s75u.spec_from_file_location("s75_isolation_entry", _s75f)
    _s75m = _s75u.module_from_spec(_s75s)
    _s75s.loader.exec_module(_s75m)
    _s75m.ensure_armed()
del _s75u, _s75o
# --- end s75 test isolation ---
import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
REPO = SKILL.parents[2]
TOOL = REPO / "installer-registration" / "package_core.py"
NAME = "75-drama-song-ad-factory"
RECORD = "references/twin-sync-fingerprints.json"
#: the drama-studio skill starts these from its own folder: the same bytes as in shared-bridge/ here
BRIDGE = ("approvals_bridge.py", "studio_bridge.py", "studio_claim.py")

# What this copy has for itself. Every other file is onboarding's, byte for byte.
# "The contract" is references/parity-contract.md.

#: Both sides have the file, each its own. SKILL.md is onboarding's, but for its one version line.
OWN = {
    "CHANGELOG.md": "the release log of this repository (the contract, Re-sync procedure 3)",
    "skill-version.txt": "the version of this copy (the contract, Re-sync procedure 3)",
}

#: On this side only.
ONLY_HERE = {
    "tests/test_parity_layout.py": "the contract's own byte check (How parity is proven)",
    "tests/test_cli_smoke.py": "the contract's own smoke check (Re-sync procedure 2)",
    "tests/test_launcher_plain_claude.py": "runtime adapter: plain Claude Code, with no router",
    "tests/test_studio_bridge_twin.py": "host wiring: the bridge files in the drama-studio skill",
    RECORD: "host wiring: what that test reads, and the commit this copy was taken from",
    "references/twin-sync-receipt.md": "the packaging record of this repository",
    "tests/test_ds_u15b.py": "host wiring: the keep-alive on the folders a 999 install has",
    "tests/test_ds_u24b.py": "host wiring: the messages, with Skill 74 where a 999 checkout has it",
    "tests/test_ds_u41.py": "this file",
    "scripts/ds_tests/conftest.py": "host wiring: a 999 checkout has no KIE skills beside this one",
}

_SKIP = """    if __name__ == "__main__":
        print("SKIP: " + _WHY)
        raise SystemExit(0)
    import pytest
    pytest.skip(_WHY, allow_module_level=True)
"""
_NO_INSTALLERS = ("REPO = os.path.dirname(SKILL_ROOT)\n", """REPO = os.path.dirname(SKILL_ROOT)
# 999: the two installers are onboarding's. Beside them this proof runs in full; without them it says so.
if not all(os.path.isfile(os.path.join(REPO, f)) for f in ("install.sh", "update-skills.sh")):
    _WHY = ("install.sh/update-skills.sh are not shipped at %s in this repository; "
            "the S75-X11 call-site proof runs where they exist" % REPO)
""" + _SKIP)

#: Onboarding's file with these places changed and nothing else: {file: (why, [(its text, ours), ...])}
EDITS = {
    "tests/test_x11_install_gate.py": ("host wiring: no installers here", [_NO_INSTALLERS]),
    "tests/test_x11_preserve_contract_parity.py": ("host wiring: no installers here", [_NO_INSTALLERS]),
    "tests/test_x11_preserve_inventory.py": ("host wiring: no installers here", [_NO_INSTALLERS]),
    "package/test_999_adapter.py": ("host wiring: the proof starts from the onboarding folder", [
        ("_SCADAPTER.loader.exec_module(A)\n", """_SCADAPTER.loader.exec_module(A)

# 999: this proof builds a 999 package out of the onboarding folder. In the 999 folder it says so.
if A.layout_of(A.SKILL_ROOT) != "source":
    _WHY = "this is the %s layout; the package proof starts from the onboarding one" % A.layout_of(A.SKILL_ROOT)
""" + _SKIP)]),
    "tests/story_first_acceptance/test_cross_flavor_acceptance.py": (
        "host wiring: which of the two layouts is here is looked at, not taken as given", [
            ('FLAVORS = ("onboarding", "999")\n', """FLAVORS = ("onboarding", "999")
#: 999: the layouts this repository carries
HERE_IS = {f: os.path.isdir(os.path.join(M.REPO_ROOT, M.FLAVOR.resolve(f)["skill_root_anchor"]))
           for f in FLAVORS}
"""),
            ('["character_approval_present"] is True\n',
             '["character_approval_present"] is HERE_IS["onboarding"]\n'),
            ('["package_layout_provisioned"] is True\n',
             '["package_layout_provisioned"] is HERE_IS["onboarding"]\n'),
            ('["package_layout_provisioned"] is False\n',
             '["package_layout_provisioned"] is HERE_IS["999"]\n')]),
    "tests/test_clean_install_discovery.py": (
        "host wiring: the folder's name here, and the helper skills 999 does not carry", [
            ('SKILL_DIR_NAME = "75-drama-song-ad-factory"\n',
             "SKILL_DIR_NAME = SELF.parents[1].name      # 999: the folder has another name here\n"),
            ('    row("ok" if ok else "FAIL", name, detail)\n', """\
    # 999: this repository does not carry all nine helper skills. With DSAF_ALLOW_ABSENT_HELPERS=1 a row
    # that needs an absent one is a named SKIP. A tree that has them all never sets it.
    absent = (not ok and os.environ.get("DSAF_ALLOW_ABSENT_HELPERS") == "1" and "MANIFEST" not in name
              and name.startswith(("helpers: ", "control: ")) and missing_helpers(resolve_root()[0]))
    row("ok" if ok else "SKIP" if absent else "FAIL", name, detail)
""")]),
    "timer-artifacts/keepalive-cron-prompt.txt": (
        "host wiring: a text for an agent, no script; the intake here runs bash -n on a file whose first "
        "line says bash, and this one can not pass. Onboarding can drop the line too", [
            ("#!/usr/bin/env bash\n# keepalive-cron-prompt.txt", "# keepalive-cron-prompt.txt")]),
}


class CannotLook(Exception):
    pass


def package_core():
    if not TOOL.is_file():
        raise CannotLook("this is an installed copy: %s is in the 999 repository" % TOOL.name)
    spec = importlib.util.spec_from_file_location("package_core", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def unpack(checkout, commit, into, *paths):
    """These paths of the commit, in this folder. Reads the checkout and changes nothing in it."""
    tar = subprocess.run(["git", "-C", str(checkout), "archive", commit, *paths], capture_output=True)
    if tar.returncode:
        raise CannotLook(tar.stderr.decode("utf-8", "replace").strip())
    into.mkdir(parents=True, exist_ok=True)
    subprocess.run(["tar", "-xf", "-", "-C", str(into)], input=tar.stdout, check=True)
    return into


def wanted(checkout, commit, into, skill):
    """Onboarding's skill at this commit, as this copy has to have it. -> the folder"""
    want = unpack(checkout, commit, into, NAME) / NAME
    for rel in (*OWN, *EDITS, "SKILL.md"):
        if not (want / rel).is_file():
            raise CannotLook("%s: onboarding has it no more, and %s names it" % (rel, Path(__file__).name))
    for rel in OWN:
        (want / rel).unlink()
    for rel, (_why, places) in EDITS.items():
        text = (want / rel).read_text(encoding="utf-8")
        for its, ours in places:
            if ours in text and (len(ours) > len(its) or its not in text):
                continue                                   # onboarding has it by now
            if text.count(its) != 1:
                raise CannotLook("%s: onboarding changed the place this copy changes, so EDITS in %s must "
                                 "be brought up to date: %r" % (rel, Path(__file__).name, its))
            text = text.replace(its, ours)
        (want / rel).write_text(text, encoding="utf-8")
    page = (want / "SKILL.md").read_text(encoding="utf-8")
    version = (skill / "skill-version.txt").read_text(encoding="utf-8").strip()
    (want / "SKILL.md").write_text(
        re.sub(r"(?m)^version: .*$", "version: " + version, page, count=1), encoding="utf-8")
    return want


def differences(want, skill):
    """Every file that is not as it has to be, by name."""
    core = package_core()
    files, here = core.collect(want), core.collect(skill)
    ours, studio = set(OWN) | set(ONLY_HERE), skill.parent / "drama-studio"
    return (core.drift(files, skill)
            + ["missing: " + rel for rel in sorted(ours - set(here))]
            + ["too many: " + rel for rel in sorted(set(here) - set(files) - ours)]
            + ["may be run on one side only: " + rel for rel in files
               if rel in here and os.access(want / rel, os.X_OK) != os.access(skill / rel, os.X_OK)]
            + ["hash differs: drama-studio/" + name for name in BRIDGE
               if not (studio / name).is_file()
               or (studio / name).read_bytes() != (want / "shared-bridge" / name).read_bytes()])


def copy(want, skill, commit):
    """Make this copy so. A file onboarding has no more goes too, unless ONLY_HERE names it."""
    core = package_core()
    files = core.collect(want)
    written, others = core.sync(want, skill, files)
    gone = [rel for rel in others if rel not in OWN and rel not in ONLY_HERE]
    for rel in gone:
        (skill / rel).unlink()
    for rel in files:
        shutil.copymode(want / rel, skill / rel)
    record = json.loads((skill / RECORD).read_text(encoding="utf-8"))
    twin = record["studio_bridge_twin"]
    twin["canonical"]["base_sha"] = commit
    twin["canonical"].pop("branch", None)                  # the commit says it; a branch moves
    for name in BRIDGE:
        shutil.copy(want / "shared-bridge" / name, skill.parent / "drama-studio" / name)
        same = hashlib.sha256((want / "shared-bridge" / name).read_bytes()).hexdigest()
        twin["files"][name].update(canonical_sha256=same, packaged_sha256=same)
    (skill / RECORD).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("copied %d file(s)" % written + "".join("\nremoved: " + rel for rel in gone))


def main(argv, skill=SKILL):
    ask = argparse.ArgumentParser(description="The 999 copy of Skill 75 against onboarding.")
    ask.add_argument("--copy", action="store_true")
    ask.add_argument("--compare", action="store_true")
    ask.add_argument("checkout")
    ask.add_argument("commit")
    said = ask.parse_args(argv)
    if said.copy == said.compare:
        ask.error("--copy or --compare")
    with tempfile.TemporaryDirectory(prefix="u41-") as tmp:
        try:
            head = subprocess.run(["git", "-C", said.checkout, "rev-parse", "--verify", "--quiet",
                                   said.commit + "^{commit}"], capture_output=True, text=True).stdout.strip()
            if not head:
                raise CannotLook("%s has no commit %s" % (said.checkout, said.commit))
            want = wanted(said.checkout, head, Path(tmp), skill)
            if said.copy:
                copy(want, skill, head)
            found = differences(want, skill)
        except CannotLook as why:
            print("COULD NOT LOOK: %s" % why)
            return 2
    print("\n".join(found + [
        "%s: onboarding %s, %d difference(s) outside the list; allowed: %d of its own, %d on this side only, "
        "%d with a place changed" % ("DIFFERENT" if found else "THE SAME", head, len(found),
                                     len(OWN) + 1, len(ONLY_HERE), len(EDITS))]))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

import pytest                                                        # noqa: E402  the commands need none

pytestmark = pytest.mark.skipif(not TOOL.is_file(), reason="an installed copy, not the 999 repository")
PARITY = "tests/test_x11_preserve_contract_parity.py"


@pytest.fixture(scope="module")
def onboarding():
    """(an onboarding checkout, the commit this copy was taken from)"""
    commit = json.loads((SKILL / RECORD).read_text())["studio_bridge_twin"]["canonical"]["base_sha"]
    told = os.environ.get("DS_ONBOARDING")
    for place in [told] if told else [REPO / "openclaw-onboarding", REPO.parent / "openclaw-onboarding"]:
        if subprocess.run(["git", "-C", str(place), "cat-file", "-e", commit + "^{commit}"],
                          capture_output=True).returncode == 0:
            return str(place), commit
    assert not told, "DS_ONBOARDING is no checkout with commit %s: %s" % (commit, told)
    pytest.skip("NOT COMPARED: no onboarding checkout with commit %s here; set DS_ONBOARDING" % commit)


def _snapshot(*folders):
    return {path: path.read_bytes() for folder in folders for path in folder.rglob("*") if path.is_file()}


def _run(*command, **env):
    return subprocess.run([sys.executable, *map(str, command)], capture_output=True, text=True,
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **env))


# ── U41-A1 on the two real copies ──────────────────────────────────────────
def test_u41_a1_no_file_differs_outside_the_list(onboarding, tmp_path, capsys):
    assert main(["--compare", *onboarding]) == 0, capsys.readouterr().out
    # planted: one letter in one real file, in a copy of this copy
    skill = tmp_path / "skills" / SKILL.name
    for name in (SKILL.name, "drama-studio"):
        shutil.copytree(SKILL.parent / name, skill.parent / name,
                        ignore=shutil.ignore_patterns("__pycache__"))
    with open(skill / "references" / "client-messages.json", "a", encoding="utf-8") as file:
        file.write(" ")
    capsys.readouterr()
    assert main(["--compare", *onboarding], skill) == 1
    assert capsys.readouterr().out.startswith("hash differs: references/client-messages.json\nDIFFERENT")


def test_u41_a1_the_parity_test_passes_from_both_sides_on_a_clean_install(onboarding, tmp_path):
    box = unpack(*onboarding, tmp_path / "box", NAME, "install.sh", "update-skills.sh")
    theirs = _run("-I", box / NAME / PARITY)
    assert theirs.returncode == 0 and " failures=0" in theirs.stdout, theirs.stdout + theirs.stderr
    # the contract's own byte check ("How parity is proven"), against the core of that commit
    proven = _run(SKILL / "tests" / "test_parity_layout.py",
                  DSAF_CANONICAL_CORE=str(box / NAME / "scripts" / "core"))
    assert proven.returncode == 0 and "(parity proven)" in proven.stdout, proven.stdout + proven.stderr
    # this copy, where onboarding's installers put it
    shutil.rmtree(box / NAME)
    shutil.copytree(SKILL, box / NAME, ignore=shutil.ignore_patterns("__pycache__"))
    ours = _run("-I", box / NAME / PARITY)
    assert ours.returncode == 0 and ours.stdout == theirs.stdout, ours.stdout + ours.stderr
    # and in this repository, which has no installers, it says so
    here = _run("-I", SKILL / PARITY)
    assert here.returncode == 0 and here.stdout.startswith("SKIP: install.sh/update-skills.sh"), here


def test_the_switch_ships_off_here_too():
    assert json.loads((SKILL / "references" / "engine-settings.json").read_text())["engine_enabled"] is False


# ── the two commands, on two small copies: no onboarding needed ────────────
def _put(root, files):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")


def _commit(checkout):
    for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@example.com",
                                                    "-c", "commit.gpgsign=false", "commit", "-q", "-m", "x"]):
        subprocess.run(["git", "-C", str(checkout), *command], check=True, capture_output=True)


@pytest.fixture
def pair(tmp_path, capsys):
    """(a small onboarding checkout, a 999 copy of it that was behind and is copied now)"""
    checkout, skill = tmp_path / "onboarding", tmp_path / "999" / "skills" / "drama-song-ad-factory"
    _put(checkout / NAME, {
        **{rel: "".join(its for its, _ours in places) for rel, (_why, places) in EDITS.items()},
        **{"shared-bridge/" + name: "# new " + name for name in BRIDGE}, **{rel: "its own" for rel in OWN},
        "SKILL.md": "---\nversion: v9.9.9\n---\nThe words.\n", "scripts/core/a.py": "A = 2\n",
        "scripts/run.sh": "#!/bin/sh\n"})
    (checkout / NAME / "scripts" / "run.sh").chmod(0o755)
    _commit(checkout)
    _put(skill, {**{rel: "ours" for rel in (*OWN, *ONLY_HERE)}, "skill-version.txt": "v1.0.0\n",
                 "scripts/core/a.py": "A = 1\n", "scripts/core/old.py": "", "scripts/run.sh": "#!/bin/sh\n",
                 RECORD: json.dumps({"studio_bridge_twin": {"canonical": {"base_sha": "none"},
                                                            "files": {name: {} for name in BRIDGE}}})})
    _put(skill.parent / "drama-studio", {"studio.py": "ours", "studio_bridge.py": "old"})
    assert main(["--compare", str(checkout), "HEAD"], skill) == 1
    said = capsys.readouterr().out
    for line in ("hash differs: scripts/core/a.py", "too many: scripts/core/old.py", "missing: SKILL.md",
                 "may be run on one side only: scripts/run.sh", "hash differs: drama-studio/studio_bridge.py"):
        assert line in said.splitlines(), said
    assert main(["--copy", str(checkout), "HEAD"], skill) == 0
    return checkout, skill


def test_the_copy_takes_what_must_be_the_same_and_leaves_what_may_differ(pair):
    checkout, skill = pair
    read = lambda rel: (skill / rel).read_text(encoding="utf-8")      # noqa: E731
    assert read("scripts/core/a.py") == "A = 2\n" and not (skill / "scripts/core/old.py").exists()
    assert read("SKILL.md") == "---\nversion: v1.0.0\n---\nThe words.\n"
    assert all(read(rel) == "ours" for rel in (*OWN, *ONLY_HERE) if rel not in ("skill-version.txt", RECORD))
    assert (skill.parent / "drama-studio" / "studio.py").read_text() == "ours"
    for rel, (_why, places) in EDITS.items():
        assert read(rel) == "".join(ours for _its, ours in places), rel
    # the record names the commit, and what tests/test_studio_bridge_twin.py holds the bridge files against
    head = subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"], capture_output=True, text=True)
    twin = json.loads(read(RECORD))["studio_bridge_twin"]
    assert twin["canonical"]["base_sha"] == head.stdout.strip()
    assert twin["files"]["studio_claim.py"]["packaged_sha256"] == hashlib.sha256(
        (skill.parent / "drama-studio" / "studio_claim.py").read_bytes()).hexdigest()
    # once more changes nothing, and the version marks are this repository's to move
    before = _snapshot(skill.parent)
    assert main(["--copy", str(checkout), "HEAD"], skill) == 0 and _snapshot(skill.parent) == before
    _put(skill, {"CHANGELOG.md": "v1.0.1", "skill-version.txt": "v1.0.1",
                 "SKILL.md": read("SKILL.md").replace("v1.0.0", "v1.0.1")})
    assert main(["--compare", str(checkout), "HEAD"], skill) == 0


@pytest.mark.parametrize("plant, said", [
    (lambda s: _put(s, {"scripts/core/a.py": "A = 3\n"}), "hash differs: scripts/core/a.py"),
    (lambda s: (s / "scripts/core/a.py").unlink(), "missing: scripts/core/a.py"),
    (lambda s: _put(s, {"scripts/core/b.py": ""}), "too many: scripts/core/b.py"),
    (lambda s: (s / "scripts/run.sh").chmod(0o644), "may be run on one side only: scripts/run.sh"),
    (lambda s: _put(s, {"SKILL.md": "---\nversion: v1.0.0\n---\nOther words.\n"}), "hash differs: SKILL.md"),
    (lambda s: (s / PARITY).write_text("# more\n" + (s / PARITY).read_text()), "hash differs: " + PARITY),
    (lambda s: (s / "tests/test_cli_smoke.py").unlink(), "missing: tests/test_cli_smoke.py"),
    (lambda s: _put(s.parent, {"drama-studio/studio_claim.py": "x"}),
     "hash differs: drama-studio/studio_claim.py"),
], ids=["a line", "a file less", "a file more", "the run mark", "the skill page beside its version",
        "a changed place and more", "one of our own is gone", "the bridge in drama-studio"])
def test_a_planted_difference_turns_the_compare_red(pair, capsys, plant, said):
    checkout, skill = pair
    plant(skill)
    capsys.readouterr()
    assert main(["--compare", str(checkout), "HEAD"], skill) == 1
    assert capsys.readouterr().out.splitlines()[:-1] == [said]


def test_a_later_onboarding_is_followed_or_refused_with_nothing_written(pair, capsys):
    checkout, skill = pair
    prompt = "timer-artifacts/keepalive-cron-prompt.txt"
    _put(checkout / NAME, {"scripts/core/c.py": "C = 1\n", prompt: EDITS[prompt][1][0][1]})
    (checkout / NAME / "scripts" / "run.sh").unlink()
    _commit(checkout)
    assert main(["--compare", str(checkout), "HEAD"], skill) == 1
    # onboarding dropped the line itself: that file is not in the way
    assert main(["--copy", str(checkout), "HEAD"], skill) == 0
    assert (skill / "scripts/core/c.py").is_file() and not (skill / "scripts/run.sh").exists()
    # it rewrote a place this copy changes: somebody has to look, and until then nothing moves
    _put(checkout / NAME, {PARITY: "ROOT = up(SKILL_ROOT)\n", "scripts/core/c.py": "C = 2\n"})
    _commit(checkout)
    before = _snapshot(skill.parent)
    capsys.readouterr()
    assert main(["--copy", str(checkout), "HEAD"], skill) == 2
    assert capsys.readouterr().out.startswith("COULD NOT LOOK: %s: onboarding changed the place" % PARITY)
    (checkout / NAME / PARITY).unlink()
    _commit(checkout)
    assert main(["--copy", str(checkout), "HEAD"], skill) == 2
    assert "onboarding has it no more" in capsys.readouterr().out
    assert main(["--compare", str(checkout), "no-such-commit"], skill) == 2
    assert _snapshot(skill.parent) == before
