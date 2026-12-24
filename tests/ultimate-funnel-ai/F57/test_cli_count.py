"""NINE-CLI: `cli.py count` counts what is handed over through the engine's one counting, each record once by its own id."""
import json
import shutil
import unittest
from unittest import mock

import cli_support as C
import support as S
from ufa.campaign.composition import joins
from ufa.core.contracts import records
from ufa.journeys.forms import marks

PAYMENT = {"event_id": "event-1", "source": "stripe", "event_type": "payment", "occurred_at": "2026-01-05T09:10:00Z", "environment": "live",
           "transaction_id": "transaction-1", "contact_id": "contact-a", "status": "succeeded", "amount": {"amount_minor": 9700, "currency": "USD"}}
SIGN_UP = {"form_id": "form-solo-A", "source_record_id": "sub-a-1", "channel": "web_form", "state": "completed", "environment": "live",
           "page_key": "solo", "version": "A", "contact_id": "contact-a", "audience_tag": "solo", "occurred_at": "2026-01-05T09:00:00Z"}


class Count(unittest.TestCase):
    def setUp(self):
        self.dir = S.scratch("f57-count-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.data = self.dir / "data"
        self.eng = S.engine(self.data)
        S.seed(self.eng)

    def count(self, kind, given, *, text=None, run_id=S.RUN):
        path = self.dir / "records.json"
        path.write_text(json.dumps(given) if text is None else text, encoding="utf-8")
        return C.typed(self.data, "count", "--client-id", S.CLIENT, "--run-id", run_id, "--kind", kind, "--file", str(path))

    def kept(self):
        return [(line["outcome_kind"], line["arm"], line["value"]) for line in self.eng.store.find(S.CLIENT, "assignment_outcome")]

    def test_a_payment_handed_over_twice_is_counted_once(self):
        code, said = self.count("payment", [PAYMENT, PAYMENT])
        self.assertEqual(0, code, said)
        self.assertIn("2 handed over: 1 counted, 1 added nothing new, 0 refused.", said)
        code, said = self.count("payment", PAYMENT)  # one record needs no list
        self.assertEqual(0, code, said)
        self.assertIn("1 handed over: 0 counted, 1 added nothing new, 0 refused.", said)
        self.assertEqual([("sale", None, {"amount_minor": 9700, "currency": "USD"})], self.kept())

    def test_a_sign_up_is_counted_once_for_the_version_whose_form_was_filled(self):
        self.eng.store.put("form_copy", records.new(
            "stored_record", client_id=S.CLIENT, workspace_id=S.WORKSPACE, location_id=S.LOCATION, run_id=S.RUN, kind="form_copy",
            record_id=f"{S.RUN}:solo:A:copy", revision=1,
            body={"page_key": "solo", "version": "A", "form_id": "form-solo-A", "version_tag": marks.version_tag("solo", "A")}))
        for counted in (1, 0):
            code, said = self.count("sign_up", {"records": [SIGN_UP]})
            self.assertEqual(0, code, said)
            self.assertIn(f"1 handed over: {counted} counted", said)
        self.assertEqual([("registration", "A", None)], self.kept())

    def test_every_kind_refuses_a_record_without_its_own_id_and_still_counts_the_others(self):
        for kind, own_id in joins.OWN_ID.items():
            with self.subTest(kind=kind):
                code, said = self.count(kind, [{"contact_id": "contact-a"}])
                self.assertEqual(4, code, said)
                self.assertIn(f"Record 1 was refused: this {kind} record has no {own_id}", said)
                self.assertEqual([], self.kept())
        code, said = self.count("payment", [{**PAYMENT, "event_id": ""}, {**PAYMENT, "client_id": "client-b"}, PAYMENT])
        self.assertEqual(4, code, said)
        self.assertIn("3 handed over: 1 counted, 0 added nothing new, 2 refused.", said)
        self.assertIn("Record 2 was refused: the record is for another client_id", said)
        self.assertEqual(1, len(self.kept()))

    def test_what_the_engine_does_not_hold_yet_is_refused_as_the_guide_says(self):
        booking = {"event_id": "event-1", "contact_id": "contact-a", "calendar_id": "calendar-1", "booking_source": "gcal",
                   "booking_record_id": "booking-1", "occurred_at": "2026-01-05T09:20:00Z"}
        mark = {"appointment_id": "appointment-1", "attendance_source": "check_in", "source_record_id": "att-1", "status": "attended",
                "occurred_at": "2026-01-05T19:00:00Z"}
        for kind, record, why in (("sign_up", SIGN_UP, "not the selected form"), ("booking", booking, "there is no such event"),
                                  ("attendance", mark, "there is no such appointment")):
            with self.subTest(kind=kind):
                code, said = self.count(kind, record)
                self.assertEqual(4, code, said)
                self.assertIn(why, said)
        self.assertEqual([], self.kept())

    def test_the_count_is_the_engines_own(self):
        with mock.patch.object(joins, "count_record", side_effect=joins.count_record) as asked:
            self.count("payment", PAYMENT)
        self.assertEqual([("payment", PAYMENT)], [call.args[2:] for call in asked.call_args_list])

    def test_a_file_or_a_campaign_that_is_not_there_is_refused_in_one_line(self):
        for given, run_id, why in ((PAYMENT, "run-z", "There is no such campaign."), ("words", S.RUN, "--file is not a list of records")):
            code, said = self.count("payment", given, run_id=run_id)
            self.assertEqual((4, f"refused: {why}\n"), (code, said))
        self.assertEqual((4, "refused: --file is not JSON\n"), self.count("payment", None, text="{"))
        self.assertEqual([], self.kept())


if __name__ == "__main__":
    unittest.main()
