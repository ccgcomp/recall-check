# Recall Shelf-Check

[![tests](https://github.com/ccgcomp/recall-check/actions/workflows/tests.yml/badge.svg)](https://github.com/ccgcomp/recall-check/actions/workflows/tests.yml)

AI-assisted recall notice matching for store-level shelf checks. CEN 4010 Final Project, Cody Graham.

## Purpose
When a store receives a food recall notice, nothing connects the notice to what is on its shelves. This prototype reads the product codes, lot codes and dates from a recall notice, matches them against the store's purchase records, and gives a named person a shelf-check worklist to confirm. It never decides that a product is safe, never tells a store it is clear, and contacts no one outside the store.

![A shelf-check worklist line in the review workbench: where the item is stocked, the codes to look for with the notice text each came from, and buttons to record what the shelf held](docs/screenshots/review-workbench.png)

*A worklist line in the review workbench, from the demo.*

## Architecture
Built on the Document Intelligence pipeline from the CEN 4010 Guide to Canonical Architectures, with case follow-through from the Case and Workflow pipeline. The full design is in the Solution Design Report.

| Element | Code | Status |
|:--|:--|:--|
| E1 Notice intake | `recall_check/intake.py` | Built |
| E2 Notice store | `recall_check/db.py` | Built |
| E3 Code extraction, the only AI part | `recall_check/extract.py` | Built |
| E4 Purchase record store | `recall_check/purchases.py` | Built |
| E5 Rule-based matcher, tiers 1 to 3, no AI | `recall_check/matcher.py` | Built |
| E6 Candidate and review store | `recall_check/review.py` | Built |
| E7 Coordinator: closing, staleness, review targets | `recall_check/coordinator.py` | Built |
| E8 Review workbench, local web page | `recall_check/web.py` | Built |
| E9 Worklist composer, and the offline worklist | `recall_check/worklist.py`, `recall_check/offline.py` | Built |
| E10 Access gate: sign-in and roles | `recall_check/access.py` | Built |
| E11 Audit log, append-only | `recall_check/audit.py` | Built |

The whole prototype is one Python program and one SQLite database file on one computer. The review page is served only on `127.0.0.1`, so nothing outside that computer can reach it. Where the build differs from the design, the change and its reason are recorded in [docs/DESIGN_CHANGES.md](docs/DESIGN_CHANGES.md).

## Setup
Requires Python 3.10 or newer. No packages to install.

```
git clone https://github.com/ccgcomp/recall-check.git
cd recall-check
```

## Quick demo
```
python -m recall_check demo
python -m recall_check --db data/local/demo.db review
```

Open http://127.0.0.1:8000 and sign in as **Demo Manager**, password `manager-demo`. These sign-ins exist only in the local demo database that `demo` builds; it is rebuilt from scratch each time you run it.

A path through the demo that shows the normal and the exception cases:

1. **Notices.** The list puts open Class I recalls first, with each one's review target.
2. **Open H-0088-2025.** The notice text is highlighted where each code came from. One purchase line is a candidate; a second delivery of the same cookies is listed under *Compared and set aside* because its lot is not on the notice.
3. **Confirm the candidate.** A *Pull* line appears on the worklist.
4. **Open H-0552-2026 and choose *Needs check on shelf*.** The invoice shows no lot, so the line becomes a *Check on shelf* line telling the person at the shelf what to read on each package.
5. **Sign out and sign in as Demo Floor**, password `floor-demo`. The floor role sees only the worklist. Record *Found and pulled* on one line and *Could not verify* on the other; *Could not verify* sends the recall back to the manager.
6. **Try the offline worklist.** On the worklist page, download the offline worklist. It opens on any phone or tablet with no connection, records outcomes, and saves an outcomes file to sync back.
7. **Sign in as the manager again and close H-0088-2025.** Closing is refused while anything is undecided or open, and the reason is shown.
8. **Expand a completed recall.** Stop the review page with Ctrl+C, then run:
   ```
   python -m recall_check --db data/local/demo.db upload --id SAMPLE-H-0088-EXP --file data/samples/expansion-H-0088.txt --expands H-0088-2025 --classification "Class II" --by "Demo Manager"
   python -m recall_check --db data/local/demo.db extract --id SAMPLE-H-0088-EXP
   python -m recall_check --db data/local/demo.db match
   ```
   H-0088-2025 is marked **Stale**, with the added lots and the affected worklist line named, and the delivery that was set aside before is now a candidate under the expansion. The expansion is a made-up sample, labelled as such in its text.
9. **Audit log.** `python -m recall_check --db data/local/demo.db audit H-0088-2025` prints the whole recall, rebuilt from the log alone.

## Configuration
Code extraction runs in one of two modes:

- `replay`, the default. Replays answers Claude gave earlier for the sample notices, saved in `data/extractions`. Needs no Claude account.
- `claude`. Calls Claude through the Claude Code command line using your own Claude login. Requires [Claude Code](https://code.claude.com/docs/en/setup) and a paid Claude plan. No API key is used.

Review targets by FDA class are set in `TARGET_HOURS` in `recall_check/coordinator.py`.

## Run with your own data
```
python -m recall_check add-user --name "Your Name" --role manager   # the first user must be a manager
python -m recall_check fetch-samples     # download sample notices from openFDA
python -m recall_check register          # register them (FR-1)
python -m recall_check extract           # read their codes, replay mode
python -m recall_check import-purchases --file your.csv --by "Your Name"
python -m recall_check match             # match notices against purchases (FR-4)
python -m recall_check review            # open http://127.0.0.1:8000
```

Commands that act for a person (`--by`) ask for that person's password. Everything on the review page also works from the command line: `candidates`, `decide`, `worklist`, `outcome`, `status`, `complete`, `export-offline`, `sync-outcomes`, `conflicts`, `resolve-conflict`, `users` and `audit`. Run `python -m recall_check <command> --help` for each.

The purchase file is a CSV with the columns `invoice_date, supplier, invoice_number, product_code, description, brand, pack_size, quantity, lot_code, best_by, shelf_location`. Only `invoice_date`, `description` and `quantity` are required. Dates are written YYYY-MM-DD. `data/store/purchases_sample.csv` is an example.

To start over, delete `data/local/recall.db`.

## Test
```
python -m unittest -v
```

81 tests, including the five end-to-end scenarios SC-1 to SC-5 in `tests/test_scenarios.py` and a test that runs the review page over HTTP. They need no network and no Claude account. The hand spot check of the AI's extraction on six real notices, required by NFR-5, is in [docs/SPOT_CHECK.md](docs/SPOT_CHECK.md).

## Data
Recall notices are public records from the [openFDA food enforcement endpoint](https://open.fda.gov/apis/food/enforcement/). Store purchase records in `data/store/purchases_sample.csv` are made up. Some rows are written to match the real notices, some are near misses, and two are deliberately invalid to show rejected rows. Made-up product codes start with 2. GS1 reserves that prefix for restricted circulation numbers, which are not global product codes, so these codes do not point at a real brand's product ([GS1 summary of prefixes 02 and 20 to 29](https://www.gs1.org/docs/barcodes/SummaryOfGS1MOPrefixes20-29.pdf)). `data/samples/expansion-H-0088.txt` is a made-up expansion notice for scenario SC-5, and its replay answer in `data/extractions` was written by hand, not by Claude. No real store data, personal data, credentials or keys are stored in this repository; users and their password hashes live only in the local database, which is not committed.

## Known limitations
- **Matching is by fixed rules.** A product whose invoice description is worded very differently from the notice can be missed. Description matches are marked lower certainty for this reason.
- **Replay is a snapshot.** Replay mode reproduces Claude's answers from November 12, 2026. A new Claude call can read a notice differently.
- **No encryption at rest.** The database file is not encrypted by the prototype (NFR-8). Run it on a computer with disk encryption turned on, such as BitLocker or FileVault.
- **No HTTPS.** The review page uses plain HTTP and is reachable only from the same computer. A multi-computer deployment would need HTTPS.
- **Sign-ins last until the review page stops.** Sessions are kept in memory and have no idle timeout.
- **Offline names are typed, not signed in.** The offline page cannot check a password. On sync, each name must belong to a registered user who may record outcomes, and the person syncing is recorded too.
- **A decision is final.** A decision on a candidate cannot be corrected in the prototype.
- **One store, one computer.** The design's unit of work is one store location, and the prototype does not share data between computers.
- **Not built by design:** FR-9, the purchasing hold and returns flag.

## AI assistance
Claude helped draft the code, tests and documentation, and every draft was run and checked before it was kept. Inside the prototype, AI is used in one place only: reading codes out of a notice. [docs/AI_ASSISTANCE.md](docs/AI_ASSISTANCE.md) records what AI did, what was checked, and what was rejected or revised.

## Repository
https://github.com/ccgcomp/recall-check
