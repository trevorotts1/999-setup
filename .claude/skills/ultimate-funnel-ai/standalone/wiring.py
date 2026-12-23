"""The bundled engine with its real modules in it, on this machine and nothing else.

`compose()` builds the store, the person's yes, the one dispatcher and the scheduler for claude-nine by
itself. What this machine does not have is left out or answers that it is not here; nothing is stubbed.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

from standalone.nine_host import ClaudeNineHost
from owner import local, shapes
from owner.approvals import OwnerApprovals

from ufa.adapters.access.access import Access
from ufa.adapters.forms.prerequisites import Forms
from ufa.adapters.graphics.graphics import Graphics
from ufa.adapters.media.library import Media
from ufa.adapters.models.routes import ModelRoutes
from ufa.adapters.plai.draft.adapter import Plai
from ufa.adapters.skill06.module import Skill06
from ufa.adapters.skill44.adapter import Skill44Adapter
from ufa.adapters.skill48.creative_records import Skill48Creative
from ufa.adapters.skill48.selection import Skill48Selection
from ufa.adapters.skill49.adapter import Skill49Adapter
from ufa.adapters.skill71.adapter import Skill71Adapter
from ufa.campaign.commands.dispatcher import Dispatcher
from ufa.campaign.creative_matrix.combinations import CreativeMix
from ufa.campaign.handoffs.module import FullFunnelGate
from ufa.campaign.intake.intake import Intake
from ufa.campaign.playbooks.rules import Playbooks
from ufa.campaign.routes.module import Routes
from ufa.campaign.stages.reporter import StageReporter
from ufa.campaign.workorders.work_orders import WorkOrders
from ufa.core.authority.authority import Authority
from ufa.core.contracts import records, tables
from ufa.core.contracts.interfaces import NotAuthorized, NotAvailable, Refusal
from ufa.core.store import Store
from ufa.experiments.assignment.chooser import Chooser
from ufa.experiments.backlog.recommendations import Recommendations
from ufa.experiments.native_split.split import Split
from ufa.experiments.plan.experiments import Experiments
from ufa.journeys.conversation.skill38 import Skill38
from ufa.journeys.forms.form_builder import FormBuilder
from ufa.measurement.metrics.business import BusinessMetrics
from ufa.measurement.reconcile.reconciler import Reconciler
from ufa.measurement.records.ledger import OutcomeLedger
from ufa.operations.scheduler.scheduler import Scheduler
from ufa.releases.history.history import History
from ufa.releases.restore.recovery import Recovery
from ufa.reports.compose.composer import ReportComposer
from ufa.reports.delivery.report_delivery import ReportDelivery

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


class ClientReports:
    """F48's composer for whichever client is asked for, with that client's one account."""

    def __init__(self, store, *parts, **named):
        self.store, self.parts, self.named = store, parts, named

    def compose(self, client_id, period):
        found = self.store.find(client_id, "binding")
        if len(found) != 1:
            raise Refusal(f"this client has {len(found)} connected accounts; a report needs exactly one")
        return ReportComposer(self.store, *self.parts, binding=found[0], **self.named).compose(client_id, period)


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


class NoLedger:
    def next_idea(self, *asked, **more):
        raise NotAvailable("the shared design folder is not installed beside this skill")

    add = lines = next_idea


def learning_ledger(host):
    """D15's ledger from the shared design folder installed beside this skill."""
    path = host._skills / "shared-utils" / "signature_launch" / "design" / "learning" / "learning_ledger.py"
    if not path.is_file():
        return NoLedger()
    spec = importlib.util.spec_from_file_location("ufa_learning_ledger", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.LearningLedger(host.data_dir / "learning")


def missing_prerequisites(host):
    """What a live step needs and does not find here, by name only."""
    return ([f"Skill {number} is not installed ({what})." for number, what in NEEDED_SKILLS.items()
             if not host.skill_folder(number)]
            + [f"{name} is not set." for name in NEEDED_SETTINGS if not host.setting(name)])


def compose(data_dir=None, *, host=None, now=local.utcnow):
    host = host or ClaudeNineHost(data_dir)
    reporter = StageReporter()
    store = Store(host=host, now=now, stage_reporter=reporter)
    approvals = LocalApprovals(data_dir, now=now)
    authority = Authority(approvals, store, now)
    access = Access(store, host=host, now=now, view_reader=lambda *asked, **more: None,
                    prereq_reader=lambda *asked: missing_prerequisites(host))
    models, chooser, ledger = ModelRoutes(host), Chooser(), learning_ledger(host)
    intake, routes = Intake(store, host, now=now), Routes(store, now=now)
    playbooks, gate = Playbooks(intake), FullFunnelGate(store, now=now)
    orders = WorkOrders(store, stage_reporter=reporter, now=now, host=host)
    skill71 = Skill71Adapter(host, store, now=now)
    history = History(store, host, now, skill71=skill71)
    skill06 = Skill06(host, store, approvals, authority, skill71, now=now)
    outcomes, reconciler = OutcomeLedger(store), Reconciler(store=store, now=now)
    experiments = Experiments(store, history, playbooks, outcomes, ledger, now)
    recovery = Recovery(store, host, authority=authority, skill06=skill06, history=history, access=access,
                        stage_reporter=reporter, now=now)
    delivery = ReportDelivery(host=host, store=store, authority=authority, now=now)
    metrics = BusinessMetrics(outcomes, reconciler, store=store, now=now)
    advice = Recommendations(store, metrics=metrics, experiments=experiments, creative_mix=CreativeMix(store), now=now)
    dispatcher = OneYesDispatcher(store, now, host=host, access=access, authority=authority, work_orders=orders, modules=(
        approvals, intake, routes, skill71, history, skill06, experiments, recovery, delivery,
        Split(store, host, now, authority=authority, access=access, skill06=skill06, chooser=chooser),
        FormBuilder(host=host, store=store, skill06=skill06, now=now),
        Forms(host=host, authority=authority, access=access, intake=intake, now=now),
        Skill44Adapter(host=host, store=store, authority=authority, work_orders=orders, full_funnel_gate=gate, now=now),
        Skill48Selection(host=host, intake=intake, playbooks=playbooks, authority=authority, now=now),
        Skill48Creative(host, store, now),
        Graphics(host=host, store=store, authority=authority, now=now),
        Media(host=host, store=store, access=access, models=models, now=now),
        Plai(host=host, authority=authority, approvals=approvals, access=access, routes=routes, store=store, now=now),
        Skill49Adapter(host, store, full_funnel_gate=gate, routes=routes, now=now),
        Skill38(host=host, store=store, routes=routes, now=now)))
    scheduler = ReportsKeptHere(
        host=host, store=store, recovery=recovery, reconciliation=reconciler, approvals=approvals, now=now,
        reports=ClientReports(store, metrics, reconciler, advice, host, now=now), report_delivery=delivery)
    return SimpleNamespace(host=host, store=store, approvals=approvals, authority=authority, access=access,
                           dispatcher=dispatcher, scheduler=scheduler, now=now)
