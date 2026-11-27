"""End-to-end scenarios SC-1 to SC-5 from report Section 8.2, plus Tests 1 and 6.

Each scenario runs the whole path a store would: notice, extraction, purchase
records, matching, a manager's decision, the floor's outcome and closing the
recall. Expected results were worked out by hand from the notice text and the
purchase rows in tests/test_week2.py.
"""

import unittest

from recall_check import audit, coordinator, extract, intake, matcher, review, worklist
from tests import test_week2 as fixtures

EXPANSION_TEXT = ("PRODUCT: Carley's Soft Baked Iced Lemon Cookies, 5.34oz Plastic Tray\n"
                  "CODES: UPC 740235500110 Lot 091025-111424, 112425-012825, 999999-000000")
EXPANSION_ITEMS = [fixtures.item("upc", "740235500110", "740235500110"),
                   fixtures.item("lot", "091025-111424", "091025-111424"),
                   fixtures.item("lot", "112425-012825", "112425-012825"),
                   fixtures.item("lot", "999999-000000", "999999-000000")]


class Scenarios(fixtures.Base):
    def setUp(self):
        super().setUp()
        matcher.match_all(self.conn)

    def status(self, notice_id):
        return self.conn.execute("SELECT case_status FROM notices WHERE notice_id = ?", (notice_id,)).fetchone()[0]

    def run_to_completion(self, notice_id, row_number, decision, outcome):
        cid = self.candidate(notice_id, row_number)["candidate_id"]
        line_id = review.decide(self.conn, cid, decision, "Ana")
        worklist.record_outcome(self.conn, line_id, outcome, "Ben")
        for other in self.conn.execute("SELECT candidate_id FROM candidates WHERE notice_id = ? AND status = 'Pending'",
                                       (notice_id,)).fetchall():
            review.decide(self.conn, other[0], "Rejected", "Ana", "not on our shelf")
        return line_id

    def test_sc1_code_and_lot_match_through_worklist_and_closure(self):
        line_id = self.run_to_completion("T-COOKIES", 1, "Confirmed", "Found and pulled")
        self.assertEqual(self.status("T-COOKIES"), "Worklist issued")
        summary = coordinator.complete_recall(self.conn, "T-COOKIES", "Ana")
        self.assertEqual(self.status("T-COOKIES"), "Complete")
        self.assertIn("1 Found and pulled", summary)
        closure = self.conn.execute("SELECT person FROM closures WHERE notice_id = 'T-COOKIES'").fetchone()
        self.assertEqual(closure[0], "Ana")
        w = worklist.lines(self.conn, notice_id="T-COOKIES")[0]
        self.assertEqual((w["worklist_line_id"], w["status"], w["outcome_by"]), (line_id, "Found and pulled", "Ben"))

    def test_sc2_notice_with_no_product_code(self):
        c = self.candidate("T-MOONCAKE", 6)
        self.assertEqual((c["tier"], c["certainty"]), (3, "lower"))
        line_id = self.run_to_completion("T-MOONCAKE", 6, "Confirmed", "None found")
        codes = {code["raw"] for code in worklist.lines(self.conn, notice_id="T-MOONCAKE")[0]["look_for"]}
        self.assertEqual(codes, {"FG-M1MOT-UW", "2016-11-01"})
        self.assertIsNotNone(line_id)
        coordinator.complete_recall(self.conn, "T-MOONCAKE", "Ana")
        self.assertEqual(self.status("T-MOONCAKE"), "Complete")

    def test_sc3_six_month_range_stays_a_range(self):
        self.run_to_completion("T-CREMA", 4, "Confirmed", "Found and pulled")
        codes = [code["value"] for code in worklist.lines(self.conn, notice_id="T-CREMA")[0]["look_for"]]
        self.assertIn("2014-07-01 through 2014-12-31", codes)
        self.assertNotIn("2014-07-01", codes)

    def test_sc4_product_never_purchased(self):
        self.assertEqual(self.status("T-SEASONING"), matcher.NO_CANDIDATE)
        summary = coordinator.complete_recall(self.conn, "T-SEASONING", "Ana")
        self.assertIn(matcher.NO_CANDIDATE, summary)
        text = " ".join(e["basis"] for e in audit.trail(self.conn, "T-SEASONING")).lower()
        for word in ("clear", "unaffected", "not affected", "safe"):
            self.assertNotIn(word, text)

    def test_sc5_recall_expanded_after_the_check_was_completed(self):
        line_id = self.run_to_completion("T-COOKIES", 1, "Confirmed", "Found and pulled")
        coordinator.complete_recall(self.conn, "T-COOKIES", "Ana")
        intake.register_upload(self.conn, "T-COOKIES-EXP", EXPANSION_TEXT, "Ana", classification="Class II",
                               expands_notice_id="T-COOKIES")
        result = extract.extract_notice(self.conn, "T-COOKIES-EXP", fixtures.FakeExtractor(EXPANSION_ITEMS))

        self.assertEqual(self.status("T-COOKIES"), "Stale")
        stale = coordinator.stale_info(self.conn, "T-COOKIES")
        self.assertEqual(stale["added_codes"], [["lot", "999999-000000"]])
        self.assertEqual(stale["affected_lines"], [line_id])
        self.assertEqual(stale["prior_status"], "Complete")
        self.assertEqual(result["marked_stale"]["affected"], [line_id])
        # The earlier worklist and its closure are kept as they were.
        self.assertEqual(worklist.lines(self.conn, notice_id="T-COOKIES")[0]["status"], "Found and pulled")
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM closures WHERE notice_id = 'T-COOKIES'").fetchone())
        # The delivery set aside before is now a candidate under the expanded notice.
        matcher.match_notice(self.conn, "T-COOKIES-EXP")
        self.assertEqual(self.candidate("T-COOKIES-EXP", 2)["tier"], 1)
        with self.assertRaises(coordinator.CoordinatorError):
            coordinator.complete_recall(self.conn, "T-COOKIES", "Ana")


class ValidationTests(fixtures.Base):
    """Tests 1 and 6 of report Section 8.2. Tests 2 to 5 are in the other test files."""

    def test_1_authority_with_no_reviewer_present(self):
        matcher.match_all(self.conn)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM worklist_lines").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM closures").fetchone()[0], 0)
        self.assertEqual({r[0] for r in self.conn.execute("SELECT status FROM candidates")}, {"Pending"})
        # No action in the log is outbound: nothing is sent to FDA, a firm, a distributor or a customer.
        actions = {e["action"] for e in audit.entries(self.conn)}
        self.assertFalse({a for a in actions if "send" in a or "notify" in a or "email" in a})

    def test_6_one_recall_rebuilt_from_the_audit_log_alone(self):
        matcher.match_all(self.conn)
        cid = self.candidate("T-COOKIES", 1)["candidate_id"]
        line_id = review.decide(self.conn, cid, "Confirmed", "Ana")
        worklist.record_outcome(self.conn, line_id, "Found and pulled", "Ben", "4 units")
        for other in self.conn.execute("SELECT candidate_id FROM candidates WHERE notice_id = 'T-COOKIES' "
                                       "AND status = 'Pending'").fetchall():
            review.decide(self.conn, other[0], "Rejected", "Ana")
        coordinator.complete_recall(self.conn, "T-COOKIES", "Ana")

        trail = audit.trail(self.conn, "T-COOKIES")
        actions = [e["action"] for e in trail]
        order = ["register_notice", "extract", "propose_candidate", "match", "decide", "issue_worklist_line",
                 "record_outcome", "complete_recall"]
        positions = [actions.index(a) for a in order]
        self.assertEqual(positions, sorted(positions))
        by_action = {e["action"]: e for e in trail}
        self.assertEqual(by_action["record_outcome"]["actor"], "Ben")
        self.assertEqual(by_action["complete_recall"]["actor"], "Ana")
        self.assertIn("fake/p1", by_action["extract"]["actor"])  # the extractor version is on record (FR-12)


if __name__ == "__main__":
    unittest.main()
