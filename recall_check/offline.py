"""Offline worklist (NFR-13, report Section 7.7).

A worklist can be exported as one self-contained HTML file. It opens on a
phone, tablet or laptop with no connection and no server. The person at the
shelf records each outcome there, and the page keeps the outcomes in that
browser until they are saved as an outcomes file. Back online, the outcomes
file is synchronized:

  - an outcome for an open line is recorded under the name of the person who
    entered it, with the time they entered it;
  - an outcome that repeats one already recorded is skipped;
  - an outcome that disagrees with one already recorded is kept as a
    conflict, both outcomes are kept, and the manager decides which stands.

Nothing in an outcomes file is trusted blindly: the export must be known, the
line must belong to it, the outcome must be one of the three allowed, and the
person named must be a registered user who may record outcomes.
"""

import html
import json
import secrets

from . import access, audit, db, worklist


class SyncError(ValueError):
    pass


def export(conn, person, notice_id=None):
    """Return (export_id, html) for every open worklist line."""
    person = access.require(conn, person, "view_worklist")
    lines = worklist.lines(conn, notice_id=notice_id, status="Open")
    export_id = secrets.token_hex(6)
    with db.transaction(conn):
        conn.execute("INSERT INTO offline_exports VALUES (?, ?, ?, ?)",
                     (export_id, person, audit.now(), json.dumps([l["worklist_line_id"] for l in lines])))
        audit.log(conn, person, "export_offline", f"export-{export_id}",
                  f"{len(lines)} open worklist line(s) exported for offline use")
    payload = {"export_id": export_id, "exported_at": audit.now(), "exported_by": person,
               "outcomes": list(worklist.OUTCOMES),
               "lines": [{k: l[k] for k in ("worklist_line_id", "notice_id", "kind", "item", "location",
                                            "last_received", "instruction", "look_for", "classification")}
                         for l in lines]}
    return export_id, OFFLINE_PAGE.replace("__DATA__", json.dumps(payload).replace("</", "<\\/")) \
                                   .replace("__TITLE__", html.escape(f"Offline worklist {export_id}"))


def sync(conn, person, data):
    """Apply an outcomes file. Returns a summary dict."""
    person = access.require(conn, person, "sync_outcomes")
    if isinstance(data, (bytes, str)):
        try:
            data = json.loads(data)
        except ValueError:
            raise SyncError("the file is not an outcomes file")
    export_id = str(data.get("export_id", ""))
    exp = conn.execute("SELECT * FROM offline_exports WHERE export_id = ?", (export_id,)).fetchone()
    if exp is None:
        raise SyncError(f"export {export_id or '(none)'} was not made by this system")
    allowed_lines = set(json.loads(exp["line_ids"]))
    summary = {"recorded": 0, "duplicates": 0, "conflicts": 0, "rejected": []}

    with db.transaction(conn):
        for entry in data.get("outcomes", []):
            line_id, outcome = entry.get("worklist_line_id"), entry.get("outcome")
            who, when, note = (entry.get("person") or "").strip(), entry.get("at") or audit.now(), entry.get("note", "")
            if line_id not in allowed_lines:
                summary["rejected"].append(f"line {line_id}: not part of export {export_id}")
                continue
            if outcome not in worklist.OUTCOMES:
                summary["rejected"].append(f"line {line_id}: '{outcome}' is not an allowed outcome")
                continue
            if not access.allowed(conn, who, "record_outcome"):
                summary["rejected"].append(f"line {line_id}: '{who or '(no name)'}' may not record outcomes")
                continue
            row = conn.execute("SELECT * FROM worklist_lines WHERE worklist_line_id = ?", (line_id,)).fetchone()
            if row["status"] == "Open":
                worklist.close_line(conn, row, outcome, who, note, when=when,
                                    extra=f"; recorded offline at {when}, synced by {person}")
                summary["recorded"] += 1
            elif row["status"] == outcome:
                summary["duplicates"] += 1
            else:
                cursor = conn.execute(
                    """INSERT INTO outcome_conflicts (worklist_line_id, export_id, recorded_outcome, recorded_by,
                           offline_outcome, offline_by, offline_at, offline_note, synced_by, synced_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (line_id, export_id, row["status"], row["outcome_by"], outcome, who, when, note or None,
                     person, audit.now()))
                audit.log(conn, "E7 coordinator", "route_to_manager", row["notice_id"],
                          f"conflict {cursor.lastrowid} on worklist line {line_id}: {row['status']} by "
                          f"{row['outcome_by']} online, {outcome} by {who} offline; both kept")
                summary["conflicts"] += 1
        audit.log(conn, person, "sync_outcomes", f"export-{export_id}",
                  f"{summary['recorded']} recorded, {summary['duplicates']} already recorded, "
                  f"{summary['conflicts']} conflict(s), {len(summary['rejected'])} rejected"
                  + "".join(f"; {r}" for r in summary["rejected"]))
    return summary


def conflicts(conn, open_only=True):
    sql = """SELECT c.*, w.item, w.location, w.notice_id FROM outcome_conflicts c
             JOIN worklist_lines w ON w.worklist_line_id = c.worklist_line_id"""
    if open_only:
        sql += " WHERE c.resolved_at IS NULL"
    return [dict(r) for r in conn.execute(sql + " ORDER BY c.conflict_id")]


def resolve(conn, conflict_id, keep, person, note=""):
    """The manager decides which outcome stands: keep 'recorded' or 'offline'."""
    person = access.require(conn, person, "resolve_conflict")
    if keep not in ("recorded", "offline"):
        raise SyncError("choose which outcome to keep: recorded or offline")
    c = conn.execute("SELECT * FROM outcome_conflicts WHERE conflict_id = ?", (conflict_id,)).fetchone()
    if c is None or c["resolved_at"]:
        raise SyncError(f"conflict {conflict_id} does not exist or is already resolved")
    with db.transaction(conn):
        if keep == "offline":
            conn.execute("""UPDATE worklist_lines SET status = ?, outcome_by = ?, outcome_at = ?, outcome_note = ?
                            WHERE worklist_line_id = ?""",
                         (c["offline_outcome"], c["offline_by"], c["offline_at"], c["offline_note"],
                          c["worklist_line_id"]))
        chosen = c["offline_outcome"] if keep == "offline" else c["recorded_outcome"]
        conn.execute("UPDATE outcome_conflicts SET resolved_by = ?, resolved_at = ?, resolution = ? "
                     "WHERE conflict_id = ?", (person, audit.now(), f"kept {keep}: {chosen}", conflict_id))
        audit.log(conn, person, "resolve_conflict", f"worklist-{c['worklist_line_id']}",
                  f"conflict {conflict_id}: kept {keep} outcome {chosen}; other was "
                  f"{c['recorded_outcome'] if keep == 'offline' else c['offline_outcome']}"
                  + (f"; note: {note}" if note else ""))


OFFLINE_PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>__TITLE__</title>
<style>
body{margin:0;font:16px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;color:#1d2433;background:#f6f7f9}
header{background:#14213d;color:#fff;padding:12px 16px}
main{max-width:760px;margin:0 auto;padding:12px 16px 80px}
.card{background:#fff;border:1px solid #d9dee7;border-radius:8px;padding:12px 14px;margin:10px 0}
.k{color:#5b6475;font-size:13px}.src{font-family:ui-monospace,Consolas,monospace;background:#ffd36b;padding:0 3px;border-radius:3px}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:600;background:#eef1f6;color:#5b6475}
.c1{background:#fdeaea;color:#a32020}.done{background:#e7f5ec;color:#1e7a3c}
button{padding:8px 12px;border-radius:6px;border:1px solid #d9dee7;background:#fff;font:inherit;margin:4px 4px 0 0}
button.primary{background:#1f5fbf;color:#fff;border-color:#1f5fbf}
input{padding:8px;border:1px solid #d9dee7;border-radius:6px;font:inherit;width:100%;box-sizing:border-box;margin-top:6px}
.bar{position:fixed;left:0;right:0;bottom:0;background:#fff;border-top:1px solid #d9dee7;padding:10px 16px;text-align:center}
.warn{background:#fff4e0;color:#a15c00;padding:8px 12px;border-radius:8px}
</style></head><body>
<header><b>Offline shelf-check worklist</b> <span id="meta" class="k" style="color:#cfd8ea"></span></header>
<main>
<p class="warn">This page works with no connection. Your outcomes stay on this device until you press
<b>Save outcomes file</b> and hand that file to the manager to sync.</p>
<label class="k">Your name, exactly as registered<input id="who" autocomplete="name"></label>
<div id="lines"></div>
</main>
<div class="bar"><button class="primary" id="save">Save outcomes file</button> <span id="count" class="k"></span></div>
<script>
const DATA = __DATA__;
const KEY = "recall-offline-" + DATA.export_id;
let state = {};
try { state = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { state = {}; }
function persist() { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {} }
function esc(s) { const d = document.createElement("div"); d.textContent = s == null ? "" : String(s); return d.innerHTML; }
document.getElementById("meta").textContent = "export " + DATA.export_id + ", " + DATA.lines.length + " line(s)";
const who = document.getElementById("who");
try { who.value = localStorage.getItem("recall-offline-name") || ""; } catch (e) {}
who.addEventListener("input", () => { try { localStorage.setItem("recall-offline-name", who.value); } catch (e) {} });
function render() {
  const box = document.getElementById("lines"); box.innerHTML = "";
  DATA.lines.forEach(l => {
    const rec = state[l.worklist_line_id];
    const card = document.createElement("div"); card.className = "card";
    card.innerHTML = "<b>" + esc(l.item) + "</b> <span class='pill'>" + esc(l.kind) + "</span> " +
      (l.classification === "Class I" ? "<span class='pill c1'>Class I</span> " : "") +
      (rec ? "<span class='pill done'>" + esc(rec.outcome) + "</span>" : "") +
      "<div class='k'>line " + l.worklist_line_id + " &middot; " + esc(l.notice_id) + "</div>" +
      "<p><span class='k'>Where</span><br><b>" + esc(l.location) + "</b></p>" +
      "<p>" + esc(l.instruction) + "</p><span class='k'>Codes to look for</span><ul>" +
      l.look_for.map(c => "<li>" + esc(c.label) + " <b>" + esc(c.value) + "</b> <span class='src'>" +
        esc(c.source_text) + "</span></li>").join("") + "</ul>" +
      "<input placeholder='Note, e.g. units pulled' value='" + esc(rec ? rec.note : "") + "'>";
    DATA.outcomes.forEach(o => {
      const b = document.createElement("button"); b.textContent = o;
      if (o === "Found and pulled") b.className = "primary";
      b.onclick = () => {
        if (!who.value.trim()) { alert("Enter your name first."); who.focus(); return; }
        state[l.worklist_line_id] = { worklist_line_id: l.worklist_line_id, outcome: o, person: who.value.trim(),
          at: new Date().toISOString().replace(/\.\d+Z$/, "+00:00"), note: card.querySelector("input").value };
        persist(); render();
      };
      card.appendChild(b);
    });
    box.appendChild(card);
  });
  document.getElementById("count").textContent = Object.keys(state).length + " of " + DATA.lines.length + " recorded";
}
document.getElementById("save").onclick = () => {
  const out = { export_id: DATA.export_id, saved_at: new Date().toISOString(), outcomes: Object.values(state) };
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 2)], { type: "application/json" }));
  a.download = "outcomes-" + DATA.export_id + ".json"; a.click();
};
render();
</script></body></html>"""
