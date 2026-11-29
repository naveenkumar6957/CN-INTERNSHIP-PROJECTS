# Entity-Relationship Diagram

```mermaid
erDiagram
    User ||--|| UserProfile : "1:1"
    User ||--o{ Event : "created_by"
    User ||--o{ Shift : "created_by"
    User ||--o{ Signup : "volunteer"
    User ||--o{ AuditLog : "actor"
    User ||--o{ Announcement : "created_by"
    User ||--o{ Zone : "lead (nullable)"

    Event ||--o{ Zone : "has"
    Event ||--o{ Shift : "has"
    Event ||--o{ Announcement : "targets (nullable)"

    Zone ||--o{ Shift : "contains"
    Zone ||--o{ Announcement : "targets (nullable)"

    Shift ||--o{ Signup : "has"
    Shift ||--o{ Announcement : "targets (nullable)"
    Shift ||--o{ AuditLog : "target_model=Shift"

    UserProfile {
        int id PK
        int user_id FK
        string role "volunteer|organizer|zone_lead|admin"
    }

    Event {
        int id PK
        string title
        date start_date
        date end_date
        string location_text
        int created_by_id FK
        datetime created_at
        datetime updated_at
    }

    Zone {
        int id PK
        int event_id FK
        string name
        string description
        int lead_id FK "nullable"
        string color_token "teal|indigo|amber|rose|blue|lime"
    }

    Shift {
        int id PK
        int event_id FK
        int zone_id FK
        string title
        datetime start_at
        datetime end_at
        smallint capacity
        string status "draft|published|cancelled"
        int created_by_id FK
        datetime created_at
        datetime updated_at
    }

    Signup {
        int id PK
        int shift_id FK
        int volunteer_id FK
        string status "confirmed|withdrawn"
        datetime created_at
        datetime updated_at
    }

    Announcement {
        int id PK
        string title
        text body
        int event_id FK "nullable"
        int zone_id FK "nullable"
        int shift_id FK "nullable"
        int created_by_id FK
        datetime created_at
    }

    AuditLog {
        bigint id PK
        int actor_id FK "nullable"
        string action "signup|withdraw|capacity_change|shift_create|shift_update|role_change"
        string target_model
        bigint target_id
        json old_state
        json new_state
        string result "accepted|rejected"
        text reason
        datetime created_at
    }
```

## Key Constraints

| Model       | Constraint                                              |
|-------------|---------------------------------------------------------|
| Event       | `end_date >= start_date`                               |
| Zone        | `UNIQUE(event, name)`                                  |
| Shift       | `end_at > start_at`, `capacity >= 1`                   |
| Shift       | Shift window must fall within Event window (clean())   |
| Signup      | `UNIQUE(shift, volunteer)` — re-signup updates row     |
| Announcement| At least one of event / zone / shift must be set       |
| AuditLog    | Indexed on `(target_model, target_id)`, `created_at`   |

