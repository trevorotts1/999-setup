#!/usr/bin/env python3
"""pins-follow.py — keep the 999 pins on their newest, or say exactly why not.

Pin kinds live in PIN_KINDS below; `--table` renders that same list, so the
PR body and the code cannot disagree.

Covered by the hourly Action (.github/workflows/pins-follow.yml):
  1 release-pin          CONTROL/release-pin.json
  2 bundle-digests       CONTROL/bundle-digests.json
  3 bundled-components   CONTROL/bundled-components.json component versions
  4 helper-deps          installer-registration/helper-dependencies.json

Reported, never written here (each has its own owner, named in PIN_KINDS):
  5 vercel, 6 SF-PROVER-PIN, 7 CANONICAL-RENDERER-PIN, 9 council vendoring,
 10 DIST-02 source_commit, 11 root version stamps

  12 department-map 23-ai-workforce-blueprint/skill-department-map.json is
     re-vendored byte for byte from onboarding by --bump (its VENDORED.md
     facts re-stamped), the same re-vendor VENDORED.md already names.
  8 ENGINE-PIN is EXCLUDED outright: Sonnet's lane, PR #4074.

Modes:
  --check   newest vs pinned for every kind.
            Exit 0 current / 10 behind / 2 undetermined (an input could not
            be read; undetermined is never reported as current).
  --bump    content half: re-vendor stale helper trees from the onboarding
            checkout, repin, rebuild the Skill 86 pack manifest when a helper
            it needs moved, then recompute the bundle digests and sync the
            component versions from the tree as it now stands. Never touches
            the release pin (see --mint). Ends with its own check: a kind still
            behind exits non-zero so the workflow opens no pull request.
  --mint    pin half: write CONTROL/release-pin.json naming --commit.
            Run it after --bump's commit exists, so tested_commit is a real
            commit whose skill content equals this tree (the pin file itself
            is not covered by any digest). Ends with its own check; red exits
            non-zero so no pull request opens.
  --table   the markdown pin-kind table (PR body).

stdlib only; no network. The helper "newest" is read from a local checkout of
trevorotts1/openclaw-onboarding at --ref (default origin/main).
"""
import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = "installer-registration/bundle_adapter.py"
CHECK_HELPERS = "installer-registration/check-helper-pins.py"
MANIFEST = "installer-registration/helper-dependencies.json"
HELPERS = "installer-registration/helpers"
REGISTRY = "CONTROL/bundled-skills.txt"
PIN = "CONTROL/release-pin.json"
DIGESTS = "CONTROL/bundle-digests.json"
COMPONENTS = "CONTROL/bundled-components.json"
PACK = ".claude/skills/ultimate-funnel-ai/standalone/pack.py"

RC_CURRENT, RC_BEHIND, RC_UNDETERMINED = 0, 10, 2

# (id, title, newest command, pinned command, covered, note)
# {onb} is the onboarding checkout; {skill} a bundled skill name.
PIN_KINDS = [
    ("release-pin", "`CONTROL/release-pin.json`",
     "per skill: `python3 -I -B installer-registration/bundle_adapter.py --digest .claude/skills/{skill}` "
     "(digest) and `cat .claude/skills/{skill}/VERSION` (fallback `skill-version.txt`)",
     "`python3 -c \"import json;d=json.load(open('CONTROL/release-pin.json'))['skills']['{skill}'];print(d['version'],d['digest'])\"`",
     "yes", "bumped by --bump + --mint; guard `scripts/check-release-pin.py --check`"),
    ("bundle-digests", "`CONTROL/bundle-digests.json`",
     "`python3 -I -B installer-registration/bundle_adapter.py --write-digests --digests-path /tmp/new-digests.json`",
     "`python3 -I -B installer-registration/bundle_adapter.py --check` (exit 0 = recorded equals computed; 2 = undetermined, never a pass; 3 = drift)",
     "yes", "rewritten by --bump via the adapter, its only writer"),
    ("bundled-components", "`CONTROL/bundled-components.json` `components[].version`",
     "`for s in $(sed '/^#/d;/^$/d' CONTROL/bundled-skills.txt); do printf '%s ' \"$s\"; cat \".claude/skills/$s/VERSION\" 2>/dev/null || cat \".claude/skills/$s/skill-version.txt\"; done`",
     "`python3 -c \"import json;d=json.load(open('CONTROL/bundled-components.json'));print('\\n'.join(f\\\"{k} {v[0]['version']}\\\" for k,v in d['components'].items()))\"`",
     "yes", "drift guard: bundle_adapter --check exit 3 (manifest drift)"),
    ("helper-deps", "`installer-registration/helper-dependencies.json`",
     "`python3 -I installer-registration/check-helper-pins.py --onboarding {onb} --ref origin/main` (exit 0 = every pin equals onboarding origin/main; exit 1 names each stale pin old vs new) and per skill `git -C {onb} show origin/main:66-kie-image/skill-version.txt`",
     "`python3 -c \"import json;d=json.load(open('installer-registration/helper-dependencies.json'));print('\\n'.join(f\\\"{h['name']} {h['version']} {h['treeSha256']}\\\" for h in d['helpers']))\"`",
     "yes", "revendored from onboarding origin/main + `helper-deps.py repin` by --bump; guard `check-helper-pins.py`"),
    ("presentation-vendoring", "`.claude/skills/signature-presentation/VENDORED.md` (source commit + tree digest)",
     "`git -C {onb} rev-parse HEAD`",
     "`python3 -c \"import re;print(re.search(r'Source commit: `(\\w+)`', open('.claude/skills/signature-presentation/VENDORED.md').read()).group(1))\"`",
     "yes", "record-only re-stamp by --bump (`{onb}/scripts/sync_presentations_to_999.py --source-commit <head>`); guard = helper-pin-guard's presentation step, which fails SOURCE MOVED"),
    ("vercel", "`CONTROL/bundled-components.json` `runtimePins.vercel` + `.claude/skills/blackceo-signature-page/references/vercel-cli-pin.json`",
     "`curl -fsS https://registry.npmjs.org/vercel/latest | python3 -c \"import json,sys;print(json.load(sys.stdin)['version'])\"`",
     "`python3 -c \"import json;print(json.load(open('.claude/skills/blackceo-signature-page/references/vercel-cli-pin.json'))['pinned_version'])\"` (floor also in `scripts/vercel_deploy.py` `MIN_VERCEL_CLI`)",
     "no", "a MINIMUM floor, not an exact pin: newer installs already pass; moving the floor is a reviewed bootstrap decision (Item 28), so it is reported, never auto-bumped"),
    ("sf-prover-pin", "`.claude/skills/signature-funnel/scripts/SF-PROVER-PIN.sha256`",
     "`.claude/skills/signature-funnel/scripts/front_door.py hashpin`",
     "`cat .claude/skills/signature-funnel/scripts/SF-PROVER-PIN.sha256`",
     "no", "one minting authority: `.github/workflows/sf-prover-pin-authority.yml`; a second writer would defeat it"),
    ("canonical-renderer-pin", "`.claude/skills/signature-presentation/scripts/CANONICAL-RENDERER-PIN.sha256`",
     "`shasum -a 256` over `build_deck.py` + `run_signature_deck.py` (see `presentation-canonical-entry.sh`)",
     "`cat .claude/skills/signature-presentation/scripts/CANONICAL-RENDERER-PIN.sha256`",
     "no", "owned by the onboarding -> 999 presentation sync; helper-pin-guard's presentation step already fails when the pair separates"),
    ("engine-pin", "`.claude/skills/email-engine/ENGINE-PIN.sha256`",
     "n/a — EXCLUDED", "n/a — EXCLUDED", "no",
     "EXCLUDED by order: Sonnet's lane (PR #4074 owns ENGINE-PIN)"),
    ("council-vendoring", "`installer-registration/council-vendoring.json` `canonical_source`",
     "`git -C {onb} show origin/main:77-council-of-wise-elders/skill-version.txt`",
     "`python3 -c \"import json;print(json.load(open('installer-registration/council-vendoring.json'))['canonical_source']['skill_version'])\"`",
     "no", "re-vendoring replays 999-local patches (`scripts/revendor-council.mjs`) and needs the canonical .skill archive; a mechanical bump would drop them"),
    ("dist02-source", "`DIST-02-PACKAGING-MANIFEST.json` `sources[].commit`",
     "none — a provenance record, not a follow-newest pin",
     "`python3 -c \"import json;print(json.load(open('DIST-02-PACKAGING-MANIFEST.json'))['sources'][0]['commit'])\"`",
     "no", "names the commit 999 last vendored FROM; rewriting it without a re-vendor would fabricate provenance (its own --check enforces the distinction)"),
    ("root-stamps", "`VERSION`, `skill-version.txt`, `SKILL.md` frontmatter",
     "none — repo stamps, no upstream to follow",
     "`cat VERSION skill-version.txt`",
     "n/a", "not a pin; `scripts/qc-assert-skill-frontmatter-version.sh` enforces the internal pair"),
    ("department-map", "`23-ai-workforce-blueprint/skill-department-map.json` (vendored; provenance in `23-ai-workforce-blueprint/VENDORED.md`)",
     "`git -C {onb} show origin/main:23-ai-workforce-blueprint/skill-department-map.json` (compared by bytes; a map that names a retired pick-up job is never current)",
     "`shasum -a 256 23-ai-workforce-blueprint/skill-department-map.json`",
     "yes", "re-vendored byte for byte from onboarding origin/main by --bump; VENDORED.md re-stamped"),
]

# Retired operator plumbing no re-vendored map may still name. A map that
# names one is behind no matter what onboarding carries: those names describe
# the 2-minute pick-up job Trevor ordered gone (RR-E15a/E15d, order N1/N7).
RETIRED_MAP_NAMES = ("rescue-poll.sh", "rescue-supervise.py", "rr_outbox",
                     "rescue-rr-box-poll", "rescue-rangers-poll")
DEPT_MAP = "23-ai-workforce-blueprint/skill-department-map.json"
DEPT_MAP_VENDORED = "23-ai-workforce-blueprint/VENDORED.md"


def load_module(rel, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    # Register before exec: bundle_adapter uses @dataclass, and dataclasses on
    # Python 3.9 resolves cls.__module__ through sys.modules (absent -> crash).
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def presentation_byte_divergences(onb):
    """Bytes-only comparison of the vendored Presentations tree against onboarding.

    Uses onboarding's own sync script (plan, hashing, digest) but ignores the
    recorded Source commit: an Onboarding merge that touched no vendored byte
    is a record-only move and must read as current. Returns a list of
    divergence strings; empty means every vendored byte, the file count and
    the tree digest match. Raises SystemExit when the sync script is unusable."""
    sync = Path(onb) / "scripts/sync_presentations_to_999.py"
    if not sync.is_file():
        raise SystemExit(f"{sync} not found")
    spec = importlib.util.spec_from_file_location("sync_presentations_to_999", sync)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["sync_presentations_to_999"] = mod
    spec.loader.exec_module(mod)
    dest = ROOT / mod.DEST_REL
    try:
        rows = mod.plan(Path(onb))
        count, tree, _sha = mod.recorded(dest)
    except mod.Refused as exc:
        raise SystemExit(str(exc))
    out = [f"MISSING {p}" for p in sorted(rows) if not (dest / p).is_file()]
    if out:
        return out
    expected = dict(mod.plan_rows(rows))
    actual = mod.file_rows(rows, dest)
    out = [f"CHANGED {p}" for p, h in actual if expected[p] != h]
    if len(rows) != count:
        out.append(f"plan has {len(rows)} file(s), VENDORED.md records {count}")
    if mod.digest(actual) != tree:
        out.append(f"tree digest sha256:{mod.digest(actual)[:12]} != recorded sha256:{tree[:12]}")
    return out


def jload(rel):
    with open(ROOT / rel, encoding="utf-8") as handle:
        return json.load(handle)

def department_map_retired_hits():
    """Every line of the vendored map that names retired pick-up plumbing, one
    hit per line (a line naming two retired names is still one hit)."""
    path = ROOT / DEPT_MAP
    if not path.is_file():
        return [f"MISSING {DEPT_MAP}"]
    hits = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        named = [name for name in RETIRED_MAP_NAMES if name in line]
        if named:
            hits.append(f"names retired pick-up plumbing: {', '.join(named)} (line {number})")
    return hits

def department_map_divergence(onb, ref):
    """Bytes of DEPT_MAP against onboarding's at the checked ref, plus any
    retired plumbing name the vendored map still carries. Empty means the map
    is onboarding's map, byte for byte, and names nothing retired."""
    spec = importlib.util.spec_from_file_location("check_helper_pins_dm", ROOT / CHECK_HELPERS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = department_map_retired_hits()
    try:
        want = mod.Onboarding(onb, ref).read(DEPT_MAP)
    except FileNotFoundError:
        return out + [f"onboarding has no {DEPT_MAP} at {ref}"]
    path = ROOT / DEPT_MAP
    have = path.read_bytes() if path.is_file() else b""
    if want != have:
        out.append(f"vendored map differs from onboarding {DEPT_MAP} "
                   f"({len(have)} bytes vs {len(want)} bytes)")
    return out

def revendor_department_map(onb, ref):
    """Vendor DEPT_MAP byte for byte from onboarding, then re-stamp the facts
    VENDORED.md records about it. Returns the change log (empty = current)."""
    spec = importlib.util.spec_from_file_location("check_helper_pins_dm", ROOT / CHECK_HELPERS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    want = mod.Onboarding(onb, ref).read(DEPT_MAP)
    target = ROOT / DEPT_MAP
    changed = not (target.is_file() and target.read_bytes() == want)
    log = []
    if changed:
        commit = subprocess.run(["git", "-C", str(onb), "rev-parse", ref],
                                capture_output=True, text=True, check=True).stdout.strip()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(want)
        blob = subprocess.run(["git", "-C", str(ROOT), "hash-object", str(target)],
                              capture_output=True, text=True, check=True).stdout.strip()
        sha = hashlib.sha256(want).hexdigest()
        log.append(f"{DEPT_MAP} re-vendored from onboarding {commit[:12]} "
                   f"(blob {blob[:12]}, sha256 {sha[:12]})")
    else:
        commit = subprocess.run(["git", "-C", str(onb), "rev-parse", ref],
                                capture_output=True, text=True, check=True).stdout.strip()
        blob = subprocess.run(["git", "-C", str(ROOT), "hash-object", str(target)],
                              capture_output=True, text=True, check=True).stdout.strip()
        sha = hashlib.sha256(want).hexdigest()
    vendored = ROOT / DEPT_MAP_VENDORED
    if vendored.is_file():
        old = vendored.read_text(encoding="utf-8")
        facts = (
            "- Source repo: `trevorotts1/openclaw-onboarding`\n"
            "- Source ref: `origin/main` of onboarding (`scripts/pins-follow.py --bump`)\n"
            f"- Source commit: `{commit}`\n"
            f"- Git blob: `{blob}`\n"
            f"- SHA-256: `{sha}`\n"
            "- Divergence: none; the map is byte-identical to onboarding main at the source commit above.\n")
        new, count = re.subn(r"(?ms)^- Source repo: .*?(?=^- Entries: )", facts, old)
        if count != 1:
            raise SystemExit(f"pins-follow: {DEPT_MAP_VENDORED} has no facts block to re-stamp")
        new = re.sub(r"by the 999\s+combined re-sync",
                     "by `scripts/pins-follow.py --bump`", new)
        if new != old:
            vendored.write_text(new, encoding="utf-8")
            log.append(f"{DEPT_MAP_VENDORED} re-stamped at onboarding {commit[:12]}")
    return log


def write_json(rel, data):
    (ROOT / rel).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def registry():
    lines = (ROOT / REGISTRY).read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]


def snapshot():
    ba = load_module(ADAPTER, "ba")
    bundle = ba.load_bundle(ROOT)
    return ba, bundle


def compare(onb, ref):
    """rows: (kind, status, pinned_text, newest_text, details[]). status in
    current / behind / undetermined."""
    ba, bundle = snapshot()
    order = registry()
    by_name = {s.name: s for s in bundle.skills}
    rows = []

    def row(kind, details, newest, pinned):
        status = "behind" if details else "current"
        rows.append((kind, status, pinned, newest, details))

    pin = jload(PIN)
    dig = jload(DIGESTS)
    comp = jload(COMPONENTS)

    # 1 release-pin
    details = []
    if list(pin.get("skills") or {}) != order:
        details.append("skill set/order differs from CONTROL/bundled-skills.txt")
    for name in order:
        skill = by_name.get(name)
        pinned = (pin.get("skills") or {}).get(name) or {}
        if skill is None or skill.digest is None:
            details.append(f"{name}: no tree to hash")
            continue
        if pinned.get("version") != skill.version:
            details.append(f"{name} version {pinned.get('version')} -> {skill.version}")
        if pinned.get("digest") != "sha256:" + skill.digest:
            details.append(f"{name} digest {str(pinned.get('digest'))[:19]} -> sha256:{skill.digest[:12]}")
    if pin.get("skill_count") != len(order):
        details.append(f"skill_count {pin.get('skill_count')} -> {len(order)}")
    row("release-pin", details, f"{len(order)} skills at tested_commit {pin.get('tested_commit')}",
        f"{len(pin.get('skills') or {})} skills at tested_commit {pin.get('tested_commit')}")

    # 2 bundle-digests
    details = []
    recorded = dig.get("skills") or {}
    # The record is written with sort_keys=True, so its own key order is the
    # registry order only inside distribution_order.order.
    if set(recorded) != set(order):
        details.append("recorded skill set differs from the registry")
    if (dig.get("distribution_order") or {}).get("order") != order:
        details.append("recorded distribution order differs from the registry")
    for name in order:
        skill = by_name.get(name)
        rec = recorded.get(name) or {}
        if skill is None or skill.digest is None:
            details.append(f"{name}: no tree to hash")
            continue
        if rec.get("digest") != skill.digest or rec.get("version") != skill.version:
            details.append(f"{name} {rec.get('version')} -> {skill.version} ({str(rec.get('digest'))[:12]} -> {skill.digest[:12]})")
    row("bundle-digests", details, "the tree (bundle_adapter computes)",
        f"recorded {len(recorded)} skill(s)")

    # 3 bundled-components versions
    details = []
    declared = comp.get("components") or {}
    if list(declared) != order:
        details.append("component records differ from the registry order")
    for name in order:
        skill = by_name.get(name)
        entries = declared.get(name) or []
        got = entries[0].get("version") if entries else None
        if skill is None:
            continue
        if got != skill.version:
            details.append(f"{name} {got} -> {skill.version}")
    row("bundled-components", details, "the tree VERSION/skill-version.txt stamps",
        f"{len(declared)} component record(s)")

    # 4 helper-deps
    details = None
    pinned_text = newest_text = "unreadable"
    onb_head = None
    if onb is None:
        rows.append(("helper-deps", "undetermined", "not read (no --onboarding checkout)",
                     "not read", ["not checked: every helper pin vs onboarding --ref"]))
        rows.append(("presentation-vendoring", "undetermined", "not read (no --onboarding checkout)",
                     "not read", ["not checked: VENDORED.md source commit vs onboarding HEAD"]))
        # A retired name in the map is behind on its own evidence: it needs no
        # onboarding checkout to be wrong.
        retired = department_map_retired_hits()
        if [h for h in retired if h.startswith("names retired")]:
            rows.append(("department-map", "behind", "not read", "not read", retired))
        else:
            rows.append(("department-map", "undetermined", "not read (no --onboarding checkout)",
                         "not read", ["not checked: the vendored map vs onboarding --ref"] + retired))
    else:
        cp = load_module(CHECK_HELPERS, "check_helper_pins")
        try:
            onb_reader = cp.Onboarding(onb, ref)
            failures = cp.check(str(ROOT / MANIFEST), str(ROOT / HELPERS), onb_reader)
        except SystemExit as exc:
            rows.append(("helper-deps", "undetermined", "not read", "not read", [str(exc)]))
        else:
            details = failures
            try:
                manifest = jload(MANIFEST)
                pinned_text = ", ".join(f"{h['name']}={h['version']}" for h in manifest["helpers"])
            except Exception:
                pinned_text = "unreadable"
            newest_text = f"openclaw-onboarding {ref} (check-helper-pins.py)"
            row("helper-deps", details, newest_text, pinned_text)

        # 5 presentation-vendoring (VENDORED.md: source commit + tree digest)
        details = []
        newest_text = pinned_text = "unreadable"
        try:
            onb_head = subprocess.run(["git", "-C", str(onb), "rev-parse", ref],
                                      capture_output=True, text=True, check=True).stdout.strip()
        except subprocess.SubprocessError as exc:
            rows.append(("presentation-vendoring", "undetermined", "not read", "not read", [str(exc)]))
        else:
            vendored = ROOT / ".claude/skills/signature-presentation/VENDORED.md"
            pinned_text = "VENDORED.md unreadable"
            if vendored.is_file():
                match = re.search(r"Source commit: `([0-9a-f]{40})`", vendored.read_text(encoding="utf-8"))
                if not match:
                    details.append("VENDORED.md has no Source commit line")
                    pinned_text = "no Source commit line"
                else:
                    pinned_text = match.group(1)
                    if pinned_text != onb_head:
                        # Behind only when a vendored byte differs. A record-only
                        # Onboarding commit move (zero bytes differ) is current,
                        # otherwise every Onboarding merge reds helper-pins and
                        # spawns a bump PR.
                        try:
                            diverged = presentation_byte_divergences(onb)
                        except SystemExit as exc:
                            diverged = [f"bytes not compared: {exc}"]
                        if diverged:
                            details.append(f"source commit {pinned_text[:12]} -> {onb_head[:12]} "
                                           f"({len(diverged)} byte divergence(s): {'; '.join(diverged[:3])})")
            else:
                details.append("VENDORED.md is missing")
            newest_text = onb_head or "unreadable"
            row("presentation-vendoring", details, newest_text, pinned_text)

        # 12 department-map (vendored byte for byte + provenance in VENDORED.md)
        try:
            details = department_map_divergence(onb, ref)
        except (FileNotFoundError, subprocess.SubprocessError, SystemExit) as exc:
            rows.append(("department-map", "undetermined", "not read", "not read", [str(exc)]))
        else:
            path = ROOT / DEPT_MAP
            pinned_text = "unreadable"
            if path.is_file():
                pinned_text = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()[:12]
            row("department-map", details, f"openclaw-onboarding {ref}", pinned_text)

    return rows


def revendor(onb, ref):
    """Copy every helper that is behind its onboarding source, then repin.
    Returns the change log (old -> new per file)."""
    cp = load_module(CHECK_HELPERS, "check_helper_pins")
    reader = cp.Onboarding(onb, ref)
    manifest = jload(MANIFEST)
    changes = []
    for helper in manifest.get("helpers") or []:
        name = helper["name"]
        dest = ROOT / HELPERS / name
        if not dest.is_dir():
            raise SystemExit(f"pins-follow: vendored helper missing: {dest}")
        src = cp.repo_rel(helper.get("sourcePath", ""))
        if helper.get("kind") == "files":
            # Only the files this helper declares; extras in the folder are its
            # own and stay (the pin covers them through treeSha256).
            for entry in helper.get("files") or []:
                data = reader.read(entry["sourcePath"])
                target = dest / entry["path"]
                before = target.read_bytes() if target.is_file() else None
                if before != data:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                    changes.append(f"{name}/{entry['path']}")
        else:
            # A "skill" helper is the onboarding tree exactly: its guard hashes
            # the folder and compares it to the onboarding tree hash, so files
            # upstream no longer carries are removed (logged below).
            wanted = {rel: reader.read(f"{src}/{rel}") for rel in reader.listdir(src)}
            for rel, data in wanted.items():
                target = dest / rel
                before = target.read_bytes() if target.is_file() else None
                if before != data:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                    changes.append(f"{name}/{rel}")
            for path in sorted(dest.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(dest).as_posix()
                if cp._skip(rel) or rel in wanted:
                    continue
                path.unlink()
                changes.append(f"{name}/{rel} (removed: not in {ref})")
    if not changes:
        return changes
    subprocess.run([sys.executable, "-I", "-B", str(ROOT / "installer-registration/helper-deps.py"), "repin"],
                   cwd=str(ROOT), check=True)
    return changes


def pack_manifest_problems():
    """What the Skill 86 standalone pack's own check says differs from its manifest."""
    if not (ROOT / PACK).is_file():
        return []
    return load_module(PACK, "pins_follow_pack").problems()


def rebuild_pack_manifest():
    """Rebuild pack-manifest.json with pack.py's own builder (engine block kept)
    when a vendored helper the pack needs moved. None when already current."""
    pack = load_module(PACK, "pins_follow_pack")
    if not pack.problems():
        return None
    data = pack.build()
    text = json.dumps(data, indent=1) + "\n"
    if text == pack.MANIFEST.read_text(encoding="utf-8"):
        return None
    pack.MANIFEST.write_text(text, encoding="utf-8")
    return (f"BUMP pack-manifest: {pack.MANIFEST.name} rebuilt by pack.py build "
            f"({len(data['files'])} files, {len(data['needs'])} skills beside them)")


ONBOARDING_KINDS = ("helper-deps", "presentation-vendoring", "department-map")


def red_lines(onb, ref, ignore=()):
    """What is still not current after a write: every covered kind that is behind
    (or undetermined), plus the Skill 86 pack check. --bump and --mint call this
    so a red result exits non-zero before the workflow opens a pull request.
    An onboarding kind is skipped only when no onboarding checkout was given."""
    red = []
    for kind, status, _pinned, _newest, details in compare(onb, ref):
        if kind in ignore or status == "current":
            continue
        if onb is None and kind in ONBOARDING_KINDS and status == "undetermined":
            continue
        why = "; ".join(details[:4]) or "no detail"
        red.append(f"SELF-CHECK RED: KIND {kind} status={status}: {why}")
    for problem in pack_manifest_problems()[:8]:
        red.append(f"SELF-CHECK RED: pack-manifest: {problem}")
    return red


def bump(onb, ref):
    """Content half of the bump. Returns (report lines, exit code).

    Order matters: every vendoring step runs first, then the Skill 86 pack
    manifest, then the digest record and component versions read from the tree
    as it now stands. The status snapshot at the top decides only which
    vendoring steps are needed; it never decides what gets rewritten."""
    report = []
    rows = {kind: status for kind, status, _p, _n, _d in compare(onb, ref)}
    if rows.get("helper-deps") == "behind":
        changes = revendor(onb, ref)
        report.append(f"BUMP helper-deps: revendored {len(changes)} file(s) from openclaw-onboarding {ref} + repin")
        report.extend("  " + line for line in changes)
    if rows.get("department-map") == "behind":
        changes = revendor_department_map(onb, ref)
        report.append(f"BUMP department-map: re-vendored from openclaw-onboarding {ref}")
        report.extend("  " + line for line in changes)
    if rows.get("presentation-vendoring") == "behind":
        # Record-only re-stamp: the sync copies nothing when the tree already
        # matches and writes VENDORED.md with the current source commit; a real
        # byte difference is caught by the guard on the PR, not papered over.
        sync = Path(onb) / "scripts/sync_presentations_to_999.py"
        if not sync.is_file():
            raise SystemExit(f"pins-follow: {sync} not found; cannot re-stamp presentation vendoring")
        head = subprocess.run(["git", "-C", str(onb), "rev-parse", ref],
                              capture_output=True, text=True, check=True).stdout.strip()
        result = subprocess.run([sys.executable, "-I", str(sync), "--onb-root", str(onb),
                                 "--nine-root", str(ROOT), "--source-commit", head],
                                capture_output=True, text=True)
        report.append(f"BUMP presentation-vendoring: re-stamped at {head[:12]} "
                      f"({result.stdout.strip().splitlines()[0] if result.stdout.strip() else 'no copy output'})")
        if result.returncode != 0:
            report.append("  REFUSED: " + (result.stderr or result.stdout).strip()[-400:])
    # The vendoring above moved bytes in a bundled skill (the presentation
    # re-stamp copies shared-utils in) and in helpers the Skill 86 pack needs.
    pack_line = rebuild_pack_manifest()
    if pack_line:
        report.append(pack_line)
    # Recompute the record and the component versions from the tree as it now
    # stands. bundle_adapter --write-digests is deterministic and writes the
    # same bytes when nothing moved, so this runs every bump: --mint reads only
    # this record, and it is what the PR's helper-pins check hashes against.
    ba, bundle = snapshot()
    dig_path = ROOT / DIGESTS
    dig_before = dig_path.read_bytes() if dig_path.is_file() else b""
    ba.write_digest_record(bundle)
    if dig_path.read_bytes() != dig_before:
        report.append("BUMP bundle-digests: CONTROL/bundle-digests.json recomputed by bundle_adapter --write-digests")
    comp = jload(COMPONENTS)
    moved = []
    for skill in bundle.skills:
        entries = comp.get("components", {}).get(skill.name)
        if entries and entries[0].get("version") != skill.version:
            moved.append(f"{skill.name} {entries[0].get('version')} -> {skill.version}")
            entries[0]["version"] = skill.version
    if moved:
        write_json(COMPONENTS, comp)
        report.append(f"BUMP bundled-components: {len(moved)} version(s) synced to the tree")
        report.extend("  " + line for line in moved)
    # README carries the version of the skills check-docs-fresh.sh names, so a
    # moved stamp there has to move here too or the PR is born red.
    readme = ROOT / "README.md"
    if readme.is_file():
        text = readme.read_text(encoding="utf-8")
        by_name = {s.name: s.version for s in bundle.skills}
        moved = []
        for name in ("spec-protocol", "nine-router-setup", "kaizen", "eli5", "bro",
                     "blackceo-signature-page", "hook-skill", "kiss"):
            version = by_name.get(name)
            if not version:
                continue
            # Punctuation after the version (a comma, a full stop) stays put.
            match = re.search(r"`(%s)` (v?[0-9][0-9A-Za-z.\-]*)" % re.escape(name), text)
            if match and match.group(2) != version:
                moved.append(f"{name} {match.group(2)} -> {version}")
                text = text[:match.start(2)] + version + text[match.end(2):]
        if moved:
            readme.write_text(text, encoding="utf-8")
            report.append(f"BUMP README: {len(moved)} stamp(s) follow the tree (keeps check-docs-fresh green)")
            report.extend("  " + line for line in moved)
    # Self-check: release-pin is the one kind left behind (--mint writes it
    # next); every other covered kind and the pack must now be current. Red
    # exits non-zero: the workflow's bump step fails and no pull request opens.
    red = red_lines(onb, ref, ignore=("release-pin",))
    if red:
        report.append("SELF-CHECK RED after bump — no pull request:")
        report.extend("  " + line for line in red)
        return report, 1
    return report, 0


def mint(commit, onb=None, ref="origin/main"):
    pin = jload(PIN)
    dig = jload(DIGESTS)
    skills = {}
    for name in registry():
        row = (dig.get("skills") or {}).get(name) or {}
        if not row.get("digest") or not row.get("version"):
            raise SystemExit(f"pins-follow: bundle-digests has no complete row for {name}; run --bump first")
        skills[name] = {"version": row["version"], "digest": "sha256:" + row["digest"]}
    # Idempotent: tested_at/pin_id move only when the pinned set or commit does,
    # so an unchanged tree is never re-stamped every hour.
    if (pin.get("skills") == skills and pin.get("skill_count") == len(skills)
            and pin.get("tested_commit") == commit):
        print("release pin already current; nothing to mint")
        return 1
    pin["skills"] = skills
    pin["skill_count"] = len(skills)
    pin["tested_commit"] = commit
    pin["tested_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    pin["pin_id"] = "n999-%s-%s" % (time.strftime("%Y-%m-%d", time.gmtime()), commit[:7])
    write_json(PIN, pin)
    print(f"BUMP release-pin: re-minted at {commit[:12]} ({len(skills)} skills) pin_id={pin['pin_id']}")
    # Self-check: the pin just written must name the tree, and the pack check
    # must be clean (the onboarding kinds were checked by --bump). Red exits
    # non-zero so the workflow stops before its pull-request step.
    red = red_lines(onb, ref)
    if red:
        print("SELF-CHECK RED after mint — no pull request:")
        print("\n".join("  " + line for line in red))
        return 1
    return 0


def table(onb):
    out = ["| # | pin kind | newest (command) | pinned (command) | covered by pins-follow |",
           "|---|---|---|---|---|"]
    ref = onb or "<openclaw-onboarding checkout>"
    for index, (kind, file, newest, pinned, covered, note) in enumerate(PIN_KINDS, 1):
        out.append(f"| {index} | `{kind}` — {file} | {newest.replace('{onb}', ref).replace('{skill}', '<name>')} "
                   f"| {pinned.replace('{onb}', ref).replace('{skill}', '<name>')} | **{covered}** — {note} |")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="newest vs pinned for every 999 pin")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--bump", action="store_true")
    mode.add_argument("--mint", action="store_true")
    mode.add_argument("--table", action="store_true")
    mode.add_argument("--presentation-bytes", action="store_true",
                      help="exit 0 when every vendored Presentations byte equals --onboarding "
                           "(the recorded Source commit is ignored); 1 and name each divergence otherwise")
    ap.add_argument("--onboarding", default=None, help="checkout of trevorotts1/openclaw-onboarding")
    ap.add_argument("--ref", default="origin/main")
    ap.add_argument("--commit", default=None, help="--mint: the commit whose skill content this pin names")
    args = ap.parse_args(argv)

    if args.table:
        print(table(args.onboarding))
        return 0
    if args.presentation_bytes:
        if not args.onboarding:
            print("pins-follow: --presentation-bytes needs --onboarding")
            return 2
        diverged = presentation_byte_divergences(args.onboarding)
        print("\n".join(diverged) if diverged else "PRESENTATION BYTES OK: every vendored byte equals onboarding")
        return 1 if diverged else 0
    if args.mint:
        return mint(args.commit or subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                                                  capture_output=True, text=True, check=True).stdout.strip(),
                    args.onboarding, args.ref)
    if args.bump:
        report, rc = bump(args.onboarding, args.ref)
        print("\n".join(report) if report else "nothing to bump")
        return rc if rc else (0 if report else 1)

    rows = compare(args.onboarding, args.ref)
    for kind, status, pinned, newest, details in rows:
        print(f"KIND {kind} status={status}")
        print(f"  pinned: {pinned}")
        print(f"  newest: {newest}")
        for detail in details:
            print(f"  - {detail}")
    behind = [k for k, s, *_ in rows if s == "behind"]
    unknown = [k for k, s, *_ in rows if s == "undetermined"]
    if behind:
        print(f"RESULT behind: {', '.join(behind)}")
        return RC_BEHIND
    if unknown:
        print(f"RESULT undetermined: {', '.join(unknown)} (NOT a pass)")
        return RC_UNDETERMINED
    print("RESULT current: every covered pin equals its newest")
    return RC_CURRENT


if __name__ == "__main__":
    sys.exit(main())
