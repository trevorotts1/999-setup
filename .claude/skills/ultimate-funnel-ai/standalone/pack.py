#!/usr/bin/env python3
"""The one pack definition of claude-nine by itself, and its installer.

    pack.py check                 every file against pack-manifest.json; anything that differs is named
    pack.py install [--home DIR] [--config-root DIR]
                                  check, then copy the pack into <config root>/skills and make `caf`
    pack.py engine --from DIR --commit SHA
                                  bring in the engine of a checked-out Skill 86 folder (release work)
    pack.py build                 write pack-manifest.json again after a file of the pack changed (release work)

`pack-manifest.json` lists every file of the pack with its digest, and one digest over the whole tree of each
skill of this repository the pack needs. Nothing is copied until all of it matches. Digests are the canonical
ones of installer-registration/bundle_adapter.py, so a Windows checkout gives the same ones. A skill that is
already installed and differs is kept, never overwritten. Exit codes: 0 done; 1 refused; 2 usage; 3 something
of the person's was kept.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]  # the 999 checkout this file belongs to
ROOT = REPO  # the tree being checked or installed
MANIFEST = HERE / "pack-manifest.json"
ENGINE = HERE / "engine" / "86-ultimate-funnel-ai"
SKILLS, HELPERS = ".claude/skills/", "installer-registration/helpers/"
# What the pack itself is made of: every file of these is listed. The caf helper is run, not copied.
OWN = {"ultimate-funnel-ai": SKILLS + "ultimate-funnel-ai", "48-facebook-ad-generator": SKILLS + "48-facebook-ad-generator",
       "caf": "installer-registration/caf"}
# The skills of this repository it needs beside it, by their install name.
NEEDS = {**{name: SKILLS + name for name in (
             "ghl-install-pages", "convert-and-flow-operator", "blackceo-signature-page", "signature-funnel", "email-engine",
             "signature-product-selection", "signature-order-form", "signature-upsell", "signature-downsell",
             "signature-thank-you")},
         **{name: HELPERS + name for name in (
             "07-kie-setup", "46-kie-callback-relay", "66-kie-image", "74-kie-live-adapter", "shared-utils")}}
ENGINE_PARTS = ("ufa", "kits", "pages", "workflows")
ENGINE_LEFT_OUT = "ufa/adapters/access/host.py"  # the other machine's host; this one's is nine_host.py


class PackError(Exception):
    pass


def canon():
    """The repository's own digest rules (line endings, what is skipped)."""
    path = REPO / "installer-registration" / "bundle_adapter.py"
    if not path.is_file():
        raise PackError("run this from the 999 checkout; an installed copy cannot check or install the pack")
    if "ufa_bundle_adapter" not in sys.modules:
        spec = importlib.util.spec_from_file_location("ufa_bundle_adapter", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return sys.modules["ufa_bundle_adapter"]


def listing(folder):
    entries, problem = canon().tree_manifest(folder)
    if problem:
        raise PackError(problem)
    return {rel: value for kind, rel, value in entries if (folder / rel) != MANIFEST}


def build(root=None):
    root = ROOT if root is None else root
    old = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {}
    return {"schema": "blackceo.ultimate-funnel-pack/1", "name": "ultimate-funnel-ai, claude-nine by itself",
            "digests": "sha256 of the canonical bytes, installer-registration/bundle_adapter.py",
            "engine": old.get("engine"),
            "files": {f"{base}/{rel}": digest for base in OWN.values() for rel, digest in listing(root / base).items()},
            "needs": {name: {"path": path, "tree": canon().tree_digest(root / path)[0]} for name, path in NEEDS.items()}}


def problems(root=None, manifest=None):
    """Every way this checkout is not the pack the manifest describes."""
    root = ROOT if root is None else root
    manifest = manifest or json.loads((root / MANIFEST.relative_to(ROOT)).read_text(encoding="utf-8"))
    found, now = [], {}
    for base in OWN.values():
        now.update({f"{base}/{rel}": digest for rel, digest in listing(root / base).items()
                    if f"{base}/{rel}" != MANIFEST.relative_to(ROOT).as_posix()})
    for path, digest in manifest["files"].items():
        if path not in now:
            found.append(f"missing: {path}")
        elif now[path] != digest:
            found.append(f"does not match its digest: {path}")
    found += [f"not in the pack definition: {path}" for path in now if path not in manifest["files"]]
    for name, need in manifest["needs"].items():
        if canon().tree_digest(root / need["path"])[0] != need["tree"]:
            found.append(f"does not match its digest: {need['path']}")
    return found


def place(source, target):
    """Copy one skill, whole or not at all. 'kept' says another copy is there and was left alone."""
    if target.exists() or target.is_symlink():
        return "there" if canon().tree_digest(target)[0] == canon().tree_digest(source)[0] else "kept"
    target.parent.mkdir(parents=True, exist_ok=True)
    half = target.with_name(f".{target.name}.part-{os.getpid()}")
    try:
        shutil.copytree(source, half, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        os.replace(half, target)
    finally:
        shutil.rmtree(half, ignore_errors=True)
    return "copied"


def install(home, config_root):
    found = problems()
    if found:
        raise PackError("nothing was installed, because this checkout is not the pack it says it is:\n  "
                        + "\n  ".join(found[:20]))
    kept = []
    for name, path in {**OWN, **NEEDS}.items():
        if name == "caf":
            continue
        answer = place(ROOT / path, config_root / "skills" / name)
        print(f"{answer}: {name}")
        if answer == "kept":
            kept.append(name)
    env = {**os.environ, "HOME": str(home), "CLAUDE_CONFIG_DIR": str(config_root)}
    caf = subprocess.run([sys.executable, "-I", str(ROOT / OWN["caf"] / "install_caf.py")], env=env)
    cli = config_root / "skills" / "ultimate-funnel-ai" / "standalone" / "cli.py"
    print(f'Show my campaign:  python3 "{cli}" show --client-id CLIENT --run-id CAMPAIGN')
    print("Your yes:          each question prints its own line to paste into a separate Terminal window")
    if kept:
        print("Kept, because the copy there is not this pack's: " + ", ".join(kept)
              + ". Move that folder away and run this again to use the pack's copy.")
    return 3 if kept or caf.returncode == 3 else 1 if caf.returncode else 0


def bring_engine(source, commit):
    if len(commit) != 40:
        raise PackError("name the full 40-character commit the folder was taken from")
    if not (source / "ufa" / "core" / "contracts" / "interfaces.py").is_file():
        raise PackError(f"{source} is not a Skill 86 folder")
    shutil.rmtree(ENGINE, ignore_errors=True)
    for part in ENGINE_PARTS:
        shutil.copytree(source / part, ENGINE / part, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    (ENGINE / ENGINE_LEFT_OUT).unlink()
    data = build()
    data["engine"] = {"source": "onboarding, 86-ultimate-funnel-ai", "commit": commit, "parts": list(ENGINE_PARTS),
                      "left_out": ENGINE_LEFT_OUT,
                      "version": (source / "skill-version.txt").read_text(encoding="utf-8").strip()}
    return data


def write(data):
    MANIFEST.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {MANIFEST.name}: {len(data['files'])} files, {len(data['needs'])} skills beside them")


def main(argv=None):
    parser = argparse.ArgumentParser(description="The standalone pack: check, install, build.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    sub.add_parser("build")
    put = sub.add_parser("install")
    put.add_argument("--home", type=Path, default=Path.home())
    put.add_argument("--config-root", type=Path, default=None, help="default: $CLAUDE_CONFIG_DIR, else <home>/.claude")
    engine = sub.add_parser("engine")
    engine.add_argument("--from", dest="source", type=Path, required=True)
    engine.add_argument("--commit", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            found = problems()
            print("\n".join(found) or "every file of the pack matches its digest")
            return 1 if found else 0
        if args.command == "install":
            home = args.home.expanduser().resolve()
            named = args.config_root or (None if args.home != Path.home() else os.environ.get("CLAUDE_CONFIG_DIR"))
            return install(home, Path(named).expanduser().resolve() if named else home / ".claude")
        write(build() if args.command == "build" else bring_engine(args.source, args.commit))
        return 0
    except PackError as why:
        print(f"refused: {why}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
