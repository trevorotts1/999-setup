#!/usr/bin/env python3
"""An installed 999 layout knows its own account, so the Skill 49 stub approval binds to it.

approval_record.box_account() reads the box's account from shared-utils/ghl_creds.py beside the
installed shared-utils tree. 999 ships that helper through installer-registration/helpers/
shared-utils/ghl_creds.py, and `installer-registration/helper-deps.py install` copies it into
<config root>/skills/shared-utils/. This test builds that installed layout in a temp dir and drives
the real path (.claude/skills/signature-funnel/scripts/stub_approval.py -> approval_record.verify
with test_only=False) against the loopback FakeCommandCenter, with made-up fixture values only:

  - account set (GHL_LOCATION_ID=fixtureAccount01) and a matching stub_render approval -> accepted;
  - no account on the box -> refused APPROVAL-SCOPE (box_account() is "");
  - an approval minted for another account -> refused APPROVAL-SCOPE.

Run: python3 -I -B tests/test_install_box_account_999.py
"""
import contextlib
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OTHER = "anotherAccount02"
LEDGER = {"funnel_size": 3}


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@contextlib.contextmanager
def box_env(tmp, cc, location="default"):
    """A made-up box: fresh HOME (no real env stores), the fake Command Center's env.

    location="default" keeps the fake's GHL_LOCATION_ID; None removes it; a string sets it.
    """
    saved = dict(os.environ)
    try:
        for k in list(os.environ):
            if "LOCATION" in k.upper() or k.startswith(("MC_", "GHL_")) or k == "COMPANY_SLUG":
                os.environ.pop(k, None)
        os.environ["HOME"] = str(tmp / "home")
        os.environ.update(cc.env())
        if location != "default":
            if location is None:
                os.environ.pop("GHL_LOCATION_ID", None)
            else:
                os.environ["GHL_LOCATION_ID"] = location
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


class InstalledBoxAccount(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        root = cls.tmp / "config-root"
        done = subprocess.run(
            [sys.executable, "-I", "-B", str(ROOT / "installer-registration" / "helper-deps.py"),
             "install", "--root", str(root), "--backup-dir", str(cls.tmp / "backups")],
            capture_output=True, text=True)
        if done.returncode != 0:
            raise AssertionError("helper-deps.py install failed:\n" + done.stdout + done.stderr)
        skills = root / "skills"
        shutil.copytree(ROOT / ".claude" / "skills" / "signature-funnel", skills / "signature-funnel",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        cls.skills = skills
        cls.approval = load("ar_installed", skills / "shared-utils" / "signature_launch_contract" / "approval_record.py")
        cls.stub = load("stub_installed", skills / "signature-funnel" / "scripts" / "stub_approval.py")
        cls.fake = load("fake_cc_installed", skills / "signature-funnel" / "tests" / "fake_command_center.py")
        cls.ledger = cls.tmp / "copy_ledger.json"
        cls.ledger.write_text(json.dumps(LEDGER), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def mint(self, cc, location):
        plan_hash = hashlib.sha256(self.ledger.read_bytes()).hexdigest()
        return cc.mint("stub_render", plan_hash, location=location)

    def test_installed_layout_carries_the_helper(self):
        self.assertTrue((self.skills / "shared-utils" / "ghl_creds.py").is_file())
        self.assertEqual(self.stub._APPROVAL_RECORD,
                         (self.skills / "shared-utils" / "signature_launch_contract" / "approval_record.py").resolve())

    def test_box_account_reads_the_installed_helper(self):
        with self.fake.FakeCommandCenter() as cc:
            with box_env(self.tmp, cc):
                self.assertEqual(self.approval.box_account(), self.fake.ACCOUNT)
            with box_env(self.tmp, cc, location=None):
                self.assertEqual(self.approval.box_account(), "")

    def test_matching_account_approval_is_accepted(self):
        with self.fake.FakeCommandCenter() as cc:
            approval_id = self.mint(cc, self.fake.ACCOUNT)
            with box_env(self.tmp, cc):
                out = self.stub.verify_for_ledger(approval_id, self.ledger)
            self.assertTrue(out["verified"])
            self.assertEqual(out["approval_id"], approval_id)

    def test_no_account_is_refused_with_approval_scope(self):
        with self.fake.FakeCommandCenter() as cc:
            approval_id = self.mint(cc, self.fake.ACCOUNT)
            with box_env(self.tmp, cc, location=None):
                self.assertEqual(self.approval.box_account(), "")
                with self.assertRaises(self.stub.StubApprovalRefused) as raised:
                    self.stub.verify_for_ledger(approval_id, self.ledger)
            self.assertIn("APPROVAL-SCOPE", str(raised.exception))

    def test_another_account_is_refused_with_approval_scope(self):
        with self.fake.FakeCommandCenter() as cc:
            approval_id = self.mint(cc, self.fake.ACCOUNT)
            with box_env(self.tmp, cc, location=OTHER):
                with self.assertRaises(self.stub.StubApprovalRefused) as raised:
                    self.stub.verify_for_ledger(approval_id, self.ledger)
            self.assertIn("APPROVAL-SCOPE", str(raised.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
