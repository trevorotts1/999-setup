"""999 only (tests/test_ds_u41.py names it): where the tests of the engine run.

They run the engine on a clean install, with the KIE skills and shared-utils beside this skill, each file
in a process of its own. An install has those skills there and nothing here changes. A checkout of the 999
repository keeps some of them in installer-registration/helpers instead: there these files are left out,
also of a run over the whole scripts/ folder, and the last lines of the run say so.
"""
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[3]
AWAY = [name for name in ("66-kie-image", "67-kie-video", "68-kie-audio", "74-kie-live-adapter", "shared-utils")
        if not (SKILLS / name).is_dir()]
collect_ignore_glob = ["test_*.py"] if AWAY else []


def pytest_terminal_summary(terminalreporter):
    if AWAY:
        terminalreporter.write_line("NOT RUN: scripts/ds_tests needs %s beside this skill, as an install "
                                    "has them" % ", ".join(AWAY))
