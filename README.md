# AI Document Intelligence

**Invoice extraction with schema-constrained LLM output, deterministic validation, and a human review workflow.**

An AI-assisted system that reads PDF invoices, extracts structured data, validates it against
accounting rules, and routes every record to a person before anything can be exported. Built to
demonstrate the unglamorous part of applied AI: quality control, traceability, failure handling, and
a repeatable evaluation loop.

**Live demos:**

- **Funcional (backend real):** <https://ai-document-intelligence-wxjq.onrender.com/app/> — corre el
  motor completo (FastAPI + PyMuPDF + reglas + SQLite) en el plan free de Render. Se duerme tras 15
  minutos sin uso (la primera carga puede tardar ~1 minuto) y los datos se reinician con el servicio.
- **Estática (sin backend):** <https://ai-document-intelligence-demo.pages.dev> — la UI con datos
  sintéticos y acciones simuladas en el navegador, siempre disponible.

```
Upload PDF  ->  Extract text  ->  LLM proposes JSON  ->  Normalize  ->  Deterministic rules
            ->  Evidence location  ->  Human review  ->  Approve  ->  CSV/JSON export
```

No invoice is auto-approved. The model proposes; the rules and the reviewer decide.

---

## Table of contents

- [Why this project](#why-this-project)
- [Feature tour](#feature-tour)
- [Quickstart](#quickstart)
- [Docker](#docker)
- [Architecture](#architecture)
- [Pipeline and failure handling](#pipeline-and-failure-handling)
- [Deterministic validation](#deterministic-validation)
- [Human review](#human-review)
- [Money, dates and tax IDs](#money-dates-and-tax-ids)
- [Security model](#security-model)
- [Evaluation](#evaluation)
- [API](#api)
- [Configuration](#configuration)
- [Tests](#tests)
- [Design decisions](#design-decisions)
- [Limitations and roadmap](#limitations-and-roadmap)
- [Project structure](#project-structure)

---

## Why this project

A `POST /extract` endpoint that forwards a PDF to an LLM is a weekend demo, not a product. The hard
questions are the ones this repository answers:

| Question | Where it is answered |
|---|---|
| What stops the model from inventing an amount? | `null`-only schema, evidence requirement, hallucination metric |
| What if the response is not valid JSON? | bounded retries, then manual review with the fields empty |
| What if the provider times out? | typed errors, bounded retries, `failed` state, explicit retry |
| How do you know the extraction is any good? | versioned synthetic dataset, per-field holdout metrics |
| Who is allowed to change a value? | immutable extractions, corrections stored in `reviews`, full audit trail |
| What if the document tries to instruct the model? | document treated as data, no tools, injection detection |
| What happens when the PDF is a scan? | no-text detection, `needs_ocr`, routed to manual entry (OCR is phase 2) |

The default provider is a **deterministic rule-based extractor**. That is deliberate: the whole
system runs, is tested, and is evaluated offline with no API key and no cost. Swapping in a real
model is one environment variable because everything goes through the `LLMProvider` interface.

## Feature tour

- **Upload** — multipart PDF upload with magic-byte checks, size/page limits, duplicate detection by
  SHA-256, and content-addressed storage.
- **Extraction** — per-page text extraction with PyMuPDF, a versioned prompt, JSON-only output, and a
  lenient-but-validated model schema.
- **Normalization** — locale-tolerant amounts (`1.234,56` and `1,234.56`), dates, currencies, and
  Argentine CUIT checksum validation. Unparseable values become `null` and raise a flag.
- **Validation** — required fields, `net + taxes - discounts = total`, line-item arithmetic,
  date coherence, sign conventions, duplicates, low confidence, missing evidence.
- **Evidence** — every field is located back in the real PDF (`page` + `bbox`); the model's excerpt
  is verified by searching the document, never trusted.
- **Review** — side-by-side PDF and editable fields, flags with severity, totals breakdown, audit
  history. Corrections are stored as a diff; the original extraction is immutable.
- **Export** — approved records only, CSV/JSON, with spreadsheet formula-injection escaping.
- **Evaluation** — 40 synthetic invoices (dev/holdout), per-field accuracy, hallucination rate,
  missing-value detection, latency and cost.

## Web UI (Quasar SPA)

The repository ships two frontends on purpose:

- `/` — server-rendered **Jinja2 + HTMX** (the original UI, feature-complete).
- `/app` — **Vue 3 + Quasar** SPA (TypeScript, Pinia, Vue Router) that consumes the same JSON API.

The SPA also has a **static demo build** with synthetic fixtures and no backend, published at
<https://ai-document-intelligence-demo.pages.dev> (Cloudflare Pages). The **functional demo** runs
the real Python backend on Render free at
<https://ai-document-intelligence-wxjq.onrender.com/app/>; see [`docs/RENDER.md`](docs/RENDER.md).

The SPA was added as a learning project with one rule: the backend keeps every business rule. It is
served by FastAPI in production and by Vite in development, and the classic UI remains available as a
fallback.

| Inbox | Review |
|---|---|
| ![Inbox](docs/screenshots/inbox.png) | ![Review](docs/screenshots/review.png) |

![Metrics](docs/screenshots/metrics.png)

```bash
# backend on :8000
uvicorn app.main:app --reload

# frontend on :9000 (proxies /api to :8000)
cd frontend
npm install
npm run dev        # http://localhost:9000/app/
npm run build      # writes frontend/dist, served by FastAPI at /app
npm run smoke      # Playwright smoke test against a running backend

# static demo: no backend, synthetic fixtures (base /)
npm run build:demo # writes frontend/dist-demo
npx vite preview --mode demo   # http://localhost:4173
npm run smoke:demo             # Playwright against the demo
npm run deploy:demo            # requires CLOUDFLARE_ACCOUNT_ID + API token
```

Architecture, auth decisions and a reading guide: [`docs/FRONTEND.md`](docs/FRONTEND.md).

## Quickstart

Requires Python 3.11+.

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -e ".[dev]"
cp .env.example .env          # optional; the defaults work as-is

python -m app.cli seed-demo --count 4      # synthetic invoices, processed end to end
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. The UI is in Spanish (the domain is Argentine invoicing); code, tests
and documentation are in English.

Useful pages:

| Page | What it shows |
|---|---|
| `/` | upload form, document inbox, status filters |
| `/documents/{id}` | PDF viewer, extracted fields, validation flags, totals, audit |
| `/metrics` | operational counters + the latest evaluation report |
| `/api/docs` | OpenAPI / Swagger UI |

Generate the evaluation dataset and run the holdout evaluation:

```bash
python -m scripts.generate_dataset
python -m scripts.run_eval --split holdout
```

## Docker

```bash
docker compose up --build
```

The app listens on <http://localhost:8000> and persists SQLite and files in the `app-data` volume.
Optional PostgreSQL:

```bash
docker compose --profile postgres up -d postgres
docker compose run --rm \
  -e DI_DATABASE_URL=postgresql+psycopg://di:di@postgres:5432/di \
  app alembic upgrade head
# then start the app with the same DI_DATABASE_URL
```

## Architecture

```mermaid
flowchart LR
    U[Browser or API client] -->|multipart| A[FastAPI]
    A --> V[Upload validation<br/>magic bytes, size, pages,<br/>active content]
    V --> S[(Content-addressed<br/>storage)]
    V --> DB[(documents)]
    DB --> JOB[Background job]
    JOB --> T[PyMuPDF<br/>text extraction]
    T -->|no text layer| REV[needs_review]
    T --> P[LLMProvider]
    P -->|mock or any OpenAI-compatible API| J[JSON parser<br/>+ schema validation]
    J -->|invalid after bounded retries| REV
    J --> N[Normalizer<br/>Decimal, dates, CUIT]
    N --> E[Evidence locator<br/>search the real PDF]
    E --> R[Deterministic rules]
    R --> REV
    REV --> H[Human review UI]
    H -->|correct, approve, reject| AUD[(reviews + audit_events)]
    AUD -->|approved only| X[CSV / JSON export]

    classDef store fill:#eef2ff,stroke:#4338ca;
    class S,DB,AUD store;
```

The full component breakdown, state machine and sequence diagram live in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Pipeline and failure handling

Every failure has a defined destination. Nothing is silently swallowed and nothing loops forever.

| Condition | Outcome | State |
|---|---|---|
| Not a PDF / wrong MIME | rejected at upload, `400`/`415` | — |
| File too large | rejected at upload, `413` | — |
| Corrupt, encrypted, too many pages, active content | rejected at upload, `422` | — |
| Duplicate bytes (same SHA-256) | returns the existing document, `200` | unchanged |
| PDF without a text layer | manual entry, `no_text_layer` flag | `needs_review` |
| Provider timeout / outage after retries | typed error, retry available | `failed` |
| Invalid JSON / schema mismatch after retries | empty fields + `schema_invalid` flag | `needs_review` |
| Model returns an unknown field | ignored + `unsupported_field` flag | `needs_review` |
| Output truncated by context limit | `truncated_input` flag | `needs_review` |
| Instruction-like text in the document | `suspicious_content` flag, result unchanged | `needs_review` |
| Unexpected internal error | safe error message, audited | `failed` |

Retry policy: `DI_LLM_MAX_RETRIES` attempts with exponential backoff, then a terminal decision.
There is no unbounded retry and no retry inside the request path (the job runs in the background).

## Deterministic validation

The rules run on the normalized invoice, never on raw model text.

| Rule | Severity | Blocking |
|---|---|---|
| Required: supplier, invoice number, issue date, total, currency | error | yes |
| `net + taxes - discounts` vs reported total (tolerance configurable, default `0.01`) | error | yes |
| Duplicate supplier + invoice number (non-rejected documents) | error | yes |
| CUIT check digit (mod 11) | error | configurable |
| `quantity × unit_price` vs line amount | warning | no |
| Sum of line items vs net amount | warning | no |
| Due date before issue date, future issue date | warning | no |
| Negative amounts on a document that is not a credit note | warning | no |
| Currency not in ISO-4217 | warning | no |
| Field without located evidence | warning | no |
| Confidence below threshold | warning | no |
| Zero total | warning | no |

Blocking rules can be overridden by a reviewer, but only together with a written reason, and the
override is recorded as a `forced_approval` audit event.

## Human review

The UI is the product, not a formality:

- PDF on the left, editable fields on the right, synchronized by page/evidence links.
- Flags sorted by severity with the field they refer to.
- Totals breakdown showing the expected value, the reported value and the difference.
- Corrections saved as a diff (`corrected_fields`); the original extraction stays untouched.
- Save, approve (optionally with corrections in the same submit) and reject with a reason.

Invariants enforced in the service layer, not in the template:

1. An extraction is immutable once written.
2. Only `needs_review` documents can be approved.
3. Approval re-runs the rules on the **corrected** data.
4. Corrections are rejected after approval or rejection.
5. Every transition, correction and decision writes an audit event.

## Money, dates and tax IDs

- Amounts are `Decimal` in the backend and canonical strings (`"1234.56"`, 2 decimals,
  `ROUND_HALF_UP`) in JSON and the database. No binary floats touch the money path.
- Locale-tolerant parsing: `1.234,56`, `1,234.56`, `$ 1.234,56`, `(1.234,56)` for negatives.
  The unavoidable ambiguity (`1.234`) is resolved as thousands and documented.
- Dates accept `dd/mm/yyyy`, `dd-mm-yyyy`, `yyyy-mm-dd`, `dd/mm/yy` and Spanish month names.
  Anything else becomes `null` plus an `invalid_date` flag.
- Tax rates are percentage points (`21` = 21%). Fractions below `1` without a `%` sign are converted,
  which is the common model mistake.
- CUIT/CUIL is validated with the mod-11 check digit and stored as `XX-XXXXXXXX-X`. Foreign
  identifiers are kept but marked unchecked.

## Security model

| Threat | Mitigation |
|---|---|
| Malicious file / parser exploit | magic bytes, size and page limits, reject JavaScript, `/OpenAction`, `/Launch`, embedded files and risky annotations; PyMuPDF is the only parser |
| Path traversal / stored filename abuse | display name sanitized, files stored by SHA-256 under a validated key prefix |
| IDOR / predictable document URLs | short-lived HMAC-signed URLs; IDs are random 32-hex |
| Prompt injection | document fenced as data, fence-breaking sequences neutralized, no tools, detection flag |
| Hallucinated fiscal data | `null`-only schema, evidence requirement, deterministic totals check, human approval |
| Sensitive data in logs | audit details are scrubbed, no document text is logged |
| CSV formula injection | cells starting with `= + - @` are prefixed with `'` |
| Brute force / cost abuse | in-process upload rate limit, LLM call budget via timeouts + bounded retries |
| Unauthorized access | optional bearer token for the API and cookie login for the UI |

Known limits, stated honestly: the in-process limiter is per worker; extraction runs in-process
(a production deployment should sandbox PDF parsing in a worker); encryption at rest is delegated to
the platform; the MVP has a single reviewer identity.

## Evaluation

The dataset is 40 synthetic invoices (28 dev / 12 holdout), generated deterministically from a seed,
with real PDFs and text layers. Variants include: multiple tax rates, exempt invoices, discounts,
USD/EUR, credit notes with negative totals, missing fields, inconsistent totals, multi-page invoices,
pipe tables, receipt layouts, noise, prompt injection, a foreign tax ID and a scanned (image-only) PDF.

Run it:

```bash
python -m scripts.generate_dataset                 # writes eval/dataset + ground truth
python -m scripts.run_eval --split holdout         # writes eval/report.json and report.md
python -m scripts.run_eval --split holdout --provider openai --model gpt-4o-mini
```

Holdout results with the deterministic mock provider (12 documents):

| Metric | Value |
|---|---:|
| Schema-valid responses | 100% |
| Exact field accuracy (12 fields) | **99.3%** |
| Documents fully correct | 11 / 12 |
| Hallucinations (GT null → value) | 0.0% |
| Missing-value detection | 100% |
| Documents with blocking errors | 3 |
| Latency (avg / p95) | 18.7 ms / 29 ms |
| Cost | $0.00 |

Per-field: 11 of 12 fields are at 100%. The single failure is an invoice whose total label
(`"Importe a abonar"`) is not in the mock's vocabulary — the system leaves `total_amount` null and
blocks approval instead of guessing. That is the intended behavior.

**Read this correctly:** the mock provider is a deterministic baseline, not a claim about a
frontier model. Its purpose is to make the *system* measurable without an API key. Numbers for a real
provider require `DI_LLM_API_KEY` and a run of the command above; the harness, metrics and report are
provider-agnostic. Methodology, definitions and caveats: [`docs/EVALUATION.md`](docs/EVALUATION.md).

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/documents` | upload a PDF (`multipart/form-data`, field `file`) |
| `GET` | `/api/documents` | list with `status`, `limit`, `offset` |
| `GET` | `/api/documents/{id}` | detail: extraction, normalized data, validation, actions, audit |
| `POST` | `/api/documents/{id}/retry` | schedule a new extraction attempt (`202`) |
| `PUT` | `/api/documents/{id}/review` | save partial corrections `{ "data": {...} }` |
| `POST` | `/api/documents/{id}/approve` | approve; `{ force, force_reason }` for a documented override |
| `POST` | `/api/documents/{id}/reject` | reject with `{ "reason": "..." }` |
| `GET` | `/api/documents/{id}/file` | signed inline PDF |
| `GET` | `/api/documents/{id}/pages/{n}.png` | signed page render with evidence highlights |
| `GET` | `/api/documents/{id}/audit` | audit trail |
| `GET` | `/api/export.csv` / `/api/export.json` | approved records only |
| `GET` | `/api/metrics` | operational snapshot + latest evaluation |
| `GET` | `/healthz` | liveness + database check |

Interactive docs at `/api/docs`. Example:

```bash
curl -F "file=@invoice.pdf" http://127.0.0.1:8000/api/documents
curl http://127.0.0.1:8000/api/documents/<id>
curl -X PUT http://127.0.0.1:8000/api/documents/<id>/review \
     -H "Content-Type: application/json" \
     -d '{"data": {"total_amount": "36300.00"}}'
curl -X POST http://127.0.0.1:8000/api/documents/<id>/approve \
     -H "Content-Type: application/json" -d '{}'
```

## Configuration

All settings use the `DI_` prefix and can be set via environment or `.env`.

| Variable | Default | Notes |
|---|---|---|
| `DI_DATABASE_URL` | `sqlite:///./data/app.db` | any SQLAlchemy URL; Postgres needs `psycopg` |
| `DI_STORAGE_DIR` | `./data/storage` | content-addressed PDF storage |
| `DI_AUTO_CREATE_SCHEMA` | `true` | set `false` in production and use Alembic |
| `DI_SEED_DEMO_ON_START` | `false` | seed synthetic documents when the DB is empty (free hosts with ephemeral disks) |
| `DI_MAX_UPLOAD_BYTES` | `10485760` | 10 MB |
| `DI_MAX_PAGES` | `20` | per document |
| `DI_MAX_TEXT_CHARS` | `24000` | prompt truncation limit |
| `DI_LLM_PROVIDER` | `mock` | `mock` or `openai` (any compatible API) |
| `DI_LLM_MODEL` | `mock-rules-v1` | provider default |
| `DI_LLM_BASE_URL` | `https://api.openai.com/v1` | for compatible gateways |
| `DI_LLM_API_KEY` | — | never commit it |
| `DI_LLM_MAX_RETRIES` | `2` | bounded |
| `DI_TOTAL_TOLERANCE` | `0.01` | totals comparison |
| `DI_LOW_CONFIDENCE_THRESHOLD` | `0.55` | warning threshold |
| `DI_SECRET_KEY` | dev placeholder | signs short-lived URLs; change it |
| `DI_AUTH_TOKEN` | — | enables bearer auth + UI login |
| `DI_REVIEWER_NAME` | `demo-reviewer` | recorded in reviews and audit |

Schema migrations: `alembic upgrade head` from an empty database with
`DI_AUTO_CREATE_SCHEMA=false`. The demo bootstrap (`python -m app.cli ...`) and the default
configuration use SQLAlchemy's `create_all` so a fresh checkout runs with one command; do not mix the
two paths on the same database.

## Tests

```bash
python -m pytest                      # unit + integration + pipeline end to end
python -m pytest --cov=app            # coverage report
ruff check app scripts tests          # lint
```

Current state: **187 tests, 91% statement coverage**, including:

- normalization and rounding edge cases, CUIT checksum, date/currency parsing;
- every validation rule, blocking vs non-blocking;
- state machine, signed URLs, filename sanitization, storage keys, rate limiting;
- PDF limits: corrupt, encrypted, too many pages, active content, no text layer;
- upload API: size, MIME, duplicates, rate limit, 404s;
- review: corrections, blocked approval, forced approval with reason, reject, retry, immutability;
- provider failures: timeout, outage, invalid JSON, truncated output, crash containment;
- prompt injection that must not change the result;
- auth: bearer, cookie login, redirects;
- export: approved-only and formula escaping;
- evaluation harness end to end.

The Quasar SPA adds browser smoke tests: `cd frontend && npm run smoke` (real backend), `npm run
smoke:auth` (cookie session) and `npm run smoke:demo` (static demo). They use the installed
Edge/Chrome channel, so they do not download a browser.

## Design decisions

The reasoning behind the non-obvious choices — mock-as-default, always-human review, decimal strings,
evidence verification, the duplicate scan, rate limiting, Postgres, and the deltas from the original
spec — is documented in [`docs/DECISIONS.md`](docs/DECISIONS.md). Frontend choices (hybrid UI, cookie
session, history mode, dev proxy) are in [`docs/FRONTEND.md`](docs/FRONTEND.md).

## Limitations and roadmap

Deliberately out of scope for the MVP: OCR for scanned invoices, automatic approval, multi-tenant
roles, accounting integrations, RAG over document libraries, and autonomous agents with tools.

The next steps, in order of value:

1. **Real-provider evaluation** against the same holdout with 2–3 models and a published comparison.
2. **OCR pipeline** behind the same `PDFTextExtractor` interface, with a confidence signal from OCR.
3. **Queue + workers** (Redis/RQ or Celery) to move extraction out of the web process and sandbox PDF
   parsing.
4. **Postgres JSONB queries** for duplicate detection and reporting at volume.
5. **Per-field reviewer edits** for taxes and line items in the UI (currently API-only).
6. **Reviewer identity and roles** (read-only auditor vs approver).

## Licensing note

There is no top-level license file yet — that is a decision for the repository owner. Two
dependencies deserve attention:

- **PyMuPDF** is AGPL-3.0 or commercial. Fine for an AGPL/open-source portfolio; a closed-source or
  SaaS product needs a commercial license or a swap to `pdfplumber`/`pypdf`. The PDF layer is
  isolated in `app/services/pdf.py` and `app/services/evidence.py` for exactly this reason.
- **HTMX** is vendored under 0BSD.

Full list: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Project structure
```
app/
  api/            JSON API, auth session, presenters, DTOs
  services/
    llm/          provider interface, mock, OpenAI-compatible adapter, prompt, parser
    extraction.py pipeline orchestration and failure routing
    validation.py deterministic rules
    normalization.py amounts, dates, currencies, tax IDs
    evidence.py   locate field excerpts in the PDF
    pdf.py        safe inspection, text extraction, page rendering
    review.py     corrections, approval, rejection
    export.py     approved-only CSV/JSON
  web/            Jinja2 templates, HTMX, CSS (classic UI)
  models.py       SQLAlchemy models
  factory.py      application factory + SPA serving
frontend/         Quasar SPA (Vue 3 + TypeScript), served at /app; static demo build in dist-demo
migrations/       Alembic
scripts/          dataset generator, evaluation runner, PDF factory, demo fixtures
tests/            unit, integration, evaluation
docs/             architecture, decisions, evaluation, frontend, screenshots
```

---

Built as a portfolio piece about the engineering around AI, not the API call to it.
