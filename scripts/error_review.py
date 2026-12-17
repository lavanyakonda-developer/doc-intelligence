"""Write every test error of the production run to evalsets/error_review.csv for human review.

Re-running keeps the human columns (draft_category, final_category, verdict, note) for rows that
still exist, keyed by (doc_id, field), so the review survives prompt/model changes.
Prints the category summary (final_category if reviewed, else draft, else auto).

  uv run python scripts/error_review.py
  uv run python scripts/error_review.py --split test_ext   # -> evalsets/error_review_ext.csv

The extended test set gets its own file, so error_review.csv stays the reviewed 22-doc set.
demo_url opens the contract in the demo; it is blank for docs the demo does not include
(everything in the extended set).
"""

import argparse
import csv
from collections import Counter
from pathlib import Path

from export_demo import key_for  # noqa: E402  (scripts/ is on sys.path)

from docintel.corpus import golden_set
from docintel.eval.db import connect
from docintel.eval.taxonomy import CATEGORIES, VERDICTS, error_rows

PRODUCTION = "6-luna-low-extract_v3-pypdf-clean-r0"
EVALSETS = Path(__file__).resolve().parents[1] / "evalsets"
CSV_BY_SPLIT = {
    "test": EVALSETS / "error_review.csv",
    "test_ext": EVALSETS / "error_review_ext.csv",
}
DEMO = "https://lavanyakonda-developer.github.io/doc-intelligence/#/c/"
HUMAN = ["draft_category", "final_category", "verdict", "note"]
COLUMNS = ["doc_id", "demo_url", "field", "outcomes", "auto_category", *HUMAN, "pred", "gold",
           "pred_evidence", "gold_evidence"]  # fmt: skip


def category(row: dict) -> str:
    return row.get("final_category") or row.get("draft_category") or row["auto_category"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=list(CSV_BY_SPLIT), default="test")
    args = ap.parse_args()
    CSV = CSV_BY_SPLIT[args.split]
    con = connect()
    (rid,) = con.execute(
        "SELECT run_id FROM runs WHERE starts_with(run_id, ?)", [PRODUCTION]
    ).fetchone()
    old = {}
    if CSV.exists():
        with open(CSV) as f:
            old = {(r["doc_id"], r["field"]): r for r in csv.DictReader(f)}
    in_demo = {g["file"] for g in golden_set()}  # the demo shows only the golden set
    rows = []
    for r in error_rows(con, rid, args.split):
        r["demo_url"] = DEMO + key_for(r["doc_id"]) if r["doc_id"] in in_demo else ""
        prev = old.get((r["doc_id"], r["field"]), {})
        for h in HUMAN:
            r[h] = prev.get(h, "")
        bad = [c for c in (r["draft_category"], r["final_category"]) if c and c not in CATEGORIES]
        if bad:
            raise SystemExit(f"unknown category {bad} for {r['doc_id']} / {r['field']}")
        if r["verdict"] and r["verdict"] not in VERDICTS:
            raise SystemExit(f"unknown verdict {r['verdict']!r} for {r['doc_id']} / {r['field']}")
        rows.append({k: (r[k] or "")[:600] for k in COLUMNS})
    with open(CSV, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    reviewed = sum(bool(r["final_category"]) for r in rows)
    print(f"{len(rows)} error rows -> {CSV.name} ({reviewed} human-reviewed)")
    for cat, n in Counter(category(r) for r in rows).most_common():
        print(f"  {cat:14s} {n}")


if __name__ == "__main__":
    main()
