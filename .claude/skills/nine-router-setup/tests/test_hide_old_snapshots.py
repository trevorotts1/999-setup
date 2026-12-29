"""The update hides the logins inside workflow copies saved before copies were redacted.

Every value here is invented, and the program runs from a copy of the engine in a throwaway home,
so no real saved copy is ever read. Run from the 999 repo root:
    python3 -m pytest .claude/skills/nine-router-setup/tests/test_hide_old_snapshots.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2]
ENGINE = SKILLS / "convert-and-flow-operator" / "tools" / "engine"
PROGRAM = SKILLS / "nine-router-setup" / "scripts" / "hide_old_snapshots.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


hide = _load("hide_old_snapshots", PROGRAM)
redact_secrets = _load("snapshot_manager", ENGINE / "cli_anything/gohighlevel/utils/snapshot_manager.py").redact_secrets
SECRETS = ("fake-bearer-value-alpha", "fake-header-key-value-bravo", "fake-plain-login-charlie")
OLD = {"id": "WF001", "name": "Synthetic – café", "version": 3, "ratio": 0.1, "none": None, "workflowData": {
    "templates": [{"id": "s1", "name": "Guard", "type": "custom_webhook", "attributes": {
        "url": "https://example.invalid/hook",
        "authorization": {"type": "BEARER", "data": {"token": SECRETS[0]}},
        "headers": [{"key": "Content-Type", "value": "application/json"}, {"key": "X-Api-Key", "value": SECRETS[1]}]}},
        {"id": "s2", "attributes": {"Authorization": SECRETS[2], "headers": {"Accept": "text/plain"}}}]}}


def save(folder, name="20261101T010203Z-pre-update.json", data=OLD):
    path = Path(folder) / "snapshots" / "LOC001" / "WF001" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, indent=2), encoding="utf-8")
    os.chmod(path, 0o640)
    os.utime(path, (1_700_000_000, 1_700_000_000))
    return path


def state(folder):
    return {str(p): (p.lstat().st_mode, p.lstat().st_mtime_ns, p.lstat().st_ino, None if p.is_dir() else p.read_bytes())
            for p in Path(folder).rglob("*")}


def clear_text(folder):
    return [p for p in Path(folder).rglob("*") if p.is_file() and any(s.encode() in p.read_bytes() for s in SECRETS)]


@pytest.fixture
def home(tmp_path):
    shutil.copytree(ENGINE / "cli_anything", engine(tmp_path / "home/.claude/skills/convert-and-flow-operator") / "cli_anything",
                    ignore=shutil.ignore_patterns("__pycache__"))
    skill = tmp_path / "home/.claude/skills/nine-router-setup"
    (skill / "scripts").mkdir(parents=True)
    shutil.copy2(PROGRAM, skill / "scripts" / PROGRAM.name)
    return tmp_path / "home"


def engine(skill):
    return Path(skill) / "tools" / "engine"


def run(home, *args, **env):
    program = home / ".claude/skills/nine-router-setup/scripts" / PROGRAM.name
    done = subprocess.run([sys.executable, "-I", "-B", str(program), *args], capture_output=True, text=True,
                          env={"HOME": str(home), "PATH": os.environ["PATH"], **env})
    said = done.stdout + done.stderr
    assert not any(word in said for word in (*SECRETS, "LOC001", "WF001", "Guard", "example.invalid")), "output is counts only"
    return done.returncode, said


def test_an_old_copy_loses_only_its_logins_and_a_second_run_changes_nothing(home):
    copy = save(engine(home / ".claude/skills/convert-and-flow-operator") / "data")
    before = state(home)
    code, said = run(home, "--check")
    assert code == 0 and "1 WOULD have logins hidden" in said and state(home) == before
    code, said = run(home)
    assert code == 0 and "1 had logins hidden now" in said
    # Byte for byte what today's capture_payload would have written for the same workflow.
    assert copy.read_text(encoding="utf-8") == json.dumps(redact_secrets(OLD), indent=2)
    assert copy.stat().st_mode & 0o777 == 0o640 and copy.stat().st_mtime == 1_700_000_000
    assert clear_text(home) == [] and [p.name for p in copy.parent.iterdir()] == [copy.name]
    after = state(home)
    code, said = run(home)
    assert code == 0 and "0 had logins hidden now; 1 already without logins" in said and state(home) == after


def test_only_the_secret_values_differ():
    hidden = redact_secrets(OLD)
    first, second = hidden["workflowData"]["templates"]
    first["attributes"]["authorization"]["data"] = {"token": SECRETS[0]}
    first["attributes"]["headers"][1]["value"] = SECRETS[1]
    second["attributes"]["Authorization"] = SECRETS[2]
    assert hidden == OLD


def test_every_place_a_999_engine_saves_to_is_covered(home, tmp_path):
    skill = "convert-and-flow-operator"
    linked = tmp_path / "older-checkout" / skill
    save(engine(linked) / "data")
    (home / ".claude-nine/skills").mkdir(parents=True)
    (home / ".claude-nine/skills" / skill).symlink_to(linked)
    save(engine(home / ".codex/skills" / skill) / "data")
    save(engine(tmp_path / "own-config/skills" / skill) / "data")
    save(engine(home / ".claude-skill-backups" / f"{skill}.20260901-010203") / "data")
    save(engine(home / ".cache/sync-nine-skills/backups" / f"{skill}-20260901T010203Z") / "data")
    save(tmp_path / "from-env")
    save(tmp_path / "from-settings")
    (home / ".claude/settings.json").write_text(json.dumps({"env": {"CAF_DATA_DIR": str(tmp_path / "from-settings")}}))
    (home / ".claude-nine/settings.json").write_text("not json")
    save(home / "Library/Application Support/BlackCEO/999/ultimate-funnel-ai/workspace/runs/client/run/.caf")
    assert len(clear_text(tmp_path)) == 8
    # also the copy of the skill the program runs beside (its own parent)
    code, said = run(home, CAF_DATA_DIR=str(tmp_path / "from-env"), CLAUDE_CONFIG_DIR=str(tmp_path / "own-config"))
    assert code == 0 and "8 had logins hidden now" in said and clear_text(tmp_path) == []


def test_what_is_not_a_saved_copy_and_what_a_link_leads_to_stay_untouched(tmp_path):
    folder = tmp_path / "data" / "snapshots"
    save(tmp_path / "data", "20261101T010204Z.json", '{"authorization": "' + SECRETS[0])
    save(tmp_path / "data", "20261101T010205Z.json", json.dumps([OLD]))
    save(tmp_path / "data", "notes.json")
    outside = save(tmp_path / "outside")
    (folder / "LOC001/WF001/20261101T010206Z.json").symlink_to(outside)
    (folder / "LOC002").symlink_to(tmp_path / "outside/snapshots/LOC001")
    before = state(tmp_path)
    count, why = hide.hide_all([folder])
    assert count == {hide.OTHER: 3, hide.LINK: 2} and not why and state(tmp_path) == before


def test_one_failure_is_reported_and_the_other_copies_are_still_hidden(tmp_path, monkeypatch):
    first, second = save(tmp_path, "20261101T010203Z.json"), save(tmp_path, "20261101T010204Z.json")
    replace, whole = os.replace, first.read_bytes()

    def refuse_first(new, path):
        if path == first:
            raise PermissionError(f"invented refusal of {path}")
        replace(new, path)

    monkeypatch.setattr(os, "replace", refuse_first)
    count, why = hide.hide_all([tmp_path / "snapshots"])
    assert count == {hide.FAILED: 1, hide.HIDDEN: 1, hide.LINK: 0} and why == {"PermissionError"}
    assert first.read_bytes() == whole and clear_text(tmp_path) == [first]
    assert sorted(p.name for p in first.parent.iterdir()) == [first.name, second.name]


@pytest.mark.parametrize("moment", ["fsync", "chmod", "replace"])
def test_a_crash_in_the_middle_leaves_the_copy_whole_and_no_clear_text_behind(tmp_path, moment):
    copy = save(tmp_path)
    whole = copy.read_bytes()
    code = (f"import importlib.util, os, sys; os.{moment} = lambda *a, **k: os._exit(9)\n"
            "spec = importlib.util.spec_from_file_location('hide', sys.argv[1])\n"
            "hide = importlib.util.module_from_spec(spec); spec.loader.exec_module(hide)\nhide.hide_all(sys.argv[2:])")
    done = subprocess.run([sys.executable, "-B", "-c", code, str(PROGRAM), str(tmp_path / "snapshots")], capture_output=True)
    assert done.returncode == 9, done.stderr
    assert copy.read_bytes() == whole and clear_text(tmp_path) == [copy]
    assert len(list(copy.parent.iterdir())) == 2  # the unfinished new text, already without logins
    count, _ = hide.hide_all([tmp_path / "snapshots"])
    assert count[hide.HIDDEN] == 1 and list(copy.parent.iterdir()) == [copy] and clear_text(tmp_path) == []
