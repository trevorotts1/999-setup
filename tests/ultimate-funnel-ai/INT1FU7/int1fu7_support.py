"""Shared helpers for the INT1FU7 installer tests (standard library only).

Every home folder used here is a temporary scratch folder. Nothing reads a real home
folder, a credential, a provider or a browser. The macOS step is taken out of
setup-macos.sh verbatim and run for real in a scratch home; the whole installer is
never run, so the real home is never touched.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / ".claude" / "skills" / "nine-router-setup" / "scripts"
MAC = SCRIPTS / "setup-macos.sh"
WIN = SCRIPTS / "setup-windows.ps1"
PACK_DIR = ROOT / ".claude" / "skills" / "ultimate-funnel-ai" / "standalone"
PACK_MANIFEST = PACK_DIR / "pack-manifest.json"
SKILL44_CAF = ROOT / ".claude" / "skills" / "convert-and-flow-operator" / "tools" / "engine" / "caf"
SKILL44_NO_KEY = "ERROR: GOHIGHLEVEL_API_KEY is not set"
# The three pack folders the manifest lists file by file (pack.py OWN).
PACK_OWN = (".claude/skills/ultimate-funnel-ai", ".claude/skills/48-facebook-ad-generator",
            "installer-registration/caf")


def scratch(prefix="int1fu7-"):
    return Path(tempfile.mkdtemp(prefix=prefix, dir=os.environ.get("TMPDIR") or tempfile.gettempdir()))


def path_with_python():
    """System folders plus the interpreter running these tests; nothing from a real home."""
    return os.pathsep.join([str(Path(sys.executable).parent), "/usr/bin", "/bin", "/usr/sbin", "/sbin"])


def clean_env(home, extra=None):
    env = {"HOME": str(home), "PATH": path_with_python(), "LANG": "C",
           "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": os.environ.get("TMPDIR") or tempfile.gettempdir()}
    env.update(extra or {})
    return env


def run(argv, *, home, extra=None, cwd=None, timeout=300):
    return subprocess.run([str(a) for a in argv], env=clean_env(home, extra), cwd=str(cwd or home),
                          capture_output=True, text=True, timeout=timeout)


def _line_starting(lines, prefix):
    for line in lines:
        if line.startswith(prefix):
            return line
    raise AssertionError("setup-macos.sh has no line starting %r" % prefix)


def mac_wrapper_text(script=None):
    """The installer's own log() and fail() lines, its real skill-linking functions and the
    standalone-pack step, taken verbatim from setup-macos.sh (bundled_skills() through just
    before main()), plus a dispatcher that runs the function named by $1."""
    script = Path(script or MAC)
    lines = script.read_text(encoding="utf-8").splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("bundled_skills() {")), None)
    end = next((i for i, line in enumerate(lines) if start is not None and i > start
                and line.startswith("main() {")), None)
    if start is None or end is None:
        raise AssertionError("setup-macos.sh no longer carries bundled_skills() ... main()")
    head = ["#!/usr/bin/env bash", "set -euo pipefail",
            _line_starting(lines, "log() {"), _line_starting(lines, "fail() {")]
    tail = ["", "# dispatcher used by the tests", '[ "${1:-}" != "" ] && "$@"', "exit 0", ""]
    return "\n".join(head + lines[start:end] + tail)


def write_wrapper(dest):
    path = Path(dest) / "wrapper.sh"
    path.write_text(mac_wrapper_text(), encoding="utf-8")
    path.chmod(0o755)
    return path


def run_mac_function(wrapper, name, *args, home, extra=None, cwd=None, timeout=300):
    return run(["bash", str(wrapper), name, *args], home=home, extra=extra, cwd=cwd, timeout=timeout)


def link_into_root(wrapper, claude_root, home):
    """Run the real setup-macos.sh skill-copy step (link_skills_into_root) for a scratch root."""
    return run_mac_function(wrapper, "link_skills_into_root", claude_root, home=home,
                            extra={"REPO_ROOT": str(ROOT), "REPO_SKILL_DIR": str(SCRIPTS.parent)})


def run_pack_step(wrapper, skills_dir, home, timeout=300):
    """Run the exact standalone-pack step from setup-macos.sh against a scratch home."""
    return run_mac_function(wrapper, "install_standalone_pack", skills_dir, home=home, timeout=timeout)


def function_text(path, name):
    """The named shell function verbatim: from '<name>() {' at column 0 to its closing '}'."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(name + "() {")), None)
    if start is None:
        return None
    for j in range(start + 1, len(lines)):
        if lines[j] == "}":
            return "\n".join(lines[start:j + 1]) + "\n"
    return None


def ps_function_text(path, name):
    """The named PowerShell function verbatim: from 'function <name>' to its closing '}'."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("function " + name)), None)
    if start is None:
        return None
    for j in range(start + 1, len(lines)):
        if lines[j] == "}":
            return "\n".join(lines[start:j + 1]) + "\n"
    return None


def snapshot(root):
    """Every path under root: kind, bytes or link target, mode, and for files mtime and inode."""
    root = Path(root)
    out = {}
    if not root.exists():
        return out
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        st = path.lstat()
        if path.is_symlink():
            out[rel] = ("link", os.readlink(str(path)))
        elif path.is_dir():
            out[rel] = ("dir", st.st_mode & 0o777, 0, 0)
        else:
            out[rel] = ("file", path.read_bytes(), st.st_mode & 0o777, st.st_mtime_ns, st.st_ino)
    return out


def make_mini_checkout(dest):
    """A throwaway copy of the three pack folders the manifest lists file by file, with the
    skills and helpers the pack needs linked to the real tree: pack.py check passes there and
    changing one file is the only difference."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for base in PACK_OWN:
        shutil.copytree(ROOT / base, dest / base, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    shutil.copyfile(ROOT / "installer-registration" / "bundle_adapter.py",
                    dest / "installer-registration" / "bundle_adapter.py")
    manifest = json.loads(PACK_MANIFEST.read_text(encoding="utf-8"))
    for need in manifest["needs"].values():
        link = dest / need["path"]
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(ROOT / need["path"], link)
    return dest
