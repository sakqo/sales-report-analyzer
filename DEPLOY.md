# Deploying to Render (free tier)

The web app runs on Render as a Python web service under gunicorn. Two ways to set it
up — the Blueprint route uses the included [render.yaml](render.yaml); the manual route
enters the same settings in the dashboard.

## Exact settings

| Setting | Value |
|---|---|
| Runtime | Python |
| Build command | `pip install -r requirements.txt` |
| Start command | `gunicorn webapp.app:app --bind 0.0.0.0:$PORT --workers 1` |
| Instance type | Free |
| Environment variable | `ANTHROPIC_API_KEY` = your key (set in the dashboard, never in the repo) |
| Environment variable (optional) | `PYTHON_VERSION` = `3.13.4` |

`PORT` is set automatically by Render — do not set it yourself. The start command binds
to it, and the app also honors it for the local dev server.

## Option A — Blueprint (uses render.yaml)

1. Push this repository to GitHub (or GitLab/Bitbucket). Before the first push, confirm
   no secrets are staged: `.env` is gitignored; run `git status` and check it's absent.
2. In the Render dashboard: **New +** → **Blueprint**.
3. Connect the repository. Render reads `render.yaml` and shows the service it will create.
4. Render prompts for `ANTHROPIC_API_KEY` (it's marked `sync: false` — the value lives
   only in Render, never in the repo). Paste your key.
5. Click **Apply**. First deploy takes a couple of minutes; the app URL appears on the
   service page.

## Option B — Manual dashboard setup

1. Push the repository to GitHub.
2. **New +** → **Web Service** → connect the repository.
3. Fill in:
   - **Language/Runtime**: Python
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `gunicorn webapp.app:app --bind 0.0.0.0:$PORT --workers 1`
   - **Instance Type**: Free
4. Under **Environment** → **Add Environment Variable**:
   - `ANTHROPIC_API_KEY` = your key
   - (optional) `PYTHON_VERSION` = `3.13.4`
5. **Create Web Service** and wait for the first deploy to go live.

## Verify after deploy

1. Open the service URL — the upload page should load.
2. Upload `data/sales_2025.csv`, pick a week, generate a report. The first report proves
   the API key is wired up (a 503 with a clear message means the key is missing).
3. Generate 6 reports in quick succession — the 6th should return the friendly
   rate-limit message (max 5 per IP per hour).

## Free-tier notes

- **Cold starts**: free services spin down after ~15 minutes idle; the next request
  takes up to a minute while the instance wakes. Subsequent requests are normal.
- **Rate limit is in-memory**: it resets on every restart/redeploy and is per-process —
  that's why the start command pins `--workers 1`. If you ever scale up or out, move the
  counter to a shared store (e.g. Redis).
- **Report generation is synchronous**: each request holds a worker for the length of
  the LLM call (~15-60s). With one worker, concurrent users queue behind each other —
  acceptable for a demo, not for real traffic.
- **Secrets**: the API key lives only in Render's environment settings. `.env` is
  gitignored for local development and must never be committed.
