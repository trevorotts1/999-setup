"""Shared helpers for the N01 tests (standard library only).

Every home folder used here is a temporary scratch folder. Nothing reads a real
home folder, a key, a provider or a browser.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HELPER = ROOT / "installer-registration" / "caf" / "install_caf.py"
CAF_README = ROOT / "installer-registration" / "caf" / "README.md"
SKILL44_CAF = ROOT / ".claude" / "skills" / "convert-and-flow-operator" / "tools" / "engine" / "caf"
ADAPTER = ROOT / ".claude" / "skills" / "ghl-install-pages" / "ADAPTER.md"
TEST_DIR = Path(__file__).resolve().parent

# The message 999's own Skill 44 caf prints before it looks for any key.
SKILL44_NO_KEY = "ERROR: GOHIGHLEVEL_API_KEY is not set"


def scratch_home():
    """A new temporary folder with an empty home inside it, cleaned up on exit."""
    base = os.environ.get("TMPDIR") or tempfile.gettempdir()
    tmp = Path(tempfile.mkdtemp(prefix="n01-caf-", dir=base))
    home = tmp / "home"
    home.mkdir()
    return tmp, home


def clean_env(home, path_dirs=None, extra=None):
    """A minimal environment: only the scratch home, never a real one or a key."""
    env = {
        "HOME": str(home),
        "PATH": ":".join(path_dirs) if path_dirs else "/usr/bin:/bin",
        "LANG": "C",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    if extra:
        env.update(extra)
    return env


def run_helper(args, home, *, path_dirs=None, extra_env=None, cwd=None):
    """Run the real installer helper against a scratch home."""
    return subprocess.run(
        [sys.executable, "-I", "-B", str(HELPER), *args],
        cwd=str(cwd or ROOT),
        env=clean_env(home, path_dirs, extra_env),
        capture_output=True,
        text=True,
        timeout=120,
    )


def run_caf_command(command, home, path_dirs=None):
    """Run a caf command (a path, or the bare name 'caf') with no key in the environment."""
    return subprocess.run(
        [str(command)],
        env=clean_env(home, path_dirs),
        capture_output=True,
        text=True,
        timeout=60,
    )


def snapshot(root):
    """Every file, link and folder under root, with bytes, mode, mtime and inode."""
    root = Path(root)
    if not root.exists():
        return {}
    out = {}
    for path in sorted(root.rglob("*")):
        rel = str(path.relative_to(root))
        stat = path.lstat()
        if path.is_symlink():
            out[rel] = ("link", os.readlink(path), 0, stat.st_mtime_ns, stat.st_ino)
        elif path.is_file():
            out[rel] = ("file", path.read_bytes(), stat.st_mode & 0o777,
                        stat.st_mtime_ns, stat.st_ino)
        elif path.is_dir():
            out[rel] = ("dir", b"", stat.st_mode & 0o777, 0, 0)
    return out


def make_script(path, text="#!/bin/sh\necho stub-caf-ok\n"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


def load_helper_module():
    """Import the helper by path so its pure functions can be checked directly."""
    spec = importlib.util.spec_from_file_location("n01_install_caf", str(HELPER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bash_path():
    found = shutil.which("bash")
    if not found:
        raise AssertionError("bash is needed to check the generated wrapper")
    return found


def read_owned_texts():
    """Every source file this unit added or changed, with its path also named."""
    files = [HELPER, CAF_README, ADAPTER]
    files.extend(sorted(TEST_DIR.glob("*.py")))
    return [(path, path.read_text(encoding="utf-8")) for path in files]
