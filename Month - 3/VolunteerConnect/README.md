# VolunteerConnect – Live Shift Planner

A multi-role volunteer roster and live coordination portal built with Django 5 + HTMX + Alpine.js.

## Stack
- **Backend:** Django 5.x, Python 3.12
- **Database:** PostgreSQL (Neon serverless)
- **Frontend:** HTMX (5s polling), Alpine.js, hand-written CSS — zero node build
- **Static:** WhiteNoise + CompressedManifestStaticFilesStorage
- **Deploy:** Vercel serverless (`@vercel/python`)

## Quick Start (local)

```bash
git clone <repo>
cd "volunteer_connect - live shift planner"
pip install -r requirements.txt
cp .env.example .env        # fill in DATABASE_URL
python manage.py migrate
python manage.py seed_demo  # idempotent synthetic data
python manage.py runserver
```

Open http://localhost:8000 — `python manage.py seed_demo` creates ten upcoming demo events and these accounts (password: `volunteer123`):

| Username | Role |
|----------|------|
| `admin1` | Admin |
| `org1` | Organizer |
| `zlead1` | Zone Lead |
| `vol1` | Volunteer |

These are shared demo credentials. Use them only in a local/demo database, never in production.

Organizers and admins can create an event with its first zone from the dashboard, then create or edit shifts from the shift drawer. Event and zone choices stay in sync, and invalid shift windows are returned inline for correction.

## Run Tests

```bash
pytest -q
```

Tests run against the configured PostgreSQL (`DATABASE_URL`). No SQLite.

## Deploy to Vercel

### Prerequisites
1. Create a [Neon](https://neon.tech) PostgreSQL database.
2. Install [Vercel CLI](https://vercel.com/docs/cli): `npm i -g vercel`

### Steps

```bash
vercel env add SECRET_KEY
vercel env add DATABASE_URL   # postgres://...?sslmode=require
vercel env add DEBUG          # False
vercel --prod
```

**After first deploy**, run migrations via Neon's SQL console or a one-off script:
```
python manage.py migrate --run-syncdb
```

> **Vercel cold-start caveat:** First request after inactivity may take 3–6s as the Python runtime initialises. Subsequent requests are fast.

> **Neon migrate step:** The `installCommand` in `vercel.json` runs `collectstatic` but NOT `migrate`. Always run `migrate` from your local machine pointing at the Neon DATABASE_URL before each deploy that includes model changes.

## Project Layout

```
api/index.py          Vercel WSGI entry-point
config/               Django project (settings, urls, wsgi)
accounts/             UserProfile model, roles, decorators
shifts/               Models, services, views, tests
  services.py         All mutations (atomic, BR-01..12)
  views/              volunteer.py, organizer.py, live.py
  tests/              pytest test suite
templates/            Jinja-free Django templates
static/               tokens.css, app.css, app.js
docs/                 ERD, PERMISSIONS, WALKTHROUGH, DECISIONS
```

## Demo Accounts

| Username | Password         | Role       |
|----------|------------------|------------|
| admin1   | volunteer123     | Admin      |
| org1     | volunteer123     | Organizer  |
| zlead1   | volunteer123     | Zone Lead  |
| vol1     | volunteer123     | Volunteer  |

