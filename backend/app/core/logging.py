import logging
from enum import StrEnum

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.models.system_event import SystemEvent

logger = logging.getLogger(__name__)


class SystemCode(StrEnum):
    DATABASE_UNAVAILABLE = "database_unavailable"
    SERVICE_FAILURE = "service_failure"
    UNHANDLED_ERROR = "unhandled_error"


COMPONENT_PREFIXES = {
    "/api/v1/admin": "administration",
    "/api/v1/auth": "authentication",
    "/api/v1/ai": "ai",
    "/api/v1/assistant": "assistant",
    "/api/v1/trips": "trips",
    "/api/v1/profile": "profile",
    "/api/v1/dashboard": "dashboard",
    "/api/v1/destinations": "catalog",
    "/health": "health",
}
SYSTEM_COMPONENTS = (*COMPONENT_PREFIXES.values(), "application")


def record_system_event(
    factory: sessionmaker[Session] | None, route_template: str, status: int, code: SystemCode,
) -> None:
    if factory is None:
        return
    component = next((name for prefix, name in COMPONENT_PREFIXES.items()
                      if route_template == prefix or route_template.startswith(prefix + "/")), "application")
    try:
        with factory.begin() as db:
            db.add(SystemEvent(component=component, code=code.value, http_status=status))
    except SQLAlchemyError:
        # The reporting database may itself be unavailable.
        logger.warning("System event could not be stored code=%s component=%s", code.value, component)
