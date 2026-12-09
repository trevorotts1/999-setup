#!/usr/bin/env python3
"""post_merge_hygiene sweep in a throwaway HOME: only clean, merged, idle clones go; unpushed/dirty work never does."""
import os, shutil, subprocess, sys, tempfile, time, unittest
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "hygiene", "post_merge_hygiene.py")


def wr(path, text):
    with open(path, "w") as f:
        f.write(text)


def sh(cmd, cwd=None, env=None):
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, env=env)


class Hygiene(unittest.TestCase):
    def setUp(self):
        self.h = os.path.realpath(tempfile.mkdtemp(prefix="hy-"))
        self.env = dict(os.environ, HOME=self.h, USERPROFILE=self.h, HOOK_SKILL_TMP_ROOTS=os.path.join(self.h, "no-tmp"), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        self.origin = os.path.join(self.h, "origin.git")
        seed = os.path.join(self.h, "seed")
        sh(["git", "init", "-q", "-b", "main", seed], env=self.env)
        wr(os.path.join(seed, "a.txt"), "a")
        sh(["git", "add", "."], seed, self.env); sh(["git", "commit", "-q", "-m", "init"], seed, self.env)
        sh(["git", "clone", "-q", "--bare", seed, self.origin], env=self.env)
        self.root = os.path.join(self.h, "lanes")
        os.makedirs(self.root)
        for n in ("merged", "unpushed", "dirty", "branchwork"):
            sh(["git", "clone", "-q", self.origin, os.path.join(self.root, n)], env=self.env)
        c = os.path.join(self.root, "unpushed")
        wr(os.path.join(c, "b.txt"), "b")
        sh(["git", "add", "."], c, self.env); sh(["git", "commit", "-q", "-m", "local only"], c, self.env)
        open(os.path.join(self.root, "dirty", "a.txt"), "w").write("changed")
        w = os.path.join(self.root, "branchwork")
        sh(["git", "checkout", "-q", "-b", "wip"], w, self.env)
        wr(os.path.join(w, "c.txt"), "c")
        sh(["git", "add", "."], w, self.env); sh(["git", "commit", "-q", "-m", "wip only"], w, self.env)
        sh(["git", "checkout", "-q", "main"], w, self.env)
        old = time.time() - 7200
        for d, _, files in os.walk(self.root):
            if os.sep + ".git" in d + os.sep:
                continue
            for f in files:
                os.utime(os.path.join(d, f), (old, old))

    def tearDown(self):
        shutil.rmtree(self.h, ignore_errors=True)

    def sweep(self, *a):
        # --min-age 0: the sweep needs no GitHub because the clone is contained in origin/main
        return subprocess.run([sys.executable, SCRIPT, "sweep", "--root", self.root, "--min-age", "0", *a], env=self.env, capture_output=True, text=True)

    def test_dry_run_deletes_nothing(self):
        p = self.sweep("--dry-run")
        self.assertIn("WOULD-DELETE clone", p.stdout)
        for n in ("merged", "unpushed", "dirty", "branchwork"):
            self.assertTrue(os.path.isdir(os.path.join(self.root, n)), n)

    def test_only_the_clean_merged_clone_is_deleted(self):
        p = self.sweep()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root, "merged")), p.stdout)
        self.assertTrue(os.path.isdir(os.path.join(self.root, "unpushed")), "unpushed work must survive")
        self.assertTrue(os.path.isdir(os.path.join(self.root, "dirty")), "uncommitted work must survive")
        self.assertTrue(os.path.isdir(os.path.join(self.root, "branchwork")), "unpushed branch must survive")
        self.assertIn("merge unproven", p.stdout)
        self.assertIn("unpushed commits on local branch wip", p.stdout)
        self.assertIn("uncommitted changes", p.stdout)
        with open(os.path.join(self.h, ".claude", "hooks", "hygiene", "hygiene.log")) as f:
            self.assertIn("DELETED clone", f.read())

    def test_test_run_folder_is_swept_after_test_end(self):
        run = subprocess.run([sys.executable, SCRIPT, "test-start", "t1"], env=self.env, capture_output=True, text=True).stdout.strip().splitlines()[-1]
        self.assertTrue(os.path.isdir(run))
        subprocess.run([sys.executable, SCRIPT, "test-end", "t1"], env=self.env, capture_output=True, text=True)
        self.sweep()
        self.assertFalse(os.path.exists(run))

    def build_area(self):
        """A temp 'build area' laid out like the real drive: <area>/lanes/<unit>/repo, with a project-storage helper
        in the fake HOME that answers <area>/batch-merger (the engine's storage sits beside the project folders)."""
        area = os.path.join(self.h, "drive", "git trees and automations")
        os.makedirs(os.path.join(area, "lanes"))
        sh(["git", "clone", "-q", self.origin, os.path.join(area, "lanes", "unit1", "repo")], env=self.env)
        sm = os.path.join(self.h, ".claude", "tools")
        os.makedirs(sm)
        wr(os.path.join(sm, "project-storage.sh"), "#!/bin/bash\necho \"" + area + "/batch-merger\"\n")
        os.chmod(os.path.join(sm, "project-storage.sh"), 0o755)
        old = time.time() - 7200
        for d, _, files in os.walk(area):
            if os.sep + ".git" in d + os.sep:
                continue
            for f in files:
                os.utime(os.path.join(d, f), (old, old))
        return area

    def test_build_area_lane_is_a_sweep_root(self):
        """R22: the folder that holds the batch merger's storage is scanned, so a unit's own lane trees are reachable.
        Without it the sweep only looked at ~/lanes and scratchpads and reported 'freed 0 MB' every time."""
        area = self.build_area()
        env = dict(self.env, BM_STORAGE="")
        p = subprocess.run([sys.executable, SCRIPT, "sweep", "--dry-run"], env=env, capture_output=True, text=True)
        found = any(area in line and "unit1" in line for line in p.stdout.splitlines())
        self.assertTrue(found, "the build area's lane tree was not discovered:\n" + p.stdout[-2000:])
        self.assertTrue(os.path.isdir(os.path.join(area, "lanes", "unit1", "repo")), "--dry-run must delete nothing")

    def test_merged_lane_in_the_build_area_is_deleted(self):
        """R22 end to end: a merged, clean, idle lane tree under the build area is actually removed and the freed size is reported."""
        area = self.build_area()
        lane = os.path.join(area, "lanes", "unit1", "repo")
        env = dict(self.env, BM_STORAGE="")
        p = subprocess.run([sys.executable, SCRIPT, "sweep", "--min-age", "0"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(os.path.exists(lane), "merged lane tree under the build area survived:\n" + p.stdout[-2000:])
        self.assertIn("DELETED clone " + lane, p.stdout)
        self.assertTrue(os.path.isdir(area), "the build area itself is never removed")

    def test_build_roots_env_override(self):
        """HOOK_SKILL_BUILD_ROOTS (tests, and any box whose storage is not the merger's) is honoured; a missing path is dropped."""
        area = self.build_area()
        env = dict(self.env, BM_STORAGE="", HOOK_SKILL_BUILD_ROOTS=area + os.pathsep + os.path.join(self.h, "nope"))
        p = subprocess.run([sys.executable, SCRIPT, "sweep", "--dry-run"], env=env, capture_output=True, text=True)
        self.assertTrue(any(area in line and "unit1" in line for line in p.stdout.splitlines()), p.stdout[-2000:])
        self.assertNotIn(os.path.join(self.h, "nope"), p.stdout)

    def test_hook_ignores_garbage_and_exits_zero(self):
        p = subprocess.run([sys.executable, SCRIPT], input="not json", env=self.env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)


if __name__ == "__main__":
    unittest.main()
