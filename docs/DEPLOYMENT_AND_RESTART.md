# Deployment, Clean-Machine Setup & Restart Guide

> **Application:** `EventSync - Live Workshop Check-In`  
> **Runtime:** Python 3.11+ / Flask 3.0.3 / Waitress WSGI / SQLite WAL

---

## 1. Clean Machine Installation (Windows PowerShell)

```powershell
git clone <your-repo-url> Event_sync
cd Event_sync
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Generate two independent 64-hex-character secrets inside `.env` (`SECRET_KEY` and `CODE_PEPPER`):

```powershell
python -c "import secrets; print('SECRET_KEY=' + secrets.token_hex(32)); print('CODE_PEPPER=' + secrets.token_hex(32))"
```

Paste those two lines into `.env` (never commit `.env` to Git).

---

## 2. Database Initialization & Migrations

```powershell
# Apply all Alembic migrations to create instance/eventsync.db
.\.venv\Scripts\flask.exe db upgrade

# Seed synthetic campus users, event WS-2026, and gates WS-101, WS-102, WS-103
.\.venv\Scripts\flask.exe seed-demo
```

To reset the demo database cleanly from scratch:

```powershell
Remove-Item -Force instance\eventsync.db* -ErrorAction SilentlyContinue
.\.venv\Scripts\flask.exe db upgrade
.\.venv\Scripts\flask.exe seed-demo
```

---

## 3. Running in Development vs. Production-Style Waitress

- **Threaded Waitress WSGI (recommended for multi-kiosk concurrent demos):**
  ```powershell
  .\.venv\Scripts\python.exe -m waitress --host=127.0.0.1 --port=5000 --threads=6 run:app
  ```
- **Flask Built-in Server (single-machine dev):**
  ```powershell
  .\.venv\Scripts\python.exe run.py
  ```

---

## 4. Safe Restart & Recovery Checklist

1. **Demonstrating Disconnected / Stale State (CP-4 Demo):**
   - Stop the server with `Ctrl + C` while `/organizer/dashboard` is open.
   - Within 4–5 seconds, the top status bar switches from `● LIVE SYNC (2s)` to `▲ DISCONNECTED / STALE` and counts seconds since the last successful update.
   - Restart Waitress with the command above; within 2 seconds the dashboard automatically recovers to `● LIVE SYNC (2s)` with zero lost data because all committed check-ins are durable in `instance/eventsync.db` (SQLite WAL).
2. **Changing Environment Rules Safely:**
   - Code expiry (`PASS_TTL_SECONDS=60`) and polling interval (`POLL_INTERVAL_MS=2000`) can be adjusted in `.env` and take effect on restart without code edits.
3. **Rotating Secrets (`SECRET_KEY` / `CODE_PEPPER`):**
   - Rotating `SECRET_KEY` invalidates existing browser sessions cleanly.
   - Rotating `CODE_PEPPER` invalidates all unredeemed active 60s pass codes cleanly (participants simply click `Rotate 60s Code`).
