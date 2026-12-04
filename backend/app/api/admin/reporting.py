from datetime import UTC, date, datetime, time
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import DateTime, Integer, Uuid, cast, literal, select, union_all

from app.ai.contracts import Operation, Outcome
from app.api.admin import ADMIN_PATH, Admin, PageLimit, PageOffset
from app.auth.dependencies import Database
from app.core.logging import SYSTEM_COMPONENTS, SystemCode
from app.models.ai_usage import AIUsageEvent
from app.models.audit import AdminAuditEvent
from app.models.system_event import SystemEvent
from app.services.analytics import AnalyticsReport, build_report

router = APIRouter(prefix=ADMIN_PATH, tags=["Administration"])
ActivityKind = Literal["audit", "system", "ai"]
AUDIT_CODES = ("account_activated", "account_deactivated", "destination_created", "destination_updated", "destination_deleted")
AI_FAILURES = tuple(outcome.value for outcome in Outcome if outcome not in (Outcome.SUCCESS, Outcome.RESERVED))
ACTIVITY_CODES = {*AUDIT_CODES, *(code.value for code in SystemCode), *AI_FAILURES}


class ActivityEvent(BaseModel):
    id: UUID
    occurred_at: datetime
    kind: ActivityKind
    code: str
    component: str
    actor_id: UUID | None
    target_id: UUID | None
    http_status: int | None


class ActivityPage(BaseModel):
    items: list[ActivityEvent]
    has_more: bool


@router.get("/analytics")
def analytics(db: Database, actor: Admin, months: Annotated[int, Query(ge=1, le=12)] = 6) -> AnalyticsReport:
    return build_report(db, months)


@router.get("/activity")
def activity(
    db: Database, actor: Admin, offset: PageOffset = 0, limit: PageLimit = 20,
    kind: ActivityKind | None = None, code: Annotated[str | None, Query(max_length=40)] = None,
    since: date | None = None, before: date | None = None,
) -> ActivityPage:
    if since is not None and before is not None and since >= before:
        raise HTTPException(422, "The start date must precede the end date")
    if code and code not in ACTIVITY_CODES:
        raise HTTPException(422, "Unknown activity code")

    null_id = cast(literal(None), Uuid)
    null_status = cast(literal(None), Integer)
    audit, system, ai = AdminAuditEvent, SystemEvent, AIUsageEvent
    sources = {
        "audit": select(audit.id, audit.created_at.label("occurred_at"), literal("audit").label("kind"),
                        audit.action.label("code"), literal("administration").label("component"),
                        audit.actor_id, audit.target_id, null_status.label("http_status"))
        .where(audit.action.in_(AUDIT_CODES)),
        "system": select(system.id, system.occurred_at, literal("system").label("kind"),
                         system.code, system.component, null_id.label("actor_id"), null_id.label("target_id"),
                         cast(system.http_status, Integer).label("http_status"))
        .where(system.code.in_(list(SystemCode)), system.component.in_(SYSTEM_COMPONENTS)),
        "ai": select(ai.id, cast(ai.requested_at, DateTime(timezone=True)).label("occurred_at"),
                     literal("ai").label("kind"), ai.outcome.label("code"), ai.operation.label("component"),
                     null_id.label("actor_id"), null_id.label("target_id"), null_status.label("http_status"))
        .where(ai.outcome.in_(AI_FAILURES), ai.operation.in_(list(Operation))),
    }
    events = (sources[kind] if kind else union_all(*sources.values())).subquery()
    query = select(events)
    if code:
        query = query.where(events.c.code == code)
    if since is not None:
        query = query.where(events.c.occurred_at >= datetime.combine(since, time.min, tzinfo=UTC))
    if before is not None:
        query = query.where(events.c.occurred_at < datetime.combine(before, time.min, tzinfo=UTC))
    rows = db.execute(query.order_by(events.c.occurred_at.desc(), events.c.kind, events.c.id)
                      .offset(offset).limit(limit + 1)).mappings().all()
    return ActivityPage(items=[ActivityEvent.model_validate(row) for row in rows[:limit]], has_more=len(rows) > limit)
