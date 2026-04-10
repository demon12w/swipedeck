# SwipeDeck Technical Reference

## Table of Contents

1. [Database Schemas / Models](#1-database-schemas--models)
2. [Request/Response Schemas](#2-requestresponse-schemas)
3. [API Endpoints](#3-api-endpoints)

---

## 1. Database Schemas / Models

### Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o| profiles : "has one"
    profiles ||--o{ photos : "has many"
    users ||--o{ swipes : "swiper"
    users ||--o{ swipes : "swipee"
    users ||--o{ matches : "user_low"
    users ||--o{ matches : "user_high"
    matches ||--o{ messages : "contains"
    users ||--o{ messages : "sender"
    users ||--o{ blocks : "blocker"
    users ||--o{ blocks : "blocked"
    users ||--o{ reports : "reporter"
    users ||--o{ reports : "reported"
    users ||--o{ audit_log : "actor"
    users ||--o{ revoked_tokens : "user"
    
    users {
        UUID id PK
        VARCHAR(255) email UK
        TEXT password_hash
        BOOLEAN is_active
        BOOLEAN is_email_verified
        VARCHAR(255) email_verification_token
        TIMESTAMPTZ created_at
        TIMESTAMPTZ updated_at
    }
    
    profiles {
        UUID id PK
        UUID user_id FK,UK
        VARCHAR(100) display_name
        DATE date_of_birth
        VARCHAR(20) gender
        VARCHAR(20) gender_preference
        TEXT bio
        NUMERIC_9_6 latitude
        NUMERIC_9_6 longitude
        INTEGER max_distance_km
        INTEGER min_age
        INTEGER max_age
        TIMESTAMPTZ created_at
        TIMESTAMPTZ updated_at
    }
    
    photos {
        UUID id PK
        UUID profile_id FK
        VARCHAR(255) storage_filename UK
        VARCHAR(50) content_type
        INTEGER file_size_bytes
        INTEGER display_order
        BOOLEAN is_primary
        TIMESTAMPTZ created_at
    }
    
    swipes {
        UUID id PK
        UUID swiper_id FK
        UUID swipee_id FK
        VARCHAR(20) swipe_type
        TIMESTAMPTZ created_at
    }
    
    matches {
        UUID id PK
        UUID user_low_id FK
        UUID user_high_id FK
        BOOLEAN is_active
        TIMESTAMPTZ created_at
    }
    
    messages {
        UUID id PK
        UUID match_id FK
        UUID sender_id FK
        TEXT content
        TIMESTAMPTZ read_at
        TIMESTAMPTZ created_at
    }
    
    blocks {
        UUID id PK
        UUID blocker_id FK
        UUID blocked_id FK
        TIMESTAMPTZ created_at
    }
    
    reports {
        UUID id PK
        UUID reporter_id FK
        UUID reported_id FK
        VARCHAR(50) reason
        TEXT description
        VARCHAR(20) status
        TIMESTAMPTZ created_at
    }
    
    audit_log {
        UUID id PK
        UUID actor_id FK
        VARCHAR(100) action
        VARCHAR(255) resource
        JSONB metadata_json
        VARCHAR(45) ip_address
        TEXT user_agent
        TIMESTAMPTZ created_at
    }
    
    revoked_tokens {
        UUID id PK
        VARCHAR(255) token_identifier
        VARCHAR(20) token_type
        UUID user_id
        VARCHAR(50) reason
        TIMESTAMPTZ revoked_at
        TIMESTAMPTZ cleanup_after
    }
    
    rate_limit_events {
        UUID id PK
        VARCHAR(255) identifier
        VARCHAR(50) bucket
        TIMESTAMPTZ event_time
    }
```

### Table Details

#### `users`
Core account table. One row per registered user.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, default uuid4 | Primary key |
| email | VARCHAR(255) | UNIQUE, NOT NULL, indexed | Login identifier, stored lowercase |
| password_hash | TEXT | NOT NULL | Argon2id hash |
| is_active | BOOLEAN | NOT NULL, default true | Soft-delete flag |
| is_email_verified | BOOLEAN | NOT NULL, default false | Email verification status |
| email_verification_token | VARCHAR(255) | nullable | One-time verification token |
| created_at | TIMESTAMPTZ | NOT NULL, server default now() | Registration time |
| updated_at | TIMESTAMPTZ | NOT NULL, server default now(), auto-update | Last modification |

#### `profiles`
One profile per user. Stores dating preferences and location.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK | Primary key |
| user_id | UUID | FK→users.id, UNIQUE, ON DELETE CASCADE | One-to-one with user |
| display_name | VARCHAR(100) | NOT NULL | Public display name |
| date_of_birth | DATE | NOT NULL | Used to compute age (never stored as age) |
| gender | VARCHAR(20) | NOT NULL | male, female, non_binary, other |
| gender_preference | VARCHAR(20) | NOT NULL | male, female, everyone |
| bio | TEXT | nullable | Profile bio, max 500 chars (app-enforced) |
| latitude | NUMERIC(9,6) | NOT NULL, CHECK -90..90 | Location latitude |
| longitude | NUMERIC(9,6) | NOT NULL, CHECK -180..180 | Location longitude |
| max_distance_km | INTEGER | NOT NULL, default 50, CHECK > 0 | Max discovery distance |
| min_age | INTEGER | NOT NULL, default 18, CHECK >= 18 | Min age preference |
| max_age | INTEGER | NOT NULL, default 99, CHECK >= min_age | Max age preference |
| created_at | TIMESTAMPTZ | NOT NULL | Profile creation time |
| updated_at | TIMESTAMPTZ | NOT NULL | Last profile update |

#### `photos`
Up to 6 photos per profile. Files stored on disk, metadata in DB.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK | Used in signed URLs |
| profile_id | UUID | FK→profiles.id, ON DELETE CASCADE | Owning profile |
| storage_filename | VARCHAR(255) | UNIQUE, NOT NULL | UUID-based filename on disk |
| content_type | VARCHAR(50) | NOT NULL | MIME type (image/jpeg, image/png, image/webp) |
| file_size_bytes | INTEGER | NOT NULL | File size |
| display_order | INTEGER | NOT NULL | 1-6, unique per profile |
| is_primary | BOOLEAN | NOT NULL, default false | Primary profile photo flag |
| created_at | TIMESTAMPTZ | NOT NULL | Upload time |

**Unique constraint**: `(profile_id, display_order)`

#### `swipes`
Append-only. One row per (swiper, swipee) pair.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK | Primary key |
| swiper_id | UUID | FK→users.id, ON DELETE CASCADE | Who swiped |
| swipee_id | UUID | FK→users.id, ON DELETE CASCADE | Who was swiped on |
| swipe_type | VARCHAR(20) | NOT NULL | LIKE, PASS, SUPER_LIKE |
| created_at | TIMESTAMPTZ | NOT NULL | Swipe time |

**Unique constraint**: `(swiper_id, swipee_id)` — can only swipe once per pair

#### `matches`
Created atomically when mutual likes detected.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK | Primary key |
| user_low_id | UUID | FK→users.id, ON DELETE CASCADE | Lower UUID (canonical ordering) |
| user_high_id | UUID | FK→users.id, ON DELETE CASCADE | Higher UUID |
| is_active | BOOLEAN | NOT NULL, default true | False when blocked |
| created_at | TIMESTAMPTZ | NOT NULL | Match time |

**Unique constraint**: `(user_low_id, user_high_id)` — prevents duplicate matches

#### `messages`
Text messages scoped to a match.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK | Primary key |
| match_id | UUID | FK→matches.id, ON DELETE CASCADE | Conversation context |
| sender_id | UUID | FK→users.id, ON DELETE CASCADE | Message author |
| content | TEXT | NOT NULL | Message text (max 2000 chars app-enforced) |
| read_at | TIMESTAMPTZ | nullable | Read receipt timestamp |
| created_at | TIMESTAMPTZ | NOT NULL | Send time |

**Indexes**: `(match_id, created_at)` for cursor pagination, `(sender_id)` for user lookups

#### `blocks`
Bidirectional discovery block.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK | Primary key |
| blocker_id | UUID | FK→users.id, ON DELETE CASCADE | Who blocked |
| blocked_id | UUID | FK→users.id, ON DELETE CASCADE | Who was blocked |
| created_at | TIMESTAMPTZ | NOT NULL | Block time |

**Unique constraint**: `(blocker_id, blocked_id)`

#### `reports`
User reports for moderation.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK | Primary key |
| reporter_id | UUID | FK→users.id, ON DELETE SET NULL | Who reported |
| reported_id | UUID | FK→users.id, ON DELETE SET NULL | Who was reported |
| reason | VARCHAR(50) | NOT NULL | SPAM, HARASSMENT, FAKE_PROFILE, INAPPROPRIATE_CONTENT, UNDERAGE, SCAM, OTHER |
| description | TEXT | nullable | Free-text detail (max 1000 chars) |
| status | VARCHAR(20) | NOT NULL, default PENDING | PENDING, REVIEWED, DISMISSED |
| created_at | TIMESTAMPTZ | NOT NULL | Report time |

#### `audit_log`
Append-only. INSERT-only for the app DB role.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK | Primary key |
| actor_id | UUID | nullable (ON DELETE SET NULL on user FK) | Who performed the action |
| action | VARCHAR(100) | NOT NULL | signup, login, password_change, block, report, match_created, account_deleted |
| resource | VARCHAR(255) | nullable | What was acted on (e.g., "user:uuid", "match:uuid") |
| metadata_json | JSONB | nullable | Extra context |
| ip_address | VARCHAR(45) | nullable | Client IP (supports IPv6) |
| user_agent | TEXT | nullable | Client user agent |
| created_at | TIMESTAMPTZ | NOT NULL | Action time |

#### `revoked_tokens`
JWT token denylist (Postgres-backed instead of Redis).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK | Primary key |
| token_identifier | VARCHAR(255) | NOT NULL, indexed | Token JTI, family ID, or composite key |
| token_type | VARCHAR(20) | NOT NULL | "access", "refresh", "family" |
| user_id | UUID | NOT NULL | Token owner |
| reason | VARCHAR(50) | NOT NULL | logout, refresh_rotation, reuse_detected, password_change |
| revoked_at | TIMESTAMPTZ | NOT NULL | Revocation time |
| cleanup_after | TIMESTAMPTZ | NOT NULL | Safe to garbage collect after this time |

#### `rate_limit_events`
Per-request rate limiting (Postgres-backed instead of Redis).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK | Primary key |
| identifier | VARCHAR(255) | NOT NULL | IP or user_id |
| bucket | VARCHAR(50) | NOT NULL | "auth", "swipe", "super_like", "message" |
| event_time | TIMESTAMPTZ | NOT NULL | Event time |

**Index**: `(identifier, bucket, event_time)` — covers the primary COUNT query

---

## 2. Request/Response Schemas

### Auth

| Schema | Fields | Used By |
|--------|--------|---------|
| **SignupRequest** | `email: EmailStr`, `password: str[8..128]` | POST /auth/signup |
| **LoginRequest** | `email: EmailStr`, `password: str[1..128]` | POST /auth/login |
| **RefreshRequest** | `refresh_token: str` | POST /auth/refresh |
| **VerifyEmailRequest** | `token: str` | POST /auth/verify-email |
| **TokenResponse** | `access_token`, `refresh_token`, `token_type: "bearer"`, `expires_in: int` | login, refresh responses |
| **UserResponse** | `id: UUID`, `email: str`, `is_email_verified: bool`, `created_at: datetime` | signup, /me responses |
| **MessageResponse** | `message: str` | logout, verify-email responses |

### Profiles

| Schema | Fields | Used By |
|--------|--------|---------|
| **ProfileCreate** | `display_name[1..100]`, `date_of_birth` (must be 18+), `gender` (male\|female\|non_binary\|other), `gender_preference`, `bio[..500]`, `latitude[-90..90]`, `longitude[-180..180]`, `max_distance_km[1..500]`, `min_age[18..100]`, `max_age[18..100]` | POST /profiles |
| **ProfileUpdate** | All ProfileCreate fields optional | PATCH /profiles/me |
| **ProfileResponse** | All fields + `id`, `user_id`, `created_at`, `updated_at` | All profile GETs |
| **PhotoResponse** | `id`, `profile_id`, `content_type`, `file_size_bytes`, `display_order`, `is_primary`, `download_url` (signed), `created_at` | Photo endpoints |

### Discovery & Matching

| Schema | Fields | Used By |
|--------|--------|---------|
| **CandidateResponse** | `user_id`, `display_name`, `date_of_birth`, `gender`, `bio`, `distance_km`, `primary_photo_url` | GET /discovery/feed |
| **SwipeRequest** | `swipee_id: UUID`, `swipe_type` (LIKE\|PASS\|SUPER_LIKE) | POST /swipes |
| **SwipeResponse** | `swipe_id`, `swipe_type`, `is_match: bool`, `match_id: UUID?` | POST /swipes response |
| **MatchResponse** | `id`, `user_low_id`, `user_high_id`, `other_user_id` (computed), `is_active`, `created_at` | Match endpoints |

### Messages

| Schema | Fields | Used By |
|--------|--------|---------|
| **MessageCreate** | `content: str[1..2000]` | POST /matches/{id}/messages |
| **MessageResponse** | `id`, `match_id`, `sender_id`, `content`, `read_at`, `created_at` | All message endpoints |

### Moderation

| Schema | Fields | Used By |
|--------|--------|---------|
| **BlockRequest** | `blocked_id: UUID` | POST /blocks |
| **BlockResponse** | `id`, `blocker_id`, `blocked_id`, `created_at` | Block endpoints |
| **ReportRequest** | `reported_id: UUID`, `reason` (enum), `description[..1000]` | POST /reports |
| **ReportResponse** | `id`, `reason`, `status`, `created_at` | POST /reports response |

---

## 3. API Endpoints

### Auth

#### POST `/api/v1/auth/signup`
- **Auth**: None
- **Request**: `SignupRequest`
- **Success**: `201 Created`, `UserResponse`
- **Errors**:
  - `409 ALREADY_EXISTS` — Email already registered
  - `422 VALIDATION_ERROR` — Invalid email or password too short

#### POST `/api/v1/auth/login`
- **Auth**: None
- **Request**: `LoginRequest`
- **Success**: `200 OK`, `TokenResponse`
- **Errors**:
  - `401 INVALID_CREDENTIALS` — Wrong email or password (same message for both)

#### POST `/api/v1/auth/refresh`
- **Auth**: None (refresh token in body)
- **Request**: `RefreshRequest`
- **Success**: `200 OK`, `TokenResponse`
- **Errors**:
  - `401 TOKEN_EXPIRED` — Refresh token expired
  - `401 TOKEN_INVALID` — Malformed or wrong type
  - `401 TOKEN_REVOKED` — Family revoked (logout)
  - `401 REFRESH_TOKEN_REUSE` — Reuse detected, entire family revoked

#### POST `/api/v1/auth/logout`
- **Auth**: Bearer token
- **Success**: `200 OK`, `MessageResponse`
- **Errors**:
  - `401 TOKEN_INVALID` — Missing or invalid token

#### POST `/api/v1/auth/verify-email`
- **Auth**: None
- **Request**: `VerifyEmailRequest`
- **Success**: `200 OK`, `MessageResponse`
- **Errors**:
  - `404 NOT_FOUND` — Invalid verification token

#### GET `/api/v1/auth/me`
- **Auth**: Bearer token
- **Success**: `200 OK`, `UserResponse`

### Profiles

#### POST `/api/v1/profiles`
- **Auth**: Bearer + verified email
- **Request**: `ProfileCreate`
- **Success**: `201 Created`, `ProfileResponse`
- **Errors**:
  - `409 ALREADY_EXISTS` — Profile already exists
  - `422 VALIDATION_ERROR` — Invalid fields (age < 18, bad coordinates, etc.)

#### GET `/api/v1/profiles/me`
- **Auth**: Bearer
- **Success**: `200 OK`, `ProfileResponse`
- **Errors**: `404 NOT_FOUND`

#### PATCH `/api/v1/profiles/me`
- **Auth**: Bearer
- **Request**: `ProfileUpdate`
- **Success**: `200 OK`, `ProfileResponse`

#### GET `/api/v1/profiles/{profile_id}`
- **Auth**: Bearer
- **Success**: `200 OK`, `ProfileResponse`
- **Errors**: `404 NOT_FOUND`

### Photos

#### POST `/api/v1/photos`
- **Auth**: Bearer
- **Request**: Multipart file upload
- **Success**: `201 Created`, `PhotoResponse` (with signed download URL)
- **Errors**:
  - `400 MAX_PHOTOS_REACHED` — Already 6 photos
  - `400 INVALID_FILE_TYPE` — Not JPEG/PNG/WebP or extension mismatch
  - `400 PROFILE_INCOMPLETE` — No profile created yet
  - `413 FILE_TOO_LARGE` — Exceeds 10MB

#### GET `/api/v1/photos/{photo_id}`
- **Auth**: Bearer
- **Success**: `200 OK`, `PhotoResponse` (with signed download URL)

#### GET `/api/v1/photos/{photo_id}/download?expires=...&signature=...`
- **Auth**: Signed URL (no Bearer needed)
- **Success**: `200 OK`, binary file stream
- **Errors**: `403 FORBIDDEN` — Invalid/expired signature

#### DELETE `/api/v1/photos/{photo_id}`
- **Auth**: Bearer
- **Success**: `204 No Content`
- **Errors**: `403 FORBIDDEN` — Not your photo

#### PATCH `/api/v1/photos/{photo_id}/primary`
- **Auth**: Bearer
- **Success**: `200 OK`, `PhotoResponse`
- **Errors**: `403 FORBIDDEN` — Not your photo

### Discovery

#### GET `/api/v1/discovery/feed?limit=20`
- **Auth**: Bearer + verified email
- **Success**: `200 OK`, `list[CandidateResponse]`
- **Errors**: `400 PROFILE_INCOMPLETE`

### Swipes

#### POST `/api/v1/swipes`
- **Auth**: Bearer + verified email
- **Request**: `SwipeRequest`
- **Success**: `201 Created`, `SwipeResponse` (includes `is_match` + `match_id`)
- **Errors**:
  - `400 CANNOT_SWIPE_SELF`
  - `409 ALREADY_SWIPED` — Already swiped this user
  - `403 USER_BLOCKED` — Blocked user
  - `429 DAILY_SWIPE_LIMIT` — 100 swipes/day exceeded
  - `429 DAILY_SUPER_LIKE_LIMIT` — 1 super like/day exceeded

### Matches

#### GET `/api/v1/matches?limit=50&offset=0`
- **Auth**: Bearer
- **Success**: `200 OK`, `list[MatchResponse]`

#### GET `/api/v1/matches/{match_id}`
- **Auth**: Bearer
- **Success**: `200 OK`, `MatchResponse`
- **Errors**: `403 FORBIDDEN` — Not your match (IDOR protection)

### Messages

#### POST `/api/v1/matches/{match_id}/messages`
- **Auth**: Bearer
- **Request**: `MessageCreate`
- **Success**: `201 Created`, `MessageResponse`
- **Errors**: `403 FORBIDDEN` — Not in match or match inactive

#### GET `/api/v1/matches/{match_id}/messages?after={cursor}&limit=50`
- **Auth**: Bearer
- **Success**: `200 OK`, `list[MessageResponse]`
- **Cursor**: Pass last message ID as `after` param

#### PATCH `/api/v1/matches/{match_id}/messages/{message_id}/read`
- **Auth**: Bearer
- **Success**: `200 OK`, `MessageResponse`
- **Errors**: `403 FORBIDDEN` — Can't mark own message as read

### Blocks

#### POST `/api/v1/blocks`
- **Auth**: Bearer
- **Request**: `BlockRequest`
- **Success**: `201 Created`, `BlockResponse`
- **Side effects**: Deactivates existing match

#### GET `/api/v1/blocks`
- **Auth**: Bearer
- **Success**: `200 OK`, `list[BlockResponse]`

#### DELETE `/api/v1/blocks/{block_id}`
- **Auth**: Bearer
- **Success**: `204 No Content`
- **Errors**: `403 FORBIDDEN` — Not your block

### Reports

#### POST `/api/v1/reports`
- **Auth**: Bearer
- **Request**: `ReportRequest`
- **Success**: `201 Created`, `ReportResponse`
