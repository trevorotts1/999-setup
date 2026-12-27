#!/usr/bin/env python3
"""helper-deps.py — pin, install and preflight the KIE helper skills (W3-03-U5).

A clean 999 install must RECEIVE the provider helpers the factory invokes;
a reference to an onboarding skill does not install it (directive 2.4).
Pinned versions and sha256 hashes live in helper-dependencies.json.

  install    verify the vendored helpers against the pins, copy each one into
             <config root>/skills/<name> (an existing different copy is backed
             up externally first, never deleted), then run preflight. A "files"
             helper owns only its pinned files inside a shared tree it does not
             own, so it is MERGED into that tree and never replaces it; a linked
             destination is never written through. One run
             covers EVERY config root the machine has: with no --root and no
             CLAUDE_CONFIG_DIR that is both ~/.claude and ~/.claude-nine when
             both exist, so plain claude and claude-nine receive the same set.
             --preserve-existing NEVER writes a backup copy: a differing or
             symlinked existing file or directory is left untouched and the run
             fails closed (nonzero) instead.
  preflight  exit 0 only when every required helper is present at its pinned
             tree hash in every root; otherwise exit 1 naming each failing
             helper, the root and the exact repair command (actionable; stdlib
             only; never prints secret values — none are read)
  repin      recompute the pins from installer-registration/helpers/ —
             operator action when a helper is upgraded; review the diff

Exit codes: 0 ok, 1 a check failed, 2 usage/internal error.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_MANIFEST = HERE / "helper-dependencies.json"
HELPERS_DIR = HERE / "helpers"
SCHEMA = "blackceo.helper-dependencies/v1"

# What ships, and where each helper comes from: the onboarding-owned canonical
# repository named in directive section 5.1. name = directory installed under
# <config root>/skills/. kind "skill" is a folder with SKILL.md; kind "files"
# is a pinned set of shared files that is not a skill of its own (KIE-U1).
HELPER_SPECS = [
    ("66", "66-kie-image", "kie-image",
     "KIE image model selection, prompt constraints, domain QC",
     "openclaw-onboarding/66-kie-image", "skill"),
    ("67", "67-kie-video", "kie-video",
     "KIE video routing (no hardcoded model registry)",
     "openclaw-onboarding/67-kie-video", "skill"),
    ("68", "68-kie-audio", "kie-audio",
     "KIE/Suno audio request contract, model selection, domain QC",
     "openclaw-onboarding/68-kie-audio", "skill"),
    ("74", "74-kie-live-adapter", "kie-live-adapter",
     "KIE paid transport: discovery, schemas, upload, submit, poll, credits",
     "openclaw-onboarding/74-kie-live-adapter", "skill"),
    ("46", "46-kie-callback-relay", "kie-callback-relay",
     "Callback relay (webhook-primary result path for paid generations)",
     "openclaw-onboarding/46-kie-callback-relay", "skill"),
    ("07", "07-kie-setup", "kie-setup",
     "KIE setup: credentials, router and the common rules 1 through 13 "
     "(references/kie-common-rules.md)",
     "openclaw-onboarding/07-kie-setup", "skill"),
    ("shared-utils", "shared-utils", "shared-utils",
     "The shared launch runtime (client_intake, signature_launch, "
     "signature_launch_contract) plus the KIE key resolver, prompt rule 12 "
     "enforcer, declared gate list and its test; merged into the installed "
     "shared-utils tree, never swapped in for it",
     "openclaw-onboarding/shared-utils", "files"),
    # Agnes doors, vendored the same way as the KIE helpers (W3-twin-sync-U2).
    # OPTIONAL: required=false, so preflight never fails a box that does not
    # run Agnes; `install` still ships them because they are already vendored.
    ("63", "63-agnes-image", "agnes-image",
     "Agnes image: one POST synchronous text/image generation, prompt policy, "
     "domain QC",
     "openclaw-onboarding/63-agnes-image", "skill"),
    ("64", "64-agnes-video", "agnes-video",
     "Agnes video: approved model router plus the create-task/poll-result "
     "workflow",
     "openclaw-onboarding/64-agnes-video", "skill"),
]

# Spec ids whose helpers are vendored and pinned but not required: a box that
# never calls Agnes still passes preflight.
OPTIONAL_SPEC_IDS = {"63", "64"}

# For a "files" helper: (path inside helpers/<name>/, path inside the
# openclaw-onboarding repository). The pin guard checks each of these against
# the onboarding ref, so a newer onboarding copy fails CI.
#
# shared-utils carries the whole launch RUNTIME, not a KIE-only subset (F13):
# client_intake (the guided interview), ghl (GHL helpers incl. the {a|b|c}
# word-choice resolver Skill 75's ghl_sender loads), signature_launch (the
# launch adapters, events, scheduler and the experience modules) and
# signature_launch_contract (the plan/approval contract Skill 83 requires).
# The list is DERIVED from the vendored tree so adding a runtime module cannot
# silently leave it unpinned; only the KIE files keep an explicit source path
# (their onboarding homes differ).
_SHARED_UTILS_DIRS = ("client_intake", "ghl", "signature_launch", "signature_launch_contract")
KIE_FILE_SOURCES = {
    "key_resolver.py": "shared-utils/key_resolver.py",
    "kie_prompt_enforcer.py": "shared-utils/kie_prompt_enforcer.py",
    "kie_prompt_gates.json": "shared-utils/kie_prompt_gates.json",
    "kie-prompt-enforcer-and-gates.test.py":
        "tests/unit/kie-prompt-enforcer-and-gates.test.py",
}
# The same four KIE entries are the base of both derived lists: the runtime-only
# derivation (_runtime_file_sources) and the whole-tree derivation (file_sources).
# One literal, two names — the merge of the two independent F13 fixes.
_SHARED_UTILS_TOP_LEVEL = KIE_FILE_SOURCES
# Test suites, fixtures and bytecode are not runtime; they stay out of the pin.
_FILES_HELPER_SKIP_DIRS = {"__pycache__", "tests", "fixtures"}


def _runtime_file_sources(name):
    """(path inside helpers/<name>/, path inside openclaw-onboarding), sorted.

    Runtime trees map to the same relative path inside the onboarding
    repository; the KIE files keep their explicit onboarding homes.
    """
    root = HELPERS_DIR / name
    found = dict(_SHARED_UTILS_TOP_LEVEL)
    for directory in _SHARED_UTILS_DIRS:
        for path in sorted((root / directory).rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            parts = set(rel.split("/"))
            if parts & _FILES_HELPER_SKIP_DIRS or rel.endswith(".pyc"):
                continue
            found[rel] = "shared-utils/" + rel
    return sorted(found.items())


FILE_SOURCES = {"shared-utils": _runtime_file_sources("shared-utils")}

# Same exclusions the repository .gitignore enforces, so a clean clone hashes
# identical to the tree this machine pinned.
def _skip(rel):
    parts = rel.split("/")
    return ("__pycache__" in parts
            or rel.endswith(".pyc")
            or ".bak-" in rel
            or rel.endswith(".log")
            or parts[-1] == ".DS_Store")

def file_sources(name):
    """(vendored path, onboarding path) for one "files" helper, sorted.

    Every regular file under helpers/<name>/ is pinned against the same
    relative path in openclaw-onboarding, so the pin guard proves the whole
    runtime this tool copies is the onboarding tree — not a subset of it.
    """
    root = HELPERS_DIR / name
    found = dict(KIE_FILE_SOURCES)
    if root.is_dir():
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if rel in found or _skip(rel):
                continue
            found[rel] = "shared-utils/" + rel
    return sorted(found.items())

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def _tree_from_lines(lines):
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()

def tree_hash(root):
    """sha256 over sorted '<file_sha256>  <relpath>' lines (posix paths)."""
    root = Path(root)
    lines = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if _skip(rel):
            continue
        lines.append(f"{sha256_file(p)}  {rel}")
    return _tree_from_lines(lines)

def tree_stats(root):
    root = Path(root)
    count = 0
    size = 0
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if _skip(rel):
            continue
        count += 1
        size += p.stat().st_size
    return count, size

def all_helpers(manifest):
    """Every pinned helper: install and repin cover optional ones too."""
    return list(manifest["helpers"])

def helper_kind(h):
    return h.get("kind", "skill")

def has_skill_md(h, src):
    """A "files" helper is not a skill folder; only "skill" needs SKILL.md."""
    if helper_kind(h) != "skill":
        return True
    return (Path(src) / "SKILL.md").is_file()

def config_roots(root_args):
    """Config roots one install/preflight run must cover.

    --root (repeatable) wins; then CLAUDE_CONFIG_DIR, which is the single root
    of a single-root machine; otherwise every config root this machine already
    has (~/.claude and ~/.claude-nine), falling back to ~/.claude when neither
    exists yet. CLAUDE_CONFIG_DIR is only ever read, never assigned.
    """
    if root_args:
        return [Path(r).expanduser() for r in root_args]
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        return [Path(env).expanduser()]
    home = Path.home()
    have = [p for p in (home / ".claude", home / ".claude-nine") if p.exists()]
    return have or [home / ".claude"]

def script_ref():
    return str(Path(__file__).resolve())

def load_manifest(path):
    path = Path(path)
    if not path.is_file():
        raise SystemExit(
            f"helper deps FATAL: manifest missing: {path}\n"
            f"  Repair: restore installer-registration/helper-dependencies.json "
            f"from the repository.")
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise SystemExit(f"helper deps FATAL: manifest unreadable: {path} ({e})")
    if not isinstance(m.get("helpers"), list) or not m["helpers"]:
        raise SystemExit(f"helper deps FATAL: manifest has no helpers: {path}")
    return m

def required_helpers(manifest):
    return [h for h in manifest["helpers"] if h.get("required", True)]

def target_of(root, name):
    return Path(root) / "skills" / name

def repair_cmd(root, roots):
    if len(roots) > 1:  # several roots on this machine: cover them all
        return f"{script_ref()} install"
    return f"{script_ref()} install --root {root}"

# ---------------------------------------------------------------- preflight --
def _preflight_root(root, roots, helpers):
    failures = []
    suffix = f" @ {root}" if len(roots) > 1 else ""
    repair = repair_cmd(root, roots)
    for h in helpers:
        name, sid, ver = h.get("name"), h.get("id"), h.get("version")
        dst = target_of(root, name)
        pin = h.get("treeSha256")
        if not pin:
            failures.append(
                f"MISSING PIN helper '{name}' (Skill {sid}): manifest entry has "
                f"no treeSha256. Repair: rerun `{script_ref()} repin` from a "
                f"repository checkout and commit the manifest.{suffix}")
            continue
        if not dst.is_dir() or not has_skill_md(h, dst):
            failures.append(
                f"MISSING helper '{name}' (Skill {sid}, {ver}): expected "
                f"{dst} with SKILL.md. Repair: run `{repair}` "
                f"(AGENT_INSTALL.md section 5), then rerun this preflight."
                f"{suffix}")
            continue
        if helper_kind(h) == "files":
            # A "files" helper is MERGED into a shared tree it does not own, so the
            # tree hash of that destination is not this helper's pin and extra files
            # beside the pinned ones are expected, not damage. Each pinned file is
            # judged on its own: presence and its own sha256.
            for row in h.get("files") or []:
                path = dst / row["path"]
                if not path.is_file():
                    failures.append(
                        f"MISSING file '{row['path']}' of helper '{name}' "
                        f"(Skill {sid}, {ver}): expected {path}. Repair: run "
                        f"`{repair}`.{suffix}")
                    continue
                got = sha256_file(path)
                if row.get("sha256") and got != row["sha256"]:
                    failures.append(
                        f"HASH MISMATCH file '{row['path']}' of helper '{name}' "
                        f"(Skill {sid}, {ver}): expected {row['sha256']}, found "
                        f"{got} at {path}. Repair: run `{repair}` to restore the "
                        f"pinned copy.{suffix}")
            continue
        got = tree_hash(dst)
        if got != pin:
            failures.append(
                f"HASH MISMATCH helper '{name}' (Skill {sid}, {ver}): expected "
                f"{pin}, found {got} at {dst}. Repair: run "
                f"`{repair}` to restore the pinned copy.{suffix}")
    return failures

def cmd_preflight(a):
    roots = config_roots(a.root)
    manifest = load_manifest(a.manifest)
    helpers = required_helpers(manifest)
    multi = len(roots) > 1
    failures = []
    for root in roots:
        failures += _preflight_root(root, roots, helpers)
    checked = len(roots) * len(helpers)
    ok = checked - len(failures)
    for f in failures:
        print(f"helper preflight: FAIL {f}")
    if failures:
        print(f"helper preflight: {ok}/{checked} helper/root pairs OK; "
              f"{len(failures)} failed.")
        return 1
    where = (", ".join(str(r) for r in roots)) if multi else str(roots[0])
    print(f"helper preflight: ok — {ok}/{checked} helpers present at "
          f"pinned hashes under {where}/skills")
    return 0

# ------------------------------------------------------------------ install --
def _backup(dst, backup_dir):
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%dT%H%M%S")
    backup = backup_dir / f"{dst.name}.{ts}"
    n = 1
    while backup.exists():  # two roots can converge in the same second
        n += 1
        backup = backup_dir / f"{dst.name}.{ts}-{n}"
    shutil.move(str(dst), str(backup))
    if not backup.is_dir():
        raise RuntimeError(f"backup verification failed: {backup}")
    return backup

def _symlinked_component(root, path):
    """First symlink from <root>/skills down to path (inclusive), or None."""
    root = Path(root)
    try:
        rel = Path(path).relative_to(root)
    except ValueError:
        return Path(path) if Path(path).is_symlink() else None
    cur = root
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            return cur
    return None

def _install_root(root, helpers, backup_dir, multi, preserve=False):
    errors = []
    suffix = f" @ {root}" if multi else ""
    for h in helpers:
        name, sid, ver = h.get("name"), h.get("id"), h.get("version")
        pin = h.get("treeSha256")
        src = HELPERS_DIR / name
        dst = target_of(root, name)
        # 1. repository integrity: vendored copy must match its pin
        if not src.is_dir() or not has_skill_md(h, src):
            errors.append(
                f"VENDORED SOURCE MISSING helper '{name}': expected {src}. "
                f"Repair: restore installer-registration/helpers/{name} from "
                f"the repository.{suffix}")
            continue
        src_hash = tree_hash(src)
        if pin and src_hash != pin:
            errors.append(
                f"VENDORED HASH MISMATCH helper '{name}' (Skill {sid}): manifest "
                f"pin {pin}, vendored {src_hash}. Repair: inspect the change; if "
                f"intended, rerun `{script_ref()} repin` and commit the "
                f"manifest.{suffix}")
            continue
        # 1b. a "files" helper is MERGED into the shared tree, never swapped in for it.
        # The destination holds the whole runtime (client_intake, signature_launch,
        # signature_launch_contract, ...) and this helper owns only its pinned files;
        # replacing the tree with the KIE subset deleted those modules on every box
        # that ran an install (F13). A linked destination is never written through:
        # the link already supplies the runtime, so the pinned files must be visible
        # through it and that is all this tool checks.
        if helper_kind(h) == "files":
            rows = h.get("files") or []
            if preserve:
                link = _symlinked_component(root, dst)
                if link is not None:
                    errors.append(
                        f"SYMLINKED DESTINATION helper '{name}' (Skill {sid}): "
                        f"{link} is a symlink; --preserve-existing refuses it "
                        f"and writes nothing there.{suffix}")
                    continue
                blocked = []
                for r in rows:
                    target = dst / r["path"]
                    link = _symlinked_component(root, target)
                    if link is not None:
                        blocked.append(f"{r['path']} (symlink component {link})")
                    elif target.is_symlink() or (
                            target.exists() and not target.is_file()):
                        blocked.append(f"{r['path']} (not a regular file)")
                    elif target.is_file() and r.get("sha256") \
                            and sha256_file(target) != r["sha256"]:
                        blocked.append(f"{r['path']} (differs from the pin)")
                if dst.exists() and not dst.is_dir():
                    blocked.append(f"{dst} (not a directory)")
                if blocked:
                    errors.append(
                        f"PRESERVE existing helper '{name}' (Skill {sid}): "
                        f"left untouched: {', '.join(blocked[:8])}"
                        f"{' and more' if len(blocked) > 8 else ''}. Repair: "
                        f"move those files aside yourself, then rerun."
                        f"{suffix}")
                    continue
                missing = [r["path"] for r in rows
                           if not (dst / r["path"]).is_file()]
                try:
                    dst.mkdir(parents=True, exist_ok=True)
                    for r in rows:
                        target = dst / r["path"]
                        if target.is_file():
                            continue
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(src / r["path"], target)
                except Exception as e:
                    errors.append(f"INSTALL FAILED helper '{name}': {e}{suffix}")
                    continue
                print(f"helper install: {name} {ver} -> {dst} "
                      f"({'merged' if missing else 'up to date'})")
                continue
            if dst.is_symlink():
                missing = [r["path"] for r in rows if not (dst / r["path"]).is_file()]
                if missing:
                    errors.append(
                        f"LINKED DESTINATION helper '{name}' (Skill {sid}): {dst} "
                        f"is a link and does not expose {missing}. Repair: add "
                        f"those files to the linked tree, or point "
                        f"{dst.parent} at a copied install; this tool never writes "
                        f"through a link.{suffix}")
                    continue
                print(f"helper install: {name} {ver} -> {dst} "
                      f"(linked; pinned files visible)")
                continue
            stale = [r["path"] for r in rows
                     if not (dst / r["path"]).is_file()
                     or (r.get("sha256")
                         and sha256_file(dst / r["path"]) != r["sha256"])]
            try:
                dst.mkdir(parents=True, exist_ok=True)
                for row in rows:
                    target = dst / row["path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src / row["path"], target)
            except Exception as e:
                errors.append(f"INSTALL FAILED helper '{name}': {e}{suffix}")
                continue
            print(f"helper install: {name} {ver} -> {dst} "
                  f"({'merged' if stale else 'up to date'})")
            continue
        # 2. converge the install target
        if preserve:
            link = _symlinked_component(root, dst)
            if link is not None:
                errors.append(
                    f"SYMLINKED DESTINATION helper '{name}' (Skill {sid}): "
                    f"{link} is a symlink; --preserve-existing refuses it and "
                    f"writes nothing there.{suffix}")
                continue
            if dst.is_dir():
                if pin and tree_hash(dst) == pin:
                    print(f"helper install: {name} {ver} -> {dst} (up to date)")
                    continue
                errors.append(
                    f"PRESERVE existing helper '{name}' (Skill {sid}): {dst} "
                    f"differs from the pin and is left untouched; "
                    f"--preserve-existing never writes a backup copy. Repair: "
                    f"move {dst} aside yourself, then rerun.{suffix}")
                continue
            if dst.exists() or dst.is_symlink():
                errors.append(
                    f"PRESERVE existing helper '{name}' (Skill {sid}): {dst} "
                    f"is not a directory and is left untouched; "
                    f"--preserve-existing never writes a backup copy. Repair: "
                    f"move {dst} aside yourself, then rerun.{suffix}")
                continue
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(src, dst)
                print(f"helper install: {name} {ver} -> {dst} (installed)")
            except Exception as e:
                errors.append(f"INSTALL FAILED helper '{name}': {e}{suffix}")
            continue
        try:
            if dst.is_dir() and not dst.is_symlink():
                if pin and tree_hash(dst) == pin:
                    print(f"helper install: {name} {ver} -> {dst} (up to date)")
                    continue
                backup = _backup(dst, backup_dir)
                print(f"helper install: {name} {ver} backed up {dst} -> {backup}")
            elif dst.is_symlink() or dst.exists():
                # link or stray file: compare through it, otherwise drop the
                # LINK only (never a link target) and replace with the copy
                try:
                    if dst.is_dir() and pin and tree_hash(dst) == pin:
                        print(f"helper install: {name} {ver} -> {dst} "
                              f"(up to date)")
                        continue
                except OSError:
                    pass
                if dst.is_dir() and not dst.is_symlink():
                    backup = _backup(dst, backup_dir)
                    print(f"helper install: {name} {ver} backed up {dst} "
                          f"-> {backup}")
                else:
                    dst.unlink()  # removes the link/stray, not its target
                    print(f"helper install: {name} {ver} removed stale link "
                          f"{dst}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dst)
            print(f"helper install: {name} {ver} -> {dst} (installed)")
        except Exception as e:
            errors.append(f"INSTALL FAILED helper '{name}': {e}{suffix}")
    return errors

def cmd_install(a):
    roots = config_roots(a.root)
    preserve = getattr(a, "preserve_existing", False)
    backup_dir = (Path(a.backup_dir).expanduser() if a.backup_dir
                  else Path.home() / ".claude-skill-backups")
    manifest = load_manifest(a.manifest)
    helpers = all_helpers(manifest)  # optional helpers ship too
    errors = []
    for root in roots:
        errors += _install_root(root, helpers, backup_dir, len(roots) > 1,
                                preserve)
    if errors:
        for e in errors:
            print(f"helper install: FAIL {e}")
        print(f"helper install: {len(errors)} helper(s) failed; not running "
              f"preflight.")
        return 1
    # 3. always finish with the preflight — install is only done on exit 0
    return cmd_preflight(a)

# -------------------------------------------------------------------- repin --
def cmd_repin(a):
    manifest_path = Path(a.manifest)
    old = {}
    prior = {}
    if manifest_path.is_file():
        try:
            prior = json.loads(manifest_path.read_text(encoding="utf-8"))
            old = {h.get("name"): h for h in prior.get("helpers", [])}
        except Exception:
            old = {}
            prior = {}
    helpers = []
    missing = []
    for sid, name, skill_name, role, source, kind in HELPER_SPECS:
        src = HELPERS_DIR / name
        if not src.is_dir() or not has_skill_md({"kind": kind}, src):
            missing.append(name)
            continue
        count, size = tree_stats(src)
        prev = old.get(name, {})
        version = prev.get("version")
        vf = src / "skill-version.txt"
        if vf.is_file():
            version = vf.read_text(encoding="utf-8").strip() or version
        entry = {
            "id": sid,
            "name": name,
            "skillName": skill_name,
            "role": role,
            "kind": kind,
            "required": sid not in OPTIONAL_SPEC_IDS,
            "version": version,
            "sourceRepo": "https://github.com/trevorotts1/openclaw-onboarding",
            "sourcePath": source,
            "installPath": f"skills/{name}",
            "fileCount": count,
            "sizeBytes": size,
            "treeSha256": tree_hash(src),
            "skillMdSha256": (sha256_file(src / "SKILL.md")
                              if (src / "SKILL.md").is_file() else None),
        }
        # A "files" helper has no skill-version.txt: its version IS its content
        # hash, so a carried-over version is never kept and "stale" is decided
        # file by file by the pin guard.
        if kind == "files":
            # Its content IS its version: never keep a stale version when the
            # composition changes (the old code kept the previous stamp).
            entry["version"] = "sha256:" + entry["treeSha256"][:12]
            entry["files"] = [
                {"path": rel, "sourcePath": onb, "sha256": sha256_file(src / rel)}
                for rel, onb in file_sources(name)
            ]
            entry["skillMdSha256"] = None
        helpers.append(entry)
    if missing:
        print("helper deps repin: FAIL vendored helper(s) missing: "
              + ", ".join(missing))
        return 1
    manifest = {
        "schema": SCHEMA,
        "unit": "W3-03-U5",
        "source": "directive section 2.4 and section 5.3; helper identities "
                  "directive section 5.1",
        "generatedBy": "installer-registration/helper-deps.py repin",
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "hash": {
            "algorithm": "sha256",
            "tree": "sha256 over the sorted lines '<file_sha256>  "
                    "<relative/path>' for every regular file under the helper "
                    "root (posix relative paths), skipping __pycache__/, "
                    "*.pyc, *.bak-*, *.log, .DS_Store — the same exclusions "
                    "the repository .gitignore enforces",
            "file": "sha256 of the raw file bytes",
        },
        "install": {
            "command": "python3 installer-registration/helper-deps.py install",
            "windowsCommand":
                "py installer-registration\\helper-deps.py install",
            "target": "<config root>/skills/<name>",
            "roots": "every config root the machine has: ~/.claude and "
                     "~/.claude-nine when both exist; CLAUDE_CONFIG_DIR when "
                     "set (single root); ~/.claude otherwise",
            "configRoot": "CLAUDE_CONFIG_DIR when set, otherwise ~/.claude "
                          "(read only; never assigned by this tool)",
            "backupDir": "~/.claude-skill-backups/<name>.<timestamp> "
                         "(existing differing copies are moved there, never "
                         "deleted)",
            "wiredInto": "AGENT_INSTALL.md section 5",
        },
        "preflight": {
            "command": "python3 installer-registration/helper-deps.py preflight",
            "exitOk": 0,
            "exitFail": 1,
            "rule": "a required helper that is absent, lacks SKILL.md (skill "
                    "kind), or does not match its pinned treeSha256 fails the "
                    "preflight with the helper name, the root and the repair "
                    "command",
        },
        "pinGuard": {
            "command": "python3 installer-registration/check-helper-pins.py "
                       "--onboarding <openclaw-onboarding checkout>",
            "exitOk": 0,
            "exitFail": 1,
            "rule": "every pin must equal trevorotts1/openclaw-onboarding at "
                    "the checked ref: skill helpers by version and tree hash, "
                    "files helpers file by file; a stale pin or a vendored "
                    "folder that drifted from its pin fails",
            "ci": ".github/workflows/helper-pin-guard.yml",
        },
        "helpers": helpers,
    }
    # F58's top-level skillClosures block (pins-follow --bump calls repin): keep
    # it with the same JSON value when the manifest being rewritten has it.
    if "skillClosures" in prior:
        manifest["skillClosures"] = prior["skillClosures"]
        manifest["helpers"] = manifest.pop("helpers")
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=False)
                             + "\n", encoding="utf-8")
    print(f"helper deps repin: wrote {manifest_path} "
          f"({len(helpers)} helpers pinned)")
    return 0

# --------------------------------------------------------------------- main --
def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="helper-deps.py",
        description="Pin, install and preflight the KIE helper skills.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
        p.add_argument("--root", action="append", default=None,
                       help="Claude config root (repeatable). Default: "
                            "CLAUDE_CONFIG_DIR if set, else every config root "
                            "the machine has, else ~/.claude")

    p = sub.add_parser("install", help="Install pinned helpers, then preflight.")
    common(p)
    p.add_argument("--backup-dir", default=None)
    p.add_argument("--preserve-existing", action="store_true",
                   help="Never write a backup copy: leave any differing or "
                        "symlinked existing file or directory untouched and "
                        "fail the run (nonzero).")

    p = sub.add_parser("preflight",
                       help="Exit 1 unless every required helper is present "
                            "at its pinned hash.")
    common(p)

    p = sub.add_parser("repin", help="Recompute pins from vendored helpers.")
    common(p)

    a = ap.parse_args(argv)
    if a.cmd == "install":
        return cmd_install(a)
    if a.cmd == "preflight":
        return cmd_preflight(a)
    return cmd_repin(a)

if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:  # internal error: nonzero, never a silent pass
        print(f"helper deps: internal error: {e}", file=sys.stderr)
        sys.exit(2)
