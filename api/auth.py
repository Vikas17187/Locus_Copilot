"""
JWT Token handling for LOCUS.
"""

import logging
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

import jwt

logger = logging.getLogger(__name__)

_configured_secret = os.getenv("LOCUS_SECRET_KEY", "").strip()
_strict_env = os.getenv("LOCUS_STRICT_ENV", "").strip() == "1"

if _configured_secret and len(_configured_secret) >= 32:
    SECRET_KEY = _configured_secret
elif _strict_env:
    raise RuntimeError("LOCUS_SECRET_KEY must be set (>= 32 chars) when LOCUS_STRICT_ENV=1.")
elif _configured_secret:
    logger.warning("LOCUS_SECRET_KEY is shorter than 32 characters; configure a strong random secret.")
    SECRET_KEY = _configured_secret
elif os.getenv("VERCEL") or os.getenv("ENV", "").lower() == "production":
    # Never fall back to a publicly known static string in production.
    SECRET_KEY = secrets.token_urlsafe(48)
    logger.critical(
        "LOCUS_SECRET_KEY is unset in production; generated an ephemeral per-instance secret. "
        "Set LOCUS_SECRET_KEY in Vercel environment variables for persistent sessions."
    )
else:
    SECRET_KEY = secrets.token_urlsafe(48)
    logger.warning("LOCUS_SECRET_KEY is unset in dev; generated an ephemeral session secret.")

ALGORITHM = "HS256"
TOKEN_EXPIRY_HOURS = 24
TOKEN_ISSUER = "locus-api"
TOKEN_AUDIENCE = "locus-web"


def create_token(user_id: int, email: str, is_admin: bool = False) -> str:
    """Create signed HS256 JWT token with issuer, audience, and unique jti."""
    now_utc = datetime.now(timezone.utc)
    payload = {
        "user_id": int(user_id),
        "email": str(email),
        "is_admin": bool(is_admin),
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
        "jti": uuid.uuid4().hex,
        "exp": now_utc + timedelta(hours=TOKEN_EXPIRY_HOURS),
        "iat": now_utc,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def verify_token(token: str) -> Optional[Dict]:
    """Verify JWT signature, issuer, audience, expiry, and required claims."""
    if not token or not isinstance(token, str):
        return None
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            issuer=TOKEN_ISSUER,
            audience=TOKEN_AUDIENCE,
            options={"require": ["user_id", "email", "exp", "iat"]},
        )
        if not isinstance(payload.get("user_id"), int) or not payload.get("email"):
            return None
        return payload
    except jwt.InvalidTokenError:
        return None


def extract_token_from_header(auth_header: str) -> Optional[str]:
    """Extract Bearer token from Authorization header."""
    if not auth_header:
        return None

    parts = auth_header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None

    return parts[1]
