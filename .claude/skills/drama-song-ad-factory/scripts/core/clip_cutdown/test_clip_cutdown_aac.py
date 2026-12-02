"""FU-AAC-FINAL-MUX: clip cutdowns are AAC 48 kHz + faststart."""
import os as _s75o, sys as _s75s; _s75s.path.insert(0, _s75o.path.join(_s75o.path.dirname(_s75o.path.abspath(__file__)), "..", "isolation_guard")); import s75_isolation as _s75i; _s75i.arm_process(); _s75s.path.pop(0)  # noqa: E402,F401  (Skill 75 test isolation: one shared entry)
import os
import sys
import unittest

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if CORE not in sys.path:
    sys.path.insert(0, CORE)
from clip_cutdown import clip_cutdown as C  # noqa: E402


class T(unittest.TestCase):
    def test_argv(self):
        a = C.build_argv("m.mp4", {"start_s": 0, "duration_s": 10, "name": "c"}, "o")
        self.assertEqual(a[a.index("-c:a") + 1], "aac")
        self.assertEqual(a[a.index("-ar") + 1], "48000")
        self.assertEqual(a[a.index("-movflags") + 1], "+faststart")


if __name__ == "__main__":
    unittest.main()
