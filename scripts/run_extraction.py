"""Run extraction for a config over a split, then score it.

  uv run python scripts/run_extraction.py --model gpt-6-luna --split dev
  uv run python scripts/run_extraction.py --model gpt-6.1-terra --split test
  uv run python scripts/run_extraction.py --model gpt-6-luna --parser vision-gpt-6-luna \
      --condition heavy --split degraded
  uv run python scripts/run_extraction.py --model gpt-6-luna --prompt extract_v3 \
      --split test_ext --parse --retry      # extended test set (128 docs), production config

Results are cached per (config, doc): re-running only pays for docs not done yet.
"""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

from docintel.corpus import EXTENDED_SPLIT, find_pdf, golden_set, ground_truth
from docintel.eval.score import format_table, score
from docintel.extraction.extractor import Extractor, RunConfig
from docintel.parsing.base import CACHE_DIR, ParseResult, parse_cached
from docintel.validation.pipeline import process


def load_parse(parser: str, condition: str, doc_id: str) -> str:
    path = CACHE_DIR / parser / condition / f"{doc_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"{path}: run scripts/run_parsers.py first")
    return ParseResult(**json.loads(path.read_text())).text


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--effort", default="low")
    ap.add_argument("--prompt", default="extract_v1")
    ap.add_argument("--parser", default="pypdf")
    ap.add_argument("--condition", default="clean")
    # "all" = the original 30 (dev + test); test_ext is only ever run explicitly.
    ap.add_argument(
        "--split", choices=["dev", "test", "all", "degraded", EXTENDED_SPLIT], default="dev"
    )
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--replicate", type=int, default=0)
    ap.add_argument("--schema", default="llm-v1", help="llm-v1 | llm-v1-value-first (ablation)")
    ap.add_argument("--parse", action="store_true", help="pypdf-parse docs missing from the cache")
    ap.add_argument(
        "--retry", action="store_true", help="validate + retry failing fields once (production)"
    )
    args = ap.parse_args()

    cfg = RunConfig(
        args.model,
        args.effort,
        args.prompt,
        args.parser,
        args.condition,
        args.replicate,
        args.schema,
    )
    golden = golden_set(extended=args.split == EXTENDED_SPLIT)
    if args.split == "degraded":
        docs = [d["file"] for d in golden if d["degraded"] == "True"]
    else:
        docs = [d["file"] for d in golden if args.split in ("all", d["split"])]

    if args.parse:
        assert (cfg.parser, cfg.condition) == ("pypdf", "clean"), "--parse is pypdf/clean only"
        from docintel.parsing.pypdf_parser import PypdfParser

        for d in docs:
            parse_cached(PypdfParser(), find_pdf(d), cfg.condition)
    ex = Extractor(cfg)
    texts = {d: load_parse(cfg.parser, cfg.condition, d) for d in docs}
    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(lambda d: ex.extract(d, texts[d]), docs))
    if args.retry:  # scoring stays on the first pass, as for every other run; this logs cost
        done = [process(ex, d, texts[d]) for d in docs]
        retried = [r for r in done if r.retry]
        print(
            f"retry: {len(retried)} docs retried, ${sum(r.retry.cost_usd for r in retried):.4f}"
            f" (new calls ${sum(r.retry.cost_usd for r in retried if not r.retry.cached):.4f}),"
            f" fixed {sum(len(r.fixed_by_retry) for r in done)}/"
            f"{sum(len(r.failed_before) for r in done)} failed fields"
        )

    print(f"run {cfg.run_id}  ({len(docs)} docs, split={args.split})")
    by_status = {}
    for r in results:
        by_status[r.status] = by_status.get(r.status, 0) + 1
        if r.status != "ok" or r.conversion_errors:
            print(f"  {r.status:10s} {r.doc_id[:45]:45s} {r.detail or ''} {r.conversion_errors}")
    cost = sum(r.cost_usd for r in results)
    secs = [r.seconds for r in results]
    print(
        f"status {by_status} | ${cost:.4f} total | in {sum(r.input_tokens for r in results):,}"
        f" (cached {sum(r.cached_tokens for r in results):,}) out "
        f"{sum(r.output_tokens for r in results):,} (reasoning "
        f"{sum(r.reasoning_tokens for r in results):,}) | latency mean {sum(secs) / len(secs):.1f}s"
        f" max {max(secs):.1f}s\n"
    )
    gt = {d: g for d, g in ground_truth(extended=True).items() if d in docs}
    print(format_table(score({r.doc_id: asdict(r) for r in results}, gt)))


if __name__ == "__main__":
    main()
