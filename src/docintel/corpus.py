"""One place that knows where CUAD files and our eval sets live (no hand-built paths elsewhere)."""

import csv
import json
from functools import cache
from pathlib import Path

from docintel.config import PROJECT_ROOT

CUAD = PROJECT_ROOT / "data" / "raw" / "CUAD_v1"
DEGRADED = PROJECT_ROOT / "data" / "degraded"
EVALSETS = PROJECT_ROOT / "evalsets"
CONDITIONS = ("clean", "light", "heavy")


@cache
def _pdf_index() -> dict[str, Path]:
    # CUAD mixes '.pdf' (199) and '.PDF' (311) extensions, so index by stem.
    return {
        p.stem: p for p in (CUAD / "full_contract_pdf").rglob("*") if p.suffix.lower() == ".pdf"
    }


def find_pdf(doc_id: str, condition: str = "clean") -> Path:
    if condition == "clean":
        return _pdf_index()[doc_id]
    path = DEGRADED / condition / f"{doc_id}.pdf"
    if not path.exists():
        raise FileNotFoundError(f"{path} (run `make degrade`)")
    return path


def reference_text(doc_id: str) -> str:
    return (CUAD / "full_contract_txt" / f"{doc_id}.txt").read_text(errors="ignore")


# The 30-doc golden set is split dev/test. EXTENDED_SPLIT holds the 128 extra held-out docs
# (scripts/select_extended.py) that grow the test set to 150 for tighter CIs. They are opt-in
# (extended=True) so every existing experiment keeps scoring exactly the original 30 docs.
CORE_SPLITS = ("dev", "test")
EXTENDED_SPLIT = "test_ext"


def golden_set(*, extended: bool = False) -> list[dict]:
    with open(EVALSETS / "golden_set.csv") as f:
        rows = list(csv.DictReader(f))
    return rows if extended else [r for r in rows if r["split"] in CORE_SPLITS]


def ground_truth(*, extended: bool = False) -> dict[str, dict]:
    lines = (EVALSETS / "ground_truth.jsonl").read_text().splitlines()
    items = [json.loads(line) for line in lines]
    return {i["doc_id"]: i for i in items if extended or i["split"] in CORE_SPLITS}
