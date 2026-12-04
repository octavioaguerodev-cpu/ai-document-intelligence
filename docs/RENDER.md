# Render deployment

The functional demo runs the real backend (FastAPI + PyMuPDF + SQLite + the mock LLM provider) on
Render's free plan.

- **URL:** <https://ai-document-intelligence-wxjq.onrender.com>
- **SPA:** <https://ai-document-intelligence-wxjq.onrender.com/app/>
- **Service ID:** `srv-dc9dqr3rjlhs73c23bsg`
- **Repo:** <https://github.com/octavioaguerodev-cpu/ai-document-intelligence>
- **Runtime:** Docker (`Dockerfile`), plan free, region Virginia.
- **Health check:** `/healthz`.

## How it behaves

- **Cold start:** free instances sleep after ~15 minutes without traffic. The first request wakes the
  instance and can take about a minute.
- **Ephemeral disk:** SQLite and uploaded PDFs live inside the container and are lost on restart,
  redeploy or spin-down. `DI_SEED_DEMO_ON_START=true` recreates four synthetic invoices when the
  database is empty, so the demo is never blank.
- **Public demo:** `DI_AUTH_TOKEN` is unset, so anyone with the URL can use it. All visitors share the
  same database and the `demo-reviewer` identity. Never upload real invoices.
- **Resources:** 0.1 CPU / 512 MB. Small, synthetic, text-layer PDFs only; there is no OCR.
- **Model:** the provider is the deterministic mock. To try a real model, set `DI_LLM_PROVIDER`,
  `DI_LLM_MODEL` and `DI_LLM_API_KEY` in the Render environment.
- **No paid services:** no persistent disk, no Postgres, no VPS. Free Render Postgres is not used
  because it expires after 30 days. The demo is a showcase; for durable data use Neon/Supabase + an
  object store.

## API key and helper

The Render API key is **not** in the repository. It lives on the machine at:

```
%USERPROFILE%\.config\render\api_key        # Windows
~/.config/render/api_key                    # macOS / Linux
```

or in the `RENDER_API_KEY` environment variable. Treat it as an account-level secret: rotate it from
the Render dashboard if it is ever shared.

`scripts/render.py` is the reusable helper (it works for any Render project):

```bash
python -m scripts.render services
python -m scripts.render status srv-dc9dqr3rjlhs73c23bsg
python -m scripts.render deploys srv-dc9dqr3rjlhs73c23bsg
python -m scripts.render deploy srv-dc9dqr3rjlhs73c23bsg
```

This is the practical "tool" equivalent to an MCP for Render: a stable CLI plus a local secret file.
A dedicated MCP server could wrap the same endpoints later.

## Deploying changes

`autoDeploy` is off. Two options:

1. **Manual** (works immediately): `python -m scripts.render deploy srv-dc9dqr3rjlhs73c23bsg`.
2. **CI**: the `deploy` job in `.github/workflows/ci.yml` runs after the tests pass on `main` and
   calls the Render API with the `RENDER_API_KEY` repository secret. Add the secret in
   **Settings → Secrets and variables → Actions** if it is not present.

The first deploy was created through the Render API with:

```json
{
  "type": "web_service",
  "name": "ai-document-intelligence",
  "ownerId": "tea-dbfp0iei0phs73db85v0",
  "repo": "https://github.com/octavioaguerodev-cpu/ai-document-intelligence",
  "branch": "main",
  "autoDeploy": "no",
  "serviceDetails": {
    "env": "docker",
    "plan": "free",
    "region": "virginia",
    "healthCheckPath": "/healthz",
    "envSpecificDetails": { "dockerContext": ".", "dockerfilePath": "./Dockerfile" }
  },
  "envVars": [
    { "key": "DI_ENVIRONMENT", "value": "production" },
    { "key": "DI_SEED_DEMO_ON_START", "value": "true" },
    { "key": "DI_SECRET_KEY", "generateValue": true }
  ]
}
```

## Verifying

```bash
curl https://ai-document-intelligence-wxjq.onrender.com/healthz
cd frontend
$env:DI_BASE_URL="https://ai-document-intelligence-wxjq.onrender.com"
npm run smoke
```

The smoke uploads a synthetic invoice, reviews and approves it, and checks the metrics page with a
real browser. The evidence locator, validation rules and audit trail are the same code that runs
locally.
