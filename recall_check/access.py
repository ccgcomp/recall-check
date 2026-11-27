"""Access gate, element E10 (NFR-7, NFR-8).

Every action a person takes is checked here against that person's role.
Access is denied by default: a name that is not a registered, active user
cannot do anything, and there is no shared or anonymous account.

Roles:
  manager  loads purchase files, uploads notices, decides candidates, closes
           recalls, resolves offline conflicts, adds users, and sees purchase
           records and the audit log.
  floor    sees the worklist and records what the shelf held.

Passwords are stored only as salted PBKDF2 hashes from Python's standard
library. Users live in the local database, which is never committed.
"""

import hashlib
import hmac
import secrets

from . import audit

ROLES = ("manager", "floor")
PERMISSIONS = {
    "manager": {"import_purchases", "upload_notice", "decide", "record_outcome", "complete_recall",
                "resolve_conflict", "sync_outcomes", "manage_users", "view_review", "view_worklist", "view_purchases",
                "view_audit"},
    "floor": {"record_outcome", "sync_outcomes", "view_worklist"},
}
ITERATIONS = 200_000
MIN_PASSWORD = 8


class AccessDenied(PermissionError):
    pass


def _hash(password, salt, iterations=None):
    """Return 'iterations$hex', so the work factor can be raised later without breaking old users."""
    iterations = iterations or ITERATIONS
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations).hex()
    return f"{iterations}${digest}"


def add_user(conn, name, role, password, added_by="setup"):
    name = (name or "").strip()
    if not name:
        raise ValueError("a user needs a name")
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    if len(password or "") < MIN_PASSWORD:
        raise ValueError(f"password must be at least {MIN_PASSWORD} characters")
    if conn.execute("SELECT 1 FROM users WHERE name = ?", (name,)).fetchone():
        raise ValueError(f"user {name} already exists")
    salt = secrets.token_bytes(16)
    conn.execute("INSERT INTO users (name, role, salt, password_hash, active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                 (name, role, salt.hex(), _hash(password, salt), audit.now()))
    audit.log(conn, added_by, "add_user", f"user-{name}", f"role {role}")
    conn.commit()


def authenticate(conn, name, password):
    """Return the user row if the name and password match an active user, otherwise None."""
    row = conn.execute("SELECT * FROM users WHERE name = ? AND active = 1", ((name or "").strip(),)).fetchone()
    if row is None:
        _hash(password or "", b"0" * 16)  # same work either way, so timing does not reveal names
        return None
    iterations = int(row["password_hash"].split("$", 1)[0])
    if hmac.compare_digest(_hash(password or "", bytes.fromhex(row["salt"]), iterations), row["password_hash"]):
        return dict(row)
    return None


def role_of(conn, name):
    row = conn.execute("SELECT role FROM users WHERE name = ? AND active = 1", ((name or "").strip(),)).fetchone()
    return row["role"] if row else None


def allowed(conn, name, action):
    role = role_of(conn, name)
    return bool(role) and action in PERMISSIONS[role]


def require(conn, name, action):
    """Raise AccessDenied unless this person may take this action. Denials are logged."""
    if allowed(conn, name, action):
        return (name or "").strip()
    who = (name or "").strip() or "(no name)"
    audit.log(conn, "E10 access gate", "deny", who, f"{action} refused: "
              + ("not a registered user" if not role_of(conn, name) else f"role {role_of(conn, name)} may not {action}"))
    conn.commit()
    raise AccessDenied(f"{who} may not {action.replace('_', ' ')}")


def users(conn):
    return [dict(r) for r in conn.execute("SELECT name, role, active, created_at FROM users ORDER BY name")]
