"""N03: scheduled checks on the person's yes, for claude-nine by itself.

Nothing runs on a clock without a current N02 yes that names the times. `ask` writes that one exact
question; `register` registers one job with the machine's own scheduler (a launch agent on a Mac, a
systemd user timer on a Linux server) only on a current yes; `report` says where it stands, or that
"checks run when you ask"; `remove` takes away exactly what was registered; `take_back` takes the
person's yes back and removes the job. `run_once` is the scheduled run: F50's tick, no model, under
the one-writer lease, with its time recorded and a missed window caught up once.
"""
from __future__ import annotations

from schedule.core import ask, register, remove, report, take_back
from schedule.runner import LocalLeases, run_once

__all__ = [
    "ask", "register", "remove", "report", "take_back",
    "LocalLeases", "run_once",
]
