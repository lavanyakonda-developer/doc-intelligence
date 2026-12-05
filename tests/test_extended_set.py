"""Extended test set (test_ext): selection logic, opt-in loading, multi-split report helpers."""

import sys
from pathlib import Path

import duckdb
import pytest

from docintel.corpus import EXTENDED_SPLIT, golden_set, ground_truth

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from eval_report import splits_counts_by, splits_list_macro  # noqa: E402
from select_extended import allocate, estimate_usd, sample  # noqa: E402

# --- selection -----------------------------------------------------------------------------


def test_allocate_is_proportional_and_exact():
    alloc = allocate({"short": 170, "medium": 213, "long": 71}, 128)
    assert sum(alloc.values()) == 128
    assert alloc == {"short": 48, "medium": 60, "long": 20}
    assert sum(allocate({"a": 1, "b": 1, "c": 1}, 2).values()) == 2  # ties still sum to n


def _pool(n: int) -> list[dict]:
    buckets = ["short", "medium", "long"]
    return [{"file": f"doc{i:03d}", "bucket": buckets[i % 3]} for i in range(n)]


def test_sample_is_deterministic_and_excludes_golden_docs():
    pool = _pool(90)
    exclude = {"doc000", "doc001", "doc002"}
    a = sample(pool, exclude, 30, seed=7)
    b = sample(list(reversed(pool)), exclude, 30, seed=7)  # input order must not matter
    assert [d["file"] for d in a] == [d["file"] for d in b]
    assert len(a) == 30 and len({d["file"] for d in a}) == 30
    assert not exclude & {d["file"] for d in a}


def test_estimate_scales_with_tokens():
    assert estimate_usd([13_500] * 10) == pytest.approx(0.02)


# --- loading: the extended docs are opt-in -------------------------------------------------


def test_extended_docs_are_opt_in():
    core, ext = golden_set(), golden_set(extended=True)
    assert len(core) == 30 and all(g["split"] in ("dev", "test") for g in core)
    assert sum(g["split"] == EXTENDED_SPLIT for g in ext) == 128
    assert ext[:30] == core
    assert set(ground_truth()) == {g["file"] for g in core}
    assert set(ground_truth(extended=True)) == {g["file"] for g in ext}


def test_extended_docs_are_clean_and_unique():
    ext = [g for g in golden_set(extended=True) if g["split"] == EXTENDED_SPLIT]
    assert all(g["degraded"] == "False" for g in ext)
    assert len({g["file"] for g in golden_set(extended=True)}) == 158


# --- report helpers ------------------------------------------------------------------------


@pytest.fixture
def con():
    c = duckdb.connect()
    c.execute("CREATE TABLE docs (doc_id VARCHAR, split VARCHAR)")
    c.execute(
        "CREATE TABLE outcomes (run_id VARCHAR, doc_id VARCHAR, field VARCHAR, type VARCHAR, "
        "outcome VARCHAR)"
    )
    c.executemany("INSERT INTO docs VALUES (?, ?)", [("a", "test"), ("b", "test_ext")])
    c.executemany(
        "INSERT INTO outcomes VALUES ('r', ?, ?, ?, ?)",
        [
            ("a", "parties", "entity_list", "tp"),
            ("a", "parties", "entity_list", "fn"),
            ("b", "parties", "entity_list", "tp"),
            ("b", "governing_law", "enum", "wrong"),
        ],
    )
    return c


def test_test_split_never_includes_test_ext(con):
    groups = splits_counts_by(con, "r", "field", ("test",))
    assert groups == {"parties": {"a": (1, 0, 1)}}


def test_splits_merge_per_doc_counts(con):
    groups = splits_counts_by(con, "r", "field", ("test", "test_ext"))
    assert groups["parties"] == {"a": (1, 0, 1), "b": (1, 0, 0)}
    assert groups["governing_law"] == {"b": (0, 1, 1)}
    # doc-macro over both splits: mean of F1(a) = 2/3 and F1(b) = 1
    assert splits_list_macro(con, "r", "parties", ("test", "test_ext")) == pytest.approx(5 / 6)
    assert splits_list_macro(con, "r", "parties", ("test",)) == pytest.approx(2 / 3)
