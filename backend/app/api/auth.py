import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.accounts import create_account
from app.auth.dependencies import Database, active_user, require_origin, signing_secret, unauthorized
from app.auth.rate_limit import limit_attempts
from app.auth.security import (
    ACCESS_SECONDS, DUMMY_HASH, REFRESH_LIFETIME, issue_access_token, password_hasher,
    refresh_digest, verify_password,
)
from app.db.models import AuthSession, UsedRefreshToken, User
from app.schemas.auth import Account, Credentials, Registration, SessionResponse

AUTH_PATH = "/api/v1/auth"
COOKIE = "travel_refresh"
router = APIRouter(prefix=AUTH_PATH, tags=["Authentication"])
SigningSecret = Annotated[str, Depends(signing_secret)]
CookieOrigin = [Depends(require_origin)]


def cookie_options(request: Request) -> dict:
    return {
        "path": AUTH_PATH, "httponly": True, "samesite": "lax",
        "secure": request.app.state.settings.auth_cookie_secure,
    }


def send_session(
    response: Response, request: Request, token: str, session: AuthSession, user: User, secret: str,
) -> SessionResponse:
    response.set_cookie(
        COOKIE, token, expires=session.expires_at.astimezone(UTC), **cookie_options(request),
    )
    return SessionResponse(
        access_token=issue_access_token(user.id, session.id, secret),
        expires_in=ACCESS_SECONDS,
        user=Account.model_validate(user),
    )


def lookup_refresh(db: Session, request: Request) -> tuple[AuthSession | None, bool]:
    token = request.cookies.get(COOKIE, "")
    if len(token) != 43 or not token.isascii():
        return None, False
    digest = refresh_digest(token)
    session_id = db.scalar(select(AuthSession.id).where(AuthSession.token_hash == digest))
    if session_id is None:
        session_id = db.scalar(select(UsedRefreshToken.session_id).where(UsedRefreshToken.token_hash == digest))
    if session_id is None:
        return None, False

    # Resolve by stable ID so a concurrent rotation cannot invalidate the row lock lookup.
    session = db.get(AuthSession, session_id, with_for_update=True)
    return session, session is not None and session.token_hash != digest


@router.post("/register", status_code=201, response_model=Account)
def register(credentials: Registration, db: Database, request: Request, secret: SigningSecret) -> Account:
    limit_attempts(db, request, secret, "register", credentials.email)
    user = create_account(db, credentials.email, credentials.password.get_secret_value(), "user")
    if user is None:
        raise HTTPException(409, "Email already registered")
    account = Account.model_validate(user)
    db.commit()
    return account


@router.post("/login", dependencies=CookieOrigin)
def login(
    credentials: Credentials, db: Database, request: Request, response: Response, secret: SigningSecret,
) -> SessionResponse:
    limit_attempts(db, request, secret, "login", credentials.email)
    user = db.scalar(select(User).where(User.email == credentials.email))
    password = credentials.password.get_secret_value()
    encoded = user.password_hash if user else DUMMY_HASH
    if not verify_password(password, encoded) or user is None or not user.is_active:
        raise unauthorized()
    user = db.get(User, user.id, populate_existing=True, with_for_update=True)
    if user is None or not user.is_active or user.password_hash != encoded:
        raise unauthorized()
    if password_hasher.check_needs_rehash(encoded):
        user.password_hash = password_hasher.hash(password)
    now = datetime.now(UTC)
    token = secrets.token_urlsafe(32)
    session = AuthSession(
        user_id=user.id, token_hash=refresh_digest(token), created_at=now, expires_at=now + REFRESH_LIFETIME,
    )
    db.add(session)
    db.flush()
    result = send_session(response, request, token, session, user, secret)
    db.commit()
    return result


@router.post("/refresh", dependencies=CookieOrigin, response_model=SessionResponse)
def refresh(db: Database, request: Request, response: Response, secret: SigningSecret) -> SessionResponse | Response:
    session, reused = lookup_refresh(db, request)
    now = datetime.now(UTC)
    if session is not None and session.revoked_at is None and session.expires_at > now:
        user = db.get(User, session.user_id)
        if not reused and user is not None and user.is_active:
            token = secrets.token_urlsafe(32)
            db.add(UsedRefreshToken(token_hash=session.token_hash, session_id=session.id))
            session.token_hash = refresh_digest(token)
            result = send_session(response, request, token, session, user, secret)
            db.commit()
            return result
        session.revoked_at = now
        db.commit()

    error = unauthorized()
    rejected = JSONResponse({"detail": error.detail}, status_code=error.status_code, headers=error.headers)
    rejected.delete_cookie(COOKIE, **cookie_options(request))
    return rejected


@router.post("/logout", dependencies=CookieOrigin, status_code=204)
def logout(db: Database, request: Request) -> Response:
    session, _ = lookup_refresh(db, request)
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(UTC)
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, **cookie_options(request))
    return response


@router.get("/session")
def current_session(user: Annotated[User, Depends(active_user)]) -> Account:
    return Account.model_validate(user)
