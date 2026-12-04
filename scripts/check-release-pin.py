#!/usr/bin/env python3
"""check-release-pin.py — verify CONTROL/release-pin.json names the tested set.

CHG-0127 / RISK-0011 (Trevor SUP-1796396048): the tested version set must be
pinned and must not drift from the registry or the generated digests.

The pin is a claim. This check fails closed when the claim is not the tree:

  * schema is exactly blackceo.n999.release-pin/1
  * tested_commit is a full 40-hex commit
  * skill_count equals the number of entries
  * the pin's skills are exactly CONTROL/bundled-skills.txt, in registry order
  * every pinned version and digest equals CONTROL/bundle-digests.json

It does not recompute tree digests (bundle_adapter.py --write-digests owns that)
and it does not tag, publish or install anything.

Usage:
  python3 scripts/check-release-pin.py --check
Exit: 0 match, 1 drift, 2 environment.
"""
import argparse
import json
import os
import re
import sys

SCHEMA = "blackceo.n999.release-pin/1"
HEX40 = re.compile(r"^[0-9a-f]{40}$")


def fail(msg):
    print("FAIL: %s" % msg, file=sys.stderr)
    return 1


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    ap = argparse.ArgumentParser(description="verify CONTROL/release-pin.json")
    ap.add_argument("--check", action="store_true", help="verify and exit 0/1")
    ap.add_argument("--root", default=root)
    args = ap.parse_args(argv)

    base = os.path.abspath(args.root)
    pin_path = os.path.join(base, "CONTROL", "release-pin.json")
    reg_path = os.path.join(base, "CONTROL", "bundled-skills.txt")
    dig_path = os.path.join(base, "CONTROL", "bundle-digests.json")
    for p in (pin_path, reg_path, dig_path):
        if not os.path.isfile(p):
            print("CANNOT RESOLVE: %s" % p, file=sys.stderr)
            return 2

    try:
        pin = json.load(open(pin_path, encoding="utf-8"))
        dig = json.load(open(dig_path, encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print("CANNOT RESOLVE: %s" % exc, file=sys.stderr)
        return 2

    if pin.get("schema") != SCHEMA:
        return fail("schema %r != %r" % (pin.get("schema"), SCHEMA))
    commit = pin.get("tested_commit")
    if not isinstance(commit, str) or not HEX40.match(commit):
        return fail("tested_commit is not a full 40-hex commit: %r" % (commit,))

    names = [
        line.strip()
        for line in open(reg_path, encoding="utf-8")
        if line.strip() and not line.strip().startswith("#")
    ]
    skills = pin.get("skills")
    if not isinstance(skills, dict):
        return fail("skills is not an object")
    if pin.get("skill_count") != len(skills):
        return fail("skill_count %r != %d entries" % (pin.get("skill_count"), len(skills)))
    if list(skills.keys()) != names:
        return fail(
            "pin skills are not the registry in order; missing=%r extra=%r"
            % ([n for n in names if n not in skills],
               [n for n in skills if n not in names])
        )

    generated = dig.get("skills", {})
    for name in names:
        row = skills.get(name) or {}
        src = generated.get(name) or {}
        if row.get("version") != src.get("version"):
            return fail("%s version %r != bundle-digests %r"
                        % (name, row.get("version"), src.get("version")))
        if row.get("digest") != "sha256:" + str(src.get("digest")):
            return fail("%s digest %r != bundle-digests sha256:%s"
                        % (name, row.get("digest"), src.get("digest")))

    print("PASS — release pin names %d skills at %s; versions and digests match bundle-digests.json"
          % (len(names), commit))
    return 0


if __name__ == "__main__":
    sys.exit(main())
