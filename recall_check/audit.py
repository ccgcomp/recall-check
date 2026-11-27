"""Append-only audit log, element E11 (FR-12, NFR-9)."""

from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(conn, actor, action, object_id, basis):
    """Append one entry. Every action that changes state calls this first.

    actor is a named person or an element with its version.
    basis says why the action happened, so a recall can be reconstructed
    from the log alone.
    """
    conn.execute(
        "INSERT INTO audit_log (ts, actor, action, object_id, basis) VALUES (?, ?, ?, ?, ?)",
        (now(), actor, action, object_id, basis),
    )


def entries(conn, object_id=None):
    if object_id:
        rows = conn.execute(
            "SELECT * FROM audit_log WHERE object_id = ? ORDER BY entry_id", (object_id,)
        )
    else:
        rows = conn.execute("SELECT * FROM audit_log ORDER BY entry_id")
    return [dict(r) for r in rows]


def trail(conn, notice_id):
    """Every entry about one recall, read from the log alone (Test 6, FR-12).

    Entries about the notice itself, plus entries about its candidates and
    worklist lines, which name the notice in their basis.
    """
    rows = conn.execute(
        "SELECT * FROM audit_log WHERE object_id = ? OR basis LIKE ? ORDER BY entry_id",
        (notice_id, f"%{notice_id}%"))
    return [dict(r) for r in rows]
