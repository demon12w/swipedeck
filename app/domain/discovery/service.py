"""
Discovery service — candidate feed with Haversine distance filtering.

Candidate feed query filters:
1. Gender preference match (bidirectional)
2. Age range match (bidirectional)
3. Within max distance (Haversine formula in SQL)
4. Not already swiped
5. Not blocked (either direction)
6. Not the user themselves

Ordering: distance ASC (closest first).
ASSUMPTION: Distance-based ordering is more useful than recency for dating.
Users want to see nearby people first. Recency ordering would surface
new signups regardless of distance, which is less actionable.

Haversine formula:
  d = 2 * R * arcsin(sqrt(sin²((φ2-φ1)/2) + cos(φ1)*cos(φ2)*sin²((λ2-λ1)/2)))
  where R = 6371 km (Earth's mean radius)
Ref: https://en.wikipedia.org/wiki/Haversine_formula

ASSUMPTION: Not using PostGIS. For a learning project, raw Haversine in SQL
is educational and sufficient. PostGIS would be faster (spatial indexes, R-tree)
and more accurate (ellipsoid vs sphere), but adds a PostgreSQL extension
dependency. The Haversine approximation error is <0.3% for distances under
500km, which is acceptable for a dating app's distance filter.
"""

from decimal import Decimal

from sqlalchemy import text, select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.block import Block
from app.db.models.profile import Profile
from app.db.models.swipe import Swipe
from app.db.models.user import User

# Earth's mean radius in km
_EARTH_RADIUS_KM = 6371


async def get_candidates(
    db: AsyncSession,
    user_id: str,
    user_profile: Profile,
    limit: int = 20,
) -> list[dict]:
    """
    Fetch discovery candidates for user, filtered and sorted by distance.

    Uses raw SQL for the Haversine formula because SQLAlchemy doesn't have
    built-in trigonometric functions that work cleanly across dialects.
    All parameters are bound (no f-string SQL — see docs/architecture.md).
    """
    # Build gender preference filter
    if user_profile.gender_preference == "everyone":
        gender_filter = "1=1"
    else:
        gender_filter = "p.gender = :user_gender_pref"

    query = text(f"""
        SELECT
            p.user_id,
            p.display_name,
            p.date_of_birth,
            p.gender,
            p.bio,
            (
                2 * {_EARTH_RADIUS_KM} * ASIN(SQRT(
                    POWER(SIN(RADIANS(CAST(p.latitude AS DOUBLE PRECISION) - CAST(:lat AS DOUBLE PRECISION)) / 2), 2)
                    + COS(RADIANS(CAST(:lat AS DOUBLE PRECISION)))
                    * COS(RADIANS(CAST(p.latitude AS DOUBLE PRECISION)))
                    * POWER(SIN(RADIANS(CAST(p.longitude AS DOUBLE PRECISION) - CAST(:lng AS DOUBLE PRECISION)) / 2), 2)
                ))
            ) AS distance_km
        FROM profiles p
        JOIN users u ON u.id = p.user_id
        WHERE
            -- Not self
            p.user_id != :user_id
            -- User is active
            AND u.is_active = true
            -- Gender preference (what the searcher wants)
            AND {gender_filter}
            -- Reverse gender preference (the candidate also wants to see searcher's gender)
            AND (p.gender_preference = 'everyone' OR p.gender_preference = :user_gender)
            -- Age range (searcher's preference)
            AND EXTRACT(YEAR FROM AGE(p.date_of_birth))
                BETWEEN :min_age AND :max_age
            -- Reverse age range (candidate's preference includes searcher's age)
            AND EXTRACT(YEAR FROM AGE(CAST(:user_dob AS DATE)))
                BETWEEN p.min_age AND p.max_age
            -- Not already swiped
            AND p.user_id NOT IN (
                SELECT swipee_id FROM swipes WHERE swiper_id = :user_id
            )
            -- Not blocked (either direction)
            AND p.user_id NOT IN (
                SELECT blocked_id FROM blocks WHERE blocker_id = :user_id
                UNION
                SELECT blocker_id FROM blocks WHERE blocked_id = :user_id
            )
        HAVING
            -- Within max distance
            (
                2 * {_EARTH_RADIUS_KM} * ASIN(SQRT(
                    POWER(SIN(RADIANS(CAST(p.latitude AS DOUBLE PRECISION) - CAST(:lat AS DOUBLE PRECISION)) / 2), 2)
                    + COS(RADIANS(CAST(:lat AS DOUBLE PRECISION)))
                    * COS(RADIANS(CAST(p.latitude AS DOUBLE PRECISION)))
                    * POWER(SIN(RADIANS(CAST(p.longitude AS DOUBLE PRECISION) - CAST(:lng AS DOUBLE PRECISION)) / 2), 2)
                ))
            ) <= :max_distance
        ORDER BY distance_km ASC
        LIMIT :limit
    """)

    result = await db.execute(query, {
        "user_id": user_id,
        "lat": float(user_profile.latitude),
        "lng": float(user_profile.longitude),
        "user_gender_pref": user_profile.gender_preference,
        "user_gender": user_profile.gender,
        "user_dob": str(user_profile.date_of_birth),
        "min_age": user_profile.min_age,
        "max_age": user_profile.max_age,
        "max_distance": user_profile.max_distance_km,
        "limit": limit,
    })

    candidates = []
    for row in result.mappings():
        candidates.append({
            "user_id": row["user_id"],
            "display_name": row["display_name"],
            "date_of_birth": row["date_of_birth"],
            "gender": row["gender"],
            "bio": row["bio"],
            "distance_km": round(row["distance_km"], 1),
        })

    return candidates
