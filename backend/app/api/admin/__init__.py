from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BeforeValidator, ConfigDict, StrictBool, StringConstraints
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.dependencies import Database, active_user, administrator
from app.db.models import AuthSession, User
from app.models.audit import AdminAuditEvent
from app.models.destination import Destination
from app.schemas.trip import TripSchema, clean_text

ADMIN_PATH = "/api/v1/admin"
CATALOG_PATH = "/api/v1/destinations"
router = APIRouter(prefix=ADMIN_PATH, tags=["Administration"])
catalog_router = APIRouter(prefix=CATALOG_PATH, tags=["Destinations"])
Admin = Annotated[User, Depends(administrator)]
PageOffset = Annotated[int, Query(ge=0)]
PageLimit = Annotated[int, Query(ge=1, le=50)]


class ManagedAccount(TripSchema):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    name: str | None
    role: Literal["user", "admin"]
    is_active: bool
    created_at: datetime


class AccountPage(TripSchema):
    items: list[ManagedAccount]
    has_more: bool


class AccountStatus(TripSchema):
    is_active: StrictBool


class DestinationInput(TripSchema):
    name: Annotated[str, BeforeValidator(clean_text), StringConstraints(min_length=1, max_length=200)]
    recommendation: Annotated[str, BeforeValidator(clean_text), StringConstraints(min_length=1, max_length=500)]


class DestinationView(DestinationInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class DestinationPage(TripSchema):
    items: list[DestinationView]
    has_more: bool


@router.get("/users")
def list_users(
    db: Database, actor: Admin, offset: PageOffset = 0, limit: PageLimit = 20,
    q: Annotated[str | None, Query(max_length=320)] = None,
    role: Literal["user", "admin"] | None = None, is_active: bool | None = None,
) -> AccountPage:
    query = select(User)
    if q and (term := q.strip().lower()):
        query = query.where(or_(
            func.lower(User.email).contains(term, autoescape=True),
            func.lower(User.name).contains(term, autoescape=True),
        ))
    if role is not None:
        query = query.where(User.role == role)
    if is_active is not None:
        query = query.where(User.is_active == is_active)
    users = db.scalars(query.order_by(User.email, User.id).offset(offset).limit(limit + 1)).all()
    return AccountPage(items=[ManagedAccount.model_validate(user) for user in users[:limit]], has_more=len(users) > limit)


@router.patch("/users/{user_id}/status")
def change_status(user_id: UUID, payload: AccountStatus, db: Database, actor: Admin) -> ManagedAccount:
    if user_id == actor.id and not payload.is_active:
        raise HTTPException(409, "You cannot deactivate your own account")
    user = db.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None:
        raise HTTPException(404, "Account not found")
    if user.is_active == payload.is_active:
        return ManagedAccount.model_validate(user)
    user.is_active = payload.is_active
    if not payload.is_active:
        db.execute(update(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
                   .values(revoked_at=func.now()))
    db.add(AdminAuditEvent(actor_id=actor.id, target_id=user_id,
                           action="account_activated" if payload.is_active else "account_deactivated"))
    result = ManagedAccount.model_validate(user)
    db.commit()
    return result


@router.get("/destinations", dependencies=[Depends(administrator)])
@catalog_router.get("", dependencies=[Depends(active_user)])
def list_destinations(db: Database, offset: PageOffset = 0, limit: PageLimit = 20) -> DestinationPage:
    rows = db.scalars(select(Destination).order_by(func.lower(Destination.name), Destination.id)
                      .offset(offset).limit(limit + 1)).all()
    return DestinationPage(items=[DestinationView.model_validate(row) for row in rows[:limit]], has_more=len(rows) > limit)


def catalog_entry(db: Session, destination_id: UUID, *, lock: bool = False) -> Destination:
    row = db.get(Destination, destination_id, with_for_update=lock)
    if row is None:
        raise HTTPException(404, "Destination not found")
    return row


@router.get("/destinations/{destination_id}", dependencies=[Depends(administrator)])
def get_destination(destination_id: UUID, db: Database) -> DestinationView:
    return DestinationView.model_validate(catalog_entry(db, destination_id))


def save_destination(db: Session, row: Destination, actor: User, action: str) -> DestinationView:
    try:
        db.flush()
        db.add(AdminAuditEvent(actor_id=actor.id, target_id=row.id, action=action))
        result = DestinationView.model_validate(row)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == "uq_destinations_name_ci":
            raise HTTPException(409, "A destination with that name already exists") from None
        raise
    return result


@router.post("/destinations", status_code=201)
def create_destination(payload: DestinationInput, db: Database, actor: Admin) -> DestinationView:
    row = Destination(**payload.model_dump())
    db.add(row)
    return save_destination(db, row, actor, "destination_created")


@router.put("/destinations/{destination_id}")
def update_destination(destination_id: UUID, payload: DestinationInput, db: Database, actor: Admin) -> DestinationView:
    row = catalog_entry(db, destination_id, lock=True)
    row.name, row.recommendation = payload.name, payload.recommendation
    return save_destination(db, row, actor, "destination_updated")


@router.delete("/destinations/{destination_id}", status_code=204)
def delete_destination(destination_id: UUID, db: Database, actor: Admin) -> None:
    db.delete(catalog_entry(db, destination_id, lock=True))
    db.add(AdminAuditEvent(actor_id=actor.id, target_id=destination_id, action="destination_deleted"))
    db.commit()
