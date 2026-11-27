"""Command line for the recall shelf-check prototype.

Run from the repository root. The quickest way to see everything working:
    python -m recall_check demo
    python -m recall_check --db data/local/demo.db review

The steps one at a time:
    python -m recall_check add-user --name "Your Name" --role manager
    python -m recall_check register
    python -m recall_check extract
    python -m recall_check import-purchases --by "Your Name"
    python -m recall_check match
    python -m recall_check review

Commands that act for a person (--by) ask for that person's password, and the
access gate checks their role.
"""

import argparse
import getpass
import os
import sys

from . import (access, audit, coordinator, db, extract, intake, matcher, offline, purchases, review, web,
               worklist)

NOTICE_FOLDER = os.path.join("data", "notices")
EXTRACTION_FOLDER = os.path.join("data", "extractions")
SAMPLE_PURCHASES = os.path.join("data", "store", "purchases_sample.csv")
DEMO_DB = os.path.join("data", "local", "demo.db")
DEMO_USERS = [("Demo Manager", "manager", "manager-demo"), ("Demo Floor", "floor", "floor-demo")]

# Sample notices: three whose code fields are quoted in the report, plus recent ones.
SAMPLE_SEARCHES = [
    ('code_info:"FG-M1MOT-UW"', 1),
    ('code_info:"632687615989"', 1),
    ('code_info:"635349 000390"', 1),
    ("report_date:[20250101 TO 20261231]", 20),
]


def signed_in(conn, name):
    """Ask for the person's password before acting in their name."""
    if not access.role_of(conn, name):
        sys.exit(f"{name} is not a registered user. A manager adds users with add-user.")
    password = getpass.getpass(f"Password for {name}: ")
    if not access.authenticate(conn, name, password):
        audit.log(conn, "E10 access gate", "deny", name, "command-line sign-in refused")
        conn.commit()
        sys.exit("Password not recognized. Nothing was recorded.")
    return name


# ---- notices ----------------------------------------------------------------

def cmd_fetch_samples(args):
    total = 0
    for search, limit in SAMPLE_SEARCHES:
        records = intake.fetch_openfda(search, limit)
        total += len(intake.save_records(records, NOTICE_FOLDER))
    print(f"Saved {total} notices to {NOTICE_FOLDER}")


def cmd_fetch(args):
    saved = intake.save_records(intake.fetch_openfda(args.search, args.limit), NOTICE_FOLDER)
    print(f"Saved {len(saved)} notices to {NOTICE_FOLDER}")


def cmd_register(args):
    conn = db.connect(args.db)
    count = 0
    for record in intake.load_records(args.folder):
        try:
            intake.register_openfda(conn, record)
            count += 1
        except intake.IntakeError as problem:
            print(f"Not registered: {problem}")
    print(f"{count} notices registered")


def cmd_upload(args):
    conn = db.connect(args.db)
    with open(args.file, encoding="utf-8") as handle:
        text = handle.read()
    intake.register_upload(conn, args.id, text, signed_in(conn, args.by), recalling_firm=args.firm,
                           classification=args.classification, expands_notice_id=args.expands)
    print(f"Registered {args.id}" + (f", which expands {args.expands}" if args.expands else ""))


def cmd_extract(args):
    conn = db.connect(args.db)
    if args.mode == "claude":
        extractor = extract.ClaudeExtractor()
    else:
        extractor = extract.ReplayExtractor(EXTRACTION_FOLDER)
    record_to = EXTRACTION_FOLDER if args.record else None
    ids = [args.id] if args.id else [r["notice_id"] for r in
                                     conn.execute("SELECT notice_id FROM notices ORDER BY notice_id")]
    for notice_id in ids:
        result = extract.extract_notice(conn, notice_id, extractor, record_to)
        if result.get("skipped"):
            print(f"{notice_id}: already extracted")
        elif result["status"] == "Extracted":
            print(f"{notice_id}: {result['kept']} values, {result['uninterpreted_share']:.0%} unread")
        else:
            print(f"{notice_id}: ROUTED TO MANAGER ({result['reason']})")
        if result.get("marked_stale"):
            s = result["marked_stale"]
            print(f"  {s['notice_id']} marked STALE: {len(s['added'])} code(s) added, {len(s['removed'])} removed, "
                  f"affected worklist lines: {', '.join(map(str, s['affected'])) or 'none'}")


def cmd_show(args):
    conn = db.connect(args.db)
    row = conn.execute("SELECT * FROM notices WHERE notice_id = ?", (args.id,)).fetchone()
    if row is None:
        sys.exit(f"{args.id} is not registered")
    print(f"{row['notice_id']}  {row['classification']}  {row['recalling_firm']}  [{row['case_status']}]")
    print(row["original_text"])
    print()
    for value in extract.values_for(conn, args.id):
        print(f"  {value['type']:<12} {value['value']:<28} from \"{value['source_text']}\" "
              f"at {value['span_start']}-{value['span_end']}")
    for unread in conn.execute("SELECT source_text FROM uninterpreted_text WHERE notice_id = ?", (args.id,)):
        print(f"  UNREAD       \"{unread['source_text']}\"")


# ---- purchases, matching, review --------------------------------------------

def cmd_import_purchases(args):
    conn = db.connect(args.db)
    _, accepted, rejected = purchases.import_csv(conn, args.file, signed_in(conn, args.by))
    print(f"{accepted} purchase lines loaded, {len(rejected)} rejected")
    for row in rejected:
        print(f"  row {row['row_number']}: {row['reason']}")


def cmd_match(args):
    conn = db.connect(args.db)
    results = [matcher.match_notice(conn, args.id)] if args.id else matcher.match_all(conn)
    for r in results:
        if "skipped" in r:
            print(f"{r['notice_id']}: not matched, {r['skipped']}")
        else:
            print(f"{r['notice_id']}: {r['result']}")


def cmd_candidates(args):
    conn = db.connect(args.db)
    ids = [args.id] if args.id else [r[0] for r in conn.execute(
        "SELECT DISTINCT notice_id FROM candidates ORDER BY notice_id")]
    for notice_id in ids:
        for c in review.candidates_for(conn, notice_id):
            print(f"[{c['candidate_id']}] {notice_id} tier {c['tier']} {c['status']:<20} "
                  f"{c['description']} ({c['shelf_location'] or 'no location'})")
            print(f"      {c['basis']}")


def cmd_decide(args):
    conn = db.connect(args.db)
    line_id = review.decide(conn, args.candidate, args.outcome, signed_in(conn, args.by), args.note)
    print(f"Candidate {args.candidate}: {args.outcome}, recorded for {args.by}"
          + (f"; worklist line {line_id} issued" if line_id else ""))


def cmd_worklist(args):
    conn = db.connect(args.db)
    for w in worklist.lines(conn, notice_id=args.id):
        print(f"[{w['worklist_line_id']}] {w['kind'].upper()}  {w['item']}  at {w['location']}  [{w['status']}]")
        print(f"      {w['instruction']}")
        print(f"      {w['last_received']}")
        for code in w["look_for"]:
            print(f"      {code['label']}: {code['value']}" + ("   <- on the invoice" if code.get("on_invoice") else ""))


def cmd_outcome(args):
    conn = db.connect(args.db)
    worklist.record_outcome(conn, args.line, args.outcome, signed_in(conn, args.by), args.note)
    print(f"Worklist line {args.line}: {args.outcome}, recorded for {args.by}")


# ---- coordinator ------------------------------------------------------------

def cmd_status(args):
    conn = db.connect(args.db)
    rows = conn.execute("SELECT notice_id, classification, case_status FROM notices ORDER BY notice_id").fetchall()
    for r in rows:
        t = coordinator.timing(conn, r["notice_id"])
        flag = "OVERDUE " if t["overdue"] else ""
        reviewed = f"reviewed {t['reviewed_at']:%Y-%m-%d %H:%M}" if t["reviewed_at"] else "not reviewed"
        print(f"{r['notice_id']:<20} {r['classification']:<10} {r['case_status']:<24} {flag}"
              f"target {t['target_hours']}h, due {t['due_at']:%Y-%m-%d %H:%M} UTC, {reviewed}")
        if args.blockers and r["case_status"] not in ("Complete", "Stale"):
            problems = coordinator.blockers(conn, r["notice_id"])
            print("      " + ("can be closed" if not problems else "open: " + "; ".join(problems)))


def cmd_complete(args):
    conn = db.connect(args.db)
    summary = coordinator.complete_recall(conn, args.id, signed_in(conn, args.by), args.note)
    print(f"{args.id} complete: {summary}")


# ---- offline worklist -------------------------------------------------------

def cmd_export_offline(args):
    conn = db.connect(args.db)
    export_id, page = offline.export(conn, signed_in(conn, args.by), args.id)
    path = args.out or os.path.join("data", "local", f"offline-worklist-{export_id}.html")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(page)
    print(f"Offline worklist written to {path}. Open it on any device; no connection is needed.")


def cmd_sync_outcomes(args):
    conn = db.connect(args.db)
    person = signed_in(conn, args.by)
    with open(args.file, encoding="utf-8") as handle:
        summary = offline.sync(conn, person, handle.read())
    print(f"{summary['recorded']} recorded, {summary['duplicates']} already recorded, "
          f"{summary['conflicts']} conflict(s) for the manager")
    for problem in summary["rejected"]:
        print(f"  rejected: {problem}")


def cmd_conflicts(args):
    conn = db.connect(args.db)
    for c in offline.conflicts(conn):
        print(f"[{c['conflict_id']}] line {c['worklist_line_id']} {c['item']}: online {c['recorded_outcome']} "
              f"by {c['recorded_by']}, offline {c['offline_outcome']} by {c['offline_by']} at {c['offline_at']}")


def cmd_resolve_conflict(args):
    conn = db.connect(args.db)
    offline.resolve(conn, args.conflict, args.keep, signed_in(conn, args.by), args.note)
    print(f"Conflict {args.conflict}: kept the {args.keep} outcome")


# ---- users, review screen, audit, demo -------------------------------------

def cmd_add_user(args):
    conn = db.connect(args.db)
    existing = access.users(conn)
    added_by = "setup"
    if any(u["role"] == "manager" for u in existing):
        if not args.by:
            sys.exit("A manager must add new users: pass --by with a manager's name.")
        added_by = access.require(conn, signed_in(conn, args.by), "manage_users")
    elif args.role != "manager":
        sys.exit("The first user must be a manager.")
    password = getpass.getpass(f"New password for {args.name}: ")
    if getpass.getpass("Type it again: ") != password:
        sys.exit("The passwords did not match. No user was added.")
    access.add_user(conn, args.name, args.role, password, added_by)
    print(f"Added {args.name} as {args.role}")


def cmd_users(args):
    conn = db.connect(args.db)
    for u in access.users(conn):
        print(f"{u['name']:<24} {u['role']:<8} {'active' if u['active'] else 'inactive'}")


def cmd_review(args):
    server = web.serve(args.db, args.port)
    print(f"Review workbench running at http://127.0.0.1:{args.port}  (press Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped")


def cmd_audit(args):
    conn = db.connect(args.db)
    entries = audit.trail(conn, args.id) if args.id else audit.entries(conn)
    for entry in entries:
        print(f"{entry['ts']}  {entry['actor']:<34} {entry['action']:<20} {entry['object_id']:<18} {entry['basis']}")


def cmd_demo(args):
    """Build a fresh demo database: demo users, all sample notices, the sample purchase file, matching."""
    path = args.db if args.db != db.DEFAULT_DB_PATH else DEMO_DB
    if os.path.exists(path):
        os.remove(path)
    conn = db.connect(path)
    for name, role, password in DEMO_USERS:
        access.add_user(conn, name, role, password, "demo setup")
    for record in intake.load_records(NOTICE_FOLDER):
        intake.register_openfda(conn, record)
    extractor = extract.ReplayExtractor(EXTRACTION_FOLDER)
    for (notice_id,) in conn.execute("SELECT notice_id FROM notices ORDER BY notice_id").fetchall():
        extract.extract_notice(conn, notice_id, extractor)
    purchases.import_csv(conn, SAMPLE_PURCHASES, DEMO_USERS[0][0])
    results = matcher.match_all(conn)
    with_candidates = sum(1 for r in results if r.get("total"))
    print(f"Demo database ready at {path}")
    print(f"  {len(results)} notices, {with_candidates} with candidates waiting for a decision")
    print("  Nothing has been decided: every candidate is Pending until a manager acts.")
    print("Demo sign-ins, for this local demo database only:")
    for name, role, password in DEMO_USERS:
        print(f"  {name:<14} role {role:<8} password {password}")
    print(f"Next: python -m recall_check --db {path} review   then open http://127.0.0.1:8000")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="recall_check", description="Recall shelf-check prototype")
    parser.add_argument("--db", default=db.DEFAULT_DB_PATH, help="database file")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("demo", help="build a ready-to-use demo database").set_defaults(func=cmd_demo)
    sub.add_parser("fetch-samples", help="download the sample notices from openFDA").set_defaults(func=cmd_fetch_samples)

    p = sub.add_parser("fetch", help="download notices matching an openFDA search")
    p.add_argument("--search", required=True)
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("register", help="register saved notices (FR-1)")
    p.add_argument("--folder", default=NOTICE_FOLDER)
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("upload", help="register a notice from a text file (manager)")
    p.add_argument("--id", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--by", required=True, help="manager uploading it")
    p.add_argument("--firm", default=intake.NOT_STATED)
    p.add_argument("--classification", default=intake.NOT_STATED)
    p.add_argument("--expands", help="notice ID this one expands or corrects (FR-11)")
    p.set_defaults(func=cmd_upload)

    p = sub.add_parser("extract", help="read codes from registered notices (FR-2, FR-3)")
    p.add_argument("--mode", choices=["replay", "claude"], default="replay",
                   help="replay saved Claude answers (default, no account needed) or call Claude")
    p.add_argument("--record", action="store_true", help="save Claude's answers for replay")
    p.add_argument("--id", help="one notice ID; default is all")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("show", help="show a notice and its extracted values")
    p.add_argument("id")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("import-purchases", help="load the store's purchase file (manager)")
    p.add_argument("--file", default=SAMPLE_PURCHASES)
    p.add_argument("--by", required=True, help="manager loading the file")
    p.set_defaults(func=cmd_import_purchases)

    p = sub.add_parser("match", help="match notices against purchase records (FR-4)")
    p.add_argument("--id", help="one notice ID; default is all")
    p.set_defaults(func=cmd_match)

    p = sub.add_parser("candidates", help="list candidate matches")
    p.add_argument("id", nargs="?")
    p.set_defaults(func=cmd_candidates)

    p = sub.add_parser("decide", help="record a decision on a candidate (manager)")
    p.add_argument("candidate", type=int)
    p.add_argument("outcome", choices=review.OUTCOMES)
    p.add_argument("--by", required=True)
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_decide)

    p = sub.add_parser("worklist", help="print the shelf-check worklist (FR-8)")
    p.add_argument("id", nargs="?")
    p.set_defaults(func=cmd_worklist)

    p = sub.add_parser("outcome", help="record what the shelf held for a worklist line")
    p.add_argument("line", type=int)
    p.add_argument("outcome", choices=worklist.OUTCOMES)
    p.add_argument("--by", required=True)
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_outcome)

    p = sub.add_parser("status", help="each recall's status and review target (NFR-1)")
    p.add_argument("--blockers", action="store_true", help="also show what keeps each recall open")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("complete", help="mark a recall complete (manager, FR-7)")
    p.add_argument("id")
    p.add_argument("--by", required=True)
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_complete)

    p = sub.add_parser("export-offline", help="write the open worklist as an offline page (NFR-13)")
    p.add_argument("--by", required=True)
    p.add_argument("--id", help="one notice ID; default is all open lines")
    p.add_argument("--out", help="where to write the file")
    p.set_defaults(func=cmd_export_offline)

    p = sub.add_parser("sync-outcomes", help="load an outcomes file saved by the offline page")
    p.add_argument("file")
    p.add_argument("--by", required=True)
    p.set_defaults(func=cmd_sync_outcomes)

    sub.add_parser("conflicts", help="list offline outcome conflicts").set_defaults(func=cmd_conflicts)

    p = sub.add_parser("resolve-conflict", help="choose which outcome stands (manager)")
    p.add_argument("conflict", type=int)
    p.add_argument("keep", choices=["recorded", "offline"])
    p.add_argument("--by", required=True)
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_resolve_conflict)

    p = sub.add_parser("add-user", help="add a manager or floor user (E10)")
    p.add_argument("--name", required=True)
    p.add_argument("--role", choices=access.ROLES, required=True)
    p.add_argument("--by", help="manager adding the user; not needed for the first manager")
    p.set_defaults(func=cmd_add_user)

    sub.add_parser("users", help="list users").set_defaults(func=cmd_users)

    p = sub.add_parser("review", help="open the review workbench in a browser (E8)")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("audit", help="print the audit log, or one recall's full trail")
    p.add_argument("id", nargs="?")
    p.set_defaults(func=cmd_audit)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except access.AccessDenied as problem:
        sys.exit(f"Refused by the access gate: {problem}. Nothing was recorded.")
    except (intake.IntakeError, purchases.ImportError_, review.DecisionError, worklist.WorklistError,
            coordinator.CoordinatorError, offline.SyncError) as problem:
        sys.exit(f"Not recorded: {problem}")


if __name__ == "__main__":
    main()
