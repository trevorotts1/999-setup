"""FINALN1-A4: the engine the pack carries comes from the onboarding history the sync record names.

The sync record is the onboarding row of DIST-02-PACKAGING-MANIFEST.json. The same commit in both needs nothing more.
When they differ, git has to say so: name a full onboarding checkout in OPENCLAW_ONBOARDING. Without one this fails;
it never passes by skipping.
"""
import json
import os
import shutil
import subprocess
import unittest

import support as S


def fault(engine, record, checkout):
    """Why the engine's commit is not in the history of the record's commit, or None when it is."""
    if engine == record:
        return None
    if not checkout:
        return (f"the pack's engine is {engine} and the sync record names {record}: "
                "set OPENCLAW_ONBOARDING to an onboarding checkout so git can compare them")
    asked = subprocess.run(["git", "-C", str(checkout), "merge-base", "--is-ancestor", engine, record],
                           capture_output=True, text=True)
    if asked.returncode == 0:
        return None
    if asked.returncode == 1:
        return f"the pack's engine {engine} is not an ancestor of {record}, the commit the sync record names"
    return f"git could not compare {engine} with {record} in {checkout}: {asked.stderr.strip()}"


class EngineCommit(unittest.TestCase):
    def test_a4_the_packs_engine_is_an_ancestor_of_the_synced_onboarding_commit(self):
        engine = json.loads((S.STANDALONE / "pack-manifest.json").read_text(encoding="utf-8"))["engine"]["commit"]
        sources = json.loads((S.ROOT / "DIST-02-PACKAGING-MANIFEST.json").read_text(encoding="utf-8"))["sources"]
        named = [row["commit"] for row in sources if row["repo"] == "trevorotts1/openclaw-onboarding"]
        self.assertEqual(1, len(named), "the sync record names one onboarding commit")
        for commit in (engine, named[0]):
            self.assertRegex(commit, r"^[0-9a-f]{40}$")
        self.assertIsNone(fault(engine, named[0], os.environ.get("OPENCLAW_ONBOARDING")))

    def test_a4_a_commit_that_is_not_an_ancestor_or_cannot_be_compared_is_a_fault(self):
        repo = S.scratch("f57-ancestor-")
        self.addCleanup(shutil.rmtree, repo, True)

        def git(*args):
            return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                                   "-c", "commit.gpgsign=false", *args],
                                  check=True, capture_output=True, text=True).stdout.strip()

        def commit(words):
            git("commit", "-q", "--allow-empty", "-m", words)
            return git("rev-parse", "HEAD")

        git("init", "-q")
        first, synced = commit("first"), commit("synced")
        git("checkout", "-q", "--detach", first)
        side = commit("a repair branch that was never merged")
        self.assertIsNone(fault(synced, synced, None), "the same commit needs no checkout")
        self.assertIsNone(fault(first, synced, repo))
        self.assertIn("is not an ancestor", fault(side, synced, repo))
        self.assertIn("is not an ancestor", fault(synced, first, repo), "newer than the record is a fault too")
        self.assertIn("could not compare", fault("0" * 40, synced, repo))
        self.assertIn("set OPENCLAW_ONBOARDING", fault(first, synced, None))


if __name__ == "__main__":
    unittest.main()
