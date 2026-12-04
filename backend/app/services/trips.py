from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, defer

from app.models.trip import Trip
from app.services.attractions import trusted_itinerary
from app.schemas.trip import TripCreate, TripDetail, TripSummary, TripUpdate


def trip_values(payload: TripCreate, secret: str) -> dict:
    return payload.model_dump(exclude={"itinerary", "revision"}) | {
        "itinerary": trusted_itinerary(payload.itinerary, payload.destination, secret).model_dump(mode="json"),
    }


def create_trip(db: Session, owner_id: UUID, payload: TripCreate, secret: str) -> TripDetail:
    trip = Trip(owner_id=owner_id, **trip_values(payload, secret))
    db.add(trip)
    db.flush()
    result = TripDetail.model_validate(trip)
    db.commit()
    return result


def list_trips(db: Session, owner_id: UUID, limit: int, offset: int) -> list[TripSummary]:
    trips = db.scalars(
        select(Trip).options(defer(Trip.itinerary)).where(Trip.owner_id == owner_id)
        .order_by(Trip.start_date, Trip.id).offset(offset).limit(limit)
    )
    return [TripSummary.model_validate(trip) for trip in trips]


def get_trip(db: Session, owner_id: UUID, trip_id: UUID) -> TripDetail:
    trip = db.scalar(select(Trip).where(Trip.id == trip_id, Trip.owner_id == owner_id))
    if trip is None:
        raise HTTPException(404, "Trip not found")
    return TripDetail.model_validate(trip)


def rejected_write(db: Session, owner_id: UUID, trip_id: UUID) -> HTTPException:
    owned = db.scalar(select(Trip.id).where(Trip.id == trip_id, Trip.owner_id == owner_id))
    if owned is None:
        return HTTPException(404, "Trip not found")
    return HTTPException(409, "Trip changed. Reload it and try again.")


def update_trip(db: Session, owner_id: UUID, trip_id: UUID, payload: TripUpdate, secret: str) -> TripDetail:
    trip = db.scalar(
        update(Trip).where(Trip.id == trip_id, Trip.owner_id == owner_id, Trip.revision == payload.revision)
        .values(**trip_values(payload, secret), revision=Trip.revision + 1, updated_at=func.statement_timestamp())
        .returning(Trip)
    )
    if trip is None:
        raise rejected_write(db, owner_id, trip_id)
    result = TripDetail.model_validate(trip)
    db.commit()
    return result


def delete_trip(db: Session, owner_id: UUID, trip_id: UUID, revision: int) -> None:
    removed = db.scalar(
        delete(Trip).where(Trip.id == trip_id, Trip.owner_id == owner_id, Trip.revision == revision)
        .returning(Trip.id)
    )
    if removed is None:
        raise rejected_write(db, owner_id, trip_id)
    db.commit()
