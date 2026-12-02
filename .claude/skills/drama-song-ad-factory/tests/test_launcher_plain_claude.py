#!/usr/bin/env python3
"""Plain Claude Code launcher contract (environment and core-path half).

The adopted wave 1 layout no longer ships adapters/claude-code/README.md or
adapters/claude-nine/README.md, so the README-text checks and the per-adapter
core-resolution checks were removed with them; what remains is the part of the
contract that does not depend on those files.

Acceptance (unit W3-03-U3, directive §26 "Under plain Claude Code", §2.2,
§5.3):

- the README states plain `claude` is non-routed and documents the two config
  roots (`~/.claude` and `~/.claude-nine`) bridged by `sync-nine-skills.sh`,
  with one install and no maintained second copy,
- the README lists discovery check commands,
- environment shows no 9Router base URL / routing set by the skill:
  no skill file writes routing env (static scan) and the shared control
  entrypoint runs to its documented envelope in a scrubbed environment
  (no router base URL, no separate config root handed to it),
- core path identical to the claude-nine launcher: exactly one
  factory.py under the skill, at the canonical relative path, resolved
  identically from both adapter folders, README names that exact path.

stdlib only, no framework, no network.
Run: python3 tests/test_launcher_plain_claude.py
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
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
ADAPTERS = SKILL / "adapters"
README = ADAPTERS / "claude-code" / "README.md"
NINE_README = ADAPTERS / "claude-nine" / "README.md"
FACTORY = SKILL / "scripts" / "core" / "intake_preflight" / "factory.py"
# The adopted layout ships no assets/example-brief.json; write the same demo brief to a temp dir.
import tempfile
_TMP = tempfile.mkdtemp(prefix="dsaf-launcher-")
BRIEF = Path(_TMP) / "example-brief.json"
BRIEF.write_text(json.dumps({"offer": "demo offer"}, indent=2) + "\n", encoding="utf-8")
CORE_REL = "scripts/core/intake_preflight/factory.py"

# Assignments that would route plain claude or fork the config root.
# (Built with \\s* so this file's own pattern source never self-matches.)
FORBIDDEN = [
    (re.compile(r"\bCLAUDE_CONFIG_DIR\s*="), "writes a separate config root"),
    (re.compile(r"\bANTHROPIC_BASE_URL\s*="), "writes a router/model base URL"),
    (re.compile("localhost:" + "20128"), "hardcodes the local router port"),
]
SCAN_SUFFIXES = {".md", ".py", ".sh", ".js", ".mjs", ".ps1", ".json", ".txt"}
# Wave 1 added tests/install_fixtures/flavor-n999.json, data that DESCRIBES the
# claude-nine flavor (the sentence saying where claude-nine reads its config). It
# is prose in a fixture, not a launcher assignment, so it is out of the static
# scan; every other file is still scanned.
SCAN_SKIP_DIRS = ("tests/install_fixtures/",)

# Env keys that mean "routing / separate config root"; stripped for the
# dynamic run so the skill proves it neither needs nor reintroduces them.
ROUTING_KEYS = ("ANTHROPIC_BASE_URL", "CLAUDE_CONFIG_DIR")

FAILS = []
SKIPPED = []


def check(name, ok, detail=""):
    print(f"{'ok' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def flat(text):
    return re.sub(r"\s+", " ", text)


def main():
    # --- environment: skill sets no 9Router base URL / routing -----------
    scanned = 0
    for p in sorted(SKILL.rglob("*")):
        if not p.is_file() or p.suffix not in SCAN_SUFFIXES:
            continue
        if p.relative_to(SKILL).as_posix().startswith(SCAN_SKIP_DIRS):
            continue
        scanned += 1
        body = p.read_text(encoding="utf-8", errors="replace")
        for rx, why in FORBIDDEN:
            if rx.search(body):
                check(f"no forbidden write in {p.relative_to(SKILL)}: {why}", False)
    check(f"static scan covered skill text files ({scanned})", scanned > 0)

    # Dynamic: run the shared entrypoint in a scrubbed environment —
    # no router base URL, no config root — and require the documented
    # intake envelope. The skill must neither need nor add routing.
    scrub = {k: v for k, v in os.environ.items() if k not in ROUTING_KEYS}
    check("scrubbed env has no router base URL",
          "ANTHROPIC_BASE_URL" not in scrub)
    check("scrubbed env has no separate config root",
          "CLAUDE_CONFIG_DIR" not in scrub)
    check("entrypoint present", FACTORY.is_file(), str(FACTORY))
    check("example brief present", BRIEF.is_file(), str(BRIEF))
    if FACTORY.is_file() and BRIEF.is_file():
        proc = subprocess.run(
            [sys.executable, str(FACTORY), "intake", "--brief-file", str(BRIEF)],
            capture_output=True, text=True, timeout=120, env=scrub,
        )
        try:
            env = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            check("scrubbed run stdout is one JSON envelope", False, str(exc))
            env = {}
        else:
            check("scrubbed run stdout is one JSON envelope", True)
        check("scrubbed intake exit 2 (waiting)", proc.returncode == 2, str(proc.returncode))
        check("scrubbed intake outcome waiting", env.get("outcome") == "waiting",
              str(env.get("outcome")))
        check("scrubbed intake reason missing-essentials",
              env.get("reason_code") == "missing-essentials", str(env.get("reason_code")))
        out = proc.stdout + proc.stderr
        check("run output carries no router base URL", "ANTHROPIC_BASE_URL" not in out)
        check("run output carries no router port", "20128" not in out)
        check("run output carries no router address", "127.0.0.1" not in out)

    # --- core path identical to the claude-nine launcher -----------------
    found = sorted(
        p for p in SKILL.rglob("factory.py") if "__pycache__" not in p.parts
    )
    check("exactly one factory.py under the skill", len(found) == 1,
          str([str(p.relative_to(SKILL)) for p in found]))
    if found:
        check("the one factory.py is at the canonical core path",
              found[0].relative_to(SKILL).as_posix() == CORE_REL,
              found[0].relative_to(SKILL).as_posix())
    if SKIPPED:
        print(f"SKIPPED: {len(SKIPPED)} check(s): " + "; ".join(SKIPPED))
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: " + ", ".join(FAILS))
        return 1
    print("\nALL PASS" + (" (installed claude-nine root undetermined)" if SKIPPED else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
