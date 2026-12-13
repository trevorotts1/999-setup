#!/usr/bin/env python3
"""bundle_adapter.py - the ONE implementation of the bundled-skill bundle.

Why this file exists (T-37). The macOS and Windows installers each parsed
CONTROL/bundled-skills.txt and resolved skill sources themselves, and update
decisions rested on version labels alone. Two implementations can drift, and a
version label says nothing about the bytes on disk, so nothing proved that the
artefact a box would install was the artefact that was shipped.

This module is now the single source for:

  * the bundled-skill list        --list-skills     (both installers call it)
  * the ordered install plan      --install-plan    (both installers call it)
  * the preservation rule         install_plan()    (decide() decides; an
    installation that is not the shipped bytes is never replaced)
  * the canonical content digest  tree_digest()     (hash parity)
  * the content record            CONTROL/bundle-digests.json (--write-digests)
  * the update decision           plan_update()     (version AND content)
  * the self-check                --check
  * the install check             --check-install   (hash parity of the installed copy)

HASH PARITY. "The same artefact hashed two ways must agree, and a hash recorded
in one place must equal the hash actually built." The record is
CONTROL/bundle-digests.json; the two computations are (a) tree_digest() over
this checkout and (b) tree_digest() over the installed copy. Both go through
canonical_bytes()/tree_manifest(), so a Windows CRLF checkout, a Mac LF
checkout, a re-ordered directory listing or a stripped trailing space all hash
to the same value. A changed byte does not. Computation (b) is
--check-install --claude-root <root>: it digests each installed skill (a link or
a copied tree below <root>/skills/) and compares it with the shipped digest and
the record, then re-derives the install-side distribution order through the same
cohort-gate digest the plan records. It is read-only; it never installs.

CANONICALISATION (recorded verbatim in the record file, so it cannot silently
change meaning):

  paths      POSIX-relative, sorted by UTF-8 bytes; creation order irrelevant
  text       UTF-8 with no NUL in the first 8 KiB: CRLF and lone CR folded to
             LF, trailing SP/TAB stripped from every line, trailing blank lines
             dropped, exactly one final LF
  binary     raw bytes (a NUL in the first 8 KiB, or non-UTF-8 content)
  symlinks   recorded by target string, never followed (no loops, no escapes)
  excluded   .git, node_modules, __pycache__, .pytest_cache, .venv, .DS_Store,
             *.pyc, workflow-guard runtime state (the `state/` dir under
             `hooks/workflow-guard/` or `tools/hooks/`, written by the guard
             at runtime and gitignored) - build/editor/runtime dross that is
             not part of the artefact. Without this exclusion a developer
             checkout that once ran the guard digests a file a clean CI
             checkout never has, and the recorded pin goes red on CI only.
  missing    an absent tree digests to (None, [], reason); it never crashes

INSTALLER PARITY. Both installers call --list-skills and --install-plan, so
they cannot disagree about which skills install, where each source lives or
which target each link takes. The OS-specific link mechanics differ by design
(symlink on POSIX, junction on Windows); that difference is named in
installer_parity_problems() and in --check, never left implicit.

Stdlib only. Python 3.9+.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA_COMPONENTS = "bundled-components@1"
SCHEMA_DIGESTS = "bundle-digests@1"

# Distinct exit codes for --check: a gate can then fail on a real defect and
# still tell an unproven-but-not-failed case apart from a pass.
RC_PASS = 0
RC_FAIL = 1
RC_UNDETERMINED = 2
RC_DRIFT = 3
REGISTRY_PATH = "CONTROL/bundled-skills.txt"
COMPONENTS_PATH = "CONTROL/bundled-components.json"
DIGESTS_PATH = "CONTROL/bundle-digests.json"

INSTALLER_MAC = ".claude/skills/nine-router-setup/scripts/setup-macos.sh"
INSTALLER_WIN = ".claude/skills/nine-router-setup/scripts/setup-windows.ps1"
INSTALLER_DELEGATION = ("bundle_adapter.py", "--install-plan")

# Tokens both consumers must still carry so the plan's preservation actions are
# obeyed. A plan row nothing honours is not a fix: the old consumers linked any
# action they did not recognise, which is how a `preserve` row could still
# replace a real installation.
INSTALLER_CONTRACT_TOKENS = ("up-to-date", "relink", "preserve",
                             "unknown plan action")

# The standalone fallback both installers carry when there is no repo checkout.
# Here so installer_parity_problems() can prove the two scripts still agree.
FALLBACK_SKILLS = ("nine-router-setup", "spec-protocol", "kaizen", "eli5", "bro")

# The harness config roots this repo recognises on a box, under $HOME. A box can
# carry several; the ACTIVE one is the root an installer is handed, never a
# guess. Only `claude` and `claude-nine` are install targets (AGENT_INSTALL.md
# step 5). `codex` and `agents` carry links into the same skills and are READ
# for visibility only: an installer never rewrites them.
HARNESS_ROOTS = (
    ("claude", ".claude"),
    ("claude-nine", ".claude-nine"),
    ("codex", ".codex"),
    ("agents", ".agents"),
)
INSTALL_HARNESSES = ("claude", "claude-nine")
SKILLS_DIRNAME = "skills"

CANONICALISATION = (
    "paths: posix-relative, sorted by utf-8 bytes | "
    "text: crlf+cr -> lf, trailing sp/tab stripped, trailing blank lines "
    "dropped, one final lf | "
    "binary: raw bytes (nul in first 8kib or non-utf-8) | "
    "symlinks: target string, not followed | "
    "excluded: .git node_modules __pycache__ .pytest_cache .venv .DS_Store *.pyc "
    "workflow-guard/state tools/hooks/state (runtime, gitignored)"
)

SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".pytest_cache", ".venv"})
SKIP_FILES = frozenset({".DS_Store"})
SKIP_SUFFIXES = (".pyc",)
# Runtime state written by the workflow guard (staffing.py default_state_dir:
# HERE/state). Gitignored in .gitignore for hook-skill; the spec-protocol copy
# under tools/hooks/state is the same file by the same writer. A `state`
# directory directly under a hooks dir is never source.
SKIP_STATE_PARENTS = frozenset({"workflow-guard", "hooks"})

# Per-host invocation claims. The macOS installer's adapter-driven install path
# is PROBED for real here (verify_host_invocation reproduces the exact
# --list-skills / --install-plan calls the installer makes and can clear or set
# the claim on evidence). The other four hosts have no probe a non-mutating
# check can run, so each names the concrete probe that would clear it and why it
# is out of scope here. Every line is movable by evidence; none is a constant.
#   name                     probe that clears it                        why not here
HOST_CLAIMS = (
    ("mac-live-install",
     "reproduce setup-macos.sh's adapter invocation (--list-skills, --install-plan)",
     "a full live install (Node, 9Router, settings, launchers) into a real $HOME"),
    ("windows-live-install",
     "pwsh setup-windows.ps1 (junction link path) on a Windows host",
     "a real Windows setup-windows.ps1 run (junctions); needs a Windows host"),
    ("vps-runtime",
     "the linux launcher install on a provisioned VPS",
     "a VPS install with the linux launcher; needs a provisioned VPS"),
    ("docker-runtime",
     "the dockerised install path inside a docker daemon",
     "the dockerised install path; needs a docker daemon"),
    ("live-tenant-provision",
     "provision a live tenant from the release channel",
     "provisioning a live tenant from the release channel; needs a live tenant"),
)


class BundleError(Exception):
    """The bundle itself cannot be read."""


class UnpermittedResource(Exception):
    """A provision request names something the bundle cannot supply."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# --------------------------------------------------------------------------
# Canonicalisation and digests
# --------------------------------------------------------------------------

def canonical_bytes(data: bytes) -> bytes:
    """Fold an artefact's bytes into the one form that is hashed.

    Line endings and trailing horizontal whitespace are the two things a git
    checkout legitimately changes between platforms, so they are normalised
    away. Everything else is kept exactly.
    """
    if b"\x00" in data[:8192]:
        return data
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip(" \t") for line in text.split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    if not lines:
        return b""
    return ("\n".join(lines) + "\n").encode("utf-8")


def file_digest(path: Path) -> str:
    return hashlib.sha256(canonical_bytes(path.read_bytes())).hexdigest()


def tree_manifest(root: Path):
    """Return (entries, reason). entries is sorted (kind, relpath, value)."""
    root = Path(root)
    if not root.exists():
        return None, f"missing: {root}"
    if not root.is_dir():
        return None, f"not a directory: {root}"
    entries = []

    def walk(directory: Path, prefix: str) -> None:
        try:
            children = sorted(directory.iterdir(), key=lambda p: p.name.encode("utf-8"))
        except OSError as exc:
            raise BundleError(f"cannot list {directory}: {exc}") from exc
        for child in children:
            name = child.name
            rel = f"{prefix}/{name}" if prefix else name
            if child.is_symlink():
                try:
                    target = os.readlink(child)
                except OSError as exc:
                    raise BundleError(f"cannot read link {child}: {exc}") from exc
                entries.append(("link", rel, target))
            elif child.is_dir():
                if name in SKIP_DIRS:
                    continue
                # workflow-guard runtime state (see SKIP_STATE_PARENTS): never
                # part of the shipped artefact, absent in a clean checkout.
                parent_name = prefix.rsplit("/", 1)[-1] if prefix else ""
                if name == "state" and parent_name in SKIP_STATE_PARENTS:
                    continue
                walk(child, rel)
            elif child.is_file():
                if name in SKIP_FILES or name.endswith(SKIP_SUFFIXES):
                    continue
                entries.append(("file", rel, file_digest(child)))

    walk(root, "")
    entries.sort(key=lambda entry: entry[1].encode("utf-8"))
    return entries, None


def tree_digest(root: Path):
    """Return (sha256 hex or None, entries, reason)."""
    entries, reason = tree_manifest(root)
    if entries is None:
        return None, [], reason
    h = hashlib.sha256()
    for kind, rel, value in entries:
        h.update(f"{kind}\t{rel}\t{value}\n".encode("utf-8"))
    return h.hexdigest(), entries, None


# --------------------------------------------------------------------------
# Bundle model
# --------------------------------------------------------------------------

_VER_RE = re.compile(r"^v?(\d+(?:\.\d+)*)$")


def parse_version(raw):
    """A comparable tuple, or None when the text is not a version."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    match = _VER_RE.match(text)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _compare(left, right) -> int:
    width = max(len(left), len(right))
    a = left + (0,) * (width - len(left))
    b = right + (0,) * (width - len(right))
    return (a > b) - (a < b)


def parse_registry_text(text: str):
    names = []
    for line in text.splitlines():
        line = re.sub(r"[ \t]*#.*$", "", line).strip()
        if line:
            names.append(line)
    return names


def read_registry(root: Path):
    path = Path(root) / REGISTRY_PATH
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise BundleError(f"cannot read {REGISTRY_PATH}: {exc}") from exc
    names = parse_registry_text(text)
    if not names:
        raise BundleError(f"{REGISTRY_PATH} lists no skills")
    return names


def read_components(root: Path):
    path = Path(root) / COMPONENTS_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise BundleError(f"cannot read {COMPONENTS_PATH}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise BundleError(f"{COMPONENTS_PATH} is not JSON: {exc}") from exc
    if data.get("schema") != SCHEMA_COMPONENTS:
        raise BundleError(
            f"{COMPONENTS_PATH} schema is {data.get('schema')!r}, "
            f"expected {SCHEMA_COMPONENTS!r}")
    return data.get("components") or {}


def read_digest_record(root: Path):
    """The recorded hashes. An absent record is {} - a stated absence, not a pass."""
    path = Path(root) / DIGESTS_PATH
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if data.get("schema") != SCHEMA_DIGESTS:
        return {}
    recorded = {}
    for name, value in (data.get("skills") or {}).items():
        if isinstance(value, str):
            recorded[name] = value
        elif isinstance(value, dict) and isinstance(value.get("digest"), str):
            recorded[name] = value["digest"]
    return recorded


def read_recorded_order_digest(root: Path):
    """The recorded distribution-order digest, or None.

    Absent is a stated absence, never the claim that the order is unchanged.
    """
    path = Path(root) / DIGESTS_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if data.get("schema") != SCHEMA_DIGESTS:
        return None
    block = data.get("distribution_order")
    if isinstance(block, dict) and isinstance(block.get("order_digest"), str):
        return block["order_digest"]
    return None

def read_skill_version(skill_dir: Path):
    """(version text, reason). Falls through VERSION -> skill-version.txt."""
    reasons = []
    for name in ("VERSION", "skill-version.txt"):
        path = skill_dir / name
        try:
            raw = path.read_text(encoding="utf-8", errors="replace").strip()
        except FileNotFoundError:
            continue
        except OSError as exc:
            reasons.append(f"{name}: {exc.strerror or exc}")
            continue
        if not raw:
            reasons.append(f"{name}: empty")
            continue
        if parse_version(raw) is None:
            reasons.append(f"{name}: {raw!r} is not a version")
            continue
        return raw, None
    return None, "; ".join(reasons) if reasons else "no VERSION and no skill-version.txt"


def read_repo_version(root: Path):
    try:
        raw = (Path(root) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return raw if parse_version(raw) is not None else None


@dataclass
class SkillInfo:
    name: str
    dir: Path
    exists: bool
    has_skill_md: bool
    version: str = None
    version_reason: str = None
    digest: str = None
    file_count: int = 0
    digest_reason: str = None
    declared_version: str = None
    recorded_digest: str = None


@dataclass
class Bundle:
    root: Path
    skills: list
    registry: list
    components: dict
    repo_version: str = None
    recorded: dict = field(default_factory=dict)

    def by_name(self, name):
        for skill in self.skills:
            if skill.name == name:
                return skill
        raise KeyError(name)


def _declared_version(components, name):
    entries = components.get(name) or []
    if isinstance(entries, list) and entries:
        entry = entries[0]
        if isinstance(entry, dict):
            return entry.get("version")
    if isinstance(entries, dict):
        return entries.get("version")
    return None


def load_bundle(root) -> Bundle:
    root = Path(root)
    registry = read_registry(root)
    components = read_components(root)
    recorded = read_digest_record(root)
    skills = []
    for name in registry:
        skill_dir = root / ".claude" / "skills" / name
        exists = skill_dir.is_dir()
        has_md = (skill_dir / "SKILL.md").is_file()
        version = reason = None
        digest = digest_reason = None
        count = 0
        if exists:
            version, reason = read_skill_version(skill_dir)
            digest, entries, digest_reason = tree_digest(skill_dir)
            count = len(entries)
        else:
            reason = f"no tree at {skill_dir}"
            digest_reason = reason
        skills.append(SkillInfo(
            name=name,
            dir=skill_dir,
            exists=exists,
            has_skill_md=has_md,
            version=version,
            version_reason=reason,
            digest=digest,
            file_count=count,
            digest_reason=digest_reason,
            declared_version=_declared_version(components, name),
            recorded_digest=recorded.get(name),
        ))
    return Bundle(root=root, skills=skills, registry=registry,
                  components=components, repo_version=read_repo_version(root),
                  recorded=recorded)


# --------------------------------------------------------------------------
# Update / provision decisions
# --------------------------------------------------------------------------

@dataclass
class Decision:
    skill: str
    action: str          # install | update | current | refuse_downgrade | undetermined
    stamp: str = None
    reason: str = ""
    version: str = None
    digest: str = None
    recorded_digest: str = None


def _content_state(skill: SkillInfo):
    """('current' | 'changed' | 'unrecorded', detail)."""
    if skill.digest is None:
        return "unrecorded", skill.digest_reason or "no tree"
    if skill.recorded_digest is None:
        return "unrecorded", "no recorded digest in " + DIGESTS_PATH
    if skill.recorded_digest != skill.digest:
        return "changed", (f"content {skill.digest} != recorded "
                           f"{skill.recorded_digest}")
    return "current", f"content {skill.digest} matches the record"


def decide(skill: SkillInfo, installed_raw) -> Decision:
    if skill.version is None:
        return Decision(skill.name, "undetermined", None,
                        f"ships no readable version ({skill.version_reason})",
                        digest=skill.digest, recorded_digest=skill.recorded_digest)
    shipped = parse_version(skill.version)

    # Only an absent or literally empty stamp is a fresh install. A blank or
    # junk stamp is an unreadable installed state, never an invitation to
    # overwrite whatever is there.
    if installed_raw is None or installed_raw == "":
        return Decision(skill.name, "install", skill.version,
                        f"fresh install: no installed stamp; shipped {skill.version}",
                        version=skill.version, digest=skill.digest,
                        recorded_digest=skill.recorded_digest)

    installed = parse_version(installed_raw)
    if installed is None:
        return Decision(skill.name, "undetermined", None,
                        f"installed state unreadable: {installed_raw!r}; "
                        "refusing to overwrite",
                        version=skill.version, digest=skill.digest,
                        recorded_digest=skill.recorded_digest)

    order = _compare(shipped, installed)
    if order < 0:
        return Decision(skill.name, "refuse_downgrade", None,
                        f"refusing downgrade: installed={installed_raw} "
                        f"shipped={skill.version}",
                        version=skill.version, digest=skill.digest,
                        recorded_digest=skill.recorded_digest)
    if order > 0:
        return Decision(skill.name, "update", skill.version,
                        f"shipped {skill.version} newer than installed {installed_raw}",
                        version=skill.version, digest=skill.digest,
                        recorded_digest=skill.recorded_digest)

    state, detail = _content_state(skill)
    if state == "current":
        return Decision(skill.name, "current", skill.version,
                        f"same version {skill.version}; {detail}",
                        version=skill.version, digest=skill.digest,
                        recorded_digest=skill.recorded_digest)
    label = "update" if state == "changed" else "update"
    return Decision(skill.name, label, skill.version,
                    f"same version {skill.version} but content is not proven "
                    f"current ({detail})",
                    version=skill.version, digest=skill.digest,
                    recorded_digest=skill.recorded_digest)


def plan_update(bundle: Bundle, installed: dict):
    installed = installed or {}
    return [decide(skill, installed.get(skill.name)) for skill in bundle.skills]


@dataclass
class ProvisionRequest:
    name: str
    version: str = None


def plan_provision(bundle: Bundle, requests):
    planned = []
    for request in requests:
        name = request.name if isinstance(request, ProvisionRequest) else str(request)
        try:
            skill = bundle.by_name(name)
        except KeyError:
            raise UnpermittedResource(
                f"refusing to provision {name!r}: not listed in {REGISTRY_PATH}")
        if not skill.has_skill_md:
            raise UnpermittedResource(
                f"refusing to provision {name!r}: listed in {REGISTRY_PATH} but its "
                f"tree is not there: no SKILL.md under .claude/skills/{name}/ "
                "(the installers link nothing without one)")
        state, detail = _content_state(skill)
        if state == "changed":
            raise UnpermittedResource(
                f"refusing to provision {name!r}: {detail}")
        planned.append(decision_for_provision(skill))
    return planned


def decision_for_provision(skill: SkillInfo) -> Decision:
    return Decision(skill.name, "provision", skill.version,
                    f"recorded content matches the tree ({(skill.digest or '')[:12]})",
                    version=skill.version, digest=skill.digest,
                    recorded_digest=skill.recorded_digest)


# --------------------------------------------------------------------------
# Install plan (what both installers consume)
# --------------------------------------------------------------------------

def _harness_rel(harness):
    for name, rel in HARNESS_ROOTS:
        if name == harness:
            return rel
    raise BundleError(
        f"unknown harness {harness!r}; known: {', '.join(n for n, _ in HARNESS_ROOTS)}")


def resolve_harness_root(home=None, harness=None, claude_root=None):
    """(config root, skills root, harness, source) for the ACTIVE install.

    `--claude-root <root>` wins (it is what both installers pass today), then
    `--harness <name>`, then `~/.claude`. The resolution is RETURNED so a caller
    can print which harness path the plan was computed against instead of a
    blanket assumption that every box is `.claude`.
    """
    home = Path(home) if home else Path.home()
    if claude_root:
        root, name, source = Path(claude_root), (harness or "explicit"), "--claude-root"
    else:
        name = harness or "claude"
        root, source = home / _harness_rel(name), ("--harness" if harness else "default")
    return root, root / SKILLS_DIRNAME, name, source


def harness_rows(bundle: Bundle, home=None, claude_root=None):
    """One row per harness root: (status, harness, detail).

    RETAINED and OLDER/UNREADABLE states are REPORTED by name. None of them is
    rewritten: a real directory (a destination-only compatibility tree) and a
    link set that does not follow the active tree are preserved, and an older or
    unreadable installed stamp is stated with both versions. `.codex/skills` and
    `.agents/skills` are inspected for exactly this reason - a link there that
    does not follow the active tree is invisible today, and silence is not a
    pass.
    """
    home = Path(home) if home else Path.home()
    rows = []
    active, _active_skills, _active_name, active_source = resolve_harness_root(
        home, claude_root=claude_root)
    for name, rel in HARNESS_ROOTS:
        skills_root = home / rel / SKILLS_DIRNAME
        if not skills_root.exists() and not skills_root.is_symlink():
            rows.append(("ABSENT", name, f"no {skills_root} on this box"))
            continue
        links, real, missing, targets = 0, 0, 0, set()
        versions = []
        for skill in bundle.skills:
            target = skills_root / skill.name
            if target.is_symlink():
                links += 1
                try:
                    targets.add(os.readlink(target))
                except OSError:
                    targets.add("<unreadable link>")
            elif target.exists():
                real += 1
                installed, _why = read_skill_version(target)
                if installed and skill.version and str(installed) != str(skill.version):
                    versions.append(f"{skill.name} installed {installed} shipped {skill.version}")
            else:
                missing += 1
        if links == 0 and real == 0:
            rows.append(("ABSENT", name, f"{skills_root} has none of the bundled skills"))
            continue
        parts = [f"{links} link(s)", f"{real} real director{'y' if real == 1 else 'ies'}",
                 f"{missing} absent"]
        if real or len(targets) > 1:
            detail = (f"{skills_root}: " + ", ".join(parts)
                      + "; RETAINED as found (never rewritten)")
            if len(targets) > 1:
                detail += f"; links point at {len(targets)} different trees"
        else:
            detail = f"{skills_root}: " + ", ".join(parts) + "; follows one tree"
        if versions:
            detail += "; OLD-VERSION " + "; ".join(sorted(versions))
        if Path(active) == home / rel:
            # Name the resolution, never a bare assertion: a defaulted root is
            # not the same fact as a root the caller chose on this box.
            detail += f"; ACTIVE install target (resolved by {active_source})"
        elif name in INSTALL_HARNESSES:
            detail += "; known install harness, not the active root"
        else:
            detail += "; read-only harness root"
        rows.append(("RETAINED" if (real or len(targets) > 1) else "LINKED", name, detail))
    return rows


def resolve_source(skill: SkillInfo, home: Path):
    if skill.has_skill_md:
        return skill.dir
    home = Path(home)
    for _name, rel in HARNESS_ROOTS:
        candidate = home / rel / SKILLS_DIRNAME / skill.name
        if (candidate / "SKILL.md").is_file():
            return candidate
    return None


def _is_link(target: Path) -> bool:
    """True for a symlink, and for a Windows junction where the runtime says so.

    Python before 3.12 does not report a junction as a link. That case falls
    through to the real-directory rule, which preserves it: a destination is
    never replaced on a guess about what it is.
    """
    if target.is_symlink():
        return True
    is_junction = getattr(target, "is_junction", None)
    if is_junction is None:
        return False
    try:
        return bool(is_junction())
    except OSError:
        return False


def _existing_row(skill: SkillInfo, target: Path):
    """(action, reason) when the destination exists but is not the shipped source.

    decide() is the ONE update authority, so the plan cannot contradict it; on
    top of the stamp this compares BYTES. Anything that is not the shipped tree
    is preserved, because a real directory can hold destination-only
    compatibility files (the tracked 999-only core files included) that a link
    cannot, and no backup is minted without explicit consent.
    """
    linked = _is_link(target)
    if linked and not target.exists():
        return "relink", "stale link: its target is gone; only the link is repointed"
    if skill.digest is None:
        return "preserve", ("the shipped tree has no digest (%s); refusing to "
                            "touch an existing installation"
                            % (skill.digest_reason or "no tree"))
    try:
        installed_digest, _entries, digest_reason = tree_digest(target)
    except BundleError as exc:
        installed_digest, digest_reason = None, str(exc)
    if installed_digest == skill.digest:
        return "up-to-date", "the destination already carries the shipped bytes"
    if installed_digest is None:
        return "preserve", ("the installed tree cannot be hashed (%s); refusing "
                            "to overwrite" % digest_reason)
    installed_raw, version_reason = read_skill_version(target)
    if installed_raw is None:
        return "preserve", ("the installed state is unreadable (%s); refusing to "
                            "overwrite" % version_reason)
    verdict = decide(skill, installed_raw)
    if verdict.action != "update":
        return "preserve", (verdict.reason +
                            "; the installed bytes differ from the shipped tree")
    if linked:
        return "relink", (verdict.reason + "; only the link is repointed, its old "
                          "target is left untouched")
    return "preserve", (verdict.reason + "; a real directory is never replaced by "
                        "a link (no backup is minted without explicit consent)")


def install_plan(bundle: Bundle, claude_root, home=None):
    """Ordered plan rows: (action, name, source, target, digest, reason).

    action is one of:

      link         nothing at the destination: a fresh install creates the link
      up-to-date   the destination already carries the shipped bytes
      relink       a link (symlink or junction) is repointed; its target is untouched
      preserve     an existing installation is kept as it is: newer stamp,
                   unreadable stamp, or bytes that are not the shipped tree.
                   NOTHING is written and no backup is minted
      missing      the bundle has no source for a registered skill

    PRESERVATION. decide() is the update authority and this plan consumes it, so
    the bytes an installer links can never contradict what the update path says
    about the installation already present. A destination that is not the
    shipped tree - a newer install, a customised same-version install, or a tree
    carrying destination-only compatibility files - is preserved. Consumers must
    honour `preserve` and must refuse an action they do not know.
    """
    home = Path(home) if home else Path.home()
    root = Path(claude_root)
    rows = []
    for skill in bundle.skills:
        source = resolve_source(skill, home)
        target = root / "skills" / skill.name
        if source is None:
            action, reason = "missing", "no source in the bundle or under the home root"
        elif not (target.is_symlink() or target.exists()):
            action, reason = "link", "fresh install: nothing at the destination"
        else:
            try:
                resolved = target.resolve()
            except OSError:
                resolved = None
            if resolved is not None and resolved == Path(source).resolve():
                action, reason = "up-to-date", "the destination points at the source"
            else:
                action, reason = _existing_row(skill, target)
        rows.append((action, skill.name,
                     str(source) if source is not None else "",
                     str(target), skill.digest or "", reason))
    return rows


def format_plan(rows):
    return "".join("\t".join(row) + "\n" for row in rows)

# --------------------------------------------------------------------------
# Distribution order (T-44): one definition, owned by the cohort gate
# --------------------------------------------------------------------------

def _cohort_order_digest(candidates):
    """Delegate the ordered-cohort digest to tools/cohort_integration.py.

    T-44 owns "explicit distribution plus hash order": the ordered identity of
    a cohort is its (name, content digest, position) tuple and the digest of
    that tuple is the receipt. The integration gate is the ONE implementation
    of that number, so the installer records what the gate reports instead of
    keeping a second hash that can drift away from it.
    """
    tools = str(Path(__file__).resolve().parents[1] / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from cohort_integration import order_digest
    return order_digest(candidates)

def distribution_order(bundle: Bundle):
    """(order, order digest) for this bundle's distribution.

    The digest is None while any skill has no content digest: an unproven
    identity is stated, never hashed.
    """
    order = [skill.name for skill in bundle.skills]
    if not order:
        return order, None
    candidates = []
    for index, skill in enumerate(bundle.skills):
        if skill.digest is None:
            return order, None
        candidates.append({
            "task_id": skill.name,
            "head_sha": "",
            "content_digest": skill.digest,
            "distribution_order": index,
        })
    return order, _cohort_order_digest(candidates)


# --------------------------------------------------------------------------
# Install half (T-44): (b) tree_digest() over the installed copy
# --------------------------------------------------------------------------
#
# ponytail: this proves the skill-bundle install half (what --install-plan
# links or copies below <claude-root>/skills/) in CHECK MODE. The live host
# side effects of a full install (Node, 9Router, settings, launchers into a
# real $HOME) stay a separately authorised scope - add their probe when such a
# host run is authorised.

_PATH_SKILLS = "skills"

def _installed_target(claude_root, name):
    return Path(claude_root) / _PATH_SKILLS / name

def installed_copy_rows(bundle: Bundle, claude_root):
    """The (b) half of hash parity: digest each skill's INSTALLED copy.

    Rows are (status, name, detail) with status PASS | FAIL | UNDETERMINED.
    The installed tree is digested with the SAME canonicalisation as the
    shipped tree, so the comparison is like-for-like. An absent, unreadable or
    unshipped installed copy is a stated status, never a pass.

    Returns (rows, installed_digests) where installed_digests[i] is the digest
    found for bundle.skills[i] (None when there is nothing to hash).
    """
    rows = []
    installed_digests = []
    for skill in bundle.skills:
        target = _installed_target(claude_root, skill.name)
        if not target.exists() and not target.is_symlink():
            rows.append(("UNDETERMINED", skill.name,
                         f"no installed copy at {target} (absent is not a pass)"))
            installed_digests.append(None)
            continue
        via = f" (via link -> {os.readlink(target)})" if target.is_symlink() else ""
        digest, entries, reason = tree_digest(target)
        installed_digests.append(digest)
        if digest is None:
            rows.append(("UNDETERMINED", skill.name,
                         f"installed copy at {target} cannot be hashed: {reason}"))
        elif skill.digest is None:
            rows.append(("UNDETERMINED", skill.name,
                         f"installed {digest[:19]}... has nothing shipped to compare: "
                         f"{skill.digest_reason}"))
        elif digest != skill.digest:
            rows.append(("FAIL", skill.name,
                         f"installed copy {digest} != shipped {skill.digest}{via}"))
        else:
            note = ""
            if skill.recorded_digest is not None and skill.recorded_digest != digest:
                note = (f" (recorded {skill.recorded_digest} differs from the shipped "
                        f"digest: hash parity on the checkout already fails)")
            rows.append(("PASS", skill.name,
                         f"installed copy digests to the shipped digest "
                         f"{digest[:19]}...{via}{note}"))
    return rows, installed_digests

def installed_order_row(bundle: Bundle, installed_digests):
    """The install-side distribution/hash order from the ONE order implementation.

    The same cohort-gate digest over (name, content digest, position) is
    re-derived from the INSTALLED copies and compared with the digest of what
    this checkout distributes. An unproven identity is never hashed and never a
    pass.
    """
    if any(digest is None for digest in installed_digests):
        return ("UNDETERMINED", "order",
                "not every installed copy has a digest; an unproven order is "
                "never hashed")
    _, shipped = distribution_order(bundle)
    if shipped is None:
        return ("UNDETERMINED", "order",
                "this checkout has no distribution-order digest (a skill lacks a "
                "content digest)")
    candidates = [
        {"task_id": skill.name, "head_sha": "",
         "content_digest": digest, "distribution_order": index}
        for index, (skill, digest) in enumerate(zip(bundle.skills, installed_digests))
    ]
    now = _cohort_order_digest(candidates)
    if now != shipped:
        return ("FAIL", "order",
                f"installed-copy order digest {now} != the digest of what this "
                f"checkout distributes {shipped}: the installed set is not the "
                f"shipped set")
    return ("PASS", "order",
            f"installed-copy order digest {now[:19]}... equals the shipped "
            f"distribution receipt (explicit distribution/hash order)")


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------

def installer_parity_problems(root: Path):
    """Named divergences, empty when both installers delegate and honour the plan."""
    problems = []
    root = Path(root)
    present = [rel for rel in (INSTALLER_MAC, INSTALLER_WIN) if (root / rel).exists()]
    if not present:
        # A fixture bundle carries no installers; there is nothing to compare,
        # which is not the same claim as "the installers agree".
        return problems
    for rel in (INSTALLER_MAC, INSTALLER_WIN):
        path = root / rel
        if not path.exists():
            problems.append(f"installer missing: {rel} (the other install path exists)")
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            problems.append(f"cannot read {rel}: {exc}")
            continue
        for token in INSTALLER_DELEGATION + INSTALLER_CONTRACT_TOKENS:
            if token not in text:
                problems.append(
                    f"{rel} no longer calls the bundle adapter or honours its plan "
                    f"(missing {token!r}); the two install paths can drift")
    return problems


def _probe_macos_install(root: Path):
    """Reproduce the macOS installer's adapter invocation against this tree.

    This is the supported invocation of the install-plan path: it runs the exact
    two adapter calls setup-macos.sh makes (--list-skills and --install-plan) and
    confirms the installer still delegates to them. A break here is a real,
    named failure that clears the VERIFIED claim - this is evidence, not a label.
    """
    mac = Path(root) / INSTALLER_MAC
    adapter = Path(root) / "installer-registration" / "bundle_adapter.py"
    if not adapter.exists():
        return "FAIL", f"the installer expects {adapter.name} and it is absent"
    text = mac.read_text(encoding="utf-8", errors="replace")
    missing = [t for t in INSTALLER_DELEGATION if t not in text]
    if missing:
        return "FAIL", (f"{INSTALLER_MAC} no longer calls the bundle adapter "
                        f"(missing {missing!r})")
    with tempfile.TemporaryDirectory() as td:
        for extra in (["--list-skills"],
                      ["--install-plan", "--claude-root", td]):
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(adapter), "--root", str(root)] + extra,
                capture_output=True, text=True)
            if proc.returncode != 0:
                return "FAIL", (f"adapter {' '.join(extra)} rc={proc.returncode}: "
                                f"{(proc.stderr or proc.stdout).strip()[:200]}")
    return "VERIFIED", (
        "the real setup-macos.sh adapter invocation (--list-skills, --install-plan) "
        "reproduces read-only against this tree; the full live install side effects "
        "(Node, 9Router, settings, launchers into a real $HOME) are a separate, "
        "still-unverified scope")


def verify_host_invocation(root: Path):
    """Per-host invocation claims, computed where a safe probe exists.

    The macOS claim is COMPUTED (see _probe_macos_install); the rest are per-host
    and name the probe that would clear them. This replaces a single blanket
    UNVERIFIED constant that no run could move.
    """
    root = Path(root)
    results = []
    if (root / INSTALLER_MAC).exists():
        status, detail = _probe_macos_install(root)
    else:
        status, detail = "UNVERIFIED", (f"not-applicable: no {INSTALLER_MAC} "
                                        f"under this root")
    results.append((status, "mac-live-install", detail))
    for name, probe, needs in HOST_CLAIMS[1:]:
        results.append(("UNVERIFIED", name,
                        f"needs: {needs} (probe: {probe})"))
    return results


def write_digest_record(bundle: Bundle, path=None) -> Path:
    path = Path(path) if path else Path(bundle.root) / DIGESTS_PATH
    order, order_digest = distribution_order(bundle)
    payload = {
        "schema": SCHEMA_DIGESTS,
        "canonicalisation": CANONICALISATION,
        "note": ("Generated by installer-registration/bundle_adapter.py "
                 "--write-digests. The recorded digest must equal the digest "
                 "computed from the tree; --check fails when it does not."),
        "skills": {
            skill.name: {
                "digest": skill.digest,
                "version": skill.version,
                "files": skill.file_count,
            }
            for skill in bundle.skills
        },
        "distribution_order": {
            "basis": REGISTRY_PATH,
            "order": order,
            "order_digest": order_digest,
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
    return path


def run_checks(bundle: Bundle, home=None):
    lines = []
    counters = {"passed": 0, "failed": 0, "undetermined": 0, "drift": 0}

    def passed(message):
        counters["passed"] += 1
        lines.append("PASS " + message)

    def failed(message):
        counters["failed"] += 1
        lines.append("FAIL " + message)

    def undetermined(message):
        counters["undetermined"] += 1
        lines.append("UNDETERMINED " + message)

    def drift(message):
        counters["drift"] += 1
        lines.append("DRIFT " + message)

    # 1. bundle-load
    if bundle.repo_version:
        passed(f"bundle-load schema={SCHEMA_COMPONENTS} registry={len(bundle.registry)} "
               f"components={len(bundle.components)} repo_version={bundle.repo_version}")
    else:
        undetermined("bundle-load repo_version=None - VERSION unreadable or not a version")
    if not bundle.recorded:
        undetermined(f"bundle-load no recorded digests in {DIGESTS_PATH} - "
                     "content parity cannot be proven")

    # 2. hash-parity: recorded digest == digest built now
    parity_ok, parity_bad, parity_unknown = [], [], []
    for skill in bundle.skills:
        if skill.digest is None:
            parity_bad.append(f"{skill.name}: no tree to hash ({skill.digest_reason})")
        elif skill.recorded_digest is None:
            parity_unknown.append(skill.name)
        elif skill.recorded_digest != skill.digest:
            parity_bad.append(f"{skill.name}: recorded {skill.recorded_digest} != "
                              f"computed {skill.digest}")
        else:
            parity_ok.append(skill.name)
    for problem in parity_bad:
        failed(f"hash-parity {problem}")
    if parity_ok and not parity_bad:
        passed(f"hash-parity {len(parity_ok)} skill(s): recorded digest == digest "
               f"built from the tree ({CANONICALISATION.split(' | ')[0]})")
    if parity_unknown:
        undetermined(f"hash-parity {len(parity_unknown)} skill(s) have no recorded "
                     f"digest: {', '.join(parity_unknown)}")

    # 3. update-stamp: the stamp comes from the tree, never from the manifest
    unstamped = [s.name for s in bundle.skills if s.version is None]
    if unstamped:
        for name in unstamped:
            skill = bundle.by_name(name)
            undetermined(f"update-stamp {name} ({skill.version_reason})")
    if len(unstamped) < len(bundle.skills):
        passed(f"update-stamp {len(bundle.skills) - len(unstamped)} skill(s) read "
               "their version from the tree")

    # 4. downgrade-refusal: a higher installed stamp is refused by name
    refused, wrong = 0, []
    for skill in bundle.skills:
        if skill.version is None:
            continue
        decision = decide(skill, f"{skill.version}.999")
        if decision.action == "refuse_downgrade" and decision.skill == skill.name:
            refused += 1
        else:
            wrong.append(f"{skill.name}: got {decision.action} ({decision.reason})")
    for problem in wrong:
        failed(f"downgrade-refusal {problem}")
    if refused and not wrong:
        passed(f"downgrade-refusal {refused} skill(s) refused a higher installed stamp "
               "by name with both versions named")

    # 5. manifest drift: declared version != tree version (named, not fatal)
    for skill in bundle.skills:
        if skill.declared_version and skill.version and \
                str(skill.declared_version) != str(skill.version):
            drift(f"{skill.name} manifest={skill.declared_version} "
                  f"shipped={skill.version} (the stamp is the tree's)")

    # 6. installer-parity: both installers consume this adapter's plan
    present = [rel for rel in (INSTALLER_MAC, INSTALLER_WIN)
               if (Path(bundle.root) / rel).exists()]
    problems = installer_parity_problems(bundle.root)
    for problem in problems:
        failed(f"installer-parity {problem}")
    if not present:
        # No installers under this root: there is nothing to compare. That is NOT
        # the claim that the installers agree - report what it is, never a PASS.
        lines.append("SKIP installer-parity no installers under this root "
                     "(nothing to compare; this is NOT the claim that the "
                     "installers agree)")
    elif not problems:
        passed("installer-parity setup-macos.sh and setup-windows.ps1 both call "
               "--list-skills and --install-plan (one plan, two link mechanisms)")

    # 7. per-host invocation claims (computed where a safe probe exists)
    host_results = verify_host_invocation(bundle.root)
    for status, name, detail in host_results:
        lines.append(f"{status} {name} {detail}")

    host_verified = sum(1 for s, _, _ in host_results if s == "VERIFIED")

    # 8. distribution-order (T-44): the recorded receipt is the cohort gate's own
    #    digest over (name, content digest, position). A reordered registry or a
    #    changed skill content moves it. An absent record is a SKIP with no
    #    counter - never the claim that the order is unchanged.
    order_names, order_digest_now = distribution_order(bundle)
    recorded_order_digest = read_recorded_order_digest(bundle.root)
    if order_digest_now is None:
        lines.append("SKIP distribution-order no order digest: not every skill has a "
                     "content digest (an unproven identity is never hashed)")
    elif recorded_order_digest is None:
        lines.append(f"SKIP distribution-order no recorded order digest in "
                     f"{DIGESTS_PATH} (nothing to compare; this is NOT the claim that "
                     f"the order is unchanged)")
    elif recorded_order_digest == order_digest_now:
        passed(f"distribution-order {len(order_names)} skill(s) in {REGISTRY_PATH} "
               f"order digest {order_digest_now[:19]}... equals the recorded receipt")
    else:
        failed(f"distribution-order recorded {recorded_order_digest} != computed "
               f"{order_digest_now}: {REGISTRY_PATH} order or a skill's content moved "
               f"since --write-digests")

    # 9. harness roots: which installed skill path each harness on this box
    #    resolves to, and every retained directory or old-version condition in it.
    #    Reported, never counted as a pass and never rewritten.
    for status, harness, detail in harness_rows(bundle, home):
        lines.append(f"HARNESS {status} {harness} {detail}")

    summary = (f"SUMMARY: {counters['passed']} passed, {counters['failed']} failed, "
               f"{counters['undetermined']} undetermined, {counters['drift']} manifest "
               f"drift, hosts: {host_verified} verified / "
               f"{len(host_results) - host_verified} unverified (unverified are NOT passes)")
    lines.append(summary)

    # Distinct exit codes so a gate can fail on a real defect. 1 = a FAIL above,
    # 3 = manifest drift (a real defect that MUST fail CI), 2 = genuinely
    # undetermined (unproven, e.g. a skill ships no VERSION - distinguishable
    # from a pass), 0 = pass. Drift is checked before undetermined so a real
    # drift is never masked by an unrelated unknown.
    if counters["failed"]:
        return lines, RC_FAIL
    if counters["drift"]:
        return lines, RC_DRIFT
    if counters["undetermined"]:
        return lines, RC_UNDETERMINED
    return lines, RC_PASS


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def default_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _print_decisions(decisions, as_json):
    if as_json:
        print(json.dumps([d.__dict__ for d in decisions], indent=2))
        return
    for d in decisions:
        print(f"{d.action}\t{d.skill}\tversion={d.version}\tstamp={d.stamp}\t"
              f"digest={(d.digest or '-')[:12]}\t{d.reason}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="bundled-skill bundle adapter")
    parser.add_argument("--root", default=None,
                        help="bundle root (default: the repo containing this file)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--list-skills", action="store_true")
    group.add_argument("--install-plan", action="store_true")
    group.add_argument("--plan-update", action="store_true")
    group.add_argument("--check-install", action="store_true")
    group.add_argument("--write-digests", action="store_true")
    group.add_argument("--digest", metavar="PATH",
                       help="print the canonical digest of one directory")
    parser.add_argument("--claude-root", default=None)
    parser.add_argument("--harness", default=None, choices=[n for n, _ in HARNESS_ROOTS],
                        help="the harness whose ACTIVE installed skill path to use when "
                             "--claude-root is not given (default: claude)")
    parser.add_argument("--home", default=None)
    parser.add_argument("--installed", action="append", default=[],
                        metavar="NAME=VERSION")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--digests-path", default=None)
    args = parser.parse_args(argv)

    if args.digest:
        digest, entries, reason = tree_digest(Path(args.digest))
        if args.json:
            print(json.dumps({"digest": digest, "files": len(entries),
                              "reason": reason}, indent=2))
        else:
            print(digest if digest else f"UNDETERMINED {reason}")
        return 0 if digest else 2

    root = Path(args.root) if args.root else default_root()
    try:
        bundle = load_bundle(root)
    except BundleError as exc:
        print(f"FAIL bundle-load {exc}")
        return 1

    if args.list_skills:
        for name in bundle.registry:
            print(name)
        return 0

    if args.install_plan:
        if not args.claude_root:
            # Resolve the ACTIVE harness path instead of assuming every box is
            # `.claude`; the resolution is named in the plan's own reasons, never
            # silently applied.
            args.claude_root = str(resolve_harness_root(args.home, args.harness)[0])
        # An install plan never targets a read-only harness root. `.codex/skills`
        # and `.agents/skills` are inspected by --check/--check-install, never
        # rewritten, so a plan to link into them is refused here.
        home = Path(args.home) if args.home else Path.home()
        destination = Path(args.claude_root)
        for name, rel in HARNESS_ROOTS:
            if name not in INSTALL_HARNESSES and destination == home / rel:
                print(f"REFUSED: {name} is a read-only harness root; install "
                      f"targets are {', '.join(INSTALL_HARNESSES)}. Use --check or "
                      f"--check-install to inspect it.", file=sys.stderr)
                return 2
        rows = install_plan(bundle, args.claude_root, args.home)
        if args.json:
            print(json.dumps([dict(zip(("action", "skill", "source", "target",
                                        "digest", "reason"), row))
                              for row in rows], indent=2))
        else:
            sys.stdout.write(format_plan(rows))
        return 0

    if args.plan_update:
        installed = {}
        for item in args.installed:
            name, _, version = item.partition("=")
            installed[name] = version
        _print_decisions(plan_update(bundle, installed), args.json)
        return 0

    if args.check_install:
        # Resolve once, then reuse it: re-resolving after assigning
        # --claude-root made every run print "resolved by --claude-root",
        # which erased whether --harness or the default chose the root.
        root, skills_root, harness, source = resolve_harness_root(
            args.home, args.harness, args.claude_root)
        args.claude_root = str(root)
        rows, installed_digests = installed_copy_rows(bundle, args.claude_root)
        rows.append(installed_order_row(bundle, installed_digests))
        counts = {"PASS": 0, "FAIL": 0, "UNDETERMINED": 0}
        for status, name, detail in rows:
            counts[status] += 1
        if args.json:
            print(json.dumps({"rows": [{"status": s, "name": n, "detail": d}
                                       for s, n, d in rows],
                              "harness": {"name": harness, "root": str(root),
                                          "skills": str(skills_root), "source": source},
                              "summary": counts}, indent=2))
        else:
            print(f"HARNESS active {harness} {skills_root} (resolved by {source})")
            for status, name, detail in rows:
                print(f"{status} install-copy {name} {detail}")
            print(f"SUMMARY: {counts['PASS']} passed, {counts['FAIL']} failed, "
                  f"{counts['UNDETERMINED']} undetermined (undetermined are NOT passes)")
        if counts["FAIL"]:
            return RC_FAIL
        if counts["UNDETERMINED"]:
            return RC_UNDETERMINED
        return RC_PASS

    if args.write_digests:
        path = write_digest_record(bundle, args.digests_path)
        _, order_digest_now = distribution_order(bundle)
        print(f"wrote {path} ({len(bundle.skills)} skill(s)) "
              f"distribution_order={order_digest_now or 'UNDETERMINED'}")
        return 0

    lines, rc = run_checks(bundle, home=args.home)
    if args.json:
        print(json.dumps({"lines": lines, "exit": rc}, indent=2))
    else:
        print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
