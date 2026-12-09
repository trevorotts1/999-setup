#!/usr/bin/env python3
"""SOP zero-loss check for the 999 repository (DEC8 WS23-d, status row C7).

The December 5 method, made runnable: the lesson from December 5 was
"no SOP deleted, cut or hidden, no SOP line lost". This check proves it on
every change: every non-blank content line of every Markdown SOP file under
the vendored Presentations tree (and universal-sops) that the BASE commit
carried must still exist SOMEWHERE in the current tree. Lines may move files
(the department consolidation and the re-vendors physically relocate SOPs), so
the comparison is per line over the whole checkout, never per path: a line
counts as present when any Markdown file in the scopes still carries it.

Line rule is the same one sop_no_lost_lines.py uses: after whitespace
normalisation a line is content when it is non-empty and holds at least one
letter or digit. Punctuation-only rules and blank lines are ignored.

Reviewed exceptions
-------------------
`tests/fixtures/sop-zero-loss-exceptions.json` is the ONLY way a base line may
be absent. It is never a blanket skip: every entry names the file path and the
exact SHA-256 of the normalised line, plus a reason. The vendoring record
`VENDORED.md` is metadata the sync tool rewrites every release ("Do not edit it
here: a local edit is drift"); its stamp lines are excluded by name below and
nowhere else.

Verdict via exit code: 0 = no line lost, 1 = line(s) lost, 2 = the base could
not be read (never a pass), 3 = usage error.

Python 3 standard library only. Never edits the target.

    check-sop-zero-loss.py --base origin/main
    check-sop-zero-loss.py --base <sha> --tree /path/to/copy
"""

import argparse
import collections
import hashlib
import json
import os
import subprocess
import sys

SCOPES = (".claude/skills/signature-presentation", "universal-sops")
# Metadata the vendoring tool rewrites on every release; its stamp lines are
# not SOP content and are expected to change on a re-vendor.
METADATA_FILES = {"VENDORED.md"}
EXCEPTIONS_REL = os.path.join("tests", "fixtures", "sop-zero-loss-exceptions.json")
MAX_LINE = 120


def repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(root, *args, **kwargs):
    return subprocess.run(["git", "-C", root] + list(args), capture_output=True,
                          text=True, check=True, **kwargs)


def normalise(line):
    return " ".join(line.split())


def content_lines(text):
    for raw in text.splitlines():
        line = normalise(raw)
        if line and any(ch.isalnum() for ch in line):
            yield line


def line_id(line):
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def base_files(root, base):
    out = git(root, "ls-tree", "-r", "--name-only", base, "--", *SCOPES).stdout
    return [p for p in out.splitlines()
            if p.endswith(".md") and os.path.basename(p) not in METADATA_FILES]


def tree_lines(root):
    """Every content line carried by every Markdown file in the scopes now."""
    present = set()
    files = 0
    for scope in SCOPES:
        top = os.path.join(root, scope)
        for dirpath, _dirnames, filenames in os.walk(top):
            for name in filenames:
                if not name.endswith(".md") or name in METADATA_FILES:
                    continue
                files += 1
                with open(os.path.join(dirpath, name), encoding="utf-8",
                          errors="replace") as handle:
                    for line in content_lines(handle.read()):
                        present.add(line)
    return present, files


def load_exceptions(root):
    path = os.path.join(root, EXCEPTIONS_REL)
    if not os.path.isfile(path):
        return {}, []
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("exceptions"), list):
        raise SystemExit("error: %s must hold {\"exceptions\": [...]}" % EXCEPTIONS_REL)
    by_path = collections.defaultdict(set)
    for entry in data["exceptions"]:
        if not (isinstance(entry, dict) and entry.get("path")
                and entry.get("line_sha256") and entry.get("reason")):
            raise SystemExit("error: %s entry needs path, line_sha256 and reason: %r"
                             % (EXCEPTIONS_REL, entry))
        by_path[entry["path"]].add(entry["line_sha256"])
    return by_path, data["exceptions"]


def main(argv):
    ap = argparse.ArgumentParser(description="SOP zero-loss check (exit code is the verdict).")
    ap.add_argument("--base", default="origin/main",
                    help="commit whose SOP lines must all survive (default origin/main)")
    ap.add_argument("--tree", default=None,
                    help="directory holding the tree to check (default: this checkout)")
    args = ap.parse_args(argv)

    root = repo_root()
    tree = args.tree or root
    exceptions, _ = load_exceptions(root)

    try:
        git(root, "rev-parse", "--verify", "%s^{commit}" % args.base)
    except subprocess.CalledProcessError:
        print("sop-zero-loss: UNREAD base %r is not a commit in this clone "
              "(fetch it first; an unarmed check never passes)" % args.base)
        print("RESULT UNREAD")
        return 2

    paths = base_files(root, args.base)
    present, after_files = tree_lines(tree)

    start_lines = 0
    losses = 0
    excepted = 0
    for path in paths:
        text = git(root, "show", "%s:%s" % (args.base, path)).stdout
        for line in content_lines(text):
            start_lines += 1
            if line in present:
                continue
            if line_id(line) in exceptions.get(path, ()):
                excepted += 1
                continue
            losses += 1
            if losses <= 200:
                print("LOSS %s: %s" % (path, line[:MAX_LINE]))
            elif losses == 201:
                print("LOSS ... more than 200 lines; further lines not printed")

    print("sop-zero-loss: base=%s scopes=%s files_checked=%d after_files=%d "
          "start_lines=%d excepted=%d losses=%d"
          % (git(root, "rev-parse", "--short", args.base).stdout.strip(),
             ",".join(SCOPES), len(paths), after_files, start_lines, excepted, losses))
    if losses:
        print("RESULT FAIL")
        return 1
    print("RESULT PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
