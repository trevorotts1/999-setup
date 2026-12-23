"""Shared helpers for the F122 offline tests (standard library only)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILL_PARENT = ROOT / ".claude" / "skills" / "ultimate-funnel-ai"
STUDIO_DIR = SKILL_PARENT / "studio"
F56_DIR = ROOT / "tests" / "ultimate-funnel-ai" / "F56"
TEST_DIR = Path(__file__).resolve().parent

for entry in (str(SKILL_PARENT), str(TEST_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from studio import APP_OFF_SENTENCE, StudioRefusal, StudioSession  # noqa: E402
from studio.door import ConnectionLost, ServiceUnavailable  # noqa: E402
from standin_forwarder import StandInForwarder  # noqa: E402

URL_ENV = "UFA_COMMAND_CENTER_URL"
TOKEN_ENV = "MC_API_TOKEN"


def session_for(forwarder: StandInForwarder, **overrides) -> StudioSession:
    env = {URL_ENV: forwarder.url, TOKEN_ENV: forwarder.token}
    env.update(overrides.pop("environ", {}))
    return StudioSession(environ=env, transport=forwarder.transport, **overrides)
