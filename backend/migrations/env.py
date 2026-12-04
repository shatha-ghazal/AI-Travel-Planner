from alembic import context

from app.core.config import Settings
from app.db.session import create_database_engine
from app.models import ai_usage, audit, conversation, destination, system_event  # Register tables with the shared metadata.
from app.models.trip import Trip


def run_migrations() -> None:
    if context.is_offline_mode():
        context.configure(dialect_name="postgresql", target_metadata=Trip.metadata)
        with context.begin_transaction():
            context.run_migrations()
        return

    url = Settings().sqlalchemy_url()
    if url is None:
        raise RuntimeError("Set DATABASE_URL before running database migrations")
    engine = create_database_engine(url)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Trip.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
