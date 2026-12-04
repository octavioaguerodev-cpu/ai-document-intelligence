# Design decisions

Each entry is a decision that a reviewer might reasonably challenge. The context, the choice and the
trade-off are recorded so the reasoning survives the code.

---

## 1. A deterministic mock provider is the default

**Context.** The portfolio needs to run, be tested and be evaluated without an API key or a bill.

**Decision.** All model access goes through a small `LLMProvider` protocol. The default
implementation is rule-based and deterministic; an OpenAI-compatible adapter is one environment
variable away.

**Consequences.** CI is hermetic and free. The mock is intentionally weaker on unusual layouts, which
makes the validation layer and the evaluation meaningful. The flip side: the published metrics are a
baseline, not a claim about a frontier model — stated explicitly in the README.

---

## 2. Nothing is auto-approved

**Context.** The original design asked to "reduce manual work without trusting unverified output".

**Decision.** Every successful extraction ends in `needs_review`. Approval is a human action. Approval
re-runs the rules on the corrected data. There is no threshold at which the system approves on its own.

**Consequences.** The product is slower than a fully automated pipeline, and that is the point for
accounting data. The relevant metrics become review efficiency (corrected fields, blocking errors per
document), not "documents requiring review" — which would be trivially 100%.

---

## 3. Extractions are immutable; corrections are stored separately

**Context.** Auditing requires knowing what the model said, what the human changed and who approved.

**Decision.** `extractions` is append-only. Corrections live in `reviews.corrected_data` with a list of
changed fields. Retries create a new attempt and deactivate the previous one.

**Consequences.** The diff is always available; no destructive update exists. Storage grows with
retries, which is acceptable and bounded by the retry policy.

---

## 4. Money is `Decimal` and serialized as strings

**Context.** Binary floats lose cents, and models emit locale-specific formats.

**Decision.** Parse with a locale-tolerant parser into `Decimal`, quantize to 2 decimals with
`ROUND_HALF_UP`, persist canonical strings. Comparisons use a configurable tolerance.

**Consequences.** Exact arithmetic and portable JSON. Every consumer must parse the string as a
decimal; the API documents it. The heuristic for a single separator with three trailing digits
(`1.234` → thousands) is documented and tested.

---

## 5. Evidence is verified, not trusted

**Context.** A model can fabricate a quote that looks plausible but is not in the document.

**Decision.** The model returns an excerpt per field; the evidence locator searches the actual page
text and only then stores `page` + `bbox`. If the search fails, no evidence is stored and the field is
flagged.

**Consequences.** Highlights are honest by construction. A paraphrased excerpt loses its highlight,
which is the correct failure mode; the field still has a value and a warning.

---

## 6. Active PDF content is rejected, not sanitized

**Context.** JavaScript, launch actions and embedded files have no business in an invoice.

**Decision.** Reject at upload (`422`) based on catalog/annotation inspection plus a raw-byte marker
scan.

**Consequences.** A legitimate-but-unusual PDF could be refused; the error is explicit and the raw
scan is deliberately conservative. Production should still sandbox the parser.

---

## 7. Upload processing is a background task, not a queue

**Context.** Real model calls take seconds; the MVP must not block the request.

**Decision.** `BackgroundTasks` plus a job wrapper that owns its session and marks `failed` on any
uncaught exception. Stuck `processing` documents are detectable via `processing_started_at`.

**Consequences.** Simple, no Redis. It is not durable across process restarts and is not distributed —
both stated in the architecture doc, with the queue as the next step.

---

## 8. SQLite first, PostgreSQL switchable

**Context.** The portfolio must run with one command; the spec wants a production-shaped model.

**Decision.** SQLAlchemy 2 + Alembic with SQLite by default. No SQLite-specific SQL; JSON columns are
portable. The Postgres driver is an optional extra and the compose file has a profile.

**Consequences.** Zero infra to demo, one URL to change for real. Duplicate detection scans in Python
(see #9) instead of using JSONB operators, which is the main thing to revisit at volume.

---

## 9. Duplicate detection scans active extractions in Python

**Context.** Duplicate invoices across documents are an accounting risk. JSON-path queries are
dialect-specific and the invoice identity is `(supplier, number)` with fuzzy formatting.

**Decision.** Load active extractions of non-rejected documents (bounded at 2000) and compare
normalized supplier/tax id/number in Python.

**Consequences.** Correct and portable for MVP volumes; O(n) per extraction. At scale: a generated
`invoice_key` column with a unique index.

---

## 10. Signed, short-lived URLs for files and page images

**Context.** Document IDs are unguessable, but "unguessable" is not an authorization model.

**Decision.** HMAC-signed paths with expiry (`exp`, `sig`) generated server-side, plus `nosniff` and
`no-store` headers. Optional bearer/cookie auth on top.

**Consequences.** A leaked URL stops working after the TTL. Signing does not replace auth; both can be
enabled.

---

## 11. Rate limiting is in-process

**Context.** Uploads and model calls are the expensive operations.

**Decision.** A sliding-window limiter per client in memory, disabled by default in tests.

**Consequences.** Adequate for a single-worker demo; per-worker in production. Documented.

---

## 12. Forced approval requires a written reason

**Context.** Real documents contain legitimate rounding differences. A hard block would make the tool
unusable; a silent bypass would make it unsafe.

**Decision.** Blocking flags can be overridden with `force=true` plus a reason of 10+ characters. The
reason and the overridden flags are written to `audit_events` as `forced_approval`.

**Consequences.** Accountability without paralysis. The reason is free text, so its quality depends on
the reviewer; it is still better than an unrecorded click.

---

## 13. Prompt injection: data fencing, no tools, detection

**Context.** Invoice text is untrusted input and can contain instructions.

**Decision.** The document is delimited, fence-breaking sequences are neutralized, the model is told
the document is data, it has no tools, and a deterministic scan flags instruction-like phrases for the
reviewer.

**Consequences.** Even a successful injection cannot trigger actions, only bad extraction, which the
rules and the human catch. Detection is advisory (regex), not a guarantee.

---

## 14. Bounded retries with typed errors

**Context.** Provider failures are inevitable and have different meanings.

**Decision.** `LLMTimeout`, `LLMUnavailable` and `LLMInvalidOutput` are distinct. Retries are bounded
and backed off. Infrastructure failures end in `failed`; model-format failures end in `needs_review`
with empty fields so a human can type them.

**Consequences.** Predictable costs and no infinite loops. A provider outage never looks like a data
problem.

---

## 15. Evaluation: synthetic dataset with a dev/holdout split

**Context.** The portfolio must show measurement, and no real invoices may be used.

**Decision.** 40 synthetic PDFs (28 dev, 12 holdout) generated from a seed, with adversarial variants.
Metrics are per field, plus hallucination and missing-value detection. The holdout is never used to
tune the mock.

**Consequences.** Reproducible and private. Small n and synthetic layouts limit external validity;
both are stated. A real-model run requires a key and is a separate command.

---

## 16. Spanish UI, English code and docs

**Context.** The domain is Argentine invoicing; the audience is international.

**Decision.** User-facing copy and domain labels are Spanish; identifiers, comments, tests, README and
docs are English.

**Consequences.** Natural demo for local users, readable repository for reviewers.

---

## 17. Deltas from the original specification

The implementation resolves the inconsistencies found while reviewing the spec:

| Spec issue | Resolution |
|---|---|
| Diagram routed "valid" and "invalid" to the same queue | extraction always ends in `needs_review`; flags determine urgency |
| Validation mentioned discounts, schema had none | `discounts` added to the model schema and the totals rule |
| Confidence requested but absent from the schema | `confidence` map added, clamped, and used by a warning rule |
| No `rejected` state despite a reject action | `rejected` state + transitions + audit |
| "Documents requiring review" metric would be 100% | replaced by clean extractions, blocking errors and corrected fields |
| Negative amounts forbidden globally | allowed on credit notes, flagged elsewhere |
| Eval set size 30–50 vs 10–15 in phase 0 | 40 documents with an explicit dev/holdout split |
| Evaluation scheduled after the LLM phase | dataset/harness built before prompt tuning, run in CI |

---

## 18. A Quasar SPA next to the Jinja UI (hybrid)

**Context.** Learning Quasar/Vue was an explicit goal. A big-bang rewrite would put the working app at
risk and make it hard to compare the two approaches.

**Decision.** Keep the classic UI at `/` (Jinja + HTMX) and add a Vue 3 + Quasar SPA at `/app`. The SPA
consumes the existing JSON API; FastAPI serves the built assets with a history-mode fallback; Vite
proxies `/api` in development. Two API affordances were added specifically for a browser client:

- `POST /api/auth/session` sets an HttpOnly cookie (the PDF iframe cannot send an `Authorization`
  header).
- Corrections are normalized server-side (`36.300,00`, `12/03/2025`) and `POST /approve` accepts the
  corrections, making "edit + approve" atomic.

**Consequences.** Two UIs coexist until the SPA reaches parity, which means some duplication in labels
and presentation (never in business rules). The classic UI is the safe fallback. When parity is reached,
`app/web` can be deleted and `/` can redirect to `/app`.

---

## 19. The Quasar SPA is the only UI

**Context.** The SPA reached parity with the Jinja UI (inbox, review, evidence, metrics, login).
Keeping both meant duplicate copy, duplicate tests and two auth paths.

**Decision.** Remove `app/web` and its templates/HTMX assets. `/`, `/login`, `/metrics` and
`/documents/{id}` redirect to the SPA; auth is enforced only on `/api/*` (the SPA shell is public and
its guard handles the login page). `jinja2` is no longer a dependency.

**Consequences.** One UI and one auth flow to maintain. The SPA build (`frontend/dist`) is required to
use the app; if the server-rendered fallback is ever needed, it is in git history. ADR 18 is kept as
the record of the migration and is superseded by this one.

