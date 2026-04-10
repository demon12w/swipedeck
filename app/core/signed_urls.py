"""
HMAC-signed URL generation and verification for photo access control.

Photos are never served from a public directory. Clients receive a signed URL
with an expiry timestamp. On download, the server verifies the HMAC signature
in constant time before streaming the file.

Ref: https://docs.python.org/3/library/hmac.html
"""

import hashlib
import hmac
import time


def generate_signed_url(
    file_id: str,
    secret: str,
    expire_seconds: int,
    base_path: str = "/api/v1/photos",
) -> str:
    """
    Build a signed download URL for a photo.

    The signature covers file_id + expiry to prevent:
    - Accessing other users' photos (file_id is bound)
    - Using expired links (expiry is bound)

    Args:
        file_id: Unique photo identifier (UUID).
        secret: Server-side HMAC secret.
        expire_seconds: Seconds until the URL expires.
        base_path: URL prefix.

    Returns:
        URL string like /api/v1/photos/{file_id}/download?expires=...&signature=...
    """
    expires = int(time.time()) + expire_seconds
    message = f"{file_id}:{expires}"
    signature = hmac.new(
        secret.encode(), message.encode(), hashlib.sha256
    ).hexdigest()
    return f"{base_path}/{file_id}/download?expires={expires}&signature={signature}"


def verify_signed_url(file_id: str, expires: int, signature: str, secret: str) -> bool:
    """
    Verify a signed download URL.

    Uses hmac.compare_digest for constant-time comparison to prevent
    timing attacks that could be used to forge signatures.
    Ref: https://docs.python.org/3/library/hmac.html#hmac.compare_digest

    Args:
        file_id: Photo ID from the URL path.
        expires: Expiry timestamp from query param.
        signature: HMAC signature from query param.
        secret: Server-side HMAC secret.

    Returns:
        True if signature is valid AND not expired.
    """
    if time.time() > expires:
        return False

    message = f"{file_id}:{expires}"
    expected = hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()

    # Constant-time comparison — prevents timing side-channel attacks
    # Ref: OWASP Cryptographic Failures — https://owasp.org/Top10/A02_2021-Cryptographic_Failures/
    return hmac.compare_digest(expected, signature)
