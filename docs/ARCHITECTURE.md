# Architecture

## Overview

The system is a single FastAPI application with a background job per document. It is intentionally
modular at the seams that matter: file handling, text extraction, model provider, normalization,
validation, review and export are independent units with pure-ish interfaces and their own tests.

```
app/
  factory.py          application factory (settings, DB, storage, provider, routers)
  state.py            AppState: the objects shared per process
  api/                JSON API + presenters
  web/                server-rendered UI (Jinja2 + HTMX)
  services/
    ingest.py         upload validation, dedupe, storage, audit
    pdf.py            safe inspection + per-page text + page rendering
    evidence.py       locate excerpts in the real PDF
    normalization.py  model payload -> strict domain objects
    validation.py     deterministic business rules
    extraction.py     the pipeline and its failure routing
    review.py         corrections, approval, rejection
    export.py         approved-only CSV/JSON
    jobs.py           background entry point and crash containment
    llm/              provider protocol, mock, OpenAI-compatible adapter, prompt, parser
```

## Responsibilities

| Component | Owns | Must not |
|---|---|---|
| `api/` / `web/` / `frontend/` | transport, validation of user input, rendering | business rules |
| `ingest` | file acceptance, dedupe, storage, upload audit | parsing content beyond validation |
| `pdf` | safety checks, text extraction, page images | business decisions |
| `llm/` | talking to a model, prompt versioning, JSON parsing | normalization or validation |
| `normalization` | strict types, `null` for unparseable values, flags | arithmetic rules |
| `validation` | deterministic rules and blocking decisions | mutating extracted data |
| `extraction` | orchestration, retries, persistence, state transitions | HTTP or HTML |
| `review` | human decisions, correction diffs, audit | model calls |

## Presentation

Two clients share the same services:

- **Classic UI (`/`)** — Jinja2 + HTMX, rendered by `app/web`, calling the service layer in-process.
- **SPA (`/app`)** — Vue 3 + Quasar, calling `/api`. FastAPI mounts `frontend/dist/assets` and returns
  `index.html` for any other `/app/*` path (history-mode fallback). In development, Vite proxies `/api`
  to the backend, so both origins are the same for cookies.

Both end at the same `documents` state machine, validation rules and review service. The SPA does not
reimplement business rules; it sends strings and the API normalizes them.

## Request sequence

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant A as API
    participant DB as Database
    participant J as Background job
    participant P as PDF service
    participant L as LLMProvider
    participant R as Rules

    C->>A: POST /api/documents (multipart)
    A->>A: magic bytes, size, MIME, page count, active content
    A->>DB: INSERT document (uploaded) + audit
    A-->>C: 201 {id, status}
    A->>J: process_document_job(id)
    J->>DB: status = processing
    J->>P: inspect + extract text
    alt no text layer
        P-->>J: empty text
        J->>DB: needs_review + no_text_layer
    else text available
        J->>L: versioned prompt (data-fenced)
        L-->>J: JSON text
        J->>J: parse + schema validation (retry bounded)
        J->>J: normalize + locate evidence
        J->>R: business rules (duplicates included)
        J->>DB: extraction + validation_result + needs_review
    end
    C->>A: GET /api/documents/{id}
    A->>DB: document + active extraction + review
    A-->>C: normalized data, flags, actions, signed URLs
```

## State machine

`documents.status` is the single source of truth; `reviews.review_status` mirrors the human
decision for cheap queries.

```mermaid
stateDiagram-v2
    [*] --> uploaded
    uploaded --> processing
    uploaded --> failed
    processing --> needs_review
    processing --> failed
    needs_review --> approved
    needs_review --> rejected
    needs_review --> processing: retry
    failed --> processing: retry
    failed --> rejected
    rejected --> processing: retry
    approved --> [*]
```

Illegal transitions raise `InvalidTransition`; the UI exposes only the actions the state allows.
There is no path from `processing` to `approved`: approval requires `needs_review` plus a reviewer.

## Data model

```mermaid
erDiagram
    documents ||--o{ extractions : "has attempts"
    documents ||--o| reviews : "has current review"
    documents ||--o{ audit_events : "logs"

    documents {
        string id PK
        string original_filename
        string storage_key
        string sha256 UK
        string status
        int page_count
        bool needs_ocr
        datetime uploaded_at
        datetime decided_at
        datetime deleted_at
    }
    extractions {
        string id PK
        string document_id FK
        int attempt_no
        bool is_active
        string provider
        string model
        string prompt_version
        string schema_version
        bool schema_valid
        json normalized_data
        json validation_result
        int latency_ms
        int cost_micros
    }
    reviews {
        string id PK
        string document_id FK
        string extraction_id FK
        string reviewer
        string review_status
        json corrected_data
        json corrected_fields
        datetime reviewed_at
    }
    audit_events {
        string id PK
        string document_id FK
        string event_type
        string actor
        json details
        string trace_id
    }
```

Design notes:

- **Attempts are append-only.** A retry deactivates the previous extraction and creates a new one
  with `attempt_no + 1`; only one row per document has `is_active = true`.
- **Corrections are a diff.** `reviews.corrected_data` holds the full corrected payload and
  `corrected_fields` the changed top-level keys, so the original extraction remains auditable.
- **Money never becomes a float.** Amounts are stored as canonical decimal strings inside JSON;
  `cost_micros` is an integer to stay exact and portable.
- **Timestamps are naive UTC** because SQLite does not preserve offsets; conversion happens at the
  serialization edge (`...Z`).

## Failure containment

| Layer | Failure | Handling |
|---|---|---|
| Upload | bad magic bytes, size, MIME | 4xx with a safe code, nothing persisted |
| Upload | corrupt/encrypted/active content | 4xx with a safe code, nothing persisted |
| Storage | file missing on read | `failed`, `storage_unavailable`, retryable |
| Parser | unexpected exception | `failed`, `corrupt_pdf` |
| Provider | timeout / 429 / 5xx | bounded retries, then `failed` + typed code |
| Provider | invalid JSON / schema | bounded retries, then `needs_review` + empty fields |
| Evidence | lookup exception | degraded to no evidence, never fatal |
| Pipeline | any uncaught exception | job wrapper marks `failed` + audits |
| Review | invalid correction payload | 409/422, transaction rolled back |

The background job opens its own session and commits per document, so a crash cannot leave a
half-written extraction visible. The state transition is the last persistence step before the audit.

## Concurrency

- Uploads are deduplicated by SHA-256 under a unique index; a duplicate returns the existing document.
- A document can only enter `processing` from states that allow it, so two retries cannot both start
  from `needs_review` in the same database (the second transition fails).
- SQLite serializes writes; for multi-worker deployments use PostgreSQL and a real queue.
- The in-process rate limiter is per worker. This is documented, not hidden.

## Scaling path

| MVP | Production step |
|---|---|
| SQLite | PostgreSQL (`postgresql+psycopg://`) with the same models |
| `BackgroundTasks` | Redis/RQ/Celery workers, one job per document, idempotent by document id |
| Local content-addressed storage | S3/GCS with the same `storage_key` contract |
| In-process PDF parsing | sandboxed worker/container with CPU/memory limits |
| Python duplicate scan over active extractions | JSONB columns + GIN index or a normalized invoice key table |
| In-memory rate limiting | Redis sliding window |
| `/metrics` reading `eval/report.json` | OpenTelemetry traces + metrics + eval history table |
