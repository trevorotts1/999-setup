"""INT1FU7-A1/A6: setup-macos.sh holds the standalone-pack step after the bundled skills
are copied and before the end, runs pack.py install from the skills folder it was just
handed (never a fixed path), and still parses with bash -n."""
from __future__ import annotations

import subprocess
import unittest

import int1fu7_support as S


class MacWiring(unittest.TestCase):
    def setUp(self):
        self.text = S.MAC.read_text(encoding="utf-8")

    def test_a1_the_step_sits_after_the_skill_copy_and_before_the_report(self):
        copy = self.text.index('link_skills_into_root "$CLAUDE_SKILLS_ROOT"')
        call = self.text.index('install_standalone_pack "$CLAUDE_SKILLS_ROOT/skills"')
        report = self.text.index("999 SETUP: COMPLETE")
        main_call = self.text.rindex('main "$@"')
        self.assertLess(copy, call, "the step runs after the bundled skills are copied")
        self.assertLess(call, report, "the step runs before the completion report")
        self.assertLess(report, main_call)
        self.assertIn("Standalone ultimate-funnel-ai pack (caf): $STANDALONE_PACK_STATUS", self.text)
        self.assertIn('CLAUDE_SKILLS_ROOT="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"', self.text)

    def test_a1_the_step_runs_python3_pack_py_install_from_the_folder_it_is_given(self):
        body = S.function_text(S.MAC, "install_standalone_pack")
        self.assertIsNotNone(body, "setup-macos.sh defines install_standalone_pack()")
        self.assertIn('local pack="$skills/ultimate-funnel-ai/standalone/pack.py"', body)
        self.assertIn('python3 -I -B "$pack" install', body)
        self.assertIn('if [ ! -f "$pack" ]; then', body)
        self.assertIn('STANDALONE_PACK_STATUS="SKIPPED - ', body)
        self.assertIn('fail "the standalone ultimate-funnel-ai pack was not installed', body)
        self.assertIn('"$rc" -ne 0', body)
        self.assertIn('"$rc" -ne 3', body)
        self.assertNotIn(".claude/skills/ultimate-funnel-ai/standalone/pack.py", self.text,
                         "no fixed path: the step uses the folder it was handed")

    def test_a6_setup_macos_parses_with_bash_n(self):
        parsed = subprocess.run(["bash", "-n", str(S.MAC)], capture_output=True, text=True, timeout=60)
        self.assertEqual(0, parsed.returncode, parsed.stderr)

    def test_a6_the_extracted_functions_parse_with_bash_n(self):
        text = S.mac_wrapper_text()
        parsed = subprocess.run(["bash", "-n"], input=text, capture_output=True, text=True, timeout=60)
        self.assertEqual(0, parsed.returncode, parsed.stderr)
        self.assertIn("install_standalone_pack() {", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
