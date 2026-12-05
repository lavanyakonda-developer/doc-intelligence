# docintel

[![CI](https://github.com/lavanyakonda-developer/doc-intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/lavanyakonda-developer/doc-intelligence/actions/workflows/ci.yml)
![F1 87.2](https://img.shields.io/badge/F1-87.2-2ea44f)
![Cost per contract](https://img.shields.io/badge/cost-%240.002%20per%20contract-0969da)
![Scans supported](https://img.shields.io/badge/scanned%20PDFs-supported-8250df)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab)

I built docintel to read business contracts and pull out the facts a reviewer
usually has to hunt for: who signed, the key dates, how renewal works, how much
notice you need to give, which state's law applies, and a handful of risk
clauses like non-compete and uncapped liability. It works on typed PDFs and on
scans. Every answer comes with the sentence it was taken from, so you can check
it in one click.

[Try the demo](https://lavanyakonda-developer.github.io/doc-intelligence/).
Pick a contract, click a field, and the clause it came from is highlighted.

## How well it works

I tested it on real contracts from [CUAD](https://www.atticusprojectai.org/cuad),
a public dataset labelled by lawyers. I tuned on 8 of them and kept 150 aside
for the final numbers.

On those 150 contracts it scores 87.2 F1 (95% CI 84.9 to 89.3). I first
measured it on 22 contracts and got 84.5, but the interval was ±9 points, so I
added 128 more. Governing law, notice periods and expiration dates score
between 92 and 97. Liability clauses are the hardest, at about 76.

It costs about $0.002 per contract. I also tried a model that costs ten times
as much, and on the original 22 contracts it scored the same, so I kept the cheap one.

Scans score about the same as typed PDFs (85.5 against 86.0). For scans I send
the page images to a vision model, which costs about $0.61 per 1,000 pages.

I went through all 33 mistakes on the original 22 contracts by hand.
The model was wrong in 16 of them.
In 14, the lawyers' label was wrong or missing, which puts a ceiling on any score measured against this dataset.

The whole project, every experiment included, cost $1.23 in API calls. The full
results tables, with confidence intervals, are in [docs/RESULTS.md](docs/RESULTS.md).

## How it works

1. If the PDF has a text layer, I read it with pypdf for free. If it's a scan,
   the page images go to a vision model.
2. One LLM call extracts all 14 fields and quotes the contract for each.
3. Plain code checks the answers. It looks for the quote in the contract,
   checks the value appears in its own quote, and checks the dates agree with
   each other. A field that fails gets one retry.
4. Results land in a DuckDB database you can query ("which contracts renew in
   the next 60 days?") and behind an API you can upload PDFs to.

The model never does date arithmetic. When a contract says "five years from
the Effective Date", the model reports the term and my code works out the date.
Those dates came out right every time.

Before comparing any two versions, I ran the same setup three times to see how
much the score moves on its own. It moves by up to about 2 points, which is
more than the gap between my last two prompts. That stopped me from claiming
improvements that were just noise.

CI re-scores saved model outputs on every push, without calling the API, and
fails the build if accuracy drops. I checked it by planting a bug, and the
build failed.

There's no live API. Every upload would be a paid model call, so the demo shows
real pipeline output that I computed once.

Each contract also shows up as a trace in [Arize Phoenix](https://github.com/Arize-ai/phoenix),
tagged with which fields were right or wrong.

## Tech stack

| Area | Tools | What I used them for |
|---|---|---|
| LLM | OpenAI API (gpt-6-luna), Structured Outputs | Extracting all 14 fields in one call, always as valid JSON |
| Data models | Pydantic, pydantic-settings | The output schema, typed records, API models, and config loaded from `.env` |
| PDF reading | pypdf, pypdfium2 | Reading the text layer, and turning scanned pages into images for the vision model |
| OCR (compared, not shipped) | Docling, RapidOCR | The local OCR option I tested against the vision model on scans |
| Matching | RapidFuzz | Finding the model's quotes in the contract when the text isn't an exact match |
| Storage and analytics | DuckDB | Storing results, running the saved queries, and holding the eval database |
| API | FastAPI, Uvicorn | The upload and job API, with interactive docs at `/docs` |
| Tracing | OpenTelemetry, OpenInference, Arize Phoenix | One trace per contract, with eval results attached |
| Evaluation | Custom harness (DuckDB, bootstrap resampling), CUAD | Scoring against lawyer labels, with confidence intervals |
| Test data | Pillow, NumPy, tiktoken | Making synthetic scans, and sizing contracts in tokens when picking the test set |
| Python tooling | uv, Ruff, pytest, pre-commit, gitleaks | Python 3.12 and dependencies, lint and format, 160+ tests, blocking leaked secrets |
| Frontend | React, TypeScript, Vite, Vitest, Testing Library | The demo UI and its tests. TypeScript types are generated from the Pydantic models |
| CI and hosting | GitHub Actions, GitHub Pages | Lint, tests and the accuracy check on every push, and hosting the demo |

## Run it

```bash
make setup         # needs Python 3.12 and uv
make serve         # API docs at http://127.0.0.1:8000/docs
make web           # the demo UI
```

It starts with the 30 contracts already processed, so you can look around
without an API key. To run your own PDFs, add `OPENAI_API_KEY` to `.env` and
run `uv run docintel extract contract.pdf`.

## Under the hood

This part is for anyone reading the code.

### Architecture

```mermaid
flowchart LR
    PDF[PDF upload] --> R{text layer?}
    R -- yes --> P[pypdf<br/>free]
    R -- no / scan --> V[vision LLM<br/>$0.61 / 1k pages]
    P --> X[LLM extraction<br/>structured output, quote + value]
    V --> X
    X --> N[normalize<br/>dates, durations, jurisdictions]
    N --> VAL[validate<br/>grounding, value vs quote, cross-field]
    VAL -- failed fields --> RT[retry once<br/>with feedback]
    RT --> VAL
    VAL --> S[(DuckDB<br/>results + analytics)]
    S --> API[FastAPI<br/>job API]
    S --> Q[saved SQL queries]
```

Everything goes through one function, `process_pdf()` in
`src/docintel/pipeline.py`. The CLI, the API and the demo export all call it,
so they can't drift apart. Each stage is cached on disk by a hash of the file,
so processing the same PDF twice costs nothing.

### Extraction and checks

The model fills in a fixed schema using OpenAI structured outputs, so the JSON
always has the right shape. Each field holds a quote from the contract and a
value. My own code then turns the raw values into proper types: partial dates
like "September 2019", durations (where 30 business days is kept apart from
30 days on purpose), and jurisdictions as country plus state.

The checks don't use an LLM. For each field I find the quote in the contract
(exact match first, then fuzzy), check the value actually appears in its quote,
and check fields against each other, like the expiry coming after the start
date. Each field ends up verified, unverified, failed or absent, and the
character positions of the quote are saved so the demo can highlight it.

### API

Extracting a typed contract takes about 5 seconds and a scan about 40, so the
API works with jobs instead of making you wait on one request:

```bash
curl -F "file=@contract.pdf" localhost:8000/v1/jobs           # returns a job id
curl localhost:8000/v1/jobs/<job_id>                          # queued, running or done
curl "localhost:8000/v1/queries/renewal_notice_deadlines"     # a saved query
```

Uploading the same file again gives back the stored result straight away. It
rejects files over 10 MB, anything that isn't really a PDF, and contracts over
60 pages.

### Saved queries

Results are stored in DuckDB as typed columns, so questions about a whole set
of contracts become SQL. There are six saved queries: contracts expiring soon,
the last day to send a non-renewal notice, uncapped liability with the clause
quoted, which jurisdictions govern the set, fields that need a human to look,
and contracts ranked by risk flags. Only these named queries can run, with
their parameters bound, so nobody can send in their own SQL.

Here's `renewal_notice_deadlines` called through the API. It finds the five
contracts that renew automatically and works out the last day to send a
non-renewal notice:

![The renewal_notice_deadlines query returning 5 contracts from the API](docs/img/api-queries.png)

### Tracing

With tracing on, each contract becomes one trace in a local
[Arize Phoenix](https://github.com/Arize-ai/phoenix), with no account and
nothing sent to the cloud. Here is one contract. Validation failed the
`non_compete` field, so you can see the retry call after it:

![One contract traced in Phoenix: parse, extract, validate, retry](docs/img/phoenix-trace-tree.png)

After a traced run, I attach the eval result for
every field to its trace. Then I can open Phoenix's Spans tab, filter with
`annotations['uncapped_liability'].label == 'wrong'`, and see every contract
that field got wrong, with the exact prompt and response one click away.

![Phoenix Spans tab filtered to uncapped_liability == wrong, 3 results](docs/img/phoenix-annotation-filter.png)

The root span also records the parser, page count, run id and cost:

![process_pdf span attributes in Phoenix](docs/img/phoenix-span-attributes.png)

```bash
make phoenix   # Phoenix UI on http://localhost:6006
make traces    # a traced run over the 30 contracts (about $0.06)
```

### CI

GitHub Actions runs lint, 160+ tests, and an accuracy check on every push. The
accuracy check re-scores saved model outputs with the current code, so it needs
no API key and costs nothing. If a code change makes F1 significantly worse,
the build fails.

### Reproducing the experiments

```bash
make data       # download CUAD
make parsers    # compare pypdf, Docling and the vision model
make extract    # run extraction
make eval       # scores, confidence intervals, error breakdown
```

For the 128-contract extended test set, run
`uv run python scripts/select_extended.py`, then
`uv run python scripts/run_extraction.py --model gpt-6-luna --prompt extract_v3 --split test_ext --parse --retry`,
then `make eval`.

Every run is cached, so re-running costs nothing.

### Code layout

```
doc-intelligence/
├── src/docintel/
│   ├── pipeline.py      # process_pdf(): the one entry point
│   ├── cli.py           # docintel extract / query / seed
│   ├── config.py        # settings from .env
│   ├── tracing.py       # OpenTelemetry spans for Phoenix
│   ├── parsing/         # pypdf, vision model, Docling, and the router
│   ├── extraction/      # LLM call, output schema, conversion to a record
│   ├── schema/          # field types, normalizers, quote matching
│   ├── validation/      # the checks and the retry
│   ├── eval/            # match rules, scoring, confidence intervals
│   ├── storage/         # DuckDB store and the saved queries
│   ├── api/             # FastAPI app and job runner
│   └── llm/             # model prices
├── prompts/             # prompt versions (extract_v1 to v3)
├── scripts/             # experiments and reports (parsers, extraction, eval)
├── evalsets/            # test set, lawyer labels, error review, CI snapshot
├── tests/               # pytest suite
├── web/                 # demo UI (React, TypeScript, Vite)
└── docs/                # RESULTS.md, COSTS.md, screenshots
```
