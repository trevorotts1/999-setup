"""N01-A4: the adapter contract's paragraph says the install provides caf,
keeps the fall-back for a machine where it could not be made, and no other
paragraph of that file is changed.
"""
from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

import n01_support as support

# sha256 of ADAPTER.md with ONLY the "The caf CLI prerequisite" paragraph body
# replaced by <CAF PARAGRAPH>. Taken from the base commit; equal today means no
# other paragraph of the file changed.
OTHER_PARAGRAPHS_SHA256 = "5d0b74ab6c04aff396626b8d5af9e1cb78e7751e619c6e49db1d350c086021c4"


def caf_paragraph_parts(text):
    start = text.index("## The caf CLI prerequisite")
    body_start = text.index("\n\n", start) + 2
    end = text.index("\n## ", body_start)
    return text[:body_start], text[body_start:end], text[end:]


class AdapterContract(unittest.TestCase):
    def setUp(self):
        self.text = Path(support.ADAPTER).read_text(encoding="utf-8")
        self.head, self.body, self.tail = caf_paragraph_parts(self.text)

    def test_a4_paragraph_says_the_install_provides_caf_and_keeps_the_fallback(self):
        body = self.body
        flat = " ".join(body.split())
        self.assertIn("The 999 installer provides it", flat)
        self.assertIn("installer-registration/caf/install_caf.py", flat)
        self.assertIn("999's own copy of Skill 44", flat)
        self.assertIn("and at nothing in an OpenClaw folder", flat)
        self.assertIn("could not be made", flat)
        self.assertIn("falls back to the Tier 4 agent-browser backstop", flat)
        self.assertIn("receipts", flat)
        self.assertIn("rail used", flat)
        self.assertNotIn("declared here as an external prerequisite", flat)
        self.assertNotIn("does NOT provision caf", flat)
        self.assertTrue(body.strip().endswith("onto this pack's rails."))

    def test_a4_no_other_paragraph_of_the_adapter_file_changed(self):
        rest = self.head + "<CAF PARAGRAPH>" + self.tail
        digest = hashlib.sha256(rest.encode("utf-8")).hexdigest()
        self.assertEqual(digest, OTHER_PARAGRAPHS_SHA256,
                         "only the caf CLI prerequisite paragraph may differ from the base file")
        self.assertIn("## The caf CLI prerequisite (declared, Amendment 4)\n\n", self.head,
                      "the paragraph still sits under its unchanged heading")
        self.assertNotIn("## ", self.body, "the caf paragraph does not swallow another heading")
        self.assertIn("## Seam status and the live-write gate", self.tail)


if __name__ == "__main__":
    unittest.main(verbosity=2)
