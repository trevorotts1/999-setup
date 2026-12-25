"""999 only (tests/test_ds_u41.py names it): where the tests of the engine run.

They run the engine on a clean install, with the KIE skills and shared-utils beside this skill. An install
has those there and nothing here changes. A checkout of the 999 repository keeps some of them in
installer-registration/helpers instead: there every file in this folder is a skip that says so, also in a
run over the whole scripts/ folder.
"""
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[3]
AWAY = [name for name in ("66-kie-image", "67-kie-video", "68-kie-audio", "74-kie-live-adapter", "shared-utils")
        if not (SKILLS / name).is_dir()]


class NotHere(pytest.Module):
    def collect(self):
        pytest.skip("runs on an install: %s is not beside this skill" % ", ".join(AWAY),
                    allow_module_level=True)


def pytest_pycollect_makemodule(module_path, parent):
    return NotHere.from_parent(parent, path=module_path) if AWAY else None
