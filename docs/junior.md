# SwipeDeck — Junior Engineer's Guide

> This document is written for you — a junior backend engineer studying this project from scratch. It assumes you know Python and basic HTTP (requests, responses, status codes). Everything else is explained from first principles.

---

## Table of Contents

1. [How This Project is Organized](#1-how-this-project-is-organized)
2. [The Request Lifecycle](#2-the-request-lifecycle)
3. [Password Hashing with Argon2id](#3-password-hashing-with-argon2id)
4. [JWTs — How Authentication Works](#4-jwts--how-authentication-works)
5. [Refresh Token Rotation and Reuse Detection](#5-refresh-token-rotation-and-reuse-detection)
6. [API Keys vs JWTs — A Conceptual Deep Dive](#6-api-keys-vs-jwts--a-conceptual-deep-dive)
7. [Why NUMERIC Instead of Float for Coordinates](#7-why-numeric-instead-of-float-for-coordinates)
8. [The Haversine Formula — How Distance Works](#8-the-haversine-formula--how-distance-works)
9. [Cursor Pagination — Why Not Offset?](#9-cursor-pagination--why-not-offset)
10. [Race Conditions and Atomic Match Creation](#10-race-conditions-and-atomic-match-creation)
11. [EXIF Data — Why We Strip It](#11-exif-data--why-we-strip-it)
12. [HMAC Signed URLs — How Photo Access Control Works](#12-hmac-signed-urls--how-photo-access-control-works)
13. [Why We Didn't Use Redis (And Why You'd Want It)](#13-why-we-didnt-use-redis-and-why-youd-want-it)
14. [IDOR — The Most Common Access Control Bug](#14-idor--the-most-common-access-control-bug)
15. [Walk-Through: What Happens When a User Signs Up](#15-walk-through-what-happens-when-a-user-signs-up)
16. [Walk-Through: Login](#16-walk-through-login)
17. [Walk-Through: Refresh Token Rotation](#17-walk-through-refresh-token-rotation)
18. [Walk-Through: Photo Upload](#18-walk-through-photo-upload)
19. [Walk-Through: Swipe That Creates a Match](#19-walk-through-swipe-that-creates-a-match)
20. [Walk-Through: Sending a Message](#20-walk-through-sending-a-message)
21. [Security Decisions and Why They Matter](#21-security-decisions-and-why-they-matter)
22. [Further Reading](#22-further-reading)

---

## 1. How This Project is Organized

The project follows a **layered architecture**. Think of it like floors in a building:

```
[Client]  ←→  [API Layer]  →  [Domain Layer]  →  [Database Layer]
                   ↑                                      ↑
              HTTP stuff           Business rules      SQL/ORM
```

- **API layer** (`app/api/v1/`): Receives HTTP requests, validates input using Pydantic schemas, calls the domain layer, and formats the response. It doesn't know *how* to hash a password or calculate distance — it just asks the domain layer to do it.

- **Domain layer** (`app/domain/`): Contains business logic. "If a user likes someone who already liked them, create a match." This layer doesn't know anything about HTTP status codes or JSON.

- **Database layer** (`app/db/`): Defines what tables exist (models) and how to connect to Postgres (base.py). It doesn't know about passwords or matches — it just stores and retrieves rows.

- **Core** (`app/core/`): Cross-cutting things that every layer might need — configuration, security functions, error definitions, middleware.

- **Schemas** (`app/schemas/`): Pydantic models that define what requests and responses look like. Separate from database models because **what a client sends is not the same as what the database stores**.

**Why separate them?** Imagine you have a `User` database model with a `password_hash` column. If you accidentally return the ORM model directly to the client, you just leaked password hashes. With separate schemas, the `UserResponse` schema simply doesn't have a `password_hash` field. This is called **mass assignment prevention**.

Ref: [FastAPI project structure](https://fastapi.tiangolo.com/tutorial/bigger-applications/)

---

## 2. The Request Lifecycle

When a client sends `POST /api/v1/auth/login`, here's what happens:

```
1. Client sends HTTP request
2. Uvicorn (ASGI server) receives raw bytes
3. Starlette (inside FastAPI) parses HTTP
4. Middleware runs (in order):
   a. CorrelationIdMiddleware — generates unique request ID
   b. SecurityHeadersMiddleware — adds security headers
   c. CORSMiddleware — checks if origin is allowed
5. FastAPI matches URL to route function
6. Pydantic validates request body against schema
   - If validation fails → 422 response immediately
7. Dependencies resolve:
   - get_db() → opens database session
   - get_settings() → provides configuration
8. Route function runs → calls domain service
9. Domain service does business logic + database queries
10. Response flows back through middleware (headers added)
11. Client receives JSON response
```

The **correlation ID** deserves special attention. Every request gets a unique ID (UUID). This ID:
- Appears in every log line from that request
- Is returned in the `X-Correlation-ID` response header
- Helps you trace a single request across all log entries when debugging

Ref: [Starlette middleware](https://www.starlette.io/middleware/)

---

## 3. Password Hashing with Argon2id

### The Problem

You can't store passwords in plaintext. If your database is breached, every user's password is exposed. You also can't use simple hashing (like SHA-256) because attackers use **rainbow tables** — precomputed hash lookups — and **GPU brute force** that can try billions of SHA-256 hashes per second.

### The Solution: Argon2id

Argon2id is a **memory-hard** password hashing function. "Memory-hard" means it deliberately uses a lot of RAM during hashing, which makes GPU/ASIC attacks expensive (GPUs have limited per-core memory).

Our configuration in `app/core/security.py`:

```python
PasswordHasher(
    time_cost=3,        # 3 iterations
    memory_cost=65536,  # 64 MiB of RAM per hash
    parallelism=4,      # 4 parallel threads
    hash_len=32,        # 32-byte output
    salt_len=16,        # 16-byte random salt
    type=Type.ID,       # Argon2id variant (hybrid of i and d)
)
```

These parameters come from the [OWASP Password Storage Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#argon2id). The tradeoff: higher values = more secure but slower logins. With these settings, hashing takes ~100ms — fast enough for login, slow enough to frustrate attackers.

### The Salt

Every password gets a random **salt** — a random string mixed in before hashing. This means even if two users have the same password, their hashes are different. The salt is stored alongside the hash (Argon2 includes it in the output string).

### Why We Hash a Dummy Password on Failed Login

```python
if user is None:
    verify_password("dummy-password", DUMMY_HASH)  # Always run Argon2
    raise AuthenticationError()
```

If a user doesn't exist, we *still* run Argon2 against a dummy hash. Why? **Timing attacks**. Without this, an attacker could measure response times:
- "Login with `alice@example.com`: 102ms" → Alice exists (Argon2 ran)
- "Login with `bob@example.com`: 3ms" → Bob doesn't exist (no hashing)

By always running Argon2, both paths take ~100ms. The attacker can't tell if an email is registered.

Ref: [OWASP Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)

---

## 4. JWTs — How Authentication Works

### What is a JWT?

A **JSON Web Token** is a base64-encoded string with three parts separated by dots:

```
eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyLTEyMyIsImV4cCI6MTcxMH0.HMAC_signature
   [header]                    [payload]                              [signature]
```

- **Header**: Algorithm used (HS256 in our case)
- **Payload**: Data ("claims") — who this token is for, when it expires
- **Signature**: HMAC of header+payload using the server's secret key

Anyone can *read* a JWT (it's just base64). But nobody can *forge* one without the secret key, because the signature wouldn't match.

### Our Token Claims

**Access token** (short-lived, 15 minutes):
```json
{
  "sub": "user-uuid-here",     // Subject: who this token is for
  "iat": 1710000000,            // Issued At: when it was created
  "exp": 1710000900,            // Expires: 15 minutes later
  "type": "access",             // Token type (prevents confusion attacks)
  "family": "family-uuid"       // Token family (for revocation)
}
```

**Refresh token** (long-lived, 30 days):
```json
{
  "sub": "user-uuid-here",
  "iat": 1710000000,
  "exp": 1712592000,            // 30 days later
  "type": "refresh",
  "family": "family-uuid"
}
```

### Why Two Tokens?

The access token is sent with every API request (in the `Authorization: Bearer <token>` header). If it's stolen (e.g., via XSS), the damage is limited to 15 minutes.

The refresh token is only sent to one endpoint (`/auth/refresh`) and is used to get a new access token when the old one expires. It's long-lived but used infrequently.

### Why `type` Matters

Without the `type` claim, an attacker could use a refresh token as an access token (or vice versa). This is called a **token confusion attack**. By checking `type == "access"` in our auth middleware, we prevent this.

Ref: [RFC 8725 §3.11](https://datatracker.ietf.org/doc/html/rfc8725#section-3.11) — Use explicit typing of JWTs

### HS256 vs RS256

We chose **HS256** (symmetric — one shared secret for signing and verifying). The alternative is **RS256** (asymmetric — private key signs, public key verifies).

| | HS256 | RS256 |
|---|---|---|
| Keys | One shared secret | Private key + public key |
| Who can verify | Anyone with the secret | Anyone with the public key |
| Best for | Single service (monolith) | Multiple services that need to verify tokens |
| Speed | Faster | Slower |

For our single-service learning project, HS256 is simpler and sufficient. If we had a microservices architecture where service B needs to verify tokens issued by service A without sharing secrets, we'd use RS256.

Ref: [RFC 8725 §3.2](https://datatracker.ietf.org/doc/html/rfc8725#section-3.2)

---

## 5. Refresh Token Rotation and Reuse Detection

### The Problem

Refresh tokens are long-lived (30 days). If one is stolen, the attacker has 30 days of access. How do we detect theft?

### The Solution: Token Families

Every login creates a **token family** — a unique ID shared by all tokens in that login session.

```
Login → Family "abc-123" created
  Access Token #1  (family: abc-123)
  Refresh Token #1 (family: abc-123)
    ↓ (15 min later, access expired)
  Refresh Token #1 used → NEW tokens issued
  Access Token #2  (family: abc-123)   ← same family
  Refresh Token #2 (family: abc-123)
  Refresh Token #1 → marked as "used" in revoked_tokens table
```

### How Reuse Detection Works

Imagine an attacker steals Refresh Token #1 *before* the user refreshes:

```
ATTACKER uses stolen Refresh Token #1 → gets new tokens (Attack Token #2)
  Refresh Token #1 → marked as "used"

USER tries to use Refresh Token #1 (their copy) →
  Server checks: "Refresh Token #1 is already used!"
  → REUSE DETECTED
  → Entire family "abc-123" is revoked
  → Both user and attacker are logged out
  → User re-authenticates, attacker is locked out
```

This is why it's called **family-based reuse detection**. If any token in the family is used twice, the whole family dies.

Ref: [OAuth 2.0 Security BCP §4.14](https://datatracker.ietf.org/doc/html/draft-ietf-oauth-security-topics#section-4.14)

---

## 6. API Keys vs JWTs — A Conceptual Deep Dive

This project uses JWTs, but you'll encounter API keys everywhere in the industry (Stripe, GitHub, OpenAI). Understanding the difference is fundamental.

### What is an API Key?

An API key is a **long random string** that identifies and authenticates an API caller. Example:

```
    # Stripe API key
   # GitHub personal access token
```

### How API Keys Work

1. **Generation**: Server generates a random key (e.g., 32 bytes = 256 bits of entropy)
2. **Storage**: Server stores a **hash** of the key (never plaintext). Like passwords.
3. **Display**: Key is shown to the user **once**. They copy it. Server never stores or shows it again.
4. **Usage**: Client sends the key in every request (usually in a header: `Authorization: Bearer sk_live_...`)
5. **Verification**: Server hashes the received key and compares with stored hash.

### How Stripe Stores API Keys

Stripe's API keys have a format: `sk_live_` + random string.

- The prefix (`sk_live_`, `sk_test_`, `pk_live_`) tells you the key type without hitting the database
- The actual key is stored **hashed** (like a password) in Stripe's database
- When you call `curl -u sk_live_xxx: https://api.stripe.com/v1/charges`, Stripe hashes the key and looks it up
- Ref: [Stripe API Keys docs](https://docs.stripe.com/keys)

### How GitHub Stores Tokens

GitHub personal access tokens (PATs) have a specific format:

```
ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef
```

The prefix `ghp_` identifies it as a personal access token. GitHub's system:
- Prefix: identifies token type (ghp_ = personal, gho_ = OAuth, ghs_ = server-to-server)
- Checksum: last 6 characters are a CRC32 checksum for quick validation
- Storage: hashed with SHA-256 (fast enough because tokens have high entropy — unlike passwords where users pick "password123")
- Ref: [GitHub token format blog post](https://github.blog/engineering/platform-security/behind-githubs-new-authentication-token-formats/)

### API Keys vs JWTs — Comparison

| | API Key | JWT |
|---|---|---|
| **What it is** | Random string | Encoded JSON with signature |
| **State** | Stateful (server looks up in DB) | Stateless (server verifies signature, no DB lookup) |
| **Revocation** | Delete from DB → immediate | Must maintain a denylist or wait for expiry |
| **Content** | Just an identifier | Contains data (user ID, permissions, expiry) |
| **Expiry** | Usually never (revoked manually) | Built-in (exp claim) |
| **Size** | ~40 chars | ~300+ chars |
| **Use case** | Service-to-service, developer APIs | User sessions, single-page apps |

### Why Constant-Time Comparison Matters

When comparing an API key (or any secret), you must use **constant-time comparison**:

```python
import hmac
hmac.compare_digest(received_key, expected_key)  # ✅ Constant time
received_key == expected_key                       # ❌ Vulnerable
```

Why? Regular string comparison (`==`) returns `False` as soon as it finds the first different character. An attacker can measure the time:
- `"aaaa..." vs "abcd..."` → fails at position 0 → very fast
- `"abcd..." vs "abce..."` → fails at position 3 → slightly slower

By timing thousands of requests, an attacker can guess the key character by character. `hmac.compare_digest` always compares every character, taking the same time regardless of where differences are.

### How Rate Limiting Ties Into API Keys

API keys are the natural anchor for rate limiting in service APIs:

```
Rate limit: 100 requests/minute per API key
```

Each key maps to a customer account, so rate limits are per-customer. In our project, we rate limit per-user (using user ID from JWT) or per-IP (for unauthenticated endpoints).

---

## 7. Why NUMERIC Instead of Float for Coordinates

### The Problem with Floating Point

Computers store decimal numbers in binary floating point (IEEE 754). Some decimals can't be represented exactly:

```python
>>> 0.1 + 0.2
0.30000000000000004    # Not exactly 0.3!
```

For coordinates, we need 6 decimal places (~0.11 meter precision). With `float64`:

```python
>>> lat = 40.748817   # Empire State Building
>>> f"{lat:.20f}"
'40.74881700000000300000'   # Extra digits appear!
```

Those trailing errors compound in the Haversine formula (which involves subtraction, squaring, and trigonometric functions). A `float` might be off by centimeters at 6 decimal places.

### Why NUMERIC is Better

PostgreSQL's `NUMERIC(9,6)` stores numbers as **exact decimal**, not binary floating point. It's like doing math on paper — `0.1 + 0.2 = 0.3` exactly.

The tradeoff: `NUMERIC` is slower than `float8` (double precision) because exact decimal arithmetic is more complex. For a dating app with thousands of users, this doesn't matter. For a ride-sharing app with millions of real-time location updates per second, you'd use `float8` or PostGIS (which uses `float8` internally but compensates with proper algorithms).

Ref: [PostgreSQL Numeric Types](https://www.postgresql.org/docs/current/datatype-numeric.html)

---

## 8. The Haversine Formula — How Distance Works

### The Problem

The Earth is a sphere (roughly). You can't measure distance between two GPS coordinates by subtracting them — that would only work on a flat surface. Latitude degrees aren't even a constant distance (they're shorter near the poles).

### The Formula

The Haversine formula calculates the great-circle distance between two points on a sphere:

```
a = sin²((φ2 - φ1) / 2) + cos(φ1) × cos(φ2) × sin²((λ2 - λ1) / 2)
d = 2 × R × arcsin(√a)
```

Where:
- `φ1, φ2` = latitudes in radians
- `λ1, λ2` = longitudes in radians
- `R` = Earth's radius (6,371 km)
- `d` = distance in km

### In Our SQL

We compute this directly in Postgres:

```sql
2 * 6371 * ASIN(SQRT(
    POWER(SIN(RADIANS(p.latitude - :user_lat) / 2), 2)
    + COS(RADIANS(:user_lat))
    * COS(RADIANS(p.latitude))
    * POWER(SIN(RADIANS(p.longitude - :user_lng) / 2), 2)
))
```

This runs for every candidate in the discovery query. For a small dating app, this is fine. For millions of users, you'd use **PostGIS** which has spatial indexes (R-trees) that can eliminate candidates by bounding box *before* computing exact distances.

### Accuracy

The Haversine assumes a perfect sphere. Earth is actually an oblate spheroid (slightly flattened at the poles). The error is < 0.3% for distances under 500 km — acceptable for "how far is this person from me."

Ref: [Haversine formula (Wikipedia)](https://en.wikipedia.org/wiki/Haversine_formula)

---

## 9. Cursor Pagination — Why Not Offset?

### The Naive Way: OFFSET

```sql
SELECT * FROM messages WHERE match_id = 'abc'
ORDER BY created_at ASC
LIMIT 50 OFFSET 100;  -- Skip first 100, get next 50
```

### The Problem

If someone sends a new message while you're paginating:

```
Page 1: messages 1-50
(new message inserted → becomes message 1, everything shifts)
Page 2 with OFFSET 50: you see message 50 AGAIN (it shifted to position 51)
```

Messages get duplicated or skipped. Worse: `OFFSET 10000` means Postgres has to scan and discard 10,000 rows before returning results.

### The Better Way: Cursor

```sql
SELECT * FROM messages WHERE match_id = 'abc'
AND created_at > '2024-01-15T10:30:00Z'  -- cursor: last message's timestamp
ORDER BY created_at ASC
LIMIT 50;
```

The client sends the last item's ID/timestamp as the "cursor." The server fetches everything *after* that point. This:
- Is stable under concurrent inserts (new messages don't shift existing ones)
- Uses the `(match_id, created_at)` index efficiently (no row scanning)
- Performance is O(limit) regardless of how deep into the conversation you are

In our code, the client passes `?after=<message_id>` and we look up that message's `created_at` to use as the cursor.

Ref: [Use The Index, Luke — No Offset](https://use-the-index-luke.com/no-offset)

---

## 10. Race Conditions and Atomic Match Creation

### The Problem

Alice and Bob both swipe right at the exact same moment. Two transactions run simultaneously:

```
Transaction A (Alice swipes right on Bob):
  1. Insert swipe (Alice → Bob, LIKE)
  2. Check: did Bob already like Alice? → YES
  3. Create match (Alice, Bob)

Transaction B (Bob swipes right on Alice):
  1. Insert swipe (Bob → Alice, LIKE)
  2. Check: did Alice already like Bob? → YES
  3. Create match (Alice, Bob)    ← DUPLICATE!
```

Without protection, you get two match rows for the same pair.

### The Solution: Canonical Ordering + Unique Constraint

We store matches with **canonical ordering**: the lower UUID is always `user_low_id`, the higher is `user_high_id`.

```python
low_id = min(alice_id, bob_id)
high_id = max(alice_id, bob_id)
```

The database has a unique constraint: `UNIQUE(user_low_id, user_high_id)`. Even if both transactions try to insert, only one succeeds. The other gets an `IntegrityError` and falls back to looking up the existing match.

### What is `SELECT ... FOR UPDATE`?

Another approach is **row-level locking**:

```sql
SELECT * FROM swipes WHERE swiper_id = 'bob' AND swipee_id = 'alice'
FOR UPDATE;
```

`FOR UPDATE` locks the selected rows. Other transactions trying to read those same rows with `FOR UPDATE` will **wait** until the first transaction commits or rolls back. This serializes access.

We don't use it here because the unique constraint approach is simpler and sufficient. But you'll see `FOR UPDATE` in scenarios like bank transfers where you need to read-modify-write atomically.

Ref: [PostgreSQL Explicit Locking](https://www.postgresql.org/docs/current/explicit-locking.html)

---

## 11. EXIF Data — Why We Strip It

### What is EXIF?

Every photo taken by a smartphone embeds **EXIF metadata** — information about the photo:

- Camera model
- Date/time taken
- **GPS coordinates** (latitude, longitude) — where the photo was taken
- Exposure settings, focal length, etc.

### The Privacy Problem

If a user uploads a photo taken at their home, the EXIF data contains their **exact home address** (as GPS coordinates). If we serve this photo to other users without stripping EXIF, we're leaking precise location data.

This is not a theoretical risk. It's happened:
- John McAfee's location was exposed via EXIF data in a photo published online
- Stalking cases have used EXIF GPS data from social media photos

### Our Solution

In `app/api/v1/photos.py`, we use Pillow to strip EXIF:

```python
with Image.open(file_path) as img:
    data = list(img.getdata())       # Extract raw pixel data
    clean = Image.new(img.mode, img.size)  # New image, no metadata
    clean.putdata(data)              # Copy only pixel data
    clean.save(file_path)           # Overwrite original
```

This creates a clean copy with only pixel data — no EXIF, no GPS, no camera info.

Ref: [Pillow Image module](https://pillow.readthedocs.io/en/stable/reference/Image.html)

---

## 12. HMAC Signed URLs — How Photo Access Control Works

### The Problem

Photos should not be publicly accessible. Only authorized users should download them. But we also don't want to check authorization on every image load (it's slow and breaks caching).

### The Solution: Signed URLs

When a client requests photo metadata, we generate a URL like:

```
/api/v1/photos/{id}/download?expires=1710001800&signature=a3f2b1c...
```

The `signature` is computed as:

```python
message = f"{photo_id}:{expires_timestamp}"
signature = HMAC-SHA256(server_secret, message)
```

### What is HMAC?

**HMAC** (Hash-based Message Authentication Code) is a way to prove a message hasn't been tampered with. It takes a secret key and a message, and produces a fixed-size output (the "MAC" or "tag").

```
HMAC(key, message) → tag
```

Only someone with the `key` can produce the correct `tag` for a given `message`. If you change any part of the message (different photo ID, different expiry), the tag changes completely.

### How Verification Works

When a client accesses the download URL:

1. Server extracts `photo_id`, `expires`, `signature` from the URL
2. Server recomputes: `expected = HMAC-SHA256(server_secret, "{photo_id}:{expires}")`
3. Server compares `expected` with `signature` using **constant-time comparison**
4. If match AND not expired → serve the file

The client can't forge a URL because they don't know the `server_secret`. They can't change the expiry or photo ID because the signature would be invalid.

Ref: [Python hmac module](https://docs.python.org/3/library/hmac.html)

---

## 13. Why We Didn't Use Redis (And Why You'd Want It)

This project deliberately uses Postgres for everything — including things that production systems use Redis for. Here's what we learned:

### Rate Limiting

**Our approach (Postgres)**:
```sql
-- Record event
INSERT INTO rate_limit_events (identifier, bucket) VALUES ('user-123', 'auth');
-- Check count
SELECT COUNT(*) FROM rate_limit_events
WHERE identifier = 'user-123' AND bucket = 'auth' AND event_time > now() - interval '1 minute';
```
Cost: ~3-5ms per check (INSERT + indexed COUNT)

**Redis approach**:
```
INCR rate:user-123:auth      → returns count
EXPIRE rate:user-123:auth 60 → auto-deletes after 60 seconds
```
Cost: ~0.1ms per check

Redis is **30-50x faster** because:
- Data is in memory (no disk I/O)
- INCR is O(1) (vs COUNT which scans index entries)
- EXPIRE handles cleanup automatically (no periodic DELETE job)

### Token Denylist

**Our approach**: `revoked_tokens` table with indexed lookups (~2-5ms)

**Redis approach**: `SET` data structure with `SISMEMBER` check (~0.1ms). Each entry gets a TTL matching the token's original expiry, so it auto-cleans.

### When Postgres Is Fine

For our scale (hundreds of users, < 100 requests/second), Postgres handles everything. The extra 3ms per rate limit check is invisible to users.

### When You Need Redis

- Thousands of requests/second per rate limit bucket
- Millions of active tokens to check against
- Real-time features (pub/sub for WebSocket notifications)
- Session storage with sub-millisecond reads
- Caching frequently-read data that changes slowly

Redis exists because **some access patterns need in-memory speed**. This project shows you *why* by making you feel the pain first.

Ref: [Redis rate limiting patterns](https://redis.io/docs/latest/develop/use/patterns/rate-limiting/)

---

## 14. IDOR — The Most Common Access Control Bug

### What is IDOR?

**Insecure Direct Object Reference**. It happens when an API exposes a resource by ID without checking if the caller is allowed to access it.

Example of a vulnerable endpoint:
```
GET /api/v1/matches/abc-123
```

If the server just looks up `abc-123` and returns it without checking if the caller is part of that match, **any authenticated user can see any match** by guessing IDs.

### How We Prevent It

Every resource lookup includes the authenticated user's ID:

```python
# In matches.py — get_match()
if current_user.id not in (match.user_low_id, match.user_high_id):
    raise ForbiddenError("Not your match")
```

```python
# In photos.py — delete_photo()
if photo.profile_id != profile.id:
    raise ForbiddenError("Not your photo")
```

The rule: **never trust the URL path parameter alone**. Always verify the relationship between the authenticated user and the requested resource.

Ref: [OWASP A01 Broken Access Control](https://owasp.org/Top10/A01_2021-Broken_Access_Control/)

---

## 15. Walk-Through: What Happens When a User Signs Up

Client sends:
```json
POST /api/v1/auth/signup
{"email": "alice@example.com", "password": "secureP@ss1"}
```

### File-by-file flow:

1. **`app/core/middleware.py` (CorrelationIdMiddleware)**: Generates correlation ID `req-abc-123`, binds to structlog context.

2. **`app/api/v1/auth.py` (signup route)**: FastAPI matches the route. Pydantic validates `SignupRequest` — checks email is valid format, password is 8-128 chars.

3. **`app/api/v1/auth.py`**: Resolves dependencies: `get_db()` opens async DB session, `get_settings()` provides config.

4. **`app/domain/auth/service.py` (AuthService.signup)**:
   - Queries `SELECT * FROM users WHERE email = 'alice@example.com'` — checks not duplicate
   - Calls `hash_password("secureP@ss1")` → Argon2id hashes with 64MiB memory, returns `$argon2id$v=19$m=65536,t=3,p=4$...`
   - Creates `User` object with hashed password
   - Generates `email_verification_token` (UUID)
   - Logs the token (stub — real system would email it)
   - Creates `AuditLog` entry: action="signup"
   - Calls `db.flush()` to get user.id assigned

5. **`app/api/v1/auth.py`**: Converts User ORM object → `UserResponse` (strips password_hash, only returns id, email, is_email_verified, created_at)

6. **`app/db/base.py` (get_db)**: Session commits the transaction (User + AuditLog rows inserted atomically)

7. **Response**: `201 Created` with user info. No tokens — user must login separately.

---

## 16. Walk-Through: Login

```json
POST /api/v1/auth/login
{"email": "alice@example.com", "password": "secureP@ss1"}
```

1. **`app/domain/auth/service.py` (AuthService.login)**:
   - Queries for user by email
   - **If user not found**: runs `verify_password("dummy", DUMMY_HASH)` to match timing, then raises `AuthenticationError`
   - **If user found**: runs `verify_password("secureP@ss1", stored_hash)`
   - If password wrong → `AuthenticationError` (same message as user-not-found)
   - Checks `is_active` flag
   - Checks if hash needs rehashing (Argon2 params may have been upgraded)
   - Creates token family (UUID)
   - Calls `_create_token_pair()` → generates access token (15 min) + refresh token (30 days)
   - Writes audit log: action="login"

2. **Response**: `200 OK` with `TokenResponse`:
   ```json
   {
     "access_token": "eyJ...",
     "refresh_token": "eyJ...",
     "token_type": "bearer",
     "expires_in": 900
   }
   ```

---

## 17. Walk-Through: Refresh Token Rotation

```json
POST /api/v1/auth/refresh
{"refresh_token": "eyJ...old_refresh_token"}
```

1. **`app/domain/auth/service.py` (AuthService.refresh_tokens)**:
   - Decode the JWT (check signature, check not expired)
   - Verify `type == "refresh"` (prevent using access token here)
   - Extract `family` and `iat` (issued-at) claims
   - **Check 1**: Is the entire family revoked? (Query `revoked_tokens` where `token_identifier = family_id AND token_type = "family"`)
   - **Check 2**: Is this specific token already used? (Query where `token_identifier = "{family}:{iat}" AND token_type = "refresh"`)
     - If YES → **REUSE DETECTED**: Revoke entire family, return 401
   - Mark this token as used (INSERT into `revoked_tokens`)
   - Issue new token pair in the same family

2. **Response**: New `TokenResponse` with fresh access + refresh tokens

---

## 18. Walk-Through: Photo Upload

```
POST /api/v1/photos
Content-Type: multipart/form-data
[binary file data]
```

1. **`app/api/v1/photos.py` (upload_photo)**:
   - Get user's profile (must exist)
   - Count existing photos (max 6)
   - **Stream to disk**: Read file in 8KB chunks, counting bytes. If exceeds 10MB → delete temp file, return 413.
   - **Magic-byte check**: `magic.from_file(path, mime=True)` reads the first few bytes to determine actual file type (not trusting the extension). Only JPEG, PNG, WebP allowed.
   - **Extension mismatch**: If file claims `.png` but magic bytes say `image/jpeg` → reject
   - **Strip EXIF**: Pillow opens image, extracts raw pixel data, creates clean image without metadata
   - **Move to permanent storage**: `{uuid}.{ext}` filename
   - Create `Photo` DB row (first photo is automatically primary)
   - Generate signed download URL

---

## 19. Walk-Through: Swipe That Creates a Match

```json
POST /api/v1/swipes
{"swipee_id": "bob-uuid", "swipe_type": "LIKE"}
```

Alice likes Bob. Bob already liked Alice earlier.

1. **`app/domain/matching/service.py` (MatchingService.process_swipe)**:
   - Validate: not self, not blocked, not already swiped
   - Check daily swipe count: `SELECT COUNT(*) FROM swipes WHERE swiper_id = alice AND created_at > 24h_ago`
   - INSERT swipe row: `(alice, bob, LIKE)`
   - `_check_and_create_match()`:
     - Query: `SELECT * FROM swipes WHERE swiper_id = bob AND swipee_id = alice AND swipe_type IN ('LIKE', 'SUPER_LIKE')`
     - Found! Bob liked Alice.
     - Compute canonical order: `low_id = min(alice, bob)`, `high_id = max(alice, bob)`
     - INSERT match: `(low_id, high_id)`
     - If race condition (IntegrityError from unique constraint) → look up existing match
     - Write audit log: action="match_created"

2. **Response**: `201 Created`
   ```json
   {
     "swipe_id": "...",
     "swipe_type": "LIKE",
     "is_match": true,
     "match_id": "match-uuid"
   }
   ```

---

## 20. Walk-Through: Sending a Message

```json
POST /api/v1/matches/match-uuid/messages
{"content": "Hey! Nice to match with you!"}
```

1. **`app/api/v1/messages.py` (send_message)**:
   - `_verify_match_membership()`: Look up match by ID, verify caller is `user_low_id` or `user_high_id` (IDOR protection), verify match is active
   - Create Message row: `(match_id, sender_id=alice, content="Hey!...")`
   - `db.flush()` to get message.id

2. **Response**: `201 Created` with `MessageResponse` (includes `read_at: null`)

Later, Bob reads it:
```
PATCH /api/v1/matches/match-uuid/messages/msg-uuid/read
```
→ Sets `read_at = now()`. Only Bob (recipient) can mark it — Alice (sender) cannot mark her own message as read.

---

## 21. Security Decisions and Why They Matter

| Decision | What We Did | What Would Happen Without It |
|----------|------------|----------------------------|
| Argon2id for passwords | Memory-hard hashing, ~100ms per hash | Attacker with GPU cracks all passwords in hours (bcrypt is better than SHA but Argon2id is current best) |
| Dummy hash on missing user | Always run Argon2 even if user doesn't exist | Timing side-channel reveals which emails are registered |
| Token type checking | Access tokens have `type: "access"` | Refresh token could be used as access token (token confusion) |
| Family-based reuse detection | Detect stolen refresh tokens | Attacker with stolen refresh token has 30 days of silent access |
| EXIF stripping | Remove GPS data from photos | Users' home addresses leaked through photo metadata |
| Magic-byte validation | Check actual file content, not extension | Attacker uploads `.jpg` file that's actually malware/HTML |
| Signed URLs for photos | HMAC-SHA256 with expiry | Anyone can download anyone's photos by guessing UUID |
| Constant-time comparison | `hmac.compare_digest()` | Timing attack reveals valid signatures byte by byte |
| Separate Pydantic schemas | Create/Update/Read are different models | Mass assignment: client sends `"is_admin": true` in signup |
| NUMERIC for coordinates | Exact decimal arithmetic | Float precision errors compound in Haversine, wrong distances |
| Canonical match ordering | `min(a,b), max(a,b)` | Duplicate match rows when both users swipe simultaneously |
| `extra="forbid"` on schemas | Reject unknown fields | Client sends `"role": "admin"` and it gets silently accepted |
| Audit log (INSERT-only) | DB role can't UPDATE or DELETE audit entries | Attacker who gains app access deletes evidence of their actions |

---

## 22. Further Reading

### Standards and RFCs
- [RFC 8725 — JWT Best Current Practices](https://datatracker.ietf.org/doc/html/rfc8725)
- [RFC 6749 — OAuth 2.0 Framework](https://datatracker.ietf.org/doc/html/rfc6749)
- [OAuth 2.0 Security BCP](https://datatracker.ietf.org/doc/html/draft-ietf-oauth-security-topics)
- [RFC 6585 §4 — 429 Too Many Requests](https://datatracker.ietf.org/doc/html/rfc6585#section-4)

### OWASP
- [Password Storage Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
- [Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)
- [File Upload Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)
- [A01 Broken Access Control](https://owasp.org/Top10/A01_2021-Broken_Access_Control/)

### PostgreSQL
- [Numeric Types](https://www.postgresql.org/docs/current/datatype-numeric.html)
- [Explicit Locking](https://www.postgresql.org/docs/current/explicit-locking.html)
- [Transaction Isolation](https://www.postgresql.org/docs/current/transaction-iso.html)

### Framework Docs
- [FastAPI](https://fastapi.tiangolo.com/)
- [SQLAlchemy 2.0 Async ORM](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
- [Pydantic v2](https://docs.pydantic.dev/latest/)
- [structlog](https://www.structlog.org/en/stable/)

### API Key Design
- [Stripe API Keys](https://docs.stripe.com/keys)
- [GitHub Token Format](https://github.blog/engineering/platform-security/behind-githubs-new-authentication-token-formats/)

### Distance Math
- [Haversine Formula](https://en.wikipedia.org/wiki/Haversine_formula)

### Pagination
- [Use The Index, Luke — No Offset](https://use-the-index-luke.com/no-offset)
