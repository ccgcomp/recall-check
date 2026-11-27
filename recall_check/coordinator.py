"""Recall case coordinator, element E7 (FR-7, FR-11, NFR-1, NFR-3, NFR-12).

The coordinator owns three rules from report Section 7.4:

  No early closing     Only a named manager can mark a recall complete, and
                       only when every candidate is decided, every worklist
                       line is closed and no offline conflict is open.
  Out-of-date lists    When a later notice expands or corrects an earlier one,
                       the earlier recall is marked Stale, the lines whose codes
                       changed are named, and the earlier worklist is kept.
  Deadlines            Each recall gets a review target from its FDA class.
                       Class I comes first and has the shortest target.
"""

import json
from datetime import datetime, timedelta, timezone

from . import access, audit, db

# Hours from registration until every candidate should be decided and the
# worklist issued. A notice with no stated class gets the Class I target,
# because an unknown class must not be treated as the least urgent.
TARGET_HOURS = {"Class I": 4, "Class II": 24, "Class III": 72}
DEFAULT_TARGET_HOURS = 4

RECALL_STATUSES = ("Registered", "Extracted", "Routed to manager", "In review", "No candidate identified",
                   "Worklist issued", "Complete", "Stale")
CODE_TYPES = ("upc", "other_code", "lot", "date", "date_range")
ACTOR = "E7 coordinator"


class CoordinatorError(ValueError):
    pass


# ---- deadlines (NFR-1) ------------------------------------------------------

def _parse(ts):
    return datetime.fromisoformat(ts) if ts else None


def target_hours(classification):
    return TARGET_HOURS.get(classification, DEFAULT_TARGET_HOURS)


def timing(conn, notice_id, now=None):
    """Registration, matching and review times for one recall, against its target."""
    n = conn.execute("SELECT * FROM notices WHERE notice_id = ?", (notice_id,)).fetchone()
    received = _parse(n["received_at"])
    due = received + timedelta(hours=target_hours(n["classification"]))
    run = conn.execute("SELECT MIN(run_at) FROM match_runs WHERE notice_id = ?", (notice_id,)).fetchone()[0]
    pending = conn.execute("SELECT COUNT(*) FROM candidates WHERE notice_id = ? AND status = 'Pending'",
                           (notice_id,)).fetchone()[0]
    last_decision = conn.execute(
        """SELECT MAX(d.decided_at) FROM decisions d JOIN candidates c ON c.candidate_id = d.candidate_id
           WHERE c.notice_id = ?""", (notice_id,)).fetchone()[0]
    reviewed = None
    if run and not pending:
        reviewed = _parse(max(filter(None, [run, last_decision])))
    now = now or datetime.now(timezone.utc)
    open_case = n["case_status"] not in ("Complete", "Stale")
    return {
        "notice_id": notice_id, "classification": n["classification"],
        "received_at": received, "matched_at": _parse(run), "reviewed_at": reviewed, "due_at": due,
        "target_hours": target_hours(n["classification"]),
        "met": (reviewed <= due) if reviewed else None,
        "overdue": open_case and reviewed is None and now > due,
    }


# ---- staleness (FR-11) ------------------------------------------------------

def _codes(conn, notice_id):
    rows = conn.execute(
        f"SELECT type, value FROM extracted_values WHERE notice_id = ? AND type IN ({','.join('?' * len(CODE_TYPES))})",
        (notice_id, *CODE_TYPES))
    return {(r["type"], r["value"]) for r in rows}


def mark_stale(conn, notice_id):
    """Called once a notice that expands an earlier one has been extracted. Does not commit."""
    new = conn.execute("SELECT * FROM notices WHERE notice_id = ?", (notice_id,)).fetchone()
    prior_id = new["expands_notice_id"]
    if not prior_id:
        return None
    prior = conn.execute("SELECT * FROM notices WHERE notice_id = ?", (prior_id,)).fetchone()
    if prior is None:
        audit.log(conn, ACTOR, "route_to_manager", notice_id,
                  f"says it expands {prior_id}, which is not registered here")
        return None
    if conn.execute("SELECT 1 FROM stale_marks WHERE notice_id = ? AND superseded_by = ?",
                    (prior_id, notice_id)).fetchone():
        return None
    old, now_codes = _codes(conn, prior_id), _codes(conn, notice_id)
    added, removed = sorted(now_codes - old), sorted(old - now_codes)
    lines = [dict(r) for r in conn.execute(
        "SELECT worklist_line_id, item, location, status FROM worklist_lines WHERE notice_id = ?", (prior_id,))]
    # A changed code list means every earlier line was checked against the wrong codes.
    affected = [l["worklist_line_id"] for l in lines] if (added or removed) else []
    conn.execute("INSERT INTO stale_marks VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (prior_id, notice_id, audit.now(), prior["case_status"], json.dumps(added),
                  json.dumps(removed), json.dumps(affected)))
    conn.execute("UPDATE notices SET case_status = 'Stale' WHERE notice_id = ?", (prior_id,))
    describe = lambda codes: ", ".join(f"{t} {v}" for t, v in codes) or "none"
    audit.log(conn, ACTOR, "mark_stale", prior_id,
              f"expanded by {notice_id}; was {prior['case_status']}; codes added: {describe(added)}; "
              f"codes removed: {describe(removed)}; affected worklist lines: "
              f"{', '.join(map(str, affected)) or 'none'}")
    return {"notice_id": prior_id, "added": added, "removed": removed, "affected": affected}


def stale_info(conn, notice_id):
    row = conn.execute("SELECT * FROM stale_marks WHERE notice_id = ? ORDER BY marked_at DESC LIMIT 1",
                       (notice_id,)).fetchone()
    if not row:
        return None
    info = dict(row)
    for key in ("added_codes", "removed_codes", "affected_lines"):
        info[key] = json.loads(info[key])
    return info


# ---- completion (FR-7) ------------------------------------------------------

def blockers(conn, notice_id):
    """Everything that stops this recall from being marked complete. Empty means it may close."""
    n = conn.execute("SELECT * FROM notices WHERE notice_id = ?", (notice_id,)).fetchone()
    if n is None:
        return [f"{notice_id} is not registered"]
    out = []
    if n["case_status"] == "Complete":
        out.append("it is already complete")
    if n["case_status"] == "Stale":
        info = stale_info(conn, notice_id)
        out.append(f"it was expanded by {info['superseded_by'] if info else 'a later notice'}; close that one instead")
    if n["case_status"] in ("Registered", "Extracted"):
        out.append("it has not been matched against the purchase records yet")
    pending = conn.execute("SELECT COUNT(*) FROM candidates WHERE notice_id = ? AND status = 'Pending'",
                           (notice_id,)).fetchone()[0]
    if pending:
        out.append(f"{pending} candidate(s) still need a decision")
    open_lines = conn.execute("SELECT COUNT(*) FROM worklist_lines WHERE notice_id = ? AND status = 'Open'",
                              (notice_id,)).fetchone()[0]
    if open_lines:
        out.append(f"{open_lines} worklist line(s) are still open")
    conflicts = conn.execute(
        """SELECT COUNT(*) FROM outcome_conflicts c JOIN worklist_lines w ON w.worklist_line_id = c.worklist_line_id
           WHERE w.notice_id = ? AND c.resolved_at IS NULL""", (notice_id,)).fetchone()[0]
    if conflicts:
        out.append(f"{conflicts} offline outcome conflict(s) need the manager's decision")
    return out


def note_required(conn, notice_id):
    """Why the manager must write a note to close this recall, or '' if no note is needed."""
    n = conn.execute("SELECT case_status FROM notices WHERE notice_id = ?", (notice_id,)).fetchone()
    if n and n["case_status"] == "Routed to manager":
        return "a recall routed to the manager needs a note saying how it was handled"
    unverified = conn.execute("SELECT COUNT(*) FROM worklist_lines WHERE notice_id = ? AND status = 'Could not verify'",
                              (notice_id,)).fetchone()[0]
    if unverified:
        return (f"{unverified} worklist line(s) could not be verified at the shelf; "
                "a note must say how the manager settled them")
    return ""


def complete_recall(conn, notice_id, person, note=""):
    """A named manager marks a recall complete. Refused while anything is open."""
    person = access.require(conn, person, "complete_recall")
    problems = blockers(conn, notice_id)
    if problems:
        raise CoordinatorError(f"{notice_id} cannot be completed: " + "; ".join(problems))
    if note_required(conn, notice_id) and not (note or "").strip():
        raise CoordinatorError(note_required(conn, notice_id))
    n = conn.execute("SELECT * FROM notices WHERE notice_id = ?", (notice_id,)).fetchone()

    decisions = dict(conn.execute("SELECT status, COUNT(*) FROM candidates WHERE notice_id = ? GROUP BY status",
                                  (notice_id,)).fetchall())
    outcomes = dict(conn.execute("SELECT status, COUNT(*) FROM worklist_lines WHERE notice_id = ? GROUP BY status",
                                 (notice_id,)).fetchall())
    if decisions:
        summary = ("candidates: " + ", ".join(f"{v} {k}" for k, v in sorted(decisions.items()))
                   + "; worklist lines: " + (", ".join(f"{v} {k}" for k, v in sorted(outcomes.items())) or "none"))
    elif n["case_status"] == "Routed to manager":
        summary = "handled by the manager from the original notice text"
    else:
        summary = "No candidate identified in the purchase records on file"
    with db.transaction(conn):
        conn.execute("INSERT INTO closures VALUES (?, ?, ?, ?, ?)",
                     (notice_id, person, audit.now(), summary, note or None))
        conn.execute("UPDATE notices SET case_status = 'Complete' WHERE notice_id = ?", (notice_id,))
        audit.log(conn, person, "complete_recall", notice_id, summary + (f"; note: {note}" if note else ""))
    return summary
