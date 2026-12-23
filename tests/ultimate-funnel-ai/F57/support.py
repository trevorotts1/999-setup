"""Shared helpers for the F57 tests (standard library only).

Every folder used here is a temporary scratch folder. Nothing reads a real home folder, a credential,
a provider or a browser. Names are the made-up ones the frozen examples use.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILL = ROOT / ".claude" / "skills" / "ultimate-funnel-ai"
STANDALONE = SKILL / "standalone"
ENGINE = STANDALONE / "engine" / "86-ultimate-funnel-ai"
SKILL6 = ROOT / ".claude" / "skills" / "ghl-install-pages"
SKILL48 = ROOT / ".claude" / "skills" / "48-facebook-ad-generator"
for entry in (str(SKILL), str(SKILL6 / "tools")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from standalone.nine_host import ClaudeNineHost  # noqa: E402  (puts the bundled engine on the path)
from standalone.wiring import compose  # noqa: E402
from ufa.core.contracts import records  # noqa: E402
from owner import local  # noqa: E402

CLIENT, WORKSPACE, LOCATION, RUN = "client-a", "workspace-a", "location-a", "run-a"
T0 = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
SENTINEL = "sentinel-VALUE-7431-never-printed"


class Clock:
    def __init__(self, moment=T0):
        self.moment = moment

    def __call__(self):
        return self.moment

    def advance(self, **more):
        self.moment += timedelta(**more)
        return self.moment


def scratch(prefix="f57-"):
    return Path(tempfile.mkdtemp(prefix=prefix, dir=os.environ.get("TMPDIR") or tempfile.gettempdir()))


def clean_env(home, extra=None, drop=("CLAUDE_CONFIG_DIR", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "DISPLAY", "SECRETS_ENV")):
    env = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT") if name in os.environ}
    env.update({"HOME": str(home), "LANG": "C", "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": os.environ.get("TMPDIR", tempfile.gettempdir())})
    env.update(extra or {})
    return env


def settings(**more):
    base = {"UFA_MODEL_ROLES": json.dumps({"writer": "writer-model", "reviewer": "reviewer-model"}),
            "SECRETS_ENV": "", "UFA_OWNER_DATA_DIR": "", "UFA_OWNER_MODE": "", "UFA_PAIRED": ""}
    base.update(more)
    return base


def engine(data_dir, *, clock=None, host_settings=None, **host_more):
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    clock = clock or Clock()
    host = ClaudeNineHost(data_dir, settings=settings() if host_settings is None else host_settings, **host_more)
    return compose(data_dir, host=host, now=clock)


def binding(client_id=CLIENT, **over):
    row = records.new("binding", client_id=client_id, workspace_id=WORKSPACE, location_id=LOCATION,
                      binding_id="binding-a", revision=1, location_name="Example Company", brand_id="brand-a",
                      ad_workspace_id=None, ad_account_id=None, channel=None, domain="www.example.com", page_id=None,
                      dataset_id=None, permitted_operations=["page.install"], identity_ref="sign-in-1",
                      last_confirmed_at="2026-12-22T14:30:00Z", timezone="America/New_York", currency="USD")
    row.update(over)
    return row


def campaign(client_id=CLIENT, run_id=RUN, **over):
    row = records.new("campaign", client_id=client_id, workspace_id=WORKSPACE, location_id=LOCATION, run_id=run_id,
                      revision=1, offer_revision=1, build_state="draft", provider_delivery_state="absent",
                      experiment_state="none", working_mode="do_it_for_me", offer_name="Evening class", goal="Registrations")
    row.update(over)
    return row


def seed(eng, *, client_id=CLIENT, run_id=RUN, with_binding=True):
    if with_binding:
        eng.store.put("binding", binding(client_id=client_id))
    eng.store.put("campaign", campaign(client_id=client_id, run_id=run_id))


def publish_request(**over):
    request = {"kind": "publish", "action": "page.publish", "object": {"kind": "page", "id": "run-a:solo:A", "revision": 1},
               "plan": "Publish the page for solo owners.", "audience": "Solo owners who clicked the ad",
               "amount": None, "expires_at": "2030-01-01T00:00:00Z", "undo": "The page goes back to a draft."}
    request.update(over)
    return request


def ask_command(request=None, *, action="approval.ask", client_id=CLIENT, run_id=RUN):
    return records.new("command", client_id=client_id, workspace_id=WORKSPACE, location_id=LOCATION, run_id=run_id,
                       command_id="command-ask-1", request_key="req-ask-1", source_channel="chat",
                       principal={"kind": "agent", "id": "claude-nine"}, binding_id="binding-a", action=action,
                       target={"kind": "page", "id": "run-a:solo:A"}, expected_revision=1,
                       inputs={"request": request or publish_request()}, approval_refs=[])


def runtime_sources():
    """Every Python file the cross-client tests scan: the pack's own and Skill 48's, never tests or fixtures."""
    files = sorted(STANDALONE.glob("*.py")) + sorted((SKILL / "owner").glob("*.py")) + sorted((SKILL / "schedule").glob("*.py"))
    files += [path for path in sorted(SKILL48.rglob("*")) if path.is_file() and path.suffix in (".py", ".sh", "") and "tests" not in path.parts]
    frozen = {"contract_tests.py", "stand_ins.py"}  # F01's own contract tests name the host type "openclaw"
    files += sorted(p for p in ENGINE.rglob("*") if p.is_file() and p.suffix == ".py" and "tests" not in p.parts and p.name not in frozen)
    return [path for path in files if path.is_file()]
