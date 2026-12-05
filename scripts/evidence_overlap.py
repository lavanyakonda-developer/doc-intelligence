"""Quote accuracy: does the model's evidence quote point at the clause the lawyers highlighted?

Grounding (validation layer 2) only proves a quote exists somewhere in the document. This
checks it is the RIGHT passage: each model quote and each CUAD highlight is located in the
same parsed text, and we measure character overlap between the two sets of intervals.

  hit        model quote overlaps a lawyer highlight at all
  coverage   share of highlighted characters inside the model's quotes (recall-like)
  precision  share of quoted characters inside a highlight (how much extra text was quoted)

Scope: fields where the model returned a value AND CUAD highlighted a span, shipped config,
from the committed demo export (pypdf text). Parties are excluded: their quote is stitched
from the preamble and signature block by design. $0, no API calls.

  uv run python scripts/evidence_overlap.py [--split test|all]
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from docintel.schema.evidence import NormalizedDoc, split_spans
from docintel.schema.fields import FIELDS

ROOT = Path(__file__).resolve().parents[1]
TYPE = {f.name: f.type for f in FIELDS}


def merge(iv):
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def inter(x, y):
    i = j = tot = 0
    while i < len(x) and j < len(y):
        lo, hi = max(x[i][0], y[j][0]), min(x[i][1], y[j][1])
        tot += max(0, hi - lo)
        if x[i][1] < y[j][1]:
            i += 1
        else:
            j += 1
    return tot


def size(iv):
    return sum(b - a for a, b in iv)


def present(v):
    return v not in (None, False, [], "")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["test", "dev", "all"])
    ap.add_argument("--rows", type=Path, help="write per-field rows as JSON")
    args = ap.parse_args()
    gt = {}
    for line in open(ROOT / "evalsets" / "ground_truth.jsonl"):
        g = json.loads(line)
        gt[g["doc_id"]] = g
    rows, unlocated = [], defaultdict(int)
    for f in sorted((ROOT / "web/public/data/contracts").glob("*.json")):
        d = json.load(open(f))
        res, truth = d["result"], d["truth"]
        g = gt[res["doc_id"]]
        if args.split != "all" and g["split"] != args.split:
            continue
        doc = NormalizedDoc(res["text"])
        for name, t in truth.items():
            if TYPE[name] == "entity_list" or t["outcome"] == "excluded":
                continue
            pred, gold = res["record"][name], g["record"][name]
            if not (present(pred["value"]) and pred.get("evidence")):
                continue
            if not (present(gold["value"]) and gold.get("evidence")):
                continue
            mlocs = doc.locate_all(pred["evidence"])
            glocs = [doc.locate_long(s) for s in split_spans(gold["evidence"])]
            glocs = [x for x in glocs if x]
            if not mlocs:
                unlocated["model"] += 1
                continue
            if not glocs:
                unlocated["gold"] += 1
                continue
            m = merge([[x.start, x.end] for x in mlocs])
            gl = merge([[x.start, x.end] for x in glocs])
            ov = inter(m, gl)
            rows.append(
                {
                    "doc_id": res["doc_id"], "field": name, "type": TYPE[name],
                    "correct": t["outcome"] == "correct", "hit": ov > 0,
                    "coverage": ov / size(gl), "precision": ov / size(m),
                }
            )  # fmt: skip

    def line(label, rs):
        if not rs:
            return
        n = len(rs)
        hit = sum(r["hit"] for r in rs) / n
        cov = sum(r["coverage"] for r in rs) / n
        prec = sum(r["precision"] for r in rs) / n
        print(f"| {label} | {n} | {100 * hit:.1f}% | {100 * cov:.1f}% | {100 * prec:.1f}% |")

    print(f"split={args.split}; not located: {dict(unlocated)}\n")
    print(
        "| group | fields | quote overlaps highlight | highlight covered | quote inside highlight |"
    )
    print("|---|---|---|---|---|")
    line("all", rows)
    line("value correct", [r for r in rows if r["correct"]])
    line("value wrong", [r for r in rows if not r["correct"]])
    for ty in sorted({r["type"] for r in rows}):
        line(f"type: {ty}", [r for r in rows if r["type"] == ty])
    misses = [r for r in rows if not r["hit"]]
    print(f"\nno overlap ({len(misses)}):")
    for r in misses:
        print(f"  {'ok ' if r['correct'] else 'BAD'} {r['field']:22s} {r['doc_id'][:60]}")
    if args.rows:
        args.rows.write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
