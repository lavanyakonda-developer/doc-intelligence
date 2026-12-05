"""Extended held-out test set: 128 more CUAD contracts -> split 'test_ext' in golden_set.csv.

The 22-doc test split gives CIs ~18 F1 points wide. These docs grow it to 150 for one
production-config run, without touching the 30 original rows, so every earlier comparison
(prompts, models, parsers, replicates) stays on the same docs.

Same pool as scripts/select_docs.py (CUAD, <= 60 pages, labels matched), minus the golden set.
Sampled per length bucket, proportional to the pool's mix, with a fixed seed. No type cap, no
positives constraint and no degraded subset: the point is an unselected, representative sample.

  uv run python scripts/select_extended.py          # rewrites only the test_ext rows ($0)
"""

import csv
import random
from collections import Counter

import tiktoken
from select_docs import BOOL_FIELDS, BUCKETS, CUAD, OUT, load_pool  # scripts/ is on sys.path

N_EXT = 128
SEED = 2026
SPLIT = "test_ext"
FIELDS = ["file", "label_filename", "split", "bucket", "pages", "tokens", "contract_type",
          "part", "degraded", *BOOL_FIELDS]  # fmt: skip
LUNA_USD_PER_DOC = 0.002  # measured, first uncached run (docs/COSTS.md)
MEAN_TOKENS_MEASURED = 13_500  # input tokens/doc behind that figure


def allocate(pool_counts: dict[str, int], n: int) -> dict[str, int]:
    """Split n across buckets proportionally to pool_counts (largest-remainder rounding)."""
    total = sum(pool_counts.values())
    exact = {b: n * c / total for b, c in pool_counts.items()}
    alloc = {b: int(x) for b, x in exact.items()}
    by_remainder = sorted(exact, key=lambda b: (exact[b] - alloc[b], b), reverse=True)
    for b in by_remainder[: n - sum(alloc.values())]:
        alloc[b] += 1
    return alloc


def sample(pool: list[dict], exclude: set[str], n: int, seed: int) -> list[dict]:
    """Deterministic for a given pool: candidates are sorted before the seeded draw."""
    cands = [d for d in pool if d["file"] not in exclude]
    alloc = allocate(Counter(d["bucket"] for d in cands), n)
    rng = random.Random(seed)
    picked = []
    for b in BUCKETS:
        in_bucket = sorted((d for d in cands if d["bucket"] == b), key=lambda d: d["file"])
        picked += rng.sample(in_bucket, alloc.get(b, 0))
    return picked


def estimate_usd(tokens: list[int]) -> float:
    return sum(LUNA_USD_PER_DOC * t / MEAN_TOKENS_MEASURED for t in tokens)


def main() -> None:
    with open(OUT, newline="") as f:
        existing = list(csv.DictReader(f))
    core = [r for r in existing if r["split"] != SPLIT]  # the original 30, kept byte-identical
    pool = load_pool()
    picked = sample(pool, {r["file"] for r in core}, N_EXT, SEED)

    enc = tiktoken.get_encoding("o200k_base")
    for d in picked:
        text = (CUAD / "full_contract_txt" / f"{d['file']}.txt").read_text(errors="ignore")
        d["tokens"] = len(enc.encode(text, disallowed_special=()))
        d["split"], d["degraded"] = SPLIT, False

    # Rewrite the file as core rows (re-serialized identically: same columns, CRLF) + new rows.
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(core)
        w.writerows(sorted(picked, key=lambda d: (d["bucket"], d["file"])))

    pool_mix = Counter(d["bucket"] for d in pool if d["file"] not in {r["file"] for r in core})
    tok = [d["tokens"] for d in picked]
    print(f"seed {SEED}: {len(picked)} docs -> {OUT.name} (split={SPLIT})")
    print("pool mix:", dict(pool_mix), "| picked:", dict(Counter(d["bucket"] for d in picked)))
    print("types:", len({d["contract_type"] for d in picked}), "distinct")
    print("positives:", {f: sum(d[f] for d in picked) for f in BOOL_FIELDS})
    print(f"tokens: total {sum(tok):,}  mean {sum(tok) // len(tok):,}  max {max(tok):,}")
    print(f"estimated gpt-6-luna extraction cost: ${estimate_usd(tok):.3f}")


if __name__ == "__main__":
    main()
