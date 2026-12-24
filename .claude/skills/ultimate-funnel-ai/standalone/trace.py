"""What this machine has for a campaign by itself, and what stays a plan. It reads and never writes.

Six traces, in the words of F57-A1: path roots, secret resolution, session cleanup, seam receipts, local
grants, and the plan-only gaps. A setting is named and said to be there or not; its value is never read out.
"""
from __future__ import annotations

import sys
from pathlib import Path

from ufa.core.contracts import tables
from ufa.core.contracts.interfaces import NotAvailable

from standalone.wiring import BY_HAND_LINE, NEEDED_SETTINGS, by_hand

SKILLS = {6: "pages", 44: "records", 71: "one page", 49: "a funnel of steps", 50: "e-mail words", 48: "ads",
          45: "how a picture looks", 66: "which picture model", 74: "the one picture job"}
SETTINGS = (*NEEDED_SETTINGS, "GOHIGHLEVEL_FIREBASE_REFRESH_TOKEN", "KIE_API_KEY")
ASK_SEAMS = "import skill_runner; print('SEAMS:' + skill_runner.seams_refusal())"
NO_AD_SYSTEM = "No ad system is connected here: the brief is written and the person places the ads."


def row(trace, what, there, detail):
    return {"trace": trace, "what": what, "there": there, "detail": detail}


def paths(host):
    yield row("path roots", "this install's own data folder", host.data_dir.is_dir(), str(host.data_dir))
    for number, what in SKILLS.items():
        folder = host.skill_folder(number)
        yield row("path roots", f"Skill {number}, {what}", bool(folder), folder or "not installed")


def secrets(host):
    named = host.setting("SECRETS_ENV")
    yield row("secret resolution", "the one secrets file, named by SECRETS_ENV", bool(named and Path(named).is_file()),
              "read by name when this process does not hold it" if named else "SECRETS_ENV is not set")
    for name in SETTINGS:
        yield row("secret resolution", name, bool(host.setting(name)), "set" if host.setting(name) else "not set")


def cleanup(host):
    folder = host.skill_folder(71)
    registry = Path(folder) / "scripts" / "browser_sessions.py" if folder else None
    yield row("session cleanup", "Skill 71's browser session registry", bool(registry and registry.is_file()),
              "every browser session is registered when it opens and closed or reaped after the stage; "
              "the person's own windows are never touched")


def seams(host):
    folder = host.skill_folder(6)
    if not folder:
        yield row("seam receipts", "Skill 6's four seams", False, "Skill 6 is not installed")
        return
    try:
        answer = host.run_child([sys.executable, "-B", "-c", ASK_SEAMS], folder=folder, timeout_seconds=120,
                                optional_settings=("SECRETS_ENV", "SKILL6_SEAMS_RECEIPT_DIR", "HOME"))
        lines = [line[6:] for line in answer["output"].splitlines() if line.startswith("SEAMS:")]
    except NotAvailable:
        lines = []
    why = lines[-1] if lines else "Skill 6 did not answer"
    yield row("seam receipts", "Skill 6's four seams", not why,
              why or "all four pass and the receipt is for these files; a live page write may be asked for")


def grants(engine, client_id):
    waiting = len(engine.approvals.pending(client_id)) if client_id else 0
    yield row("local grants", "the person's yes", True,
              f"kept in {engine.host.data_dir / 'approvals'}; {waiting} waiting. Typed by the person at their own terminal, for one exact action, "
              "used once, with an end time. It is weaker than a signed-in owner: it guards against mistakes and is "
              "not proof against a model that writes files")


def gaps(engine):
    """Every action that stops at a plan here, and why."""
    skill_of = {found["job"]: found["skill"] for found in tables.skill_rows()}
    for action, spec in tables.actions().items():
        missing = sorted({skill_of[job] for job in spec["jobs"] if job in skill_of and not engine.host.skill_folder(skill_of[job])})
        why = (BY_HAND_LINE if by_hand(action)
               else "There are no department agents here; each step is done one at a time."
               if action not in engine.dispatcher._handlers
               else NO_AD_SYSTEM if spec["module"] == "plai"
               else "It stays on this machine; no e-mail sender is connected." if action == "report.send"
               else "Not installed here: " + ", ".join(f"Skill {number}" for number in missing) + "." if missing else None)
        if why:
            yield row("plan-only gaps", action, False, why)


def trace(engine, client_id=None):
    host = engine.host
    return [*paths(host), *secrets(host), *cleanup(host), *seams(host), *grants(engine, client_id), *gaps(engine)]
