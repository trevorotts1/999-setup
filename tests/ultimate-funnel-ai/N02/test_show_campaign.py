"""N02 rows A4 and A5: show my campaign and its plain page file."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import (
    CLIENT, EXPIRES, LOCATION, OWNER_ID, ROOT, RUN, T0, FakeTerminal, at, campaign_record,
    card_event, decision_record, destination_record, experiment_record, files_under,
    named_event, owner, page_revision_record, page_tags, request, step_event, stored_record,
    test_numbers_record,
)
from owner import approvals, local, show, shapes

CLI = ROOT / ".claude" / "skills" / "ultimate-funnel-ai" / "owner" / "cli.py"
OWNER_FILES = sorted((ROOT / ".claude" / "skills" / "ultimate-funnel-ai" / "owner").glob("*.py"))


class ShowBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.data = self.tmp / "data"
        self.records = show.FileRecords(self.data / "stored")
        self.now = at(T0)
        self.own = owner(self.tmp, now=T0, terminal=FakeTerminal("yes\n"))
        self.asked = self.own.ask(CLIENT, LOCATION, RUN, request())
        self.pending_id = self.asked["approval_id"]
        self.records.put("campaign", campaign_record(build_state="verified", provider_delivery_state="live",
                                                     experiment_state="awaiting_decision"))
        self.records.put("destination", destination_record())
        self.records.put("page_revision", page_revision_record("solo", "A", revision=1))
        self.records.put("page_revision", page_revision_record("solo", "B", revision=1))
        self.records.put("page_revision", page_revision_record("solo", "A", revision=2,
                                                               html_file="runs/run-a/solo/r2.html"))
        self.records.put("experiment", experiment_record("experiment-1", "solo"))
        self.records.put("experiment", experiment_record("experiment-2", "creators", state="collecting"))
        self.records.put("experiment", experiment_record("experiment-3", "main", state="collecting"))
        self.records.put("decision", decision_record("experiment-1"))
        self.records.put("test_numbers", test_numbers_record(
            "experiment-2",
            [{"version": "A", "visits": 120, "sign_ups": 12}, {"version": "B", "visits": 118, "sign_ups": 20}],
            "given_by_owner", "2026-12-22T14:00:00Z"))
        events = [
            step_event("event-1", "campaign.start", stage="plan", stage_state="working",
                       occurred_at="2026-12-22T10:00:00Z", line="Starting the campaign."),
            step_event("event-2", "offer.confirm", stage="plan", stage_state="done", state="done",
                       occurred_at="2026-12-22T11:00:00Z", line="Offer confirmed."),
            step_event("event-3", "ads.write", stage="ads", stage_state="working",
                       occurred_at="2026-12-22T12:00:00Z", line="Writing ad words."),
            step_event("event-4", "pictures.check", stage="pictures", stage_state="failed", state="failed",
                       occurred_at="2026-12-22T12:30:00Z", line="The picture check did not pass."),
            step_event("event-5", "page.approve", stage="pages", stage_state="waiting_on_owner", state="waiting",
                       occurred_at="2026-12-22T13:00:00Z", line="Waiting for your yes on the page.",
                       approval_id=self.pending_id),
            step_event("event-6", "health.check", state="done", occurred_at="2026-12-22T16:00:00Z",
                       line="Checked the live pages: all answers came back."),
            card_event("event-7", "The page for solo owners",
                       record={"kind": "page", "id": "run-a:solo:A", "revision": 2}, state="waiting_on_owner"),
            card_event("event-8", "Ad draft ready",
                       record={"kind": "ad", "id": "ad-1"}, state="ready", card_kind="ad",
                       occurred_at="2026-12-22T14:32:00Z"),
            named_event("event-9", "check_in", {"worker": "runner-1", "next_due_at": "2026-12-23T15:45:00Z"},
                        occurred_at="2026-12-22T15:30:00Z"),
        ]
        for event in events:
            self.records.emit(event)

    def tearDown(self):
        self._tmp.cleanup()

    def show(self, **over):
        kwargs = dict(approvals=self.own, data_dir=self.data, now=self.now)
        kwargs.update(over)
        return show.show_campaign(kwargs.pop("records", self.records), CLIENT, RUN, **kwargs)


class TestA4ShowMyCampaign(ShowBase):
    def test_shows_each_stages_state_and_the_three_campaign_states(self):
        text = self.show()["text"]
        self.assertIn("Build: verified | Ad delivery: live | Experiment: awaiting_decision | "
                      "Working mode: do_it_for_me", text)
        self.assertIn("Goal: Registrations", text)
        self.assertIn("Offer: Evening class", text)
        self.assertIn("plan: done — Offer confirmed. (2026-12-22T11:00:00Z)", text)
        self.assertIn("ads: working — Writing ad words. (2026-12-22T12:00:00Z)", text)
        self.assertIn("pictures: failed — The picture check did not pass. (2026-12-22T12:30:00Z)", text)
        self.assertIn("pages: waiting_on_owner — Waiting for your yes on the page.", text)
        self.assertIn("follow-up: not started", text)

    def test_shows_what_waits_on_the_person(self):
        result = self.show()
        text = result["text"]
        self.assertIn("What is waiting on you", text)
        self.assertIn("Your yes: Publish the page for solo owners.", text)
        self.assertIn(f"approval {self.pending_id}", text)
        self.assertIn("holds until " + EXPIRES, text)
        self.assertIn("Answer line: " + self.asked["terminal_command"], text)
        self.assertIn("Stage pages is waiting on you: Waiting for your yes on the page. "
                      f"(approval {self.pending_id})", text)
        self.assertIn("Card waiting for you: The page for solo owners", text)
        self.assertNotIn("Ad draft ready", text)

    def test_shows_nothing_waiting_when_nothing_waits(self):
        empty = self.tmp / "empty"
        empty_records = show.FileRecords(empty / "stored")
        empty_owner = owner(self.tmp, data_dir=empty / "data", now=T0)
        result = show.show_campaign(empty_records, CLIENT, RUN, approvals=empty_owner, data_dir=empty)
        self.assertIn("No campaign record is stored for this run yet.", result["text"])
        self.assertIn("Nothing is waiting on you.", result["text"])
        self.assertIn("No pages are stored yet.", result["text"])
        self.assertIn("No tests are stored yet.", result["text"])
        self.assertIn("No check has run yet.", result["text"])
        for stage in show.STAGES:
            self.assertIn(f"{stage}: not started", result["text"])

    def test_shows_every_page_with_both_versions_and_addresses(self):
        text = self.show()["text"]
        self.assertIn("Page main — published", text)
        self.assertIn("Address: https://www.example.com/class", text)
        self.assertIn("Version A: page id page-0, revision 1, stored revision not stored", text)
        self.assertIn("Version B: not made yet", text)
        self.assertIn("Page solo — published (audience tag solo)", text)
        self.assertIn("Address: https://www.example.com/solo", text)
        self.assertIn("Version A: page id page-1, revision 1, stored revision 2, file runs/run-a/solo/r2.html", text)
        self.assertIn("Version B: page id page-2, revision 1, stored revision 1, file runs/run-a/solo/r1.html", text)
        self.assertIn("Page creators — draft (audience tag creators)", text)
        self.assertIn("Address: address not set yet", text)
        self.assertIn("Version A: page id not set yet, revision 1, stored revision not stored", text)

    def test_a_page_known_only_from_its_stored_revisions_still_shows_both_versions(self):
        records = show.FileRecords(self.tmp / "revisions" / "stored")
        records.put("page_revision", page_revision_record("solo", "A", revision=1))
        records.put("page_revision", page_revision_record("solo", "B", revision=1, html_file="runs/run-a/solo/b1.html"))
        own_empty = owner(self.tmp, data_dir=self.tmp / "revisions" / "data", now=T0)
        result = show.show_campaign(records, CLIENT, RUN, approvals=own_empty, data_dir=self.tmp / "revisions")
        self.assertIn("Page solo — state not recorded", result["text"])
        self.assertIn("Address: address not set yet", result["text"])
        self.assertIn("Version A: page id not set yet, revision not recorded, stored revision 1, "
                      "file runs/run-a/solo/r1.html", result["text"])
        self.assertIn("Version B: page id not set yet, revision not recorded, stored revision 1, "
                      "file runs/run-a/solo/b1.html", result["text"])

    def test_shows_each_test_with_numbers_and_their_source(self):
        text = self.show()["text"]
        self.assertIn("Test experiment-1 on page solo — awaiting_decision (metric registration)", text)
        self.assertIn("Version A: 700 visitors, 70 outcomes, rate 10.0%", text)
        self.assertIn("Version B: 700 visitors, 112 outcomes, rate 16.0%", text)
        self.assertIn("Source: decision record decision-1 (evidence: runs/run-a/tests/experiment-1.json, "
                      "cutoff 2026-12-22T14:30:00Z)", text)
        self.assertIn("Verdict: recommend_b, winner B", text)
        self.assertIn("Test experiment-2 on page creators — collecting (metric registration)", text)
        self.assertIn("Version A: visits 120, sign-ups 12", text)
        self.assertIn("Version B: visits 118, sign-ups 20", text)
        self.assertIn("Source: given by the owner (read 2026-12-22T14:00:00Z)", text)
        self.assertIn("Test experiment-3 on page main — collecting (metric registration)", text)
        self.assertIn("Version A: visits not counted, sign-ups not counted", text)
        self.assertIn("Version B: visits not counted, sign-ups not counted", text)
        self.assertIn("Source: not counted", text)
        self.assertNotIn("visits 0", text)
        self.assertNotIn("sign-ups 0", text)

    def test_a_missing_count_reads_not_counted_and_a_real_zero_stays_zero(self):
        local_records = show.FileRecords(self.tmp / "zero" / "stored")
        local_records.put("experiment", experiment_record("experiment-z", "solo", state="collecting"))
        local_records.put("test_numbers", test_numbers_record(
            "experiment-z", [{"version": "A", "visits": 0, "sign_ups": 0},
                             {"version": "B", "visits": None, "sign_ups": None}],
            "convert_and_flow", "2026-12-22T14:00:00Z"))
        local_records.put("experiment", experiment_record("experiment-d", "creators", state="awaiting_decision"))
        local_records.put("decision", decision_record("experiment-d", decision_id="decision-d", number_verdict={
            "a": {"visitors": None, "outcomes": None, "rate": None},
            "b": {"visitors": 50, "outcomes": 0, "rate": 0.0},
            "difference_points": None, "z": None, "interval_points": [0, 0], "winner": None, "quality_ok": None}))
        own_empty = owner(self.tmp, data_dir=self.tmp / "zero" / "data", now=T0)
        result = show.show_campaign(local_records, CLIENT, RUN, approvals=own_empty, data_dir=self.tmp / "zero")
        text = result["text"]
        self.assertIn("Version A: visits 0, sign-ups 0", text)
        self.assertIn("Version B: visits not counted, sign-ups not counted", text)
        self.assertIn("Source: Convert & Flow's own count (read 2026-12-22T14:00:00Z)", text)
        self.assertIn("Version A: not counted, not counted, rate not counted", text)
        self.assertIn("Version B: 50 visitors, 0 outcomes, rate 0.0%", text)

    def test_last_check_is_the_latest_stored_check(self):
        text = self.show()["text"]
        self.assertIn("2026-12-22T16:00:00Z — Checked the live pages: all answers came back.", text)
        self.assertNotIn("Check-in from runner-1", text)

    def test_reads_stored_records_only_and_never_another_client_or_run(self):
        calls = []

        class Recording(show.FileRecords):
            def find(self, client_id, kind, *, run_id=None):
                calls.append(("find", kind))
                return super().find(client_id, kind, run_id=run_id)

            def get(self, client_id, kind, record_id, *, revision=None):
                calls.append(("get", kind))
                return super().get(client_id, kind, record_id, revision=revision)

            def events(self, client_id, run_id, *, after=None):
                calls.append(("events", run_id))
                return super().events(client_id, run_id, after=after)

        recorder = Recording(self.data / "stored")
        recorder.put("destination", destination_record(destination_id="destination-b", client_id="client-b",
                                                       pages=[{"page_key": "otherpage", "address": "https://www.example.com/other",
                                                               "rules": {}, "state": "published",
                                                               "versions": [{"version": "A", "revision": 1, "page_id": "p-9"}]}]))
        recorder.put("destination", destination_record(destination_id="destination-2", run_id="run-b",
                                                       pages=[{"page_key": "runbpage", "address": "https://www.example.com/runb",
                                                               "rules": {}, "state": "published",
                                                               "versions": [{"version": "A", "revision": 1, "page_id": "p-8"}]}]))
        result = self.show(records=recorder)
        self.assertTrue(calls)
        self.assertTrue(all(entry[0] in ("find", "get", "events") for entry in calls))
        for hidden in ("otherpage", "runbpage", "https://www.example.com/other", "https://www.example.com/runb"):
            self.assertNotIn(hidden, result["text"])
            self.assertNotIn(hidden, result["html"])
        # No network, model, browser or subprocess import in any owner file.
        for path in OWNER_FILES:
            source = path.read_text(encoding="utf-8")
            for forbidden in ("import urllib", "import requests", "import socket", "import subprocess",
                              "import webbrowser", "import sqlite3", "http.client", "open(\"/dev/tty"):
                self.assertNotIn(forbidden, source, f"{path.name} must not carry {forbidden}")


class TestA5PageFile(ShowBase):
    def test_page_file_is_under_the_data_folder_and_holds_the_same_facts(self):
        result = self.show()
        page_file = Path(result["page_file"])
        self.assertEqual(page_file.parent, self.data)
        self.assertTrue(page_file.is_file())
        self.assertEqual(f"{page_file.name}", "campaign-view-run-a.html")
        # No test opens the page file: its size proves the exact page HTML returned was written.
        self.assertEqual(page_file.stat().st_size, len(result["html"].encode("utf-8")))
        same_facts = [
            "Build: verified | Ad delivery: live | Experiment: awaiting_decision | Working mode: do_it_for_me",
            "Offer confirmed.", "The picture check did not pass.",
            "Publish the page for solo owners.", "https://www.example.com/solo", "address not set yet",
            "700 visitors, 70 outcomes, rate 10.0%", "visits 120, sign-ups 12", "visits not counted",
            "not counted", "decision-1", "given by the owner", "Checked the live pages",
        ]
        for piece in same_facts:
            self.assertIn(piece, result["text"], piece)
            self.assertIn(piece, result["html"], piece)

    def test_the_default_page_file_lands_in_the_installs_own_data_folder(self):
        from unittest import mock
        home = self.tmp / "home"
        with mock.patch.dict(os.environ, {"HOME": str(home)}, clear=True):
            with mock.patch.object(sys, "platform", "darwin"):
                result = show.show_campaign(self.records, CLIENT, RUN, now=self.now)
        expected = home / "Library" / "Application Support" / "BlackCEO" / "999" / "ultimate-funnel-ai" / \
            "campaign-view-run-a.html"
        self.assertEqual(Path(result["page_file"]), expected)
        self.assertTrue(expected.is_file())
        self.assertEqual(expected.stat().st_size, len(result["html"].encode("utf-8")))

    def test_page_file_holds_no_secret(self):
        secret_note = "SECRETVALUE-12345"
        key_like = "sk-" + "A" * 24
        self.records.put("secret_note", stored_record("secret_note", "note-1",
                                                      {"note": secret_note, "api_key": key_like}))
        self.records.put("binding", {"schema_version": "1.0", "client_id": CLIENT, "workspace_id": "workspace-a",
                                     "location_id": LOCATION, "binding_id": "binding-a", "revision": 1,
                                     "location_name": "Example Company", "brand_id": "brand-a",
                                     "ad_workspace_id": None, "ad_account_id": None, "channel": None,
                                     "domain": "www.example.com", "page_id": None, "dataset_id": None,
                                     "permitted_operations": [], "identity_ref": "sign-in-hidden-ref",
                                     "last_confirmed_at": "2026-12-22T14:30:00Z",
                                     "timezone": "America/New_York", "currency": "USD"})
        result = self.show()
        blob = json.dumps(result["facts"]) + result["text"] + result["html"]
        for secret in (secret_note, key_like, "sign-in-hidden-ref"):
            self.assertNotIn(secret, blob)
        self.assertNotIn("SECRET", result["html"])
        self.assertNotIn("api_key", result["html"])

    def test_page_file_loads_nothing_from_outside_and_runs_no_script(self):
        page_html = self.show()["html"]
        tags, attrs = page_tags(page_html)
        allowed_tags = {"html", "head", "meta", "title", "style", "body", "main", "h1", "h2", "h3",
                        "p", "ul", "li", "table", "thead", "tbody", "tr", "th", "td", "br", "span"}
        self.assertTrue(tags)
        self.assertTrue(set(tags) <= allowed_tags, sorted(set(tags) - allowed_tags))
        allowed_attrs = {"charset", "name", "content", "lang", "class"}
        for tag, name, value in attrs:
            self.assertIn(name, allowed_attrs, f"<{tag} {name}>")
        for forbidden in ("<script", "<link", "<iframe", "<img", "<object", "<embed", "<video", "<audio",
                          "src=", "href=", "@import", "url(", "javascript:", "onload=", "onclick="):
            self.assertNotIn(forbidden, page_html.lower(), forbidden)
        self.assertTrue(page_html.startswith("<!doctype html>"))

    def test_cli_show_prints_the_campaign_and_writes_the_page_file(self):
        result = subprocess.run(
            [sys.executable, str(CLI), "show", "--client-id", CLIENT, "--run-id", RUN,
             "--data-dir", str(self.data), "--records-dir", str(self.data / "stored")],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Campaign run-a — client client-a", result.stdout)
        self.assertIn("What is waiting on you", result.stdout)
        self.assertIn("Test experiment-1 on page solo", result.stdout)
        self.assertIn("Source: not counted", result.stdout)
        line = [l for l in result.stdout.splitlines() if l.startswith("Page file: ")]
        self.assertEqual(len(line), 1)
        page_file = Path(line[0][len("Page file: "):])
        self.assertEqual(page_file.parent, self.data)
        self.assertTrue(page_file.is_file())
        self.assertGreater(page_file.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
