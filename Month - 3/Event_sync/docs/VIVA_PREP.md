# Viva Preparation & Requirement-Change Impact Guide

> **Project:** `EventSync - Live Workshop Check-In` (SRS v2.0, Brief 03 of 13)

---

## 1. Core Viva Questions & Simple, Accurate Answers

### Q1: "Why Flask and not Django?"
- **Simple answer:** Flask keeps every security check, database transaction, and route explicit instead of hiding them behind framework conventions.
- **Concrete points from our code:**
  - In [eventsync/security.py](../eventsync/security.py), our `@roles_required(...)` decorator explicitly checks `current_user.role` and writes an `AUTH_DENIED` `AuditEntry`.
  - In [eventsync/services.py](../eventsync/services.py), `perform_checkin()` explicitly issues `BEGIN IMMEDIATE` and an atomic `UPDATE capacities ... WHERE checked_in_count < max_seats` guard.
  - Because EventSync has one focused real-time workflow (`register -> code -> check in -> live count -> audit`) rather than a generic CMS/admin site, Django's built-in admin and heavy scaffolding are unnecessary overhead.

### Q2: "What happens on simultaneous updates (two kiosks scanning at the exact same moment)?"
- **Simple answer:** SQLite WAL mode lets readers keep polling without blocking, while `BEGIN IMMEDIATE` forces the two simultaneous writers to go one after another in milliseconds, backed by database constraints.
- **Two race scenarios proven in `tests/test_eventsync.py`:**
  1. **Same participant scanned at two kiosks simultaneously (`test_concurrent_same_participant_two_kiosks_wal`):** First kiosk inserts the `Checkin` (`BOARDED`); the second sees the existing row (and would also be blocked by `UNIQUE(participant_id, session_id)`) and returns `ALREADY_CHECKED_IN` with `0` added count.
  2. **Two different participants racing for the last 1 seat (`test_concurrent_last_seat_race_two_kiosks_wal`):** First kiosk claims the seat (`checked_in_count` becomes `max_seats`); the second's conditional `UPDATE ... WHERE checked_in_count < max_seats` matches `0` rows (and `CHECK(checked_in_count <= max_seats)` enforces the ceiling), returning `DENIED_FULL`.

### Q3: "Who can change a record?"
- **Simple answer:** Nobody can change a record unless the server explicitly verifies their authenticated role and ownership—never trust hidden buttons or client JavaScript.
- **Exact server boundaries:**
  - `participant`: can only register *themselves* for an `OPEN` session and issue/rotate/revoke *their own* 60s Boarding Pass.
  - `volunteer`: can only submit check-ins on `/kiosk` and `/api/checkins`; gets `403` on `/organizer/*`.
  - `organizer`: can create/update sessions and capacities, revoke active passes, and view audit logs; **nobody** can edit or delete historical `AuditEntry` or `Checkin` rows via the UI/API.

### Q4: "What if the client disconnects or campus Wi-Fi drops?"
- **Simple answer:** The dashboard never pretends old numbers are live.
- **How our UI handles it (`static/js/eventsync.js`):**
  - Every successful 2-second poll updates `"Last successful update: HH:MM:SS UTC"` from the server's clock.
  - If a fetch fails or more than 5 seconds pass without a successful response, the status bar turns red (`▲ DISCONNECTED / STALE`), shows the exact seconds since the last sync, and keeps retrying automatically (plus a manual `Sync Now` button).

### Q5: "How are check-in codes protected against screenshots or database leaks?"
- **Simple answer:** Codes expire in 60 seconds using server UTC time (`expires_at <= utcnow()`), and the database only stores an `HMAC-SHA256` hash (`ParticipantCode.code_hash`), never the plaintext code. Rotating or revoking a pass marks old codes `revoked = True` immediately.

---

## 2. Live Mentor Requirement-Change Cheat Sheet

If the mentor asks to change a rule live during defense, here is the exact map of **Models -> Endpoints -> Tests** affected:

| Possible Mentor Change | Models Affected | Services / Endpoints Affected | Tests to Update / Run |
| :--- | :--- | :--- | :--- |
| **Change code expiry from 60s to 30s (or 120s)** | `ParticipantCode.expires_at` (data unaffected) | `.env` `PASS_TTL_SECONDS`, `eventsync/config.py`, `services._issue_fresh_code_in_tx()`, `templates/participant/pass.html` (`data-ttl`) | `test_expired_code_20_seconds_ago_rejected` |
| **Change seat capacity rule (e.g., allow 10% waitlist overflow or per-role seats)** | `Capacity` (`max_seats`, `CK` constraint) | `services.perform_checkin()` (`UPDATE capacities` guard), `routes/organizer.py` (`update_session`), `templates/organizer/dashboard.html` | `test_full_session_enforces_max_seats`, `test_concurrent_last_seat_race_two_kiosks_wal` |
| **Allow volunteers to also view Check-In timestamps or revoke passes** | None (uses `User.role`) | `@roles_required(...)` in `eventsync/routes/organizer.py` and `eventsync/routes/api.py` (`api_sessions_summary`) | `test_unauthorized_direct_url_and_api_access_blocked` |
| **Add a check-in field (e.g. "Session Track" or "Device Tag" on Kiosk)** | `Checkin` (new column + `flask db migrate`) | `forms.KioskCheckinForm`, `services.perform_checkin()`, `routes/api.py`, `templates/kiosk/index.html` | `test_happy_path_register_pass_checkin_and_reconciliation` |
| **Change polling speed from 2s to 1s or switch to SSE** | None | `.env` `POLL_INTERVAL_MS`, `static/js/eventsync.js` (`setInterval`), `routes/api.py` | Manual two-browser demo + `test_server_filters_audit_and_all_screens_render` |
