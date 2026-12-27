# FreelanceHub

A **portfolio demo** freelance marketplace built with **Flask**, **SQLite**, and **Vanilla JS**.

- **Public demo URL:** https://thefreelancehub.me/ *(live deployment is separate from local changes; verify deployed revision before relying on it)*
- **Source reference:** [NishantProjects/Freelance](https://github.com/NishantProjects/Freelance)

> **Portfolio demo boundaries:** Seeded listings are sample data labelled `Sample`. Checkout is simulated with generated `DEMO...` references — **no real payments, cards, bank details, OTPs, escrow, payouts, refunds, email delivery, or dispute teams exist**. Do not reuse real passwords or submit sensitive personal data.

---

## Architecture & How Features Work

- **Backend:** Flask 3 (`freelancehub/app.py`) with a `create_app()` factory and module-level `app` for Gunicorn (`gunicorn --chdir freelancehub app:app`).
- **Database:** SQLite (`WAL` mode, `foreign_keys=ON`, secondary indexes, context-managed connections that always close). Schema and the 8 static categories initialize via `init_db()`; sample users and listings are **not** inserted automatically unless explicitly opted in.
- **Uploads:** Stored under `FREELANCEHUB_UPLOAD_DIR` (defaults to `freelancehub/static/uploads`) and served through `/uploads/<filename>` with `X-Content-Type-Options: nosniff` and `Content-Disposition: attachment` for non-image files.
- **Frontend:** Server-rendered Jinja2 templates (`freelancehub/templates/`), `static/css/style.css`, and Vanilla JS (`static/js/main.js`).
- **Listing helpers (deterministic, no LLM or external API):**
  - **Listing Assistant (`/api/chat`):** keyword matching and SQLite title/tag/category search.
  - **Category suggestion (`/api/auto-categorize`):** keyword-count scoring.
  - **Price guidance (`/api/suggest-price`):** average, min, and max of approved listings in the selected category, or a static fallback range when empty (no random jitter).
  - **Recommendations (`/recommendations`):** when signed in, filters to categories from the user's ordered and saved listings and ranks by average rating and views (falling back to all approved listings when no history exists).
- **Order lifecycle:** Buyer places a demo order (`pending`) → seller accepts (`active`) or declines (`cancelled`) → buyer may request a revision (`revision_requested`) and seller may resubmit (`active`) → buyer approves completion (`completed`). Reviews require a `completed` order and are restricted to one review per buyer per service. Accepting a custom offer in an inquiry creates a `pending` demo order at the agreed price; accepting a proposal on the Buyer Requests board closes the request and selects the seller without automatically placing an order.

---

## Local Setup

Requires **Python 3.11+** (configured in `.python-version` as `3.11`, used by both Render and GitHub Actions; `runtime.txt` is retained only for legacy reference since Render's native Python runtime ignores it). Test dependencies live in `requirements-dev.txt`, separate from runtime `requirements.txt`.

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pip check

$env:FLASK_DEBUG = "true"
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
# Optional: seed non-privileged sample catalogue (no admin account is created)
python -m flask --app freelancehub/app.py seed-demo
python run.py
```

Open `http://127.0.0.1:5000`.

### Linux / macOS (Bash)

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pip check

export FLASK_DEBUG=true
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
# Optional: seed non-privileged sample catalogue (no admin account is created)
python -m flask --app freelancehub/app.py seed-demo
python run.py
```

Open `http://127.0.0.1:5000`.

> No demo account passwords are committed or displayed in the UI. Sign up fresh buyer/seller accounts locally, or privately set `DEMO_USER_PASSWORD` before running `seed-demo`. Re-running `seed-demo` is safe and idempotent: it never duplicates sample listings, never modifies existing user rows, and never overwrites service images.

---

## Running Tests

Tests always run in isolated temporary SQLite databases and upload directories (`tmp_path`) and never modify the project database or uploads.

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
```

```bash
# Linux / macOS
python -m pip check
python -m pytest -q
```

With coverage:

```bash
python -m pytest -q --cov=app --cov-report=term-missing
```

---

## Environment Variables

Copy `.env.example` as a reference (placeholders only — never commit real `.env` files). The app reads variables directly from the environment:

| Variable | Purpose | Default |
|---|---|---|
| `SECRET_KEY` | Flask session secret (**required** when `FLASK_DEBUG` is false) | None (fails closed in prod) |
| `FLASK_DEBUG` | Enable Flask debug mode (`true`/`false`) | `false` |
| `HOST` / `PORT` | Bind host and port for `run.py` | `127.0.0.1` / `5000` |
| `SESSION_COOKIE_SECURE` | Set `true` behind HTTPS in production | `false` |
| `FREELANCEHUB_DB_PATH` | SQLite database file path | `freelancehub/freelancehub.db` |
| `FREELANCEHUB_UPLOAD_DIR` | Directory for uploaded images/attachments | `freelancehub/static/uploads` |
| `FREELANCEHUB_SEED_DEMO` | Set `1` only for disposable demos to auto-seed non-privileged sample listings | `0` |
| `DEMO_USER_PASSWORD` | Optional private password for newly seeded demo users (otherwise random per user) | Random |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | Used **only** by explicit admin CLI commands (never auto-seeded at startup) | None |

---

## Private Admin Setup & Password Rotation

There is **no built-in default admin account or password fallback**. Missing credentials never create a privileged login.

1. **First-time admin creation** (interactive hidden prompt avoids shell history/chat exposure):

```bash
# Set FREELANCEHUB_DB_PATH first if targeting a custom database location
python -m flask --app freelancehub/app.py create-admin --email you@example.com --name "Site Admin"
```

2. **Rotating an existing admin password** (updates the existing `users` row directly — changing an environment variable alone never overwrites an existing database hash):

```bash
python -m flask --app freelancehub/app.py set-admin-password --email you@example.com
```

Both commands require a password of at least 10 characters, never print passwords to stdout, and require `SECRET_KEY` (or `FLASK_DEBUG=true` locally) to be set in the environment so app initialization fails closed in production.

---

## Data Persistence & Deployment Notes

**Disposable free demo vs. retained data:**

- **Disposable free demo:** On ephemeral filesystems (such as Render's free tier without a mounted disk), restarts and redeploys wipe local SQLite data and uploads. Only treat that setup as disposable, optionally setting `FREELANCEHUB_SEED_DEMO=1` so the sample catalogue repopulates cleanly without creating a default admin.
- **Retained-data deployment:** Mounting only `freelancehub/static/uploads` does **not** preserve SQLite. To retain user accounts, listings, orders, messages, and uploads across restarts, mount persistent storage covering **both**:
  1. `FREELANCEHUB_DB_PATH` (and its parent directory, because SQLite WAL mode creates sibling `-wal` and `-shm` files alongside the database file).
  2. `FREELANCEHUB_UPLOAD_DIR`.
- **Backup & rollback note:** For live SQLite databases, use SQLite's online backup API (not a raw file copy during writes) and back up the upload directory separately outside the repository and ephemeral disk.

Startup refuses to overwrite an existing unreadable/corrupted SQLite file and reports clear diagnostics for invalid or unwritable storage paths.

`render.yaml` and `Procfile` preserve:

```
gunicorn --chdir freelancehub app:app --workers 2 --threads 2 --bind 0.0.0.0:$PORT --timeout 120
```

Before deploying, an owner must confirm `SECRET_KEY`, `FLASK_DEBUG=false`, `SESSION_COOKIE_SECURE=true`, storage persistence requirements, and private admin setup.

---

## Project Layout

```
Freelance-main/
├── .env.example
├── .github/workflows/ci.yml
├── .python-version
├── Procfile
├── README.md
├── pytest.ini
├── render.yaml
├── requirements.txt
├── requirements-dev.txt
├── run.py
├── runtime.txt
├── freelancehub/
│   ├── app.py
│   ├── requirements.txt
│   ├── static/
│   └── templates/
└── tests/
    ├── conftest.py
    ├── test_config_storage_admin.py
    ├── test_csrf.py
    ├── test_homepage_stats.py
    ├── test_phase2_regressions.py
    ├── test_seed_and_runtime.py
    ├── test_truthful_copy_and_apis.py
    └── test_workflows.py
```

---

## Known Limitations

- SQLite is single-node local storage; multi-instance horizontal scaling is not supported.
- State-changing POST forms, multipart uploads, and `fetch`/AJAX POST endpoints are protected by Flask-WTF `CSRFProtect`. `GET /logout` remains a link for navigation convenience.
- `render.yaml` is configured for a disposable `$0` portfolio demo (`FREELANCEHUB_SEED_DEMO=1`, `SESSION_COOKIE_SECURE=true`, `FLASK_DEBUG=false`, `runtime: python`, `.python-version` set to `3.11`).
- File uploads check extensions and image magic bytes (PNG/JPEG/GIF/WEBP), but do not perform full malware scanning or re-encoding.
- The repo retains 12 inactive `hero-*.js` animation files (only `hero-v13-voronoi.js` is loaded) and `code snippets.doc` (legacy HTML report snippets).
- Support tickets are stored in SQLite only; no email notifications are sent.
- Live deployment hosting configuration, Render environment variables, and persistent disk mounts are **not** managed by this repository and must be checked separately.
