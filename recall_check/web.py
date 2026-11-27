"""Review workbench, element E8 (FR-6, FR-7, NFR-1, NFR-13).

A small local web page served by Python's standard library. It listens on
127.0.0.1 only, so nothing outside this computer can reach it. Every page
except the sign-in page needs a signed-in user, and every action is checked
by the access gate (E10) against that user's role. The name written with a
decision is the signed-in user's, never a name typed into a form.

    python -m recall_check review          then open http://127.0.0.1:8000
"""

import email.parser
import email.policy
import html
import secrets
import sqlite3
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import access, audit, coordinator, db, matcher, offline, review, worklist

STYLE = """
:root { --ink:#1d2433; --muted:#5b6475; --line:#d9dee7; --bg:#f6f7f9; --card:#fff;
        --accent:#1f5fbf; --warn:#a15c00; --warnbg:#fff4e0; --bad:#a32020; --badbg:#fdeaea;
        --ok:#1e7a3c; --okbg:#e7f5ec; --mark:#fff0a8; --cand:#ffd36b; }
* { box-sizing:border-box; }
body { margin:0; font:15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; color:var(--ink); background:var(--bg); }
header { background:#14213d; color:#fff; padding:12px 24px; display:flex; gap:24px; align-items:center; flex-wrap:wrap; }
header b { font-size:16px; margin-right:12px; }
header a { color:#cfd8ea; text-decoration:none; } header a:hover { color:#fff; }
header .who { margin-left:auto; color:#cfd8ea; font-size:13px; }
main { max-width:1100px; margin:0 auto; padding:20px 16px 48px; }
h1 { font-size:22px; margin:8px 0 4px; } h2 { font-size:17px; margin:28px 0 8px; }
.sub { color:var(--muted); margin:0 0 16px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:14px 16px; margin:10px 0; }
table { width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--line); border-radius:8px; overflow:hidden; }
th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
th { background:#eef1f6; font-size:13px; color:var(--muted); font-weight:600; }
tr:last-child td { border-bottom:none; }
a { color:var(--accent); }
.pill { display:inline-block; padding:1px 8px; border-radius:999px; font-size:12px; font-weight:600; background:#eef1f6; color:var(--muted); white-space:nowrap; }
.c1 { background:var(--badbg); color:var(--bad); }
.warn { background:var(--warnbg); color:var(--warn); }
.ok { background:var(--okbg); color:var(--ok); }
.notice-text { white-space:pre-wrap; font-family:ui-monospace, Consolas, monospace; font-size:13px; background:#fbfbfc; border:1px solid var(--line); border-radius:6px; padding:12px; }
mark.v { background:var(--mark); } mark.c { background:var(--cand); outline:1px solid #d79b00; } mark.u { background:var(--badbg); text-decoration:underline wavy var(--bad); }
.legend span { margin-right:14px; font-size:13px; color:var(--muted); }
.grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(240px, 1fr)); gap:6px 18px; }
.k { color:var(--muted); font-size:13px; }
.basis { background:#f3f6fb; border-left:3px solid var(--accent); padding:6px 10px; margin:8px 0; font-size:14px; }
.src { font-family:ui-monospace, Consolas, monospace; font-size:13px; background:var(--cand); padding:0 3px; border-radius:3px; }
form.inline { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-top:10px; }
input[type=text], input[type=password] { padding:6px 8px; border:1px solid var(--line); border-radius:6px; font:inherit; min-width:0; }
button { padding:6px 12px; border-radius:6px; border:1px solid var(--line); background:#fff; font:inherit; cursor:pointer; }
button.primary { background:var(--accent); color:#fff; border-color:var(--accent); }
button.danger { color:var(--bad); }
.banner { padding:10px 14px; border-radius:8px; margin:10px 0; }
.codes li { margin:2px 0; }
.small { font-size:13px; color:var(--muted); }
.login { max-width:360px; margin:60px auto; }
.login input { width:100%; margin:6px 0 12px; }
@media (max-width:640px) { header { padding:10px 16px; gap:14px; } header .who { margin-left:0; } }
@media print { header, form.inline, .noprint { display:none; } body { background:#fff; } .card { break-inside:avoid; } }
"""

ON_INVOICE = ' <span class="pill ok">on the invoice</span>'


def esc(value):
    return html.escape("" if value is None else str(value))


def class_pill(classification):
    css = "pill c1" if classification == "Class I" else "pill"
    return f'<span class="{css}">{esc(classification)}</span>'


def status_pill(status):
    css = {"Routed to manager": "warn", "Worklist issued": "ok", "Confirmed": "ok", "Complete": "ok",
           "Needs-check-on-shelf": "warn", "Pending": "warn", "In review": "warn", "Open": "warn",
           "Found and pulled": "ok", "Could not verify": "c1", "Stale": "c1"}.get(status, "")
    return f'<span class="pill {css}">{esc(status)}</span>'


def page(title, body, user=None):
    links = ""
    if user:
        nav = [("/", "Notices", "view_review"), ("/worklist", "Worklist", "view_worklist"),
               ("/purchases", "Purchase records", "view_purchases"), ("/audit", "Audit log", "view_audit")]
        links = "".join(f'<a href="{href}">{label}</a>' for href, label, action in nav
                        if action in access.PERMISSIONS[user["role"]])
        links += (f'<span class="who">{esc(user["name"])}, {esc(user["role"])} &middot; '
                  f'<a href="/logout">Sign out</a></span>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)}</title>
<style>{STYLE}</style></head><body>
<header><b>Recall shelf check</b>{links}</header>
<main>{body}</main></body></html>"""


def highlight(text, values, candidate_ids, unread):
    """Mark extracted values, values a candidate matched on, and unread text in the notice."""
    marks = [None] * len(text)
    for start, end in ((u["span_start"], u["span_end"]) for u in unread if u["span_start"] is not None):
        for i in range(start, end):
            marks[i] = "u"
    for value in values:
        kind = "c" if value["value_id"] in candidate_ids else "v"
        for i in range(value["span_start"], value["span_end"]):
            if marks[i] != "c":
                marks[i] = kind
    out, i = [], 0
    while i < len(text):
        j = i
        while j < len(text) and marks[j] == marks[i]:
            j += 1
        chunk = esc(text[i:j])
        out.append(f'<mark class="{marks[i]}">{chunk}</mark>' if marks[i] else chunk)
        i = j
    return "".join(out)


def fmt_time(dt):
    return dt.strftime("%Y-%m-%d %H:%M UTC") if dt else ""


def due_cell(t, candidates=None):
    if candidates == 0 and t["matched_at"]:
        return '<span class="small">no candidate to review</span>'
    if t["overdue"]:
        return f'<span class="pill c1">overdue</span><br><span class="small">due {fmt_time(t["due_at"])}</span>'
    if t["reviewed_at"]:
        return f'<span class="small">reviewed {fmt_time(t["reviewed_at"])}</span>'
    return f'<span class="small">due {fmt_time(t["due_at"])}</span>'


# ---- pages ------------------------------------------------------------------

def login_page(message=""):
    note = f'<div class="banner warn">{esc(message)}</div>' if message else ""
    return page("Sign in", f"""<div class="card login"><h1>Sign in</h1>{note}
<form method="post" action="/login"><label class="k">Name<input type="text" name="name" autocomplete="username" required></label>
<label class="k">Password<input type="password" name="password" autocomplete="current-password" required></label>
<button class="primary">Sign in</button></form>
<p class="small">Users are added by the manager with <code>python -m recall_check add-user</code>.</p></div>""")


def notices_page(conn, user):
    rows = conn.execute("""
        SELECT n.*,
          (SELECT COUNT(*) FROM candidates c WHERE c.notice_id = n.notice_id) AS cands,
          (SELECT COUNT(*) FROM candidates c WHERE c.notice_id = n.notice_id AND c.status = 'Pending') AS pending,
          (SELECT COUNT(*) FROM worklist_lines w WHERE w.notice_id = n.notice_id AND w.status = 'Open') AS open_lines
        FROM notices n""").fetchall()
    timings = {r["notice_id"]: coordinator.timing(conn, r["notice_id"]) for r in rows}
    order = {"Class I": 0, "Class II": 1, "Class III": 2}
    rows = sorted(rows, key=lambda r: (r["case_status"] in ("Complete", "Stale"), order.get(r["classification"], 0),
                                       timings[r["notice_id"]]["due_at"]))
    overdue = sum(1 for t in timings.values() if t["overdue"])
    b = ['<h1>Recall notices</h1><p class="sub">Open recalls first, Class I at the top, then by due time. '
         'Every match is a candidate until a manager decides it.</p>']
    if overdue:
        b.append(f'<div class="banner c1">{overdue} recall(s) are past their review target.</div>')
    b.append("<table><tr><th>Notice</th><th>Class</th><th>Firm and product</th><th>Status</th>"
             "<th>Candidates</th><th>Open lines</th><th>Target</th></tr>")
    for r in rows:
        product = (r["product_description"] or r["code_info"] or "")[:90]
        pending = f' <span class="pill warn">{r["pending"]} to decide</span>' if r["pending"] else ""
        b.append(
            f'<tr><td><a href="/notice/{quote(r["notice_id"])}">{esc(r["notice_id"])}</a></td>'
            f'<td>{class_pill(r["classification"])}</td>'
            f'<td><b>{esc(r["recalling_firm"])}</b><br><span class="small">{esc(product)}</span></td>'
            f'<td>{status_pill(r["case_status"])}</td><td>{r["cands"]}{pending}</td><td>{r["open_lines"]}</td>'
            f'<td>{due_cell(timings[r["notice_id"]], r["cands"]) if r["case_status"] not in ("Complete", "Stale") else ""}</td></tr>')
    b.append("</table>")
    return page("Recall notices", "".join(b), user)


def notice_page(conn, notice_id, user):
    n = conn.execute("SELECT * FROM notices WHERE notice_id = ?", (notice_id,)).fetchone()
    if n is None:
        return None
    values = matcher.values_for(conn, notice_id)
    unread = [dict(r) for r in conn.execute("SELECT * FROM uninterpreted_text WHERE notice_id = ?", (notice_id,))]
    cands = review.candidates_for(conn, notice_id)
    matched_ids = {v["value_id"] for c in cands for v in c["matched"]}
    run = conn.execute("SELECT * FROM match_runs WHERE notice_id = ? ORDER BY run_id DESC LIMIT 1",
                       (notice_id,)).fetchone()
    t = coordinator.timing(conn, notice_id)

    b = [f'<h1>{esc(n["notice_id"])} {class_pill(n["classification"])} {status_pill(n["case_status"])}</h1>',
         f'<p class="sub">{esc(n["recalling_firm"])} &middot; initiated {esc(n["initiation_date"])} &middot; '
         f'{esc(n["source"])}, received {esc(n["received_at"])} &middot; review target '
         f'{t["target_hours"]} hours</p>']
    if n["expands_notice_id"]:
        b.append(f'<div class="banner warn">This notice expands or corrects '
                 f'<a href="/notice/{quote(n["expands_notice_id"])}">{esc(n["expands_notice_id"])}</a>.</div>')
    stale = coordinator.stale_info(conn, notice_id)
    if stale:
        codes = lambda items: ", ".join(f"{esc(v)}" for _, v in items) or "none"
        b.append(f'<div class="banner c1"><b>Stale.</b> Expanded by <a href="/notice/{quote(stale["superseded_by"])}">'
                 f'{esc(stale["superseded_by"])}</a> on {esc(stale["marked_at"])}. Codes added: {codes(stale["added_codes"])}. '
                 f'Codes removed: {codes(stale["removed_codes"])}. Worklist lines affected: '
                 f'{", ".join(map(str, stale["affected_lines"])) or "none"}. The worklist below is kept as it was.</div>')
    if n["case_status"] == "Routed to manager":
        reason = conn.execute("SELECT basis FROM audit_log WHERE object_id = ? AND action = 'route_to_manager' "
                              "ORDER BY entry_id DESC LIMIT 1", (notice_id,)).fetchone()
        b.append(f'<div class="banner warn">Routed to the manager: {esc(reason[0] if reason else "")}. '
                 'Read the original text below.</div>')
    closure = conn.execute("SELECT * FROM closures WHERE notice_id = ?", (notice_id,)).fetchone()
    if closure:
        b.append(f'<div class="banner ok"><b>Complete.</b> Closed by {esc(closure["person"])} at '
                 f'{esc(closure["closed_at"])}: {esc(closure["summary"])}'
                 f'{" &middot; " + esc(closure["note"]) if closure["note"] else ""}</div>')

    b.append('<h2>Notice text</h2><p class="legend"><span><mark class="v">extracted value</mark></span>'
             '<span><mark class="c">value a candidate matched on</mark></span>'
             '<span><mark class="u">text the extractor could not read</mark></span></p>')
    b.append(f'<div class="notice-text">{highlight(n["original_text"], values, matched_ids, unread)}</div>')
    if unread:
        b.append('<p class="small">Unread text, shown as written: '
                 + " &middot; ".join(f'"{esc(u["source_text"])}"' for u in unread) + "</p>")

    b.append("<h2>Candidates</h2>")
    if run is None:
        b.append('<p class="sub">Not matched yet. Run <code>python -m recall_check match</code>.</p>')
    elif not cands:
        b.append(f'<div class="banner warn">{matcher.NO_CANDIDATE} among the {run["lines_compared"]} purchase '
                 'lines on file. Product bought outside these records would not appear here.</div>')
    for c in cands:
        tier_text = {1: "Tier 1: code and lot or date", 2: "Tier 2: code only",
                     3: "Tier 3: described match"}[c["tier"]]
        certainty = '<span class="pill warn">lower certainty</span>' if c["certainty"] == "lower" else ""
        proposed = ('<span class="pill warn">matcher suggests needs-check-on-shelf</span>'
                    if c["proposed_status"] and c["status"] == "Pending" else "")
        b.append(f'<div class="card" id="c{c["candidate_id"]}"><b>Candidate {c["candidate_id"]}</b> '
                 f'{status_pill(c["status"])} <span class="pill">{tier_text}</span> {certainty} {proposed}')
        b.append('<div class="grid" style="margin-top:8px">'
                 f'<div><span class="k">Store item</span><br>{esc(c["description"])} '
                 f'{esc(c["brand"] or "")} {esc(c["pack_size"] or "")}</div>'
                 f'<div><span class="k">Where stocked</span><br>{esc(c["shelf_location"] or "not on invoice")}</div>'
                 f'<div><span class="k">Invoice</span><br>{esc(c["invoice_number"] or "")} from '
                 f'{esc(c["supplier"] or "")}, {esc(c["invoice_date"])}, qty {c["quantity"]}</div>'
                 f'<div><span class="k">On the invoice</span><br>code {esc(c["product_code"] or "none")}, '
                 f'lot {esc(c["lot_code"] or "none")}, best-by {esc(c["best_by"] or "none")}</div></div>')
        b.append(f'<div class="basis"><span class="k">Why it matched</span><br>{esc(c["basis"])}</div>')
        b.append('<div><span class="k">Matched on, with the notice text each value came from</span><ul class="codes">'
                 + "".join(f'<li>{esc(v["type"])} <b>{esc(v["value"])}</b> from <span class="src">'
                           f'{esc(v["source_text"])}</span> <span class="small">at characters '
                           f'{v["span_start"]}-{v["span_end"]}</span></li>' for v in c["matched"])
                 + "</ul></div>")
        if c["status"] == "Pending" and n["case_status"] != "Stale":
            b.append(f'<form class="inline" method="post" action="/decide">'
                     f'<input type="hidden" name="candidate_id" value="{c["candidate_id"]}">'
                     f'<input type="hidden" name="back" value="/notice/{quote(notice_id)}#c{c["candidate_id"]}">'
                     '<input type="text" name="note" placeholder="Note (optional)">'
                     '<button class="primary" name="outcome" value="Confirmed">Confirm</button>'
                     '<button name="outcome" value="Needs-check-on-shelf">Needs check on shelf</button>'
                     '<button class="danger" name="outcome" value="Rejected">Reject</button></form>')
        else:
            d = conn.execute("SELECT * FROM decisions WHERE candidate_id = ? ORDER BY decision_id DESC LIMIT 1",
                             (c["candidate_id"],)).fetchone()
            if d:
                b.append(f'<p class="small">Decided {esc(d["outcome"])} by <b>{esc(d["person"])}</b> at '
                         f'{esc(d["decided_at"])}{" &middot; " + esc(d["note"]) if d["note"] else ""}</p>')
        b.append("</div>")

    excl = review.exclusions_for(conn, notice_id)
    if excl:
        b.append('<h2>Compared and set aside</h2><p class="sub">These purchase lines share a code or '
                 'description with the notice, but what the invoice shows falls outside it.</p><table>'
                 "<tr><th>Invoice</th><th>Item</th><th>Reason</th></tr>")
        for e in excl:
            b.append(f'<tr><td>{esc(e["invoice_number"])}<br><span class="small">{esc(e["invoice_date"])}</span></td>'
                     f'<td>{esc(e["description"])}</td><td>{esc(e["reason"])}</td></tr>')
        b.append("</table>")

    if worklist.lines(conn, notice_id=notice_id):
        b.append(f'<h2>Worklist lines</h2><p class="sub"><a href="/worklist?notice={quote(notice_id)}">'
                 f'Open the worklist for this notice</a></p>')

    if n["case_status"] not in ("Complete", "Stale"):
        problems = coordinator.blockers(conn, notice_id)
        b.append("<h2>Close this recall</h2>")
        if problems:
            b.append('<p class="sub">Not yet: ' + esc("; ".join(problems)) + ".</p>")
        else:
            needs_note = coordinator.note_required(conn, notice_id)
            if needs_note:
                b.append(f'<p class="sub">A note is required: {esc(needs_note)}.</p>')
            b.append(f'<form class="inline" method="post" action="/complete">'
                     f'<input type="hidden" name="notice_id" value="{esc(notice_id)}">'
                     f'<input type="hidden" name="back" value="/notice/{quote(notice_id)}">'
                     f'<input type="text" name="note" placeholder="{"How it was handled (required)" if needs_note else "Note (optional)"}"'
                     f'{" required" if needs_note else ""}>'
                     '<button class="primary">Mark recall complete</button></form>')
    return page(f"{notice_id} review", "".join(b), user)


def worklist_page(conn, user, notice_id=None):
    lines = worklist.lines(conn, notice_id=notice_id)
    title = f"Shelf-check worklist{' for ' + notice_id if notice_id else ''}"
    b = [f"<h1>{esc(title)}</h1><p class='sub'>Every line comes from a decision a manager made. "
         "Record what the shelf held on each line. This page prints cleanly.</p>",
         '<div class="card noprint"><b>No connection on the floor?</b> '
         f'<a href="/offline{"?notice=" + quote(notice_id) if notice_id else ""}">Download the offline worklist</a>, '
         'a single file that works on any phone or tablet without a connection. Bring back the outcomes file it saves:'
         '<form class="inline" method="post" action="/sync" enctype="multipart/form-data">'
         '<input type="file" name="file" accept=".json,application/json" required>'
         '<button>Sync outcomes file</button></form></div>']
    if access.allowed(conn, user["name"], "resolve_conflict"):
        for c in offline.conflicts(conn):
            b.append(f'<div class="card"><span class="pill c1">Conflict {c["conflict_id"]}</span> <b>{esc(c["item"])}</b> '
                     f'at {esc(c["location"])}, line {c["worklist_line_id"]}<br>Recorded online: <b>{esc(c["recorded_outcome"])}</b> '
                     f'by {esc(c["recorded_by"])}. Recorded offline: <b>{esc(c["offline_outcome"])}</b> by '
                     f'{esc(c["offline_by"])} at {esc(c["offline_at"])}{" (" + esc(c["offline_note"]) + ")" if c["offline_note"] else ""}.'
                     f'<form class="inline" method="post" action="/resolve">'
                     f'<input type="hidden" name="conflict_id" value="{c["conflict_id"]}">'
                     '<input type="hidden" name="back" value="/worklist">'
                     '<input type="text" name="note" placeholder="Note (optional)">'
                     '<button name="keep" value="recorded">Keep online outcome</button>'
                     '<button name="keep" value="offline">Keep offline outcome</button></form></div>')
    if not lines:
        b.append('<p class="sub">No worklist lines yet. Lines appear when a candidate is confirmed or '
                 'marked needs-check-on-shelf.</p>')
    for w in lines:
        b.append(f'<div class="card"><b>{esc(w["item"])}</b> '
                 f'<span class="pill {"ok" if w["kind"] == "Pull" else "warn"}">{esc(w["kind"])}</span> '
                 f'{status_pill(w["status"])} {class_pill(w["classification"])} '
                 f'<span class="small">line {w["worklist_line_id"]} &middot; {esc(w["notice_id"])}</span>')
        b.append(f'<div class="grid" style="margin-top:8px"><div><span class="k">Where</span><br>'
                 f'<b>{esc(w["location"])}</b></div><div><span class="k">Quantity received</span><br>'
                 f'{esc(w["last_received"])}</div></div>')
        b.append(f'<div class="basis">{esc(w["instruction"])}</div><span class="k">Codes to look for</span>'
                 '<ul class="codes">' + "".join(
                     f'<li>{esc(code["label"])} <b>{esc(code["value"])}</b> <span class="small">notice text: '
                     f'<span class="src">{esc(code["source_text"])}</span></span>'
                     f'{ON_INVOICE if code.get("on_invoice") else ""}</li>'
                     for code in w["look_for"])
                 + "</ul>")
        if w["status"] == "Open":
            b.append(f'<form class="inline" method="post" action="/outcome">'
                     f'<input type="hidden" name="worklist_line_id" value="{w["worklist_line_id"]}">'
                     f'<input type="hidden" name="back" value="/worklist{"?notice=" + quote(notice_id) if notice_id else ""}">'
                     '<input type="text" name="note" placeholder="Note, e.g. units pulled">'
                     '<button class="primary" name="outcome" value="Found and pulled">Found and pulled</button>'
                     '<button name="outcome" value="None found">None found</button>'
                     '<button class="danger" name="outcome" value="Could not verify">Could not verify</button></form>')
        else:
            b.append(f'<p class="small">{esc(w["status"])}, recorded by <b>{esc(w["outcome_by"])}</b> at '
                     f'{esc(w["outcome_at"])}{" &middot; " + esc(w["outcome_note"]) if w["outcome_note"] else ""}</p>')
        b.append("</div>")
    return page(title, "".join(b), user)


def purchases_page(conn, user):
    imports = conn.execute("SELECT * FROM purchase_imports ORDER BY import_id").fetchall()
    b = ['<h1>Purchase records</h1><p class="sub">Invoice lines loaded into the purchase record store (E4). '
         'They stay on this computer and only managers can see them.</p>']
    for imp in imports:
        b.append(f'<div class="card"><b>{esc(imp["file_name"])}</b> loaded by {esc(imp["imported_by"])} at '
                 f'{esc(imp["imported_at"])}: {imp["accepted"]} lines loaded, {imp["rejected"]} rejected.')
        rejected = conn.execute("SELECT * FROM rejected_rows WHERE import_id = ?", (imp["import_id"],)).fetchall()
        if rejected:
            b.append('<ul>' + "".join(f'<li>Row {r["row_number"]}: {esc(r["reason"])}</li>' for r in rejected) + "</ul>")
        b.append("</div>")
    b.append("<table><tr><th>#</th><th>Invoice</th><th>Item</th><th>Code</th><th>Lot</th><th>Best by</th>"
             "<th>Qty</th><th>Location</th></tr>")
    for p in conn.execute("SELECT * FROM purchase_lines ORDER BY line_id"):
        b.append(f'<tr><td>{p["line_id"]}</td><td>{esc(p["invoice_date"])}<br><span class="small">'
                 f'{esc(p["invoice_number"])}</span></td><td>{esc(p["description"])}<br><span class="small">'
                 f'{esc(p["brand"] or "")} {esc(p["pack_size"] or "")}</span></td><td>{esc(p["product_code"] or "")}</td>'
                 f'<td>{esc(p["lot_code"] or "")}</td><td>{esc(p["best_by"] or "")}</td><td>{p["quantity"]}</td>'
                 f'<td>{esc(p["shelf_location"] or "")}</td></tr>')
    b.append("</table>")
    return page("Purchase records", "".join(b), user)


def audit_page(conn, user):
    b = ['<h1>Audit log</h1><p class="sub">Append-only. The database refuses any edit or deletion.</p>'
         "<table><tr><th>Time (UTC)</th><th>Actor</th><th>Action</th><th>Object</th><th>Basis</th></tr>"]
    for e in reversed(audit.entries(conn)):
        b.append(f'<tr><td class="small">{esc(e["ts"])}</td><td>{esc(e["actor"])}</td><td>{esc(e["action"])}</td>'
                 f'<td>{esc(e["object_id"])}</td><td class="small">{esc(e["basis"])}</td></tr>')
    b.append("</table>")
    return page("Audit log", "".join(b), user)


# ---- server -----------------------------------------------------------------

def _upload(headers, body):
    """Read the first file field from a multipart form body."""
    message = email.parser.BytesParser(policy=email.policy.default).parsebytes(
        b"Content-Type: " + headers.get("Content-Type", "").encode("latin-1") + b"\r\n\r\n" + body)
    for part in message.iter_parts():
        if part.get_filename() is not None:
            return part.get_payload(decode=True) or b""
    return None


def make_handler(db_path):
    sessions = {}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        def _user(self, conn):
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            token = cookie["session"].value if "session" in cookie else None
            with lock:
                name = sessions.get(token)
            if not name:
                return None
            row = conn.execute("SELECT name, role FROM users WHERE name = ? AND active = 1", (name,)).fetchone()
            return dict(row) if row else None

        def _send(self, status, body, extra=None, content_type="text/html; charset=utf-8"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cache-Control", "no-store")
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self, where, cookie=None):
            self.send_response(303)
            self.send_header("Location", where)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()

        def _error(self, status, message, back="/", user=None):
            self._send(status, page("Not recorded", f'<div class="banner warn"><b>Nothing was recorded.</b> '
                                    f'{esc(message)}</div><p><a href="{esc(back)}">Go back</a></p>', user))

        def _gate(self, conn, user, action):
            if user is None:
                self._redirect("/login")
                return False
            if not access.allowed(conn, user["name"], action):
                self._error(403, "Your role cannot open this page.", "/worklist", user)
                return False
            return True

        def do_GET(self):
            url = urlparse(self.path)
            conn = db.connect(db_path)
            try:
                if url.path == "/login":
                    return self._send(200, login_page())
                if url.path == "/logout":
                    cookie = SimpleCookie(self.headers.get("Cookie", ""))
                    with lock:
                        sessions.pop(cookie["session"].value if "session" in cookie else None, None)
                    return self._redirect("/login", "session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
                user = self._user(conn)
                if url.path == "/" and user and user["role"] == "floor":
                    return self._redirect("/worklist")
                if url.path == "/":
                    if self._gate(conn, user, "view_review"):
                        self._send(200, notices_page(conn, user))
                elif url.path.startswith("/notice/"):
                    if self._gate(conn, user, "view_review"):
                        body = notice_page(conn, unquote(url.path[len("/notice/"):]), user)
                        self._send(200, body) if body else self._error(404, "No such notice.", "/", user)
                elif url.path == "/worklist":
                    if self._gate(conn, user, "view_worklist"):
                        notice = parse_qs(url.query).get("notice", [None])[0]
                        self._send(200, worklist_page(conn, user, notice))
                elif url.path == "/offline":
                    if self._gate(conn, user, "view_worklist"):
                        notice = parse_qs(url.query).get("notice", [None])[0]
                        export_id, body = offline.export(conn, user["name"], notice)
                        self._send(200, body, {"Content-Disposition":
                                               f'attachment; filename="offline-worklist-{export_id}.html"'})
                elif url.path == "/purchases":
                    if self._gate(conn, user, "view_purchases"):
                        self._send(200, purchases_page(conn, user))
                elif url.path == "/audit":
                    if self._gate(conn, user, "view_audit"):
                        self._send(200, audit_page(conn, user))
                else:
                    self._error(404, "No such page.", "/", user)
            finally:
                conn.close()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            conn = db.connect(db_path)
            try:
                if self.path == "/login":
                    form = {k: v[0] for k, v in parse_qs(body.decode("utf-8")).items()}
                    user = access.authenticate(conn, form.get("name", ""), form.get("password", ""))
                    if not user:
                        audit.log(conn, "E10 access gate", "deny", (form.get("name") or "(no name)").strip(),
                                  "sign-in refused")
                        conn.commit()
                        return self._send(401, login_page("Name or password not recognized."))
                    token = secrets.token_urlsafe(32)
                    with lock:
                        sessions[token] = user["name"]
                    audit.log(conn, user["name"], "sign_in", f"user-{user['name']}", "review workbench")
                    conn.commit()
                    return self._redirect("/", f"session={token}; Path=/; HttpOnly; SameSite=Strict")

                user = self._user(conn)
                if user is None:
                    return self._redirect("/login")
                if self.path == "/sync":
                    data = _upload(self.headers, body)
                    if data is None:
                        return self._error(400, "No file was attached.", "/worklist", user)
                    summary = offline.sync(conn, user["name"], data)
                    rejected = "".join(f"<li>{esc(r)}</li>" for r in summary["rejected"])
                    return self._send(200, page("Synced", f'<div class="banner ok">Synced: {summary["recorded"]} '
                                                f'recorded, {summary["duplicates"]} already recorded, '
                                                f'{summary["conflicts"]} conflict(s) for the manager.</div>'
                                                + (f"<p>Rejected:</p><ul>{rejected}</ul>" if rejected else "")
                                                + '<p><a href="/worklist">Back to the worklist</a></p>', user))

                form = {k: v[0] for k, v in parse_qs(body.decode("utf-8")).items()}
                back = form.get("back", "/")
                if not back.startswith("/") or back.startswith("//"):
                    back = "/"
                if self.path == "/decide":
                    review.decide(conn, int(form.get("candidate_id", 0)), form.get("outcome", ""),
                                  user["name"], form.get("note", ""))
                elif self.path == "/outcome":
                    worklist.record_outcome(conn, int(form.get("worklist_line_id", 0)), form.get("outcome", ""),
                                            user["name"], form.get("note", ""))
                elif self.path == "/complete":
                    coordinator.complete_recall(conn, form.get("notice_id", ""), user["name"], form.get("note", ""))
                elif self.path == "/resolve":
                    offline.resolve(conn, int(form.get("conflict_id", 0)), form.get("keep", ""), user["name"],
                                    form.get("note", ""))
                else:
                    return self._error(404, "No such action.", "/", user)
                self._redirect(back)
            except access.AccessDenied as problem:
                conn.rollback()
                self._error(403, str(problem), "/", None)
            except (review.DecisionError, worklist.WorklistError, coordinator.CoordinatorError,
                    offline.SyncError, ValueError, sqlite3.Error) as problem:
                conn.rollback()
                self._error(400, str(problem), "/")
            finally:
                conn.close()

    return Handler


def serve(db_path, port=8000):
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(db_path))
