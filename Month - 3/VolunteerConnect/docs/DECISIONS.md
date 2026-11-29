# Architectural & Implementation Decisions

## 1. Database: PostgreSQL Only
- **Decision:** PostgreSQL exclusively via `DATABASE_URL`. Neon serverless in production, local PG for dev.
- **Rationale:** §2 hard constraint. `DISABLE_SERVER_SIDE_CURSORS=True` required for PgBouncer/Neon pooler.

## 2. UserProfile & Auth
- **Decision:** Django built-in `User` + 1:1 `UserProfile(role)`. Auto-created via `post_save` signal.
- **Rationale:** Simplest standard Django pattern; keeps `auth.User` compatible with Django Admin and `request.user`.

## 3. No ATOMIC_REQUESTS
- **Decision:** `ATOMIC_REQUESTS=False`. Services use explicit `@transaction.atomic` + `select_for_update()`.
- **Rationale:** Vercel serverless functions do not hold persistent connections; wrapping every request in a transaction increases connection pressure on Neon pooler. Explicit atomicity in services is cleaner and testable.

## 4. Seed Demo Password Hashing
- **Decision:** Pre-hash the password with `make_password()` once and reuse for all 17 users.
- **Alternative tried:** `user.set_password()` per user caused slow Neon latency (17 roundtrips × bcrypt). Pre-hashing cuts create time significantly.

## 5. HTMX Polling Strategy
- **Decision:** `hx-trigger="every 5s[!document.hidden]"` on board, ticker, and live pill. Pause condition uses JS's `document.hidden` via HTMX expression syntax.
- **Rationale:** Avoids polling when tab is in background — no WebSockets, no Channels, no Redis. Satisfies §2 & §8.

## 6. Live Pill Stale Detection
- **Decision:** Client-side JS tracks `lastSuccessMs` via `htmx:afterRequest`. If >15 s without a successful poll, flips pill to amber and adds 2px amber top border to `<body>`.
- **Rationale:** Server cannot push; client detects stale using local timestamp delta. No backend state needed.

## 7. Capacity Ring
- **Decision:** Inline SVG `stroke-dasharray` driven by `shift.fill_pct` server-rendered value. Color: signal (green) → warn (amber >80%) → danger (red 100%).
- **Alternative rejected:** Canvas — worse accessibility and no CSS transitions.

## 8. Command Palette
- **Decision:** Alpine.js modal (`@open-palette.window`, `@keydown.escape`, focus trap), search results via HTMX `hx-get` with 150 ms debounce.
- **Rationale:** Zero extra JS framework; <100 KB total JS budget maintained.

## 9. Idempotent Withdraw + Undo Toast
- **Decision:** `withdraw()` service returns `ok=True` if already withdrawn (BR-09). Toast Undo button POSTs back to `/shifts/<id>/claim/` which is the `claim_seat` view — naturally idempotent (creates or updates Signup row).
- **Rationale:** Clean UX without a separate undo endpoint; re-claim is a first-class service function.

## 10. Zone Badge Colors
- **Decision:** Zone `color_token` values map to CSS classes `zone-stripe--teal`, etc. No runtime colour computation.
- **Rationale:** Avoids inline styles which block CSP headers and complicate theming.

## 11. Vercel Deployment
- **Decision:** `@vercel/python` builder, `api/index.py` as the entry. `installCommand` runs `collectstatic --noinput`. Migrations NOT run in installCommand — must be run locally against Neon before each deploy.
- **Rationale:** Migrations in build commands are risky (no rollback, race condition on concurrent deploys). Neon migrate step documented in README.

## 12. Test Database
- **Decision:** Tests run against the same `DATABASE_URL` (Neon Postgres). `pytest-django` creates a test DB prefixed with `test_`.
- **Alternative:** Could use a local PG for tests. Kept Neon for CI consistency.
