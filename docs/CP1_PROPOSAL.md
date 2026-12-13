# Checkpoint 1 (CP-1): Project Proposal — EventSync - Live Workshop Check-In

> **SRS Reference:** Real-Time Web Application SRS — Brief 03 of 13 (SRS Version 2.0)  
> **Checkpoint Gate:** CP-1 Proposal (Assigned title, personas, framework rationale, scope, and wireframes)

---

## 1. Project Registration & SRS Alignment

| Assignment Detail | Project Value |
| :--- | :--- |
| **Project Title (Fixed)** | `EventSync - Live Workshop Check-In` |
| **SRS Reference** | Brief 03 of 13 — Real-Time Web Application SRS (v2.0) |
| **Framework Decision** | Flask (Python) + SQLAlchemy + SQLite (WAL mode) + 2-second JSON Polling |
| **Student Name / ID** | `[ ]` |
| **Team ID** | `[ ]` |
| **Batch** | `[ ]` |
| **Department** | `[ ]` |
| **Assigned Mentor** | `[ ]` |
| **Review Dates** | `[ ]` |

### SRS Conflict Check
After cross-checking the project brief against all four pages of the attached SRS (Sections 1–12):
- **No conflicts found.** Every constraint in the brief refines an open implementation choice explicitly permitted by the SRS:
  1. **Entities (`User` added):** SRS Section 4 lists *suggested* database entities (`Event`, `Session`, `Participant Code`, `Checkin`, `Capacity`, `Audit Entry`). Adding `User` satisfies SRS FR-01 (role-based entry screen) and Section 6 (password hashing when accounts exist).
  2. **Token TTL (60 seconds):** SRS Section 4 specifies "short-lived check-in tokens"; 60 seconds (enforced strictly via server UTC time) is our concrete TTL.
  3. **Live-update transport (2-second polling):** SRS Section 6 states "polling, Server-Sent Events or WebSockets are acceptable when justified." Section 6 below provides the architectural justification.

---

## 2. Problem Description, Scope & Exclusions

### Problem Statement
At campus technical workshops, student organizers struggle to get accurate real-time attendance counts across parallel sessions without creating long queues at the door or collecting unnecessary personal information (addresses, government IDs, phone numbers, etc.). Paper sheets and static spreadsheets allow duplicate entries, seat overbooking, and delayed headcounts.

### Project Goal
Build **EventSync - Live Workshop Check-In**, a reliable, multi-user, database-backed real-time web application supporting one complete end-to-end workflow:

```text
Register for Session  -->  Get Short-Lived Boarding Code (60s)  -->  Volunteer Check-In  -->  Live Gate Count  -->  Audit Trail
```

### In Scope
1. **Role-based authentication & authorization** for three distinct roles: `Participant`, `Volunteer Checker`, and `Event Organizer`.
2. **Event & Session management** (create/update workshops and sessions with fixed seat capacities and open/closed status).
3. **Participant registration & short-lived Boarding Pass issuance** (60-second TTL, hashed in the database, QR + short text code, revocable/rotatable).
4. **Volunteer Kiosk check-in** (typed code or optional camera scan) with strict server-side validation: session check, expiry check, revocation check, duplicate-check idempotency, and atomic seat capacity enforcement.
5. **Live Organizer Dashboard** polling every 2 seconds with split-flap attendance counters, server-side session/status filters, check-in timestamps, seat map visualization, `"Last successful update"` timestamp, and explicit disconnected/stale warnings.
6. **Immutable Audit History** recording actor, action, timestamp, old state, new state, and result (accepted or rejected reason).
7. **Reproducible automated test suite (`pytest`) and synthetic seed script** runnable on a clean environment.

### Out of Scope (Explicit Exclusions)
- Payment gateways, paid ticketing, or refund processing.
- External private accounts or OAuth/SSO providers (no Google/GitHub login).
- Restricted or sensitive personal data: **no Aadhaar/national IDs, health/medical records, financial/bank details, or residential addresses**.
- Unprotected bulk exports or unauthenticated public APIs.

---

## 3. User Personas (Synthetic Profiles)

All personas use minimal, synthetic campus data (`name`, `handle/roll code`, `email`, `role`).

### Persona 1 — Participant ("Ananya Rao", `STU-2026-041`)
- **Role:** `participant`
- **Context:** Standing in line outside Lab 204 with a smartphone (mobile Chrome/Safari, variable campus Wi-Fi).
- **Goals:** Register for an available workshop session, view her **Boarding Pass** (QR + short alphanumeric code + live 60s countdown ring), and confirm she is marked `BOARDED`.
- **Pain Points:** Screenshots of old QR codes shouldn't let someone else steal her seat; slow pages waste time at the gate.
- **Allowed Actions:** Register/login, enroll in open sessions, generate/refresh/revoke her own short-lived check-in code, view her own check-in status (`PENDING` / `BOARDED`).

### Persona 2 — Volunteer Checker ("Rohan Verma", `VOL-GATE-02`)
- **Role:** `volunteer`
- **Context:** Stationed at the workshop door using a tablet or laptop (often two volunteers running two kiosks simultaneously at different entrances of the same hall).
- **Goals:** Enter or scan a participant's Boarding Pass code in under 2 seconds, immediately see an unmistakable visual + text result (`BOARDED` stamp, `ALREADY CHECKED IN`, or `DENIED` shake with exact reason), and never accidentally double-count a student or exceed room capacity.
- **Pain Points:** Two kiosks scanning the same student (or the last seat) at the exact same moment; expired codes from screenshots taken earlier.
- **Allowed Actions:** View assigned/active session gate summary, submit check-in verifications on the Kiosk endpoint. Cannot edit capacities, delete events, or alter audit logs.

### Persona 3 — Event Organizer ("Meera Nair", `ORG-LEAD-01`)
- **Role:** `organizer`
- **Context:** Managing multiple parallel workshop tracks from a laptop at the central coordination desk.
- **Goals:** Create workshops/sessions, monitor live per-session seat occupancy (`boarded / capacity`) and arrival timestamps, filter/search attendees on the server, detect stale/disconnected dashboard state immediately, revoke compromised codes if needed, and review the complete audit trail.
- **Pain Points:** Stale dashboards pretending to be live when campus Wi-Fi drops; unauthorized volunteers changing seat limits; unexplainable mismatches between attendance counts and actual check-ins.
- **Allowed Actions:** Full CRUD on Events/Sessions/Capacities, revoke participant codes, view live dashboard with server-side filters, inspect Audit History.

---

## 4. Assumptions & Workflow / Business Rules

### Key Assumptions
1. All participants, volunteers, and organizers authenticate with locally seeded or registered accounts using minimal synthetic identifiers.
2. All code expiry timestamps are generated and compared exclusively using **server UTC time** (`datetime.now(timezone.utc)`)—client clocks are never trusted for security or expiry.
3. Campus Wi-Fi may briefly drop; the UI must detect failed polls and show a clear `DISCONNECTED / STALE` banner instead of silently showing outdated counts.
4. Volunteer kiosks may run concurrently in multiple browser tabs or separate devices against the same session.

### Workflow & Business Rules
1. **Short-Lived, Hashed, Revocable Codes:** Each generated check-in code is valid for exactly **60 seconds** from server issuance, stored in `ParticipantCode` as a **cryptographic hash** (never plaintext at rest), and marked `revoked = True` if regenerated or manually revoked.
2. **Session Validation on Every Check-In:** A check-in is accepted only if the target `Session` exists, belongs to an active `Event`, and is currently `OPEN` for boarding.
3. **Single Accepted Check-In (Idempotency):** At most **one** accepted `Checkin` per `(participant_id, session_id)` is allowed (enforced by a database `UNIQUE` constraint). A repeat scan returns HTTP `200`/`409` idempotent status `"ALREADY CHECKED IN"` with the original check-in timestamp and **never increments the count**.
4. **Atomic Capacity Enforcement:** Total accepted check-ins for a session can **never exceed** `Capacity.max_seats`, even under simultaneous concurrent requests from two kiosks (enforced via SQLite `BEGIN IMMEDIATE` / transactional locking + atomic capacity/count check).
5. **Live Summary & Audit Logging:** Every state transition (registration, code issuance/revocation, accepted check-in, rejected check-in attempt, session update) writes an `AuditEntry` with actor, action, timestamp, old state, new state, and outcome.

---

## 5. Measurable Acceptance Criteria

1. **AC-1 — Zero Double-Counting & Exact Reconciliation:**  
   Across 100% of test runs—including two kiosks submitting the same check-in token concurrently and two kiosks racing for the final available seat—`0` duplicate `Checkin` rows are created, capacity is never exceeded, and `live_summary.checked_in_count == COUNT(DISTINCT Checkin.participant_id)` per session at all times.
2. **AC-2 — Server-Time Token Security & Expiry:**  
   Codes expired by `>= 1` second (specifically verified at **20 seconds past expiry**), revoked codes, and codes for closed/invalid sessions are rejected `100%` of the time by the server with a descriptive reason and an `AuditEntry`, regardless of client UI state.
3. **AC-3 — Two-Browser Real-Time Freshness & Stale Detection:**  
   When Browser A (Volunteer Kiosk) checks in a participant, Browser B (Organizer Dashboard) reflects the updated count, timestamp, and seat map within **<= 3 seconds** (2-second poll interval) and updates `"Last successful update"`. When the server stops or network fails, Browser B visibly transitions to a `STALE / DISCONNECTED` warning state within **<= 5 seconds**.
4. **AC-4 — Strict Server-Side RBAC & CSRF Protection:**  
   Direct `curl`/HTTP requests from a `participant` or `volunteer` to organizer-only endpoints (or missing/invalid CSRF tokens on state-changing requests) are rejected `100%` of the time with `401`/`403`/`400` and zero database mutations.
5. **AC-5 — Complete Auditability:**  
   Every accepted and rejected state change creates a timestamped `AuditEntry` showing actor, action, old state, new state, and result, enabling exact trace reconstruction of any 3+ timestamped demo events.

---

## 6. Framework & Live-Update Rationale

### Why Flask (and not Django)?
| Criterion | Flask (Chosen) | Django (Alternative) |
| :--- | :--- | :--- |
| **Transparency & Mentor Viva Clarity** | Explicit routing, explicit SQLAlchemy transactions (`BEGIN IMMEDIATE`), explicit Flask-WTF CSRF, and explicit Flask-Login `@roles_required` decorators. Every security boundary is visible in code rather than hidden in magic conventions. | Batteries-included admin, ORM, and middleware hide transaction boundaries and permission hooks behind conventions, making fine-grained concurrency/audit explanations harder in a student viva. |
| **Lightweight & Focused Scope** | Ideal for a single-workflow real-time app with ~7 models and custom API + Jinja2 views. Zero unused bloat (no built-in admin exposing raw models without audit logs). | Heavy project scaffolding (`settings.py`, built-in admin, signals) adds surface area unrelated to the SRS workflow. |
| **Fine-Grained Transaction Control** | SQLAlchemy gives direct control over SQLite `PRAGMA journal_mode=WAL`, `busy_timeout`, and atomic `UPDATE ... WHERE` / `BEGIN IMMEDIATE` locks needed to prevent race conditions. | Higher-level abstractions require dropping down to raw `transaction.atomic()` and `select_for_update()` (which SQLite ignores without WAL/immediate transactions anyway). |

### Why 2-Second HTTP Polling + SQLite WAL Mode (vs SSE / WebSockets)?
| Criterion | 2-Second JSON Polling + SQLite WAL (Chosen) | SSE / WebSockets (Alternative) |
| :--- | :--- | :--- |
| **Reliability Across Restarts & Campus Wi-Fi** | Stateless HTTP `GET /api/sessions/summary` automatically recovers from dropped Wi-Fi or server restarts without sticky connection state or reconnection storms. | Long-lived sockets hold open threads/workers, complicate Flask dev-server + WSGI concurrency, and require custom heartbeat/re-sync logic. |
| **Explicit Stale / Disconnected Detection (FR-04 / FR-06)** | Each poll returns server timestamp + `ok: true`. If a poll fails or lags > 4 seconds, the frontend immediately flips the status pill to `DISCONNECTED (STALE)` with the exact age of the last good update. | WebSocket/SSE silent half-open TCP drops can appear "connected" until a ping times out. |
| **SQLite Concurrency** | Enabling `PRAGMA journal_mode=WAL` lets readers (2s dashboard polls) run concurrently without blocking writers (kiosk check-ins), while `PRAGMA busy_timeout=5000` + `BEGIN IMMEDIATE` serializes concurrent seat claims safely. | Default SQLite rollback journal locks readers during writes, causing `database is locked` errors under live polling + concurrent check-ins. |
| **Latency Trade-off** | At a 2-second poll interval, updates appear in <= 2s—fast enough for a live workshop check-in desk while keeping server load trivial (~0.5 req/s per open dashboard). | Sub-100ms push is unnecessary for human-paced door check-ins and adds disproportionate complexity. |

---

## 7. UI Theme ("Boarding Gate") & Screen Wireframes

### Design System Tokens
- **Metaphor:** Workshop = *Flight* (`FLIGHT WS-101`), Session = *Gate* (`GATE A2`), Check-In Code = *Boarding Pass* (`BP-7K9M`).
- **Palette:**
  - Deep Runway Navy (Background): `#0B1220`
  - Elevated Slate Panel: `#131E33`
  - Departure Amber (Accent / Active / Headings): `#FFB000`
  - Ticket Ivory (Primary Text / Card Ink): `#F4F1EA`
  - Cleared Green (`BOARDED` / Valid): `#2ECC71`
  - Gate Hold Red (`DENIED` / Full / Disconnected): `#FF5A4E`
- **Typography:** `Barlow Condensed` (headings, flight/gate numbers), `JetBrains Mono` (boarding codes, split-flap counters, UTC/local timestamps), clean sans-serif body fallback.
- **Accessibility & Motion:**
  - High contrast (>= 4.5:1) on all text/badges.
  - **Never rely on color alone:** every state pairs color + icon + explicit text label (`[OK] BOARDED`, `[!] ALREADY CHECKED IN`, `[X] DENIED - EXPIRED`, `[!] STALE - RETRYING`).
  - Respects `@media (prefers-reduced-motion: reduce)` by disabling split-flap flips, shake animations, and pulse rings when requested by the OS.
  - **Original SVG art only:** custom inline SVG boarding-pass perforations, gate indicators, QR countdown ring, and clickable/live-lit seat map grid.

> **Interactive Visual Wireframes:** Open [`docs/wireframes.html`](./wireframes.html) in any browser to inspect rendered SVG Boarding Gate wireframes for all 7 screens.

---

### Screen 1: Login / Register (Role-Based Gate Entry)
```text
+------------------------------------------------------------------------------+
| [SVG WING LOGO]  EVENTSYNC  //  LIVE WORKSHOP CHECK-IN       [SYSTEM: READY] |
+------------------------------------------------------------------------------+
|                                                                              |
|   +----------------------------------------------------------------------+   |
|   |  TERMINAL ACCESS  //  SIGN IN OR REGISTER                            |   |
|   |  [ Sign In ]   [ New Participant ]                                   |   |
|   |                                                                      |   |
|   |  Email / Campus Handle:  [ ananya.rao@campus.edu                  ]  |   |
|   |  Password:               [ ******************                     ]  |   |
|   |  CSRF Token:             [ hidden - Flask-WTF enforced            ]  |   |
|   |                                                                      |   |
|   |  [  ENTER TERMINAL  ->  ]                                            |   |
|   |                                                                      |   |
|   |  (Seeded Demo Accounts Listed for Testing: Participant/Volunteer/Org) |   |
|   +----------------------------------------------------------------------+   |
|   Privacy Notice: Minimal synthetic campus ID only. No Aadhaar/address/pay.  |
+------------------------------------------------------------------------------+
```

### Screen 2: Participant Pass (Boarding Pass + 60s Countdown Ring)
```text
+------------------------------------------------------------------------------+
| EVENTSYNC // PASSENGER TERMINAL         Ananya Rao (STU-041)    [Sign Out]   |
+------------------------------------------------------------------------------+
| AVAILABLE SESSIONS (FLIGHTS)                                                 |
|  [ WS-101 | GATE A1 ] Flask APIs & Concurrency    Seats: 18/30   [REGISTERED]|
|  [ WS-102 | GATE B2 ] UI Systems & Accessibility  Seats: 25/25   [FULL]      |
+------------------------------------------------------------------------------+
|                                                                              |
|  +========================== BOARDING PASS ================================+ |
|  |  FLIGHT: WS-101 // FLASK APIS        GATE: A1        STATUS: [PENDING]  | |
|  |  PASSENGER: Ananya Rao (STU-041)                                        | |
|  |                                                                         | |
|  |    +-------------------+       CODE:   K 7 M 9 - P 2                    | |
|  |    |  (60s SVG RING)   |       EXPIRES IN:  42s  (Server UTC Sync)      | |
|  |    |   [ QR MATRIX ]   |                                                | |
|  |    +-------------------+       [ Regenerate Code ]   [ Revoke Code ]    | |
|  |                                                                         | |
|  |  * Screenshot protection: Code auto-expires in 60s & rotates on demand. | |
|  +=========================================================================+ |
+------------------------------------------------------------------------------+
```

### Screen 3: Volunteer Kiosk (Typed Code + Optional Camera Scan)
```text
+------------------------------------------------------------------------------+
| EVENTSYNC // GATE CHECKER KIOSK         Rohan Verma (VOL-02)    [Live: OK]   |
+------------------------------------------------------------------------------+
| ACTIVE GATE: [ WS-101 // GATE A1 - Flask APIs (18 / 30 BOARDED) v ]          |
+------------------------------------------------------------------------------+
|                                                                              |
|  +-----------------------------------+   +---------------------------------+ |
|  |  BOARDING PASS CHECK-IN           |   |  GATE DECISION STAMP            | |
|  |                                   |   |                                 | |
|  |  Enter 6-Char Pass Code:          |   |    +-----------------------+    | |
|  |  [  K 7 M 9 P 2                ]  |   |    |  [✓]  B O A R D E D   |    | |
|  |                                   |   |    +-----------------------+    | |
|  |  [  VERIFY & BOARD  ]             |   |                                 | |
|  |  [  Use Camera Scanner (QR)  ]    |   |  Passenger: Ananya Rao          | |
|  |                                   |   |  Gate: A1   Seat: #19 of 30     | |
|  |  States tested cleanly:           |   |  Time: 10:14:22 UTC             | |
|  |  - [✓] BOARDED (Green stamp)      |   +---------------------------------+ |
|  |  - [!] ALREADY CHECKED IN (Amber) |   (Or [X] DENIED shake animation if | |
|  |  - [X] DENIED: Expired / Revoked  |    expired 20s ago / full / wrong   | |
|  |        / Wrong Gate / Full (Red)  |    session — never changes count!)  | |
|  +-----------------------------------+                                       |
+------------------------------------------------------------------------------+
```

### Screen 4: Organizer Dashboard (Split-Flap Counters, Seat Map & Live Polling)
```text
+------------------------------------------------------------------------------+
| EVENTSYNC // FLIGHT CONTROL DESK     Meera Nair (ORG-01)                     |
| [● LIVE] Last successful update: 10:15:04 UTC (1s ago)  |  [Audit] [Sessions]|
| (If offline >4s -> [▲ DISCONNECTED / STALE - Last update 14s ago - Retrying])|
+------------------------------------------------------------------------------+
| FILTERS: Session [ All Gates v ]  Status [ All v ]  Search [ name/id... ]    |
+------------------------------------------------------------------------------+
|  GATE A1: WS-101 (Flask APIs)                                                |
|  BOARDED: [ 1 ][ 9 ] / [ 3 ][ 0 ]   REMAINING: [ 1 ][ 1 ]   RATE: 63%        |
|                                                                              |
|  SEAT MAP (Lights up live as participants board):                            |
|  [■01][■02][■03][■04][■05][■06][■07][■08][■09][■10]                          |
|  [■11][■12][■13][■14][■15][■16][■17][■18][★19][□20]  (■ Boarded, ★ New, □)  |
|  [□21][□22][□23][□24][□25][□26][□27][□28][□29][□30]                          |
|                                                                              |
|  RECENT CHECK-INS (Server-filtered):                                         |
|  10:14:22 UTC | Ananya Rao (STU-041) | Gate A1 | Kiosk: VOL-02 | [BOARDED]   |
|  10:13:50 UTC | Kabir Sen  (STU-019) | Gate A1 | Kiosk: VOL-01 | [BOARDED]   |
+------------------------------------------------------------------------------+
```

### Screen 5: Session Management (Organizer Only)
```text
+------------------------------------------------------------------------------+
| EVENTSYNC // GATE & SESSION CONFIGURATION                     [<- Dashboard] |
+------------------------------------------------------------------------------+
| + Create Workshop Event / Session                                            |
|   Title: [ Flask Concurrency Lab ]  Code: [ WS-101 ]  Gate: [ A1 ]           |
|   Max Seats: [ 30 ]  Status: [ OPEN v ]   [ Save Session ]                   |
|                                                                              |
| EXISTING SESSIONS:                                                           |
|  WS-101 | Gate A1 | Cap: 30 | Boarded: 19 | [OPEN]   [Edit] [Close Gate]     |
|  WS-102 | Gate B2 | Cap: 25 | Boarded: 25 | [FULL]   [Edit] [Close Gate]     |
+------------------------------------------------------------------------------+
```

### Screen 6: Audit History (Immutable Action Log)
```text
+------------------------------------------------------------------------------+
| EVENTSYNC // AUDIT LOGS (IMMUTABLE TRAIL)                     [<- Dashboard] |
+------------------------------------------------------------------------------+
| Filter Actor: [ All v ]  Result: [ All v ]  Search: [ ______________ ]       |
+------------------------------------------------------------------------------+
| TIME (UTC) | ACTOR        | ACTION         | OLD -> NEW       | RESULT       |
| 10:14:40   | VOL-02       | CHECKIN_SCAN   | BOARDED->BOARDED | REJECTED:DUP |
| 10:14:22   | VOL-02       | CHECKIN_SCAN   | PENDING->BOARDED | ACCEPTED     |
| 10:13:20   | STU-041      | CODE_ISSUED    | NONE -> ACTIVE   | ACCEPTED     |
| 10:12:05   | ORG-01       | SESSION_OPEN   | DRAFT -> OPEN    | ACCEPTED     |
+------------------------------------------------------------------------------+
```

### Screen 7: Safe Error Pages (`403 Forbidden`, `404 Not Found`, `500 Safe Error`)
```text
+------------------------------------------------------------------------------+
| EVENTSYNC // GATE ACCESS CONTROL                                             |
+------------------------------------------------------------------------------+
|   [SVG WARNING SHIELD]   403 // CLEARANCE DENIED                             |
|   You do not have permission to access Flight Control (/organizer/...).      |
|   This attempt has been safely blocked (no stack trace or secrets exposed).  |
|   [ Return to My Terminal ]                                                  |
+------------------------------------------------------------------------------+
```
