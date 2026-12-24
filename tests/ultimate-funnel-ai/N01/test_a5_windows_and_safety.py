"""Windows command file, key safety, owned-path hygiene and the README map."""
from __future__ import annotations

import shutil
import unittest

import n01_support as support


class WindowsCommandFile(unittest.TestCase):
    def setUp(self):
        self.tmp, self.home = support.scratch_home()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.fake_bash = self.tmp / "Git" / "bin" / "bash.exe"
        self.fake_bash.parent.mkdir(parents=True)
        self.fake_bash.write_text("stub bash\n", encoding="utf-8")
        self.target = (self.home / "AppData" / "Local" / "BlackCEO" / "999" / "bin"
                       / "caf.cmd")

    def test_windows_command_file_written_and_idempotent(self):
        extra = {"CLAUDE_CODE_GIT_BASH_PATH": str(self.fake_bash)}

        result = support.run_helper(["--platform", "windows"], self.home, extra_env=extra)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("INSTALLED " + str(self.target), result.stdout)
        self.assertTrue(self.target.is_file())
        data = self.target.read_bytes()
        self.assertTrue(data.startswith(b"@echo off\r\n"), data)
        self.assertIn(b"\r\n", data)
        text = data.decode("utf-8")
        self.assertIn(str(self.fake_bash), text)
        self.assertIn(str(support.SKILL44_CAF), text)
        self.assertIn("%*", text)
        self.assertNotIn("openclaw", text.lower())
        self.assertFalse((self.home / ".local" / "bin" / "caf").exists(),
                         "no POSIX command was written for Windows")

        before = support.snapshot(self.home)
        again = support.run_helper(["--platform", "windows"], self.home, extra_env=extra)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("LEFT ALONE", again.stdout)
        self.assertEqual(before, support.snapshot(self.home))

    def test_windows_check_mode_names_the_command_file_and_writes_nothing(self):
        extra = {"CLAUDE_CODE_GIT_BASH_PATH": str(self.fake_bash)}
        result = support.run_helper(["--platform", "windows", "--check"], self.home,
                                    extra_env=extra)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("WOULD WRITE " + str(self.target), result.stdout)
        self.assertIn("nothing written", result.stdout)
        self.assertEqual(support.snapshot(self.home), {})

    def test_windows_says_plainly_when_git_bash_is_missing(self):
        empty_bin = self.tmp / "empty-bin"
        empty_bin.mkdir()
        result = support.run_helper(["--platform", "windows"], self.home,
                                    path_dirs=[str(empty_bin)])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("COULD NOT", result.stdout)
        self.assertIn("Git Bash", result.stdout)
        self.assertIn("no caf.cmd was written", result.stdout)
        self.assertFalse(self.target.exists(), "a caf.cmd was written without Git Bash")
        self.assertEqual(support.snapshot(self.home), {})

    def test_windows_uses_localappdata_when_set(self):
        localapp = self.tmp / "localapp"
        extra = {"CLAUDE_CODE_GIT_BASH_PATH": str(self.fake_bash),
                 "LOCALAPPDATA": str(localapp)}
        result = support.run_helper(["--platform", "windows"], self.home, extra_env=extra)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        target = localapp / "BlackCEO" / "999" / "bin" / "caf.cmd"
        self.assertTrue(target.is_file())
        self.assertIn(str(target), result.stdout)


class KeySafetyAndHygiene(unittest.TestCase):
    def setUp(self):
        self.tmp, self.home = support.scratch_home()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)

    def test_helper_never_reads_or_prints_a_key(self):
        sentinel = "n01-placeholder-env-value"
        secret_file = self.tmp / "install_secrets.env"
        secret_file.write_text("GOHIGHLEVEL_API_KEY=" + sentinel + "\n", encoding="utf-8")
        extra = {
            "GOHIGHLEVEL_API_KEY": sentinel,
            "CAF_API_KEY": sentinel,
            "GOHIGHLEVEL_LOCATION_ID": sentinel,
            "GOHIGHLEVEL_APPROVAL_TOKEN": sentinel,
            "GHL_API_KEY": sentinel,
            "SECRETS_ENV": str(secret_file),
        }

        result = support.run_helper([], self.home, extra_env=extra)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        shim = (self.home / ".local" / "bin" / "caf").read_text(encoding="utf-8")
        for text in (result.stdout, result.stderr, shim):
            self.assertNotIn(sentinel, text, "an environment value reached output or the shim")

        checked = support.run_helper(["--check"], self.home, extra_env=extra)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertNotIn(sentinel, checked.stdout + checked.stderr)

        source = support.HELPER.read_text(encoding="utf-8")
        for token in ("GOHIGHLEVEL", "CAF_API_KEY", "CAF_LOCATION", "SECRETS_ENV", "GHL_"):
            self.assertNotIn(token, source, "the helper must never read a key: " + token)

    def test_owned_sources_carry_no_operator_path_or_client_name(self):
        # Built from pieces so this test's own source carries no operator path.
        forbidden_paths = ("/" + "Users" + "/", "/" + "Volumes" + "/", "mac mini " + "m4")
        for path, text in support.read_owned_texts():
            for forbidden in forbidden_paths:
                self.assertNotIn(forbidden, text, "%s carries an operator path" % path.name)

    def test_readme_maps_rows_to_source_tests_and_failure_paths(self):
        readme = support.CAF_README.read_text(encoding="utf-8")
        for row in ("N01-A1", "N01-A2", "N01-A3", "N01-A4"):
            self.assertIn(row, readme)
        self.assertIn("installer-registration/caf/install_caf.py", readme)
        self.assertIn("tests/ultimate-funnel-ai/N01", readme)
        self.assertIn("--check", readme)
        self.assertIn("--replace-broken", readme)
        self.assertIn("Exit codes", readme, "the failure path and its exit codes are named")
        self.assertIn("BROKEN", readme)
        self.assertIn("COULD NOT", readme.upper())


if __name__ == "__main__":
    unittest.main(verbosity=2)
