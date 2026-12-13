# Checkpoint 2 (CP-2): System Design — EventSync - Live Workshop Check-In

> **SRS Reference:** Brief 03 of 13 (SRS v2.0) — Gate CP-2 Design  
> **Deliverables:** ER Diagram, Permission Matrix, Page/API Map, State Transitions, and Test Plan

---

## 1. Entity-Relationship (ER) Model

All required entities (`User`, `Event`, `Session`, `Capacity`, `ParticipantCode`, `Checkin`, `AuditEntry`) plus `Registration` (for explicit session enrollment) are normalized in SQLite (WAL mode).

```text
+--------------------+         +--------------------+         +--------------------+
|       User         |         |       Event        |         |      Session       |
+--------------------+         +--------------------+         +--------------------+
| PK id              | 1     * | PK id              | 1     * | PK id              |
| UQ public_id       |<--------| FK created_by_id   |-------->| FK event_id        |
| UQ email           |         | UQ code (WS-2026)  |         | UQ code (WS-101)   |
| UQ campus_code     |         |    title           |         |    gate_label (A1) |
|    display_name    |         |    description     |         |    title           |
|    role            |         |    is_active       |         |    starts_at (UTC) |
|    password_hash   |         |    created_at      |         |    ends_at (UTC)   |
|    is_active       |         +--------------------+         |    status          |
|    created_at      |                                        |    created_at      |
+--------------------+                                        +--------------------+
   |       |       |                                             |       |       |
   | 1     | 1     | 1                                         1 |     1 |     1 |
   |       |       +---------------------------------+           |       |       |
   |       |                                         |           |       |       |
   v *     v *                                       v *         v 1     v *     v *
+--------------------+     +--------------------+  +--------------------+  +--------------------+
|   Registration     |     |  ParticipantCode   |  |      Checkin       |  |     Capacity       |
+--------------------+     +--------------------+  +--------------------+  +--------------------+
| PK id              |     | PK id              |  | PK id              |  | PK id              |
| UQ public_id       |     | UQ public_id       |  | UQ public_id       |  | UQ,FK session_id   |
| FK participant_id  |     | FK participant_id  |  | FK participant_id  |  |    max_seats (>=1) |
| FK session_id      |     | FK session_id      |  | FK session_id      |  |    checked_in_count|
|    status          |     | UQ code_hash       |  | FK code_id         |  |    updated_at      |
|    registered_at   |     |    issued_at (UTC) |  | FK checked_in_by_id|  +--------------------+
+--------------------+     |    expires_at(UTC) |  |    seat_number     |
  UQ(participant_id,       |    revoked (bool)  |  |    checked_in_at   |  CK: 0 <= count
     session_id)           |    revoked_at      |  +--------------------+      <= max_seats
                           |    used_at         |    UQ(participant_id,
                           +--------------------+       session_id)
                                                     UQ(session_id,
                                                        seat_number)

+------------------------------------------------------------------------+
|                              AuditEntry                                |
+------------------------------------------------------------------------+
| PK id | UQ public_id | FK actor_id (nullable) | actor_label            |
| action | target_type | target_id | old_state | new_state | result    |
| details | created_at (UTC)                                             |
+------------------------------------------------------------------------+
```

### Database Integrity & Concurrency Rules
1. **Predictable IDs (FR-02):** `USR-0001`, `EVT-001`, `SES-001`, `REG-00001`, `PASS-00001`, `CHK-00001`, `AUD-00001`.
2. **Hashed Short-Lived Codes:** `ParticipantCode.code_hash` stores `HMAC-SHA256(pepper, normalized_code)`. Plaintext codes are never persisted in the database.
3. **Database-Enforced Idempotency:** `uq_checkin_participant_session` guarantees at most one `Checkin` row per participant per session even if application checks race.
4. **Database-Enforced Seat Cap:** `Capacity` enforces `CHECK(checked_in_count >= 0 AND checked_in_count <= max_seats)` and `uq_checkin_session_seat` prevents duplicate seat numbers.
5. **SQLite WAL + Immediate Locking:** Every connection executes `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000;`. Check-in mutations use `BEGIN IMMEDIATE` so simultaneous kiosk requests serialize cleanly without lost updates or double-counts.

---

## 2. Role-Permission Matrix (RBAC)

All authorization checks run server-side via `@login_required` + `@roles_required(...)` decorators and ownership checks. Client UI hiding is never relied upon.

| Resource / Action | Anonymous | `participant` | `volunteer` | `organizer` |
| :--- | :---: | :---: | :---: | :---: |
| View Login / Register screen (`/auth/login`, `/auth/register`) | Yes | Redirect | Redirect | Redirect |
| Register new `participant` account | Yes | No | No | No |
| View open sessions list | No | Yes | Yes | Yes |
| Register self for an `OPEN` session | No | Yes (self only) | No | No |
| Issue / rotate / revoke own 60s Boarding Pass | No | Yes (own only) | No | Revoke any |
| Revoke *another* participant's code | No | No (`403`) | No (`403`) | Yes |
| Access Volunteer Kiosk & submit check-in scan (`POST /api/checkins`) | No | No (`403`) | Yes | Yes |
| Access Live Organizer Dashboard (`/organizer/dashboard`) | No | No (`403`) | No (`403`) | Yes |
| Poll live session counts (`GET /api/sessions/summary`) | No | Own status only | Active gate summary | Full summary + attendees |
| Create / edit / open / close Sessions & Capacities | No | No (`403`) | No (`403`) | Yes |
| View immutable Audit History (`/organizer/audit`) | No | No (`403`) | No (`403`) | Yes |

---

## 3. Page & API Route Map

### HTML Page Endpoints (Flask Blueprints + Jinja2 + Flask-WTF CSRF)
| Route | Method(s) | Role(s) | Purpose |
| :--- | :--- | :--- | :--- |
| `/` | `GET` | Any | Redirects authenticated users to role terminal, else `/auth/login` |
| `/auth/login` | `GET, POST` | Public | Boarding Gate sign-in |
| `/auth/register` | `GET, POST` | Public | Synthetic participant registration (`role='participant'` enforced server-side) |
| `/auth/logout` | `POST` | Authenticated | CSRF-protected logout |
| `/participant/pass` | `GET` | `participant` | Session enrollment list + live 60s Boarding Pass (QR + code + countdown ring) |
| `/participant/register-session` | `POST` | `participant` | Enroll in an `OPEN` session & issue initial 60s Boarding Pass |
| `/participant/pass/rotate` | `POST` | `participant` | Revoke prior active code & issue a new 60s code |
| `/participant/pass/revoke` | `POST` | `participant` | Immediately revoke own active Boarding Pass |
| `/kiosk` | `GET` | `volunteer, organizer` | Volunteer Gate Checker Kiosk (typed code + optional camera QR scanner) |
| `/organizer/dashboard` | `GET` | `organizer` | Flight Control live dashboard (2s polling, split-flap counters, seat map, server-side search/filter) |
| `/organizer/sessions` | `GET, POST` | `organizer` | Create & manage Events, Sessions, Gate labels, Seat Capacities, and status (`DRAFT`/`OPEN`/`CLOSED`) |
| `/organizer/sessions/<int:session_id>/update` | `POST` | `organizer` | Update session status (`OPEN`/`CLOSED`) or `max_seats` (never below `checked_in_count`) |
| `/organizer/codes/<int:code_id>/revoke` | `POST` | `organizer` | Revoke a participant's active pass |
| `/organizer/audit` | `GET` | `organizer` | Server-filtered Audit History (`actor`, `result`, `action`, `q`) |

### JSON API Endpoints (Live Updates, Registration, Check-In & Health)
| Endpoint | Method | Role(s) | CSRF | Purpose |
| :--- | :--- | :--- | :---: | :--- |
| `/api/health` | `GET` | Public | N/A | Lightweight health probe (`status`, `server_utc`) |
| `/api/sessions/register` | `POST` | `participant` | Yes | JSON registration endpoint returning registration + 60s code + QR SVG |
| `/api/checkins` | `POST` | `volunteer, organizer` | Yes | Idempotent atomic check-in endpoint (`session_id`, `code`); returns `BOARDED`, `ALREADY_CHECKED_IN`, or `DENIED` reason |
| `/api/sessions/summary` | `GET` | `volunteer, organizer` | N/A | Live 2-second poll endpoint returning per-session counts, seat map occupancy, filtered check-in rows, and `server_utc` |
| `/api/participant/status` | `GET` | `participant` | N/A | Participant 2-second poll endpoint updating `PENDING` -> `BOARDED` and remaining server TTL |

---

## 4. State Transition Diagrams

### A. Session Lifecycle
```text
[DRAFT] --(Organizer opens gate)--> [OPEN] --(Organizer closes gate)--> [CLOSED]
   ^                                   |                                    |
   +-----------(Organizer reopens)-----+------------------------------------+
```
*Rule:* Check-ins are accepted **only** when `session.status == "OPEN"` and `event.is_active == True`.

### B. Participant Check-In Code Lifecycle (`ParticipantCode`)
```text
                   +(60s elapsed on server UTC)+
                   v                           |
[NONE] --(Issue)--> [ACTIVE (60s TTL)] --------+--> [EXPIRED] (Rejected: TOKEN_EXPIRED)
                        |     |
    (Rotate / Revoke)---+     +--(Valid Kiosk Scan)--> [USED] (Checkin created)
            |                                             |
            v                                             v
        [REVOKED]                                 (Repeat Scan)
    (Rejected: TOKEN_REVOKED)                  --> [ALREADY CHECKED IN]
                                                  (0 count added; idempotent)
```

### C. Check-In Request Decision Flow (`POST /api/checkins`)
1. Authenticate user & verify role in `{volunteer, organizer}` and valid CSRF token.
2. Start SQLite `BEGIN IMMEDIATE` transaction.
3. Validate `session_id` exists, `event.is_active`, and `session.status == 'OPEN'` -> else log `AuditEntry(REJECTED_INVALID_SESSION)`, rollback, return `400/404`.
4. Hash submitted code (`HMAC-SHA256`) and look up `ParticipantCode` for `session_id`:
   - Not found -> log `AuditEntry(REJECTED_INVALID_CODE)`, return `404`.
   - `revoked == True` -> log `AuditEntry(REJECTED_REVOKED)`, return `409`.
   - `expires_at <= now_utc` (strict server UTC comparison) -> log `AuditEntry(REJECTED_EXPIRED)`, return `410`.
   - Verify participant has active `Registration` for `session_id`.
5. Check if `Checkin(participant_id, session_id)` already exists:
   - Exists -> mark code `used_at = now_utc` if unset, log `AuditEntry(REJECTED_DUPLICATE)`, return `200` with `status="ALREADY_CHECKED_IN"`, original `seat_number` & `checked_in_at`, **count unchanged**.
6. Lock & read `Capacity` row for `session_id`:
   - If `checked_in_count >= max_seats` -> log `AuditEntry(REJECTED_FULL)`, return `409` with `status="DENIED_FULL"`.
7. Atomically increment `checked_in_count += 1`, assign `seat_number = new_count`, insert `Checkin`, mark `ParticipantCode.used_at = now_utc`, insert `AuditEntry(ACCEPTED)`, commit transaction, return `201` with `status="BOARDED"`.

---

## 5. Automated & Manual Test Plan (`pytest` + Two-Browser Demo)

| Test ID | Scenario | SRS Requirement | Expected Result |
| :--- | :--- | :--- | :--- |
| `T-01` | Role-based registration, login & redirect | FR-01, Security | Participant/Volunteer/Organizer routed to respective screens; passwords hashed |
| `T-02` | Happy path: register -> issue 60s pass -> kiosk scan -> live summary | FR-01, FR-02, FR-04 | `Checkin` created, `checked_in_count == 1`, `AuditEntry(ACCEPTED)` logged, summary reconciles |
| `T-03` | Expired code (expired **20 seconds ago** via server UTC) | Sec 4, Sec 7, CP-5 | HTTP `410`, `DENIED: EXPIRED`, count stays 0, `AuditEntry(REJECTED_EXPIRED)` logged |
| `T-04` | Double scan (same code or rotated second code for same participant) | FR-05, Sec 4, Sec 7 | Returns `ALREADY_CHECKED_IN` with original timestamp; count stays 1 (0 double counts) |
| `T-05` | Invalid or `CLOSED` session on check-in | Sec 4, Sec 7 | HTTP `400`/`404`, `DENIED`, count unchanged, `AuditEntry(REJECTED_INVALID_SESSION)` |
| `T-06` | Revoked code (participant rotated or organizer revoked) | Sec 4, Sec 7 | HTTP `409`, `DENIED: REVOKED`, count unchanged, `AuditEntry(REJECTED_REVOKED)` |
| `T-07` | Full session (`checked_in_count == max_seats`) | Sec 4, Sec 7 | HTTP `409`, `DENIED: SESSION FULL`, count stays `max_seats` |
| `T-08` | Unauthorized direct URL/API access (`participant`/`volunteer` hitting organizer/kiosk routes) | FR-03, Security | HTTP `403`, safe error page/JSON, zero DB changes, `AuditEntry(REJECTED_UNAUTHORIZED)` |
| `T-09` | Missing/invalid CSRF token on `POST` endpoints | Security | HTTP `400`, request rejected before business logic |
| `T-10` | Transaction rollback on simulated DB failure during check-in | FR-05, Consistency | `Capacity.checked_in_count` and `Checkin` count roll back cleanly; no partial state |
| `T-11` | **Concurrent race 1:** Two parallel kiosk threads submit the same participant's check-in simultaneously | FR-05, Sec 7, Sec 9 | Exactly 1 `BOARDED`, 1 `ALREADY_CHECKED_IN`; DB has exactly 1 `Checkin` row |
| `T-12` | **Concurrent race 2:** Two parallel kiosk threads race two different participants for the **last 1 seat** | FR-05, Sec 9 | Exactly 1 `BOARDED`, 1 `DENIED_FULL`; `checked_in_count == max_seats` (never `max_seats + 1`) |
| `T-13` | Server-side search/filter & audit history query | FR-06, FR-07 | Filtering by session, status, search term returns exact matching records |
