"""Hide the logins and keys inside workflow copies saved before copies were redacted.

    python3 -I -B hide_old_snapshots.py [--check]

nine-router-setup/scripts/setup-macos.sh runs this on every install and update. Each saved copy
goes through redact_secrets(), the one definition of a secret, and is swapped in place. Nothing is
deleted and only counts are printed. A login hidden here cannot be restored from the copy.

It looks in the 999 copy of the skill beside this one (../convert-and-flow-operator), and in the
copies each Claude config root links to.
"""
from __future__ import annotations

import json
import os
import re
import stat
import sys
import types
from collections import Counter
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2] / "convert-and-flow-operator" / "tools" / "engine"
sys.path.insert(0, str(ENGINE))
# The engine package imports `requests`, which a stock Mac python3 lacks; this program sends nothing.
sys.modules.setdefault("requests", types.ModuleType("requests"))

from cli_anything.gohighlevel.utils.snapshot_manager import redact_secrets  # noqa: E402

SKILL = "convert-and-flow-operator"
COPY_NAME = re.compile(r"\d{8}T\d{6}Z(-[\w-]+)?\.json")  # what capture_payload and snapshot_workflow write
HIDDEN, CLEAN, OTHER, LINK, FAILED = "hidden", "clean", "other", "link", "failed"


def _override(config_root: Path):
    """CAF_DATA_DIR as Claude Code's own settings pass it to `caf`; an unattended update never sees it."""
    try:
        return str(json.loads((config_root / "settings.json").read_bytes())["env"]["CAF_DATA_DIR"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def snapshot_folders(home: Path, env, self_skill: Path | None = None) -> list[Path]:
    """Every folder on this machine where a 999 copy of the engine saves workflow copies."""
    roots = [home / name for name in (".claude", ".claude-nine", ".codex", ".agents")]
    if env.get("CLAUDE_CONFIG_DIR"):
        roots.append(Path(env["CLAUDE_CONFIG_DIR"]))
    skills = [root / "skills" / SKILL for root in roots]
    # Whole skill folders that earlier installers and sync-nine-skills.sh --migrate moved aside.
    cache = Path(env.get("XDG_CACHE_HOME") or home / ".cache")
    for moved in (home / ".claude-skill-backups", cache / "sync-nine-skills" / "backups"):
        skills += moved.glob(SKILL + "[.-]*")
    installed = [s / "tools" / "engine" for s in skills]
    beside = (self_skill or Path(__file__).resolve().parent.parent).parent / SKILL / "tools" / "engine"
    data = [e.resolve() / "data" for e in [beside, ENGINE, *installed]]
    data += [Path(value) for value in [env.get("CAF_DATA_DIR", "").strip(), *map(_override, roots)] if value]
    # ultimate-funnel-ai gives each run its own CAF_DATA_DIR.
    funnel = Path(env.get("UFA_OWNER_DATA_DIR")
                  or home / "Library" / "Application Support" / "BlackCEO" / "999" / "ultimate-funnel-ai")
    data += (funnel / "workspace" / "runs").glob("*/*/.caf")
    return sorted({(d / "snapshots").resolve() for d in data if os.path.isdir(d / "snapshots")})


def hide_one(path: Path, write: bool = True) -> str:
    """The outcome for one file, which is rewritten only when it still holds a login or key."""
    if not COPY_NAME.fullmatch(path.name) or not path.is_file():
        return OTHER
    old = path.stat()
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return OTHER
    if not isinstance(saved, dict):
        return OTHER
    hidden = redact_secrets(saved)
    if hidden == saved:
        return CLEAN
    if write:
        # A fixed name: what a crash leaves (already hidden text) is replaced by the next run.
        new = path.with_name(f".{path.name}.hiding")
        new.unlink(missing_ok=True)
        try:
            with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
                json.dump(hidden, out, indent=2)
                out.flush()
                os.fsync(out.fileno())
            os.chmod(new, stat.S_IMODE(old.st_mode))
            os.utime(new, ns=(old.st_atime_ns, old.st_mtime_ns))
            os.replace(new, path)
        finally:
            new.unlink(missing_ok=True)
    return HIDDEN


def hide_all(folders, write: bool = True) -> tuple[Counter, set]:
    """Count the outcomes, and name the kinds of failure. A link inside a folder is never followed."""
    count, why = Counter(), set()

    def failed(error):
        count[FAILED] += 1
        why.add(type(error).__name__)

    for folder in folders:
        for place, subfolders, names in os.walk(folder, onerror=failed):
            count[LINK] += sum(os.path.islink(os.path.join(place, name)) for name in subfolders)
            for path in (Path(place, name) for name in names):
                try:
                    count[LINK if path.is_symlink() else hide_one(path, write)] += 1
                except Exception as error:  # one bad copy must not stop the rest
                    failed(error)
    return count, why


def main(argv) -> int:
    write = "--check" not in argv
    count, why = hide_all(snapshot_folders(Path.home(), os.environ), write)
    print(f"[old workflow copies] {count[HIDDEN]} {'had logins hidden now' if write else 'WOULD have logins hidden'}; "
          f"{count[CLEAN]} already without logins; {count[OTHER]} left alone (not a saved copy); "
          f"{count[LINK]} link(s) not followed; {count[FAILED]} could not be read or changed")
    if why:
        print(f"[old workflow copies] FAILED: {count[FAILED]} may still show a login ({', '.join(sorted(why))})")
    return 1 if why else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
