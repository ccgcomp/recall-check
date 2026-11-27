"""Tests for the access gate (E10), the coordinator (E7), the offline worklist
(NFR-13) and the failure cases of report Section 7.7."""

import json
import unittest
from datetime import timedelta
from unittest import mock

from recall_check import access, audit, coordinator, matcher, offline, review, worklist
from tests import test_week2 as fixtures
from tests.support import PASSWORD


class AccessTests(fixtures.Base):
    def setUp(self):
        super().setUp()
        matcher.match_all(self.conn)
        self.cid = self.candidate("T-COOKIES", 1)["candidate_id"]

    def test_unregistered_name_is_refused_and_logged(self):
        with self.assertRaises(access.AccessDenied):
            review.decide(self.conn, self.cid, "Confirmed", "Mallory")
        self.assertEqual(self.candidate("T-COOKIES", 1)["status"], "Pending")
        denials = [e for e in audit.entries(self.conn) if e["action"] == "deny"]
        self.assertEqual(denials[-1]["object_id"], "Mallory")

    def test_floor_role_cannot_decide(self):
        with self.assertRaises(access.AccessDenied):
            review.decide(self.conn, self.cid, "Confirmed", "Ben")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0], 0)

    def test_floor_role_can_record_an_outcome(self):
        line_id = review.decide(self.conn, self.cid, "Confirmed", "Ana")
        worklist.record_outcome(self.conn, line_id, "None found", "Ben")

    def test_passwords_are_stored_hashed(self):
        row = self.conn.execute("SELECT * FROM users WHERE name = 'Ana'").fetchone()
        self.assertNotIn(PASSWORD, row["password_hash"])
        self.assertIsNotNone(access.authenticate(self.conn, "Ana", PASSWORD))
        self.assertIsNone(access.authenticate(self.conn, "Ana", "wrong-password"))
        self.assertIsNone(access.authenticate(self.conn, "Nobody", PASSWORD))

    def test_short_password_refused(self):
        with self.assertRaises(ValueError):
            access.add_user(self.conn, "Cal", "floor", "short")


class TransactionTests(fixtures.Base):
    def test_action_that_cannot_be_logged_does_not_take_effect(self):
        """Section 7.7: if the audit write fails, the decision and its worklist line are rolled back."""
        matcher.match_all(self.conn)
        cid = self.candidate("T-COOKIES", 1)["candidate_id"]
        real_log = audit.log

        def failing_log(conn, actor, action, object_id, basis):
            if action == "issue_worklist_line":
                raise RuntimeError("disk full")
            return real_log(conn, actor, action, object_id, basis)

        with mock.patch.object(audit, "log", side_effect=failing_log):
            with self.assertRaises(RuntimeError):
                review.decide(self.conn, cid, "Confirmed", "Ana")
        self.assertEqual(self.candidate("T-COOKIES", 1)["status"], "Pending")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM worklist_lines").fetchone()[0], 0)
        self.assertNotIn("decide", [e["action"] for e in audit.entries(self.conn)])


class CoordinatorTests(fixtures.Base):
    def setUp(self):
        super().setUp()
        matcher.match_all(self.conn)

    def test_cannot_close_with_a_pending_candidate(self):
        with self.assertRaises(coordinator.CoordinatorError) as caught:
            coordinator.complete_recall(self.conn, "T-COOKIES", "Ana")
        self.assertIn("need a decision", str(caught.exception))

    def test_cannot_close_with_an_open_line(self):
        for c in self.conn.execute("SELECT candidate_id FROM candidates WHERE notice_id = 'T-COOKIES'").fetchall():
            review.decide(self.conn, c[0], "Confirmed", "Ana")
        problems = coordinator.blockers(self.conn, "T-COOKIES")
        self.assertTrue(any("still open" in p for p in problems))
        with self.assertRaises(coordinator.CoordinatorError):
            coordinator.complete_recall(self.conn, "T-COOKIES", "Ana")

    def test_only_a_manager_closes(self):
        with self.assertRaises(access.AccessDenied):
            coordinator.complete_recall(self.conn, "T-SEASONING", "Ben")
        coordinator.complete_recall(self.conn, "T-SEASONING", "Ana")

    def test_routed_notice_needs_a_note_to_close(self):
        self.conn.execute("UPDATE notices SET case_status = 'Routed to manager' WHERE notice_id = 'T-SEASONING'")
        self.conn.commit()
        with self.assertRaises(coordinator.CoordinatorError):
            coordinator.complete_recall(self.conn, "T-SEASONING", "Ana")
        coordinator.complete_recall(self.conn, "T-SEASONING", "Ana", "read the notice; we never stocked it")

    def test_unverified_line_needs_a_note_to_close(self):
        cid = self.candidate("T-COOKIES", 1)["candidate_id"]
        line_id = review.decide(self.conn, cid, "Confirmed", "Ana")
        review.decide(self.conn, self.candidate("T-COOKIES", 3)["candidate_id"], "Rejected", "Ana")
        worklist.record_outcome(self.conn, line_id, "Could not verify", "Ben", "label torn")
        with self.assertRaises(coordinator.CoordinatorError):
            coordinator.complete_recall(self.conn, "T-COOKIES", "Ana")
        coordinator.complete_recall(self.conn, "T-COOKIES", "Ana", "pulled all units with torn labels")

    def test_class_targets_and_overdue(self):
        self.conn.execute("UPDATE notices SET classification = 'Class I' WHERE notice_id = 'T-COOKIES'")
        self.conn.commit()
        t = coordinator.timing(self.conn, "T-COOKIES")
        self.assertEqual(t["target_hours"], coordinator.TARGET_HOURS["Class I"])
        self.assertFalse(t["overdue"])
        late = t["due_at"] + timedelta(minutes=1)
        self.assertTrue(coordinator.timing(self.conn, "T-COOKIES", now=late)["overdue"])
        self.assertEqual(coordinator.target_hours("not stated"), coordinator.DEFAULT_TARGET_HOURS)

    def test_review_time_is_recorded_once_every_candidate_is_decided(self):
        for c in self.conn.execute("SELECT candidate_id FROM candidates WHERE notice_id = 'T-COOKIES'").fetchall():
            review.decide(self.conn, c[0], "Rejected", "Ana")
        t = coordinator.timing(self.conn, "T-COOKIES")
        self.assertIsNotNone(t["reviewed_at"])
        self.assertTrue(t["met"])

    def test_every_recall_has_a_defined_status(self):
        """NFR-3: nothing sits in an undefined state."""
        statuses = {r[0] for r in self.conn.execute("SELECT case_status FROM notices")}
        self.assertTrue(statuses <= set(coordinator.RECALL_STATUSES), statuses)


class OfflineTests(fixtures.Base):
    def setUp(self):
        super().setUp()
        matcher.match_all(self.conn)
        self.line = review.decide(self.conn, self.candidate("T-COOKIES", 1)["candidate_id"], "Confirmed", "Ana")
        self.export_id, self.page = offline.export(self.conn, "Ben")

    def outcomes(self, *entries, export_id=None):
        return json.dumps({"export_id": export_id or self.export_id, "outcomes": list(entries)})

    def entry(self, outcome="Found and pulled", person="Ben", line=None):
        return {"worklist_line_id": line or self.line, "outcome": outcome, "person": person,
                "at": "2026-11-27T15:00:00+00:00", "note": "3 units"}

    def test_export_is_a_self_contained_page(self):
        self.assertIn(self.export_id, self.page)
        self.assertIn("Soft Baked Iced Lemon Cookies", self.page)
        self.assertNotIn("<script src", self.page)
        self.assertNotIn("http://", self.page.split("<script>")[1])

    def test_offline_outcome_is_synced_under_the_person_who_entered_it(self):
        summary = offline.sync(self.conn, "Ana", self.outcomes(self.entry()))
        self.assertEqual(summary["recorded"], 1)
        w = worklist.lines(self.conn, notice_id="T-COOKIES")[0]
        self.assertEqual((w["status"], w["outcome_by"], w["outcome_at"]),
                         ("Found and pulled", "Ben", "2026-11-27T15:00:00+00:00"))
        self.assertIn("synced by Ana", audit.entries(self.conn)[-2]["basis"])

    def test_syncing_the_same_file_twice_changes_nothing(self):
        offline.sync(self.conn, "Ana", self.outcomes(self.entry()))
        again = offline.sync(self.conn, "Ana", self.outcomes(self.entry()))
        self.assertEqual((again["recorded"], again["duplicates"]), (0, 1))

    def test_conflicting_outcomes_are_both_kept_for_the_manager(self):
        worklist.record_outcome(self.conn, self.line, "None found", "Ana")
        summary = offline.sync(self.conn, "Ben", self.outcomes(self.entry("Found and pulled")))
        self.assertEqual(summary["conflicts"], 1)
        conflict = offline.conflicts(self.conn)[0]
        self.assertEqual((conflict["recorded_outcome"], conflict["offline_outcome"]), ("None found", "Found and pulled"))
        self.assertTrue(any("conflict" in p for p in coordinator.blockers(self.conn, "T-COOKIES")))
        with self.assertRaises(access.AccessDenied):
            offline.resolve(self.conn, conflict["conflict_id"], "offline", "Ben")
        offline.resolve(self.conn, conflict["conflict_id"], "offline", "Ana", "Ben pulled them after Ana looked")
        self.assertEqual(worklist.lines(self.conn, notice_id="T-COOKIES")[0]["status"], "Found and pulled")
        self.assertEqual(offline.conflicts(self.conn), [])

    def test_untrusted_entries_are_rejected(self):
        summary = offline.sync(self.conn, "Ana", self.outcomes(
            self.entry(person="Mallory"), self.entry(outcome="Clear"), self.entry(line=9999)))
        self.assertEqual(summary["recorded"], 0)
        self.assertEqual(len(summary["rejected"]), 3)
        with self.assertRaises(offline.SyncError):
            offline.sync(self.conn, "Ana", self.outcomes(self.entry(), export_id="made-up"))
        with self.assertRaises(offline.SyncError):
            offline.sync(self.conn, "Ana", "not json")


if __name__ == "__main__":
    unittest.main()
