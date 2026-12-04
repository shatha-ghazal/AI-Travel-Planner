from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unicodedata import category

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.contracts import Operation, Outcome
from app.db.models import AuthSession, User
from app.models.ai_usage import AIUsageEvent
from app.models.trip import Trip
from app.services.ai_usage import utc_now

MIN_DESTINATION_OWNERS = 3


class UsageValue(BaseModel):
    total: int | None
    recorded: int


class TokenTotals(BaseModel):
    input: UsageValue
    output: UsageValue
    total: UsageValue


class CostPeriod(BaseModel):
    utc_start: date
    estimated_usd: Decimal | None
    priced_requests: int
    provider_requests: int


class MonthTrend(BaseModel):
    utc_start: date
    signups: int
    saved_trips: int
    generated_itineraries: int


class DestinationCount(BaseModel):
    name: str
    saved_trips: int


class AIActivity(BaseModel):
    requests: int
    active_accounts: int
    outcomes: dict[Outcome, int]
    operations: dict[Operation, int]
    tokens: TokenTotals
    daily_cost: list[CostPeriod]
    monthly_cost: list[CostPeriod]


class AnalyticsReport(BaseModel):
    from_utc: date
    as_of_utc: datetime
    accounts: int
    active_accounts: int
    signups: int
    total_saved_trips: int
    saved_trips: int
    generated_itineraries: int
    sign_in_sessions: int
    monthly: list[MonthTrend]
    popular_destinations: list[DestinationCount]
    ai: AIActivity


def months_through(today: date, count: int) -> list[date]:
    months = [today.replace(day=1)]
    for _ in range(count - 1):
        months.append((months[-1] - timedelta(days=1)).replace(day=1))
    return list(reversed(months))


def utc_month(column):
    return func.date_trunc("month", func.timezone("UTC", column))


def monthly_counts(db: Session, column, *filters) -> dict[date, int]:
    bucket = utc_month(column)
    return {period.date(): count for period, count in db.execute(
        select(bucket, func.count()).where(*filters).group_by(bucket)
    )}


def destination_label_safe(name: str) -> bool:
    return 0 < len(name) <= 80 and any(char.isalpha() for char in name) and all(
        char in " .,'()-\u2019\u2013\u30fb" or category(char)[0] in ("L", "M") for char in name
    )


def collect_ai(db: Session, months: list[date], now: datetime, start: datetime) -> AIActivity:
    event = AIUsageEvent
    within = (event.requested_at >= start, event.requested_at < now)
    token_columns = (event.input_tokens, event.output_tokens, event.total_tokens)
    totals = db.execute(select(
        func.count(), func.count(func.distinct(event.account_id)),
        *(aggregate for column in token_columns for aggregate in (func.sum(column), func.count(column))),
    ).where(*within)).one()
    tokens = [UsageValue(total=totals[index], recorded=totals[index + 1]) for index in (2, 4, 6)]

    def breakdown(column, allowed):
        return dict(db.execute(select(column, func.count()).where(*within, column.in_(list(allowed))).group_by(column)).all())

    day_bucket = func.date(func.timezone("UTC", event.requested_at))
    cost_rows = db.execute(select(
        day_bucket, func.sum(event.estimated_paid_usd), func.count(event.estimated_paid_usd), func.count(),
    ).where(*within, event.provider != "fake").group_by(day_bucket)).all()
    per_day = {day: CostPeriod(utc_start=day, estimated_usd=total, priced_requests=priced, provider_requests=count)
               for day, total, priced, count in cost_rows}

    def empty_cost(day):
        return CostPeriod(utc_start=day, estimated_usd=None, priced_requests=0, provider_requests=0)

    per_month = {month: empty_cost(month) for month in months}
    for day, cost in per_day.items():
        month = per_month[day.replace(day=1)]
        month.priced_requests += cost.priced_requests
        month.provider_requests += cost.provider_requests
        if cost.estimated_usd is not None:
            month.estimated_usd = (month.estimated_usd or Decimal(0)) + cost.estimated_usd
    today = now.date()
    daily_start = max(months[0], today - timedelta(days=29))
    return AIActivity(
        requests=totals[0], active_accounts=totals[1],
        operations=breakdown(event.operation, Operation), outcomes=breakdown(event.outcome, Outcome),
        tokens=TokenTotals(input=tokens[0], output=tokens[1], total=tokens[2]),
        daily_cost=[per_day.get(day, empty_cost(day)) for day in
                    (daily_start + timedelta(days=i) for i in range((today - daily_start).days + 1))],
        monthly_cost=list(per_month.values()),
    )


def build_report(db: Session, month_count: int) -> AnalyticsReport:
    now = utc_now(db)
    months = months_through(now.date(), month_count)
    start = datetime.combine(months[0], datetime.min.time(), tzinfo=UTC)
    signups = monthly_counts(db, User.created_at, User.created_at >= start, User.created_at < now, User.role == "user")
    saved = monthly_counts(db, Trip.created_at, Trip.created_at >= start, Trip.created_at < now)
    event = AIUsageEvent
    generated = monthly_counts(db, event.requested_at, event.requested_at >= start, event.requested_at < now,
                               event.operation == Operation.ITINERARY, event.outcome == Outcome.SUCCESS)
    account_count, active_count = db.execute(
        select(func.count(), func.count().filter(User.is_active)).select_from(User)
    ).one()
    dest_key = func.lower(Trip.destination)
    distinct_owners = func.count(func.distinct(Trip.owner_id))
    trip_count = func.count()
    popular = db.execute(select(func.min(Trip.destination), trip_count).where(
        Trip.created_at >= start, Trip.created_at < now
    ).group_by(dest_key).having(distinct_owners >= MIN_DESTINATION_OWNERS)
        .order_by(trip_count.desc(), dest_key).limit(10)).all()
    return AnalyticsReport(
        from_utc=months[0], as_of_utc=now, accounts=account_count, active_accounts=active_count,
        signups=sum(signups.values()), total_saved_trips=db.scalar(select(func.count()).select_from(Trip)),
        saved_trips=sum(saved.values()), generated_itineraries=sum(generated.values()),
        sign_in_sessions=db.scalar(select(func.count()).select_from(AuthSession)
                                   .where(AuthSession.created_at >= start, AuthSession.created_at < now)),
        monthly=[MonthTrend(utc_start=month, signups=signups.get(month, 0), saved_trips=saved.get(month, 0),
                            generated_itineraries=generated.get(month, 0)) for month in months],
        popular_destinations=[DestinationCount(name=name, saved_trips=count) for name, count in popular
                              if destination_label_safe(name)],
        ai=collect_ai(db, months, now, start),
    )
