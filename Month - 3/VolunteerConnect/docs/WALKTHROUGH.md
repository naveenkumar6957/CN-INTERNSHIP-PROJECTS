# Walkthrough — 3 Demo Moments

## Setup

Seed the database, then run the dev server:
```bash
python manage.py seed_demo
python manage.py runserver
```

---

## Demo 1 — Two-Browser Last-Seat Race

**Goal:** Show that only one volunteer can claim the final seat; the other sees a rollback ≤5 s.

**Dispatch · Early Check-in** has capacity 3, with 2 seats already filled by seed data, leaving exactly 1 seat.

### Click path

| Step | Browser A (`vol9`)                                   | Browser B (`vol10`)                                  |
|------|------------------------------------------------------|------------------------------------------------------|
| 1    | Sign in as `vol9` / `demo-password-123`              | Sign in as `vol10` / `demo-password-123`             |
| 2    | Navigate → **Discover** → find **Dispatch · Early Check-in** | Same shift                                 |
| 3    | Open shift detail page                               | Open shift detail page                               |
| 4    | Click **Claim seat (S)** at the same moment          | Click **Claim seat (S)** at the same moment          |
| 5    | ✅ Toast: "Seat confirmed for Dispatch · Early Check-in." | ❌ Toast: "Just filled — try another shift."    |
| 6    | Capacity ring shows 3/3 (red)                        | Within 5 s HTMX poll, ring rolls back to 3/3 and claim button disappears |

**What to look for:** AuditLog: one `accepted` signup and one `rejected` signup for that shift around the same timestamp.

---

## Demo 2 — Capacity Slider Lock

**Goal:** Show that an organizer cannot drag capacity below the enrolled count; the server also rejects and audits the attempt.

### Click path

1. Sign in as **org1** / `demo-password-123`.
2. Navigate → **Dashboard**.
3. Find **Kitchen · Shift A** (4 volunteers enrolled out of 6 capacity).
4. Click **Edit** → Shift Editor drawer opens.
5. Drag the **Capacity slider** left toward 3.
   - The slider **snaps back** to 4 within 200 ms.
   - Inline hint appears: `Enrolled: 4 — cannot go below`.
6. Type `2` directly into the number field → same snap-back.
7. Submit the form with `2` anyway (or hit the **Save shift** button while the value is still below 4):
   - Server returns 400.
   - `AuditLog` row appears in **Audit Explorer** with `action=capacity_change`, `result=rejected`.

**What to look for:** In `/audit/` filter by `action=capacity_change` → see the rejected row with `old={"capacity":6}`, `new={"capacity":2}`, `reason="Enrolled: 4 — cannot go below"`.

---

## Demo 3 — ⌘K → Search "audit" → Explorer Shows Timestamped Actions

**Goal:** Demonstrate the Command Palette and the Audit Explorer diff panel.

### Click path

1. Sign in as **admin1** / `demo-password-123`.
2. Press **⌘K** (macOS) or **Ctrl+K** (Windows/Linux) from any page.
   - The Command Palette modal opens with focus trapped.
3. Type `audit` into the search box.
   - Results update in real time (HTMX, 150 ms debounce).
   - **Audit Explorer** appears as a quick-action link.
4. Click **Audit Explorer**.
5. The Audit Explorer loads with the last 100 audit entries (seed data includes 6+).
6. Click any row (e.g., the `role_change` row for Kabir).
   - The **State Diff panel** on the right shows:
     - `OLD STATE: { "role": "volunteer" }`
     - `NEW STATE: { "role": "zone_lead" }`
7. Filter by `action=signup` → see all signup attempts with timestamps `[HH:MM:SS]`.
8. Press **Esc** to close the palette from any page — focus returns to the trigger button.

**What to look for:** At least 3 timestamped entries: one `signup/accepted`, one `capacity_change/accepted`, one `role_change/accepted` from seed data.

