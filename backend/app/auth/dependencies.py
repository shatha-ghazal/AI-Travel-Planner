from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.security import decode_access_token
from app.db.models import AuthSession, User
from app.db.session import get_session

Database = Annotated[Session, Depends(get_session)]
bearer = HTTPBearer(auto_error=False)


def unauthorized() -> HTTPException:
    return HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})


def signing_secret(request: Request) -> str:
    secret = request.app.state.settings.auth_jwt_secret
    if secret is None:
        raise HTTPException(503, "Authentication unavailable")
    return secret.get_secret_value()


def require_origin(request: Request) -> None:
    origins = request.headers.getlist("origin")
    if len(origins) != 1 or origins[0] not in request.app.state.settings.auth_origins:
        raise HTTPException(403, "Origin is not allowed")


def active_user(
    request: Request,
    db: Database,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    secret: Annotated[str, Depends(signing_secret)],
) -> User:
    request.state.private_response = True
    claims = decode_access_token(credentials.credentials, secret) if credentials else None
    if claims is None:
        raise unauthorized()
    user_id, session_id = claims
    user = db.scalar(
        select(User).join(AuthSession, AuthSession.user_id == User.id).where(
            User.id == user_id,
            User.is_active.is_(True),
            AuthSession.id == session_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > func.now(),
        )
    )
    if user is None:
        raise unauthorized()
    return user


def administrator(user: Annotated[User, Depends(active_user)]) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Administrator access required")
    return user
