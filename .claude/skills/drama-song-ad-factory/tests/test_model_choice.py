"""Skill 75 must never pin a model and must state that the user's choice wins."""
import os as _s75o, sys as _s75s; _s75s.path.insert(0, _s75o.path.join(_s75o.path.dirname(_s75o.path.abspath(__file__)), "..", "scripts", "core", "isolation_guard")); import s75_isolation as _s75i; _s75i.arm_process(); _s75s.path.pop(0)  # noqa: E402,F401  (Skill 75 test isolation: one shared entry)
import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
PIN = re.compile(r"fable|opus-chain|sonnet-chain|haiku-chain|ANTHROPIC_DEFAULT_\w+_MODEL", re.I)


class ModelChoice(unittest.TestCase):
    def test_skill_md_states_user_choice_wins(self):
        t = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("the user's choice wins", t)
        self.assertIn("never silently swap", t.lower().replace("silently swap in", "silently swap"))
        self.assertIn("fail silently", t)

    def test_no_model_pin_in_skill_docs(self):
        for f in [SKILL / "SKILL.md", *SKILL.glob("adapters/*/README.md"), *SKILL.glob("references/*.md")]:
            self.assertIsNone(PIN.search(f.read_text(encoding="utf-8")), str(f))


if __name__ == "__main__":
    unittest.main()
