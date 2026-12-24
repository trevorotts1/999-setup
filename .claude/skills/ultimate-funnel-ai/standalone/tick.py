#!/usr/bin/env python3
"""One run of what is due, with no model: F50's tick over this machine's own engine.

    python3 standalone/tick.py --client CLIENT_ID

N03's scheduled wake starts it, and so may the person. The exit codes are F50's: 0 done, 1 a tick failed,
2 nothing could be run.
"""
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path[0] = str(Path(__file__).resolve().parent.parent)

from standalone.wiring import compose  # noqa: E402
from ufa.operations.scheduler import tick  # noqa: E402

if __name__ == "__main__":
    sys.exit(tick.main(scheduler=compose().scheduler))
