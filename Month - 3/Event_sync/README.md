# EventSync - Live Workshop Check-In

> **SRS Reference:** Real-Time Web Application SRS — Brief 03 of 13 (SRS Version 2.0)  
> **UI Style:** Frosted Atmospheric Glass (Light & Dark Themes) with original "Syncy" comic mascot illustrations

EventSync is a multi-user, database-backed real-time workshop registration and check-in application built with **Flask**, **SQLAlchemy**, **Flask-Migrate**, **SQLite (WAL mode)**, **Flask-Login**, **Flask-WTF**, **qrcode**, and **vanilla JavaScript** (2-second JSON polling).

---

## Core Workflow
```text
Register for Session -> Get 60s Hashed Boarding Pass -> Volunteer Kiosk Check-In -> Live 2s Gate Count -> Immutable Audit Trail
```

## Key Features & Guarantees
- **60-Second Server-Time Codes:** Codes expire strictly against server UTC time (`PASS_TTL_SECONDS=60`), are stored as **HMAC-SHA256 hashes** (`ParticipantCode.code_hash`), and can be rotated or revoked immediately.
- **Zero Double-Counting (Idempotency):** Enforced by `UNIQUE(participant_id, session_id)` on `checkins` and transactional checks. Repeat scans return `ALREADY CHECKED IN` with the original seat/timestamp and add `0` to attendance counts.
- **Concurrency-Safe Seat Capacity:** Uses SQLite `WAL` mode + `PRAGMA busy_timeout=15000` + `BEGIN IMMEDIATE` + atomic conditional `UPDATE` + `CHECK(checked_in_count <= max_seats)` so simultaneous kiosk requests never overbook seats.
- **Role-Based Access Control (RBAC):** Server-side `@roles_required(...)` decorators isolate `participant`, `volunteer`, and `organizer` routes with CSRF protection and safe error pages (`400`/`403`/`404`/`500`).
- **Live Sync & Stale Detection:** Organizer dashboard polls `/api/sessions/summary` every 2 seconds, displays `"Last successful update: HH:MM:SS UTC"`, animates split-flap counters and live seat maps, and switches to `DISCONNECTED / STALE` if polling fails.

---

## Quick Start (Clean Windows PC)

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Create environment file and generate strong random secrets + seed passwords
Copy-Item .env.example .env
python -c "import secrets; t=open('.env').read(); t=t.replace('replace-with-a-long-random-secret-key', secrets.token_hex(32)).replace('replace-with-a-separate-random-pepper', secrets.token_hex(32)).replace('replace-with-organizer-seed-password', 'OrgPass123!').replace('replace-with-volunteer-seed-password', 'VolPass123!').replace('replace-with-participant-seed-password', 'PartPass123!'); open('.env','w').write(t)"

# 4. Run database migrations and seed synthetic demo data
flask db upgrade
flask seed-demo

# 5. Start the application (threaded Flask or Waitress)
python -m waitress --host=127.0.0.1 --port=5000 --threads=6 run:app
```

Open `http://127.0.0.1:5000` in your browser.

---

## Deploying to Vercel (Zero-Config Entrypoint + Postgres)

- **Entrypoint:** `pyproject.toml` sets `tool.vercel.entrypoint = "run:app"`, and `run.py` exposes top-level `app`.
- **Static Files:** All CSS, JS, and mascot PNGs live under `public/static/` so Vercel CDN serves `/static/*` directly while Flask uses `static_folder="../public/static"`.
- **Read-Only Filesystem Safe:** Flask `instance_path` and fallback SQLite use the OS temp directory (`/tmp` on Vercel) so the app never writes files into the project folder.
- **Database:** Set `DATABASE_URL` in Vercel Project Settings (`postgres://...` and `postgresql://...` are automatically normalized to `postgresql+psycopg://...`).
- **Required Production Environment Variables on Vercel:**
  - `SECRET_KEY` (long random hex string)
  - `CODE_PEPPER` (separate long random hex string)
  - `DATABASE_URL` (Postgres connection URI)
  - `FLASK_ENV=production` (hides the dev-only Demo Logins drawer)
  - `SESSION_COOKIE_SECURE=1`
  - `SEED_ORGANIZER_PASSWORD`, `SEED_VOLUNTEER_PASSWORD`, `SEED_PARTICIPANT_PASSWORD` (only needed when running `flask seed-demo`)

After setting `DATABASE_URL` and seed passwords, initialize the Postgres schema once from your machine:

```powershell
flask db upgrade
flask seed-demo
```

---

## Synthetic Demo Accounts

| Role | Campus Handle | Email | Password | Terminal |
| :--- | :--- | :--- | :--- | :--- |
| Organizer | `ORG-LEAD-01` | `organizer@eventsync.local` | `OrgPass123!` | `/organizer/dashboard` |
| Volunteer 1 | `VOL-GATE-01` | `volunteer1@eventsync.local` | `VolPass123!` | `/kiosk` |
| Volunteer 2 | `VOL-GATE-02` | `volunteer2@eventsync.local` | `VolPass123!` | `/kiosk` |
| Participant 1 | `STU-2026-041` | `ananya@eventsync.local` | `PartPass123!` | `/participant/pass` |
| Participant 2 | `STU-2026-043` | `diya@eventsync.local` | `PartPass123!` | `/participant/pass` |
| Participant 3 | `STU-2026-044` | `vikram@eventsync.local` | `PartPass123!` | `/participant/pass` |
| Participant 4 | `STU-2026-045` | `sana@eventsync.local` | `PartPass123!` | `/participant/pass` |

---

## Running Automated Tests & CP-5 Rehearsal

```powershell
# Run full pytest suite (including real parallel WAL concurrency tests)
.\.venv\Scripts\python.exe -m pytest -v

# Run CP-5 multi-browser & last-seat race rehearsal script
.\.venv\Scripts\python.exe scripts\rehearse_cp5.py
```

---

## Project Structure
- `eventsync/` — Flask app factory, config, SQLAlchemy models, RBAC/crypto helpers, transactional services, seed data, and blueprints.
- `migrations/` — Alembic / Flask-Migrate schema migration history.
- `templates/` & `public/static/` — Frosted light/dark Jinja2 views, CSS animations, vanilla JS polling/kiosk logic, and "Syncy" mascot illustrations.
- `tests/` — Pytest integration, security, rollback, and live multi-threaded Waitress/WAL concurrency tests.
- `docs/` — CP-1 Proposal, HTML/SVG wireframes, CP-2 Design, deployment guide, viva Q&A, rehearsal log, and final `.docx` report.
