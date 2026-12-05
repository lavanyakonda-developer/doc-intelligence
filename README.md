# docintel: contracts in, validated JSON out

docintel reads commercial contracts, digital or scanned, and extracts 14 fields
such as parties, dates, renewal terms, governing law and risk clauses. The
output is validated JSON, and every value comes with the quote it was taken
from, that quote's location in the document, and a verification status. It's
evaluated against lawyer-labelled ground truth with confidence intervals and
served through a job-based API.

The [demo](https://lavanyakonda-developer.github.io/doc-intelligence/) opens on
the eval results. Under _contracts_, click any field to see the clause it came
from, how the validator rated it, and whether it matches the CUAD label.

Built on [CUAD](https://www.atticusprojectai.org/cuad) (The Atticus Project, CC BY 4.0):
510 commercial contracts with expert annotations.

## The problem

Contract review means finding a handful of facts buried in 10 to 60 pages: who
signed, when it expires, whether it auto-renews and how much notice you need to
give, whether liability is capped. An LLM can pull these out, but in practice
the hard part is everything around the call:

- Scanned PDFs have no text layer.
- Values have to be checkable. A date the model produced without evidence isn't
  worth much.
- "Is it good?" needs a number with an honest error bar, measured on more than
  a few cherry-picked files.
- An accurate pipeline that costs $0.50 per contract doesn't get used.

## Architecture

```mermaid
flowchart LR
    PDF[PDF upload] --> R{text layer?}
    R -- yes --> P[pypdf<br/>free]
    R -- no / scan --> V[vision LLM<br/>$0.61 / 1k pages]
    P --> X[LLM extraction<br/>structured output, quote + value]
    V --> X
    X --> N[normalize<br/>dates, durations, jurisdictions]
    N --> VAL[validate<br/>grounding · value↔quote · cross-field]
    VAL -- failed fields --> RT[retry once<br/>with feedback]
    RT --> VAL
    VAL --> S[(DuckDB<br/>results + analytics)]
    S --> API[FastAPI<br/>job API]
    S --> Q[named SQL queries<br/>expiring soon, notice deadlines…]
    EV[eval harness<br/>bootstrap CIs · error taxonomy] -. scores .-> X
    CI[GitHub Actions<br/>re-scores committed outputs] -. regression gate .-> EV
```

Each stage is cached on disk by content hash, so re-running the same document costs $0.

## Results

The golden set is 30 contracts (8 dev, 22 held-out test), stratified by length
and contract type. F1 counts every field, with list fields counted item by
item. The 95% CIs come from 2,000 bootstrap resamples of documents rather than
fields, because fields within one contract are correlated.

| model                    | P    | R    | F1 [95% CI]           | $ / contract |
| ------------------------ | ---- | ---- | --------------------- | ------------ |
| **gpt-6-luna** (shipped) | 79.3 | 90.4 | **84.5** [73.6, 92.2] | **$0.002**   |
| gpt-6.1-terra            | 78.8 | 90.9 | 84.4 [73.5, 91.9]     | $0.019       |

The model that costs 10× more doesn't do any better. On the same resampled
documents (paired bootstrap), terra − luna = −0.1 F1 [−3.7, +3.5], which is
inside the ±3-point noise between two runs of the same model.

| field type                     | F1 [95% CI]                         | notes                                              |
| ------------------------------ | ----------------------------------- | -------------------------------------------------- |
| governing law (enum)           | 100.0                               | normalized to country / state                      |
| durations (renewal, notice)    | 93.3 [75.0, 100]                    | `30 business days` ≠ `30 days`, on purpose         |
| document name                  | 90.9 [77.3, 100]                    |                                                    |
| dates                          | 89.8 [78.1, 97.2]                   | relative expirations computed by code, not the LLM |
| boolean risk clauses           | 82.5 [72.5, 90.9]                   |                                                    |
| cap on liability (clause text) | 75.9 [53.3, 94.1]                   |                                                    |
| parties (list)                 | 74.2 item-level · 90.8 per-contract | one contract lists 26 trusts as parties            |

### Parsing scanned contracts: cost vs quality

This uses the same 6 contracts (57 pages), once as digital PDFs and once as
synthetic scans. Evidence recall is the share of lawyer-highlighted clauses you
can still find in the parsed text.

| parser                      | clean | light scan | heavy scan | $ / 1k pages       |
| --------------------------- | ----- | ---------- | ---------- | ------------------ |
| pypdf (text layer)          | 100%  | 0%         | 0%         | $0                 |
| Docling + RapidOCR (local)  | 97.2% | 93.0%      | 84.5%      | $0 (≈3 s/page CPU) |
| **vision LLM (gpt-6-luna)** | 100%  | 100%       | **100%**   | **$0.61**          |

On the heavy scans, end-to-end extraction F1 with vision parsing is 85.5,
against 86.0 on the clean digital PDFs (Δ −0.5 [−3.1, +1.9]). Docling gets 78.0
(Δ −8.0 [−13.4, −2.4]). So the pipeline uses pypdf when a text layer exists and
vision otherwise.

Full tables, including breakdowns by document length, validator status and
match-threshold sensitivity, are in [`docs/RESULTS.md`](docs/RESULTS.md).

## What worked, what didn't, and why

### Worked

- Making every value carry a quote. Every quote is located in the document
  (exact match first, then fuzzy), which gives the UI character offsets for
  highlighting. 92.7% of quotes overlap the clause the lawyers highlighted, and
  most of the rest are correct answers quoted from another place that says the
  same thing. The order didn't matter: putting the value before the quote
  scored the same (84.6 vs 84.9 mean F1 over 3 runs, all paired CIs include 0)
  and only left a few more quotes failing grounding.
- Letting code do the arithmetic. The model reports "5 years from the Effective
  Date" and code computes the date. Derived dates scored 100% on the test set.
- Measuring noise before comparing anything. Three replicates of the same
  configuration differ by up to ~2.3 F1, which is more than the gap between
  prompt v2 and v3, or between the two models. A paired bootstrap turned "looks
  better" into "isn't distinguishable".
- Auditing the ground truth separately from the model. A script checks every
  CUAD label against its own highlighted span. Only labels that their own
  evidence contradicts are corrected (5 of ~400, listed with reasons), so the
  eval isn't bent toward the model.

### Didn't work, or worked less than hoped

- Retrying with validator feedback fixed 1 of 4 failures. The deterministic
  checks catch fabricated or malformed values, but the model almost never
  fabricates. Its errors are grounded but wrong (a real clause, misread or the
  wrong one), and no grounding check can see that.
- Abstention (holding back unverified values) raised precision from 79.3 to
  82.2 at 88% coverage, with no F1 gain. Agreement across three runs is a
  stronger signal (89.9% vs 43.8% accuracy), but it costs 3×.
- Docling was fine on light scans but lost 15% of clauses on heavy ones, and
  Apple GPU acceleration crashed on macOS 14, so it ran on CPU only.
- Label noise caps the score. A hand review of all 33 test errors found the
  model wrong in 16, the CUAD label wrong in 14, the matcher wrong in 1, and 2
  genuinely ambiguous. Examples: near-identical change-of-control clauses
  labelled _True_ in one contract and _False_ in another, and textbook
  termination-for-convenience clauses ("either party on 60 days' notice") left
  unlabelled. The official metric still uses the labels as they are; the review
  is reported next to it in [`docs/RESULTS.md`](docs/RESULTS.md). A spot check
  of 10 random answers scored correct confirmed all 10.

## Run locally

```bash
make setup                 # uv sync + pre-commit hooks (Python 3.12, uv)
cp .env.example .env       # add OPENAI_API_KEY (only needed to process new PDFs)
make serve                 # API at http://127.0.0.1:8000, docs at /docs
```

The API seeds itself with the 30 precomputed golden-set contracts, so queries
and results work without downloading CUAD or setting an API key:

```bash
curl -F "file=@contract.pdf" localhost:8000/v1/jobs           # 202 {job_id, status_url}
curl localhost:8000/v1/jobs/<job_id>                          # queued | running | done (+ result)
curl "localhost:8000/v1/queries/renewal_notice_deadlines"     # last day to send non-renewal
uv run docintel extract contract.pdf                          # same pipeline, from the CLI
make web                                                      # the demo UI (Node 22+)
```

Extraction takes ~5 s for a digital contract and ~40 s for a scan, so the API
is job-based: `POST` returns 202 and the client polls. Uploading the same file
again returns the stored result instantly, since results are keyed by content
hash.

To reproduce the experiments, run `make data` (downloads CUAD), then
`make parsers`, `make extract` and `make eval`. Every run is cached, and the
whole project cost $0.93 in API calls ([`docs/COSTS.md`](docs/COSTS.md)).

## Analytics on extracted contracts

Records are stored as typed columns (dates, durations in days, booleans), so
questions about the whole portfolio become SQL
([`storage/store.py`](src/docintel/storage/store.py)):

| query                          | question it answers                                                          |
| ------------------------------ | ---------------------------------------------------------------------------- |
| `expiring_soon as_of=… days=…` | Which contracts expire in the next N days?                                   |
| `renewal_notice_deadlines`     | Auto-renewing contracts: last day to send a non-renewal notice               |
| `uncapped_liability`           | Where is liability uncapped, with the clause quoted                          |
| `governing_law_mix`            | Which jurisdictions govern the portfolio                                     |
| `needs_review`                 | Fields that failed or couldn't be verified, with reasons                     |
| `risk_flags`                   | Contracts ranked by exclusivity / non-compete / uncapped / change of control |

## Observability

Every document produces one trace in a local
[Arize Phoenix](https://github.com/Arize-ai/phoenix), with no account and
nothing in the cloud: `process_pdf → parse → extract → [LLM call] → validate → retry`.
Model, prompt version, parser, tokens, cost and validator reasons are recorded
as span attributes. The OpenAI call is auto-instrumented (OpenInference), and
the pipeline stages are custom OpenTelemetry spans. The code only depends on
the OTel API, so with tracing off (tests, CI) it costs nothing.

Traces are also linked to eval results. After a traced run, the eval harness
attaches each field's outcome (correct, partial or wrong against the CUAD
label) and a per-document F1 to that document's root span. A question like
_"show me every contract where uncapped liability was wrong"_ is then a filter
on Phoenix's Spans tab, `annotations['uncapped_liability'].label == 'wrong'`,
and one click opens the exact prompt, response and validator verdict.

```bash
make phoenix   # UI on http://localhost:6006
make traces    # traced golden-set run (~$0.06) + eval annotations (449 on 30 traces)
```

One contract's trace. Validation failed `non_compete`, so a retry call follows;
the eval outcomes for all 15 fields sit on the root span as annotations:

![Phoenix trace tree with parse, extract, validate and retry spans](docs/img/phoenix-trace-tree.png)

Every contract where uncapped liability was scored wrong, found with one filter:

![Phoenix Spans tab filtered to uncapped_liability == wrong, 3 results](docs/img/phoenix-annotation-filter.png)

Attributes on the root span: parser, pages, run id (model, prompt and replicate),
cost from our own price table, and the fields that need review:

![process_pdf span attributes in Phoenix](docs/img/phoenix-span-attributes.png)

## Engineering

- CI runs on GitHub Actions with no secrets and no API calls. It covers lint,
  160+ tests, and an eval regression gate that re-scores the committed model
  outputs with the current code, so a change to a normalizer or matcher that
  moves F1 fails the build. Tested with an injected bug: ΔF1 −19.8, exit 1.
- There's no live API. Hosting would be free, but every upload is a paid LLM
  call, and an open endpoint is a cost and abuse risk. The public demo serves
  precomputed output from the real pipeline instead.
- Layout: `src/docintel/` with `parsing/`, `extraction/`, `validation/`,
  `eval/`, `storage/` and `api/`, plus `pipeline.py` (the single entry point),
  `scripts/` (experiments, reports), `evalsets/` (golden set, ground truth,
  overrides, CI snapshot), `prompts/` (versioned by hash) and `web/` (demo UI).
