"""The pack's one composition on this machine: its own yes, dispatcher, account reader and tick.

`compose()` builds `ufa.campaign.composition.Engine` — the same composition OpenClaw runs — with what
claude-nine by itself brings: `ClaudeNineHost`, the person's yes (`LocalApprovals`), the dispatcher that
uses a yes up (`OneYesDispatcher`), this machine's account reader and a scheduler that keeps the weekly
report here (`ReportsKeptHere`). What this machine does not have is left out or answers that it is not
here; nothing is stubbed.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from standalone.nine_host import ClaudeNineHost
from owner import local, shapes
from owner.approvals import OwnerApprovals

from ufa.adapters.access.access import Access
from ufa.campaign.commands.dispatcher import Dispatcher
from ufa.campaign.composition import Engine
from ufa.campaign.stages.reporter import StageReporter
from ufa.core.contracts import records, tables
from ufa.core.contracts.interfaces import NotAuthorized, Refusal
from ufa.core.store import Store
from ufa.operations.scheduler.scheduler import Scheduler

# Skill 44's own write gate reads a yes only from a service this session cannot write to, and a file on this
# machine is not one. So its writes are done by hand, and the person is not asked for a yes nobody can use.
BY_HAND_LINE = ("Fields, tags and workflows are set up by hand in Convert & Flow when claude-nine works by itself: "
                "Skill 44's write gate does not take a yes typed at this terminal. Nothing was written.")
BY_HAND_NEXT = "Do this step by hand in Convert & Flow, then tell me it is done."
NEEDED_SKILLS = {6: "the page installer", 44: "Convert & Flow records", 71: "landing pages"}
NEEDED_SETTINGS = ("GOHIGHLEVEL_API_KEY", "GOHIGHLEVEL_LOCATION_ID", "GOHIGHLEVEL_ALLOWED_LOCATION_IDS")


def by_hand(action):
    row = tables.actions().get(action, {})
    return bool(row.get("approval")) and row["module"] in ("skill44", "forms")


class LocalApprovals(OwnerApprovals):
    """N02's yes behind the engine's Approvals interface: it asks and reads here, and never decides."""

    def handle(self, command):
        records.check("command", command)
        at = records.time_text(self.now())
        if command["action"] != "approval.ask":
            return records.result_for(command, "refused", "This is not something this part can do.", at,
                                      failure_code="unsupported", recovery_action="Ask for it in another way.")
        request = command["inputs"]["request"]
        if by_hand(request["action"]):
            return records.result_for(command, "refused", BY_HAND_LINE, at, failure_code="unsupported",
                                      recovery_action=BY_HAND_NEXT)
        try:
            asked = self.ask(command["client_id"], command["location_id"], command["run_id"], request)
        except (shapes.Refusal, shapes.SteppedAside) as why:
            return records.result_for(command, "refused", " ".join(str(why).split())[:300], at,
                                      failure_code=getattr(why, "code", "unavailable"),
                                      recovery_action="Correct the request and ask again.")
        return records.result_for(
            command, "done", f"This needs your yes: {request['plan']}"[:300], at,
            details={"approval_id": asked["approval_id"], "status": "pending"},
            object_refs=[{"kind": "approval", "id": asked["approval_id"]}])

    def read(self, client_id, approval_id):
        try:
            return super().read(client_id, approval_id)
        except shapes.Refusal as why:
            raise Refusal(str(why)) from None

    def copy_for_publish_gate(self, client_id, run_id, approval_id, page_ids):
        try:
            return super().copy_for_publish_gate(client_id, run_id, approval_id, page_ids)
        except (shapes.Refusal, shapes.SteppedAside) as why:
            raise NotAuthorized(str(why)) from None

    def read_for_write_gate(self, client_id, run_id, approval_id):
        raise NotAuthorized(BY_HAND_LINE)


class OneYesDispatcher(Dispatcher):
    """The engine's dispatcher, where a yes that was acted on is used up."""

    def _carry_out(self, command):
        if by_hand(command["action"]):
            return self.refuse(command, "unsupported", BY_HAND_LINE, BY_HAND_NEXT)
        result = super()._carry_out(command)
        needed = tables.actions().get(command["action"], {}).get("approval")
        if needed and result["state"] in ("done", "unknown"):  # unknown may have acted
            for approval_id in command["approval_refs"]:
                try:
                    self.modules["approvals"].consume(command["client_id"], approval_id, command=command)
                except shapes.Refusal:
                    pass  # it was no current yes, so it opened nothing
        return result


class ReportsKeptHere(Scheduler):
    """A report is for the person at this machine: it is written to a page and said, and nothing is sent."""

    def _send_when_approved(self, run, entry):
        report = self.store.get(run.client_id, "report", entry["report_id"])
        if report is None:
            return
        run.awaiting.remove(entry)
        for run_id in report["run_ids"]:
            page = Path(self.host.run_folder(run.client_id, run_id)) / report["text_file"].split("/", 3)[-1]
            if page.is_file():
                self.host.message_owner(run.client_id, f"Your report is ready on this machine: {page}",
                                        message_key=f"report:{report['report_id']}")
                run.ran.append(f"weekly_report {report['report_id']}: kept on this machine.")
                return


def missing_prerequisites(host):
    """What a live step needs and does not find here, by name only."""
    return ([f"Skill {number} is not installed ({what})." for number, what in NEEDED_SKILLS.items()
             if not host.skill_folder(number)]
            + [f"{name} is not set." for name in NEEDED_SETTINGS if not host.setting(name)])


def own_access(store, host, now):
    """This machine's account reader: there is no Command Center view to read, and what this install lacks is
    named here (the engine's own list is an onboarding checkout's PREREQS.json, which the pack does not carry)."""
    return Access(store, host=host, now=now, view_reader=lambda *asked, **more: None,
                  prereq_reader=lambda *asked: missing_prerequisites(host))


def use_shared_design(engine, design):
    """Give the engine the shared learning ledger and design files from where this machine keeps them. The ledger is
    loaded under the engine's own name for it, which is where the engine looks first."""
    ledger = design / "learning" / "learning_ledger.py" if design else None
    if not ledger or not ledger.is_file():
        return  # the engine then says itself that they are not on this machine
    engine.quiz.design_root = design
    if "ufa_learning_ledger" not in sys.modules:
        spec = importlib.util.spec_from_file_location("ufa_learning_ledger", ledger)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules["ufa_learning_ledger"] = module


def compose(data_dir=None, *, host=None, now=local.utcnow):
    host = host or ClaudeNineHost(data_dir)
    store = Store(host=host, now=now, stage_reporter=StageReporter())
    approvals = LocalApprovals(data_dir, now=now)
    engine = Engine(host, now=now, store=store, approvals=approvals, dispatcher_class=OneYesDispatcher,
                    access=own_access(store, host, now))
    use_shared_design(engine, engine.host.shared_design())
    # No e-mail sender is connected here: the weekly report stays on this machine and is said, never sent.
    engine.scheduler = ReportsKeptHere(host=engine.host, store=engine.store, recovery=engine.recovery,
                                       reconciliation=engine.reconciliation, reports=engine.reports,
                                       approvals=engine.approvals, report_delivery=engine.report_delivery,
                                       now=engine.now)
    return engine
