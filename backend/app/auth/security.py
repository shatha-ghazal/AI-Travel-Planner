import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

ACCESS_SECONDS = 300
REFRESH_LIFETIME = timedelta(days=7)
ISSUER = "ai-travel-planner"
AUDIENCE = "ai-travel-planner-api"
password_hasher = PasswordHasher()
DUMMY_HASH = password_hasher.hash(secrets.token_urlsafe(32))


def verify_password(password: str, encoded: str) -> bool:
    try:
        return password_hasher.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def refresh_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_access_token(user_id: UUID, session_id: UUID, secret: str) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "sid": str(session_id), "jti": str(uuid4()), "iss": ISSUER, "aud": AUDIENCE,
         "iat": now, "exp": now + timedelta(seconds=ACCESS_SECONDS)},
        secret,
        algorithm="HS256",
    )


def decode_access_token(token: str, secret: str) -> tuple[UUID, UUID] | None:
    try:
        claims = jwt.decode(
            token, secret, algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
            options={"require": ["sub", "sid", "jti", "iss", "aud", "iat", "exp"]},
        )
        return UUID(claims["sub"]), UUID(claims["sid"])
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError, OverflowError):
        return None
