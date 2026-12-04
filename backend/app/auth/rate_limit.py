import hmac
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request
from sqlalchemy import case, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import AuthRateLimit

WINDOW = timedelta(minutes=15)
REGISTRATION_LIMIT = 5
LOGIN_IP_LIMIT = 20
LOGIN_EMAIL_LIMIT = 10


def limit_attempts(
    db: Session, request: Request, secret: str, operation: str, email: str,
) -> None:
    ip = request.client.host if request.client else "unknown"
    limits = [(f"{operation}:ip:{ip}", REGISTRATION_LIMIT if operation == "register" else LOGIN_IP_LIMIT)]
    if operation == "login":
        limits.append((f"{operation}:email:{email}", LOGIN_EMAIL_LIMIT))

    now = datetime.now(UTC)
    for scope, maximum in limits:
        key = hmac.digest(secret.encode(), scope.encode(), "sha256").hex()
        statement = insert(AuthRateLimit).values(key=key, window_end=now + WINDOW, attempts=1)
        expired = AuthRateLimit.window_end <= now
        row = db.execute(
            statement.on_conflict_do_update(
                index_elements=[AuthRateLimit.key],
                set_={
                    "attempts": case((expired, 1), else_=AuthRateLimit.attempts + 1),
                    "window_end": case((expired, statement.excluded.window_end), else_=AuthRateLimit.window_end),
                },
                where=expired | (AuthRateLimit.attempts < maximum),
            ).returning(AuthRateLimit.window_end)
        ).scalar_one_or_none()
        if row is None:
            window_end = db.scalar(select(AuthRateLimit.window_end).where(AuthRateLimit.key == key))
            db.commit()
            seconds = max(1, int((window_end - now).total_seconds()) + 1)
            raise HTTPException(429, "Too many attempts", headers={"Retry-After": str(seconds)})
    db.commit()

    # Bounded cleanup skips rows locked by concurrent requests.
    expired_keys = (
        select(AuthRateLimit.key).where(AuthRateLimit.window_end <= now)
        .order_by(AuthRateLimit.window_end).limit(50).with_for_update(skip_locked=True)
    )
    db.execute(delete(AuthRateLimit).where(AuthRateLimit.key.in_(expired_keys)))
    db.commit()
