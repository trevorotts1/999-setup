"""INT1FU7-A2/A4/A5: setup-windows.ps1 holds the same step at the same moment, with the
Python the script already uses, and stops the same way. Checked by reading the file,
because no Windows runs here."""
from __future__ import annotations

import unittest

import int1fu7_support as S


class WindowsStepByReading(unittest.TestCase):
    def setUp(self):
        self.text = S.WIN.read_text(encoding="utf-8")
        self.body = S.ps_function_text(S.WIN, "Install-StandalonePack")

    def test_a2_the_step_runs_pack_py_install_with_the_scripts_python(self):
        self.assertIsNotNone(self.body, "setup-windows.ps1 defines Install-StandalonePack")
        self.assertIn("$pack = Join-Path $SkillsDir 'ultimate-funnel-ai\\standalone\\pack.py'", self.body)
        self.assertIn("& python -I -B $pack install", self.body)
        self.assertNotIn("python3", self.body, "uses the Python the script already uses")
        self.assertIn("if (-not (Test-Path -LiteralPath $pack))", self.body)
        self.assertIn("return 'SKIPPED'", self.body)
        self.assertIn("$packRc = $LASTEXITCODE", self.body)
        self.assertIn("($packRc -ne 0) -and ($packRc -ne 3)", self.body)
        self.assertIn('Write-Blocker "the standalone ultimate-funnel-ai pack was not installed', self.body)
        self.assertIn("$packOut -join ' '", self.body)

    def test_a2_a4_the_step_sits_after_the_skill_copy_and_before_the_end(self):
        copy = self.text.index("Link-BundledSkills $skillRoot")
        call = self.text.index("Install-StandalonePack (Join-Path $skillRoot 'skills')")
        report = self.text.index("999 SETUP: COMPLETE")
        self.assertLess(copy, call, "the step runs after the bundled skills are copied")
        self.assertLess(call, report, "the step runs before the completion report")
        self.assertLess(report, self.text.index("exit 0", report))
        self.assertIn("$standalonePackStatus = Install-StandalonePack (Join-Path $skillRoot 'skills')", self.text)
        self.assertIn("Standalone ultimate-funnel-ai pack (caf): $standalonePackStatus", self.text)
        self.assertNotIn(".claude\\skills\\ultimate-funnel-ai\\standalone\\pack.py", self.text,
                         "no fixed path: the step uses the folder it was handed")

    def test_a4_both_installers_skip_without_the_skill_folder_and_keep_exit_3_moving(self):
        mac = S.function_text(S.MAC, "install_standalone_pack")
        self.assertIsNotNone(mac, "setup-macos.sh defines install_standalone_pack()")
        self.assertIn('if [ ! -f "$pack" ]; then', mac)
        self.assertIn("return 0", mac)
        self.assertIn('"$rc" -ne 3', mac)
        self.assertIn("-not (Test-Path -LiteralPath $pack)", self.body)
        self.assertIn("return 'SKIPPED'", self.body)
        self.assertIn("-ne 3", self.body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
