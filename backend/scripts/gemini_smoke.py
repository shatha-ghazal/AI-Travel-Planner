"""Run the separately authorized single-request Gemini smoke test."""

import argparse
import sys

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.ai.contracts import AIRequest, Operation
from app.ai.errors import AIError
from app.ai.service import AIService
from app.core.config import Settings
from app.db.models import User
from app.db.session import create_database_engine

PROMPT = 'Return a JSON object with destination "Kyoto" for a fictional two-day trip.'
MAX_OUTPUT_TOKENS = 64
SMOKE_ACCOUNT = "gemini-smoke@example.com"


class SmokeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    destination: str


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-live-smoke", action="store_true", help="Confirm authorization for one live request.")
    args = parser.parse_args()
    if not args.approved_live_smoke:
        print("Separate authorization for one live smoke request is required.", file=sys.stderr)
        return 2
    try:
        settings = Settings()
    except ValidationError:
        print("Local settings are invalid.", file=sys.stderr)
        return 2
    url = settings.sqlalchemy_url()
    if settings.ai_provider != "gemini" or url is None or (
        url.host, url.port, url.username, url.database, dict(url.query)
    ) != ("127.0.0.1", 55432, "ai_travel_app", "ai_travel_planner", {}):
        print("Configure Gemini and the local AI Travel Planner database first.", file=sys.stderr)
        return 2
    engine = create_database_engine(url)
    sessions = sessionmaker(engine)
    try:
        service = AIService(settings.model_copy(update={"ai_max_output_tokens": MAX_OUTPUT_TOKENS}), sessions)
        with sessions() as db:
            account_id = db.scalar(select(User.id).where(User.email == SMOKE_ACCOUNT, User.is_active.is_(True)))
        if account_id is None:
            print("The dedicated synthetic smoke account is unavailable.", file=sys.stderr)
            return 2
        result = service.run(account_id, AIRequest(Operation.SMOKE, PROMPT, SmokeResponse))
        if result.content.destination != "Kyoto":
            print("Gemini returned a different synthetic destination.", file=sys.stderr)
            return 1
        print(f"Gemini smoke passed. Usage is {'available' if result.usage.known else 'unknown'}.")
        return 0
    except AIError as error:
        print(str(error), file=sys.stderr)
        return 1
    except SQLAlchemyError:
        print("The local smoke database is unavailable.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
