# Permissions Matrix

All authorization is **server-side only**. The UI hides unavailable actions as UX polish, but every endpoint independently enforces role via `@role_required` decorator + queryset scoping.

## Role Definitions

| Role       | Description                                  |
|------------|----------------------------------------------|
| volunteer  | Claims/withdraws seats on published shifts   |
| organizer  | Manages events and shifts they created       |
| zone_lead  | Views roster and announcements for own zones |
| admin      | Full access including role changes           |

## Action Matrix

| Action                       | Volunteer | Organizer      | Zone Lead      | Admin |
|------------------------------|-----------|----------------|----------------|-------|
| Browse published shifts      | ✓         | ✓              | own zone only  | ✓     |
| Signup for shift             | ✓         | ✗ (403)        | ✗ (403)        | ✗     |
| Withdraw own signup          | ✓         | ✗              | ✗              | ✗     |
| Create / edit shift          | ✗         | own events     | ✗              | ✓     |
| Change shift capacity        | ✗         | own events     | ✗              | ✓     |
| Publish / cancel shift       | ✗         | own events     | ✗              | ✓     |
| View zone roster             | ✗         | ✓              | own zone only  | ✓     |
| Post announcement            | ✗         | ✓              | own zone only  | ✓     |
| View audit log               | own rows  | own events     | own zone       | all   |
| Change user roles            | ✗         | ✗              | ✗              | ✓     |

## Enforcement Notes

1. **Decorator**: `@role_required(*roles)` on every view that restricts access. Returns `403 errors/403.html` on mismatch.
2. **Queryset scoping**: `shifts_for_user()`, `zones_for_user()`, `announcements_for_user()`, `audit_logs_for_user()` in `shifts/querysets.py` filter at the DB layer — not just the template.
3. **Service layer**: `shifts/services.py` re-checks role inside each `@transaction.atomic` function before mutating. Views never touch ORM for mutations.
4. **Zone Lead cross-zone**: `roster_view` explicitly checks `selected_zone.lead_id == request.user.id`, returning 403 if a Zone Lead tries another zone's URL.
5. **GET never mutates**: All mutations require `POST` + CSRF (`@require_POST`). GET endpoints are safe.
6. **BR-07 queryset scope**: Zone leads see only shifts in zones where `zone.lead = request.user`.

