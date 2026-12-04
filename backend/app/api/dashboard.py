from datetime import date, datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.auth.dependencies import Database, active_user
from app.db.models import User
from app.models.trip import Trip
from app.schemas.budget import BudgetTotals, CurrencyBudget
from app.schemas.trip import Itinerary
from app.services.budget import calculate_budget, group_by_currency

DASHBOARD_PATH = "/api/v1/dashboard"
router = APIRouter(prefix=DASHBOARD_PATH, tags=["Dashboard"])


class DashboardTrip(BaseModel):
    id: UUID
    destination: str
    start_date: date
    end_date: date


class Dashboard(BaseModel):
    name: str | None
    local_date: date
    saved_trip_count: int
    upcoming_trip_count: int
    saved_trips: list[DashboardTrip]
    upcoming_trips: list[DashboardTrip]
    budgets: list[CurrencyBudget]


@router.get("")
def get_dashboard(
    owner: Annotated[User, Depends(active_user)],
    db: Database,
    timezone: Annotated[str, Query(max_length=100, description="IANA time zone for upcoming trips")] = "UTC",
) -> Dashboard:
    try:
        today = datetime.now(ZoneInfo(timezone)).date()
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Use a valid IANA time zone") from None

    saved = []
    upcoming = []
    totals: list[BudgetTotals] = []
    records = db.execute(
        select(Trip.id, Trip.destination, Trip.start_date, Trip.end_date, Trip.currency, Trip.budget, Trip.itinerary, Trip.travelers)
        .where(Trip.owner_id == owner.id).order_by(Trip.start_date, Trip.id).execution_options(yield_per=100)
    )
    for trip in records:
        item = DashboardTrip(id=trip.id, destination=trip.destination, start_date=trip.start_date, end_date=trip.end_date)
        saved.append(item)
        if trip.start_date >= today:
            upcoming.append(item)
        budget = calculate_budget(trip.currency, trip.budget, Itinerary.model_validate(trip.itinerary), trip.travelers)
        totals.append(BudgetTotals(**budget.model_dump(exclude={"daily_estimates"})))
    return Dashboard(
        name=owner.name, local_date=today, saved_trip_count=len(saved), upcoming_trip_count=len(upcoming),
        saved_trips=saved, upcoming_trips=upcoming, budgets=group_by_currency(totals),
    )
