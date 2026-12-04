# Frontend: Quasar SPA

This document explains the Vue 3 + Quasar frontend: why it exists, how it is wired, and in what order
to read it if you are learning the stack.

## Why a second frontend

The project already had a complete server-rendered UI (Jinja2 + HTMX) at `/`. The SPA at `/app` was
added as a **learning vehicle** with a deliberate constraint: the backend keeps every business rule,
and the frontend only presents data and sends intentions. That makes the migration safe: the old UI
stays available as a reference, and the 187 backend tests keep working untouched.

The hybrid is a feature, not a leftover: `/app` can be developed and deployed incrementally, and the
classic UI remains a fallback.

## Stack

| Piece | Choice | Why |
|---|---|---|
| Framework | Vue 3.5 (`<script setup lang="ts">`) | composition API, typed props/emits |
| Component library | Quasar 2.17 | ready-made table, uploader, dialogs, dark mode, mobile |
| Build | Vite 5 | fast dev server and simple production build |
| State | Pinia 2 | one store for session, one for the inbox |
| Routing | Vue Router 4 (history mode) | deep links like `/app/documents/<id>` |
| HTTP | Axios | interceptors, `withCredentials`, simple error handling |
| Language | TypeScript (strict) | the API contract is typed by hand in `src/api/types.ts` |

## Structure

```
frontend/
  index.html
  vite.config.ts          base /app/, dev proxy /api -> :8000
  src/
    main.ts               Quasar plugins + Pinia + Router
    App.vue               global 401 listener
    api/
      types.ts            API DTOs (mirrors app/api/schemas.py)
      client.ts           axios instance + endpoint functions
      errors.ts           normalizes FastAPI's heterogeneous error payloads
    router/index.ts       routes + auth guard
    stores/
      session.ts          required/authenticated/reviewer
      inbox.ts            list, filters, pagination, counts
    layouts/MainLayout.vue
    pages/
      InboxPage.vue       upload + filters + QTable (server-side pagination)
      ReviewPage.vue      PDF + fields + flags + totals + actions + audit
      MetricsPage.vue     operational counters + evaluation report
      LoginPage.vue
      NotFoundPage.vue
    components/           StatusChip, FlagList, TotalsGrid, EvidenceDialog, AuditTrail
    composables/format.ts money/date/percent formatting and status metadata
```

## How it is served

- **Development:** `npm run dev` on <http://localhost:9000/app/>. Vite proxies `/api/*` to
  `http://127.0.0.1:8000` (`VITE_API_TARGET` to change it). Cookies stay same-origin, so there is no
  CORS configuration and no token handling in JavaScript.
- **Production:** `npm run build` writes `frontend/dist`. FastAPI serves it at `/app`:
  `/app/assets/*` is a static mount, `/app/<anything-else>` returns `index.html` so history-mode deep
  links work. If the directory is missing, `/app` returns a 503 explaining how to build it.
- The router uses `createWebHistory(import.meta.env.BASE_URL)`, and `base: '/app/'` in Vite keeps dev
  and production URLs identical.

## Static demo (no backend)

Public demo: <https://ai-document-intelligence-demo.pages.dev>. It is the same SPA built with
fixtures, so it does not need Docker, FastAPI or a database.

- `VITE_DEMO=1` (`.env.demo`) switches `src/api/client.ts` from `real.ts` to `demo.ts`. Both
  implement the same `ApiClient` interface, so pages do not know which one they are using.
- `src/demo/fixtures.json` is captured from the real app with
  `python -m scripts.make_demo_fixtures` (six documents: clean, inconsistent, no-text, credit note
  and an approved record, plus their PDFs, evidence images and the evaluation report).
- The demo client mutates an in-memory store: corrections, approve/force, reject, retry and a
  simulated upload. A page reload restores the fixtures.
- PDFs become blob URLs and evidence images are data URIs. With `assetsInlineLimit` the icon font is
  inlined too, so `dist-demo` is text-only and can be uploaded to hosts that reject binary parts.
- `public/_redirects` (`/* /index.html 200`) provides the history-mode fallback on Pages.
- The UI shows a DEMO badge and banner and hides the links that need a backend.

```bash
cd frontend
npm run build:demo                  # dist-demo, base /
npx vite preview --mode demo        # http://localhost:4173
npm run smoke:demo                  # Playwright against the demo

# deploy (project already exists)
$env:CLOUDFLARE_ACCOUNT_ID = "<account id>"
npm run deploy:demo                 # uses CLOUDFLARE_API_TOKEN from the environment
```

The deploy script pins `wrangler@3` because this machine runs Node 22.6 (wrangler 4 requires
22.12+). Regenerate the fixtures after changing demo content or the seeded dataset.

## Auth: cookie, not bearer

The PDF is shown in an `<iframe>`. A browser cannot attach an `Authorization` header to an iframe
request, so a bearer token held in memory would break the viewer.

The SPA therefore uses a cookie session:

| Endpoint | Purpose |
|---|---|
| `GET /api/auth/session` | `{ required, authenticated, reviewer }` |
| `POST /api/auth/session` `{ token }` | validates `DI_AUTH_TOKEN`, sets `di_auth` (HttpOnly, SameSite=Lax) |
| `DELETE /api/auth/session` | clears the cookie |

The SPA shell (`/app`) and these endpoints are public; every other API call is protected by the
existing middleware. When `DI_AUTH_TOKEN` is unset, the session endpoint reports `required: false` and
the login page never appears.

## State and data flow

1. The router guard loads `GET /api/auth/session` once and redirects to `/login` if needed.
2. `InboxPage` uses `useInboxStore` for rows, status filter and server-side pagination. Counts come
   from `/api/metrics` (cheap enough for the demo).
3. `ReviewPage` keeps the document in local `ref` state. The editable form is a flat copy of
   `effective_data`; on save/approve it sends **strings** and the backend normalizes them
   (`36.300,00`, `12/03/2025`). That keeps formatting logic in one place.
4. `POST /api/documents/{id}/approve` accepts optional corrections, so "edit + approve" is a single
   atomic request.

## Quasar pieces worth studying

- `QTable` with `rowsNumber` and `@request` for server-side pagination. Note: it does **not** emit the
  initial request in every version, so the page also fetches on mount and skips the duplicate request.
- `QUploader` with `url` + `field-name` (instead of a custom `factory`): the browser uploads directly
  to `/api/documents` and Quasar parses the `@uploaded`/`@failed` events.
- `QDialog` for the evidence image and the rejection reason.
- `Dark` plugin + `localStorage` for the theme.
- `Notify` for transient feedback.
- `QExpansionItem` to keep the review page dense.

## Running and verifying

```bash
# backend (from the repository root)
uvicorn app.main:app --reload

# frontend (another terminal)
cd frontend
npm install
npm run dev        # http://localhost:9000/app/
npm run build      # typecheck + production build
npm run smoke      # Playwright against a running backend on :8000
```

`npm run smoke` uses the installed Edge/Chrome channel (no browser download), exercises the inbox,
uploads a synthetic invoice, approves it through the UI, visits the metrics page and fails on any
console/page error. Screenshots land in `docs/screenshots/`.

For the authenticated flow, run a second backend with a token and use the auth smoke:

```bash
# terminal 1 (backend with auth)
DI_AUTH_TOKEN=test-token DI_DATABASE_URL=sqlite:///./data/auth-spa-test.db \
  uvicorn app.main:app --port 8010

# terminal 2
cd frontend && npm run smoke:auth
```

It verifies the redirect to `/login`, the cookie session, a signed PDF fetched from inside the
browser, and approval with the session in place.

## Learning path

If you are new to the stack, read in this order:

1. `src/main.ts` — how Quasar, Pinia and Router are installed.
2. `src/router/index.ts` — routes, base path, auth guard.
3. `src/stores/session.ts` — the smallest possible Pinia store.
4. `src/api/client.ts` and `types.ts` — the API boundary and types.
5. `src/pages/InboxPage.vue` — `QTable`, `QUploader`, filters, Pinia actions.
6. `src/pages/ReviewPage.vue` — the most interesting one: local form state, polling, conditional
   actions, dialogs, components.
7. `src/pages/MetricsPage.vue` — read-only dashboard.

## What is intentionally not done yet

- Taxes and line items are read-only in the UI; the API supports editing them.
- No component unit tests (the smoke test covers the wiring; Vitest would be the next step).
- No i18n (copy is Spanish); Quasar's i18n layer is a natural next lesson.
- No PWA/offline mode, although Quasar makes it a one-line addition.
- The API types are hand-written; `openapi-typescript` would generate them from `/openapi.json`.
