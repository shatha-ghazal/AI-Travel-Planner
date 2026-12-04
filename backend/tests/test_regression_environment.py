import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.ai.fake import FakeProvider
from app.ai.service import configured_provider
from app.core.config import Settings
from regression_environment import external_socket, project_url, unsafe_postgres_destination

TEST_URL = "postgresql+psycopg://ai_travel_app:synthetic@127.0.0.1:55432/ai_travel_planner_test"


@pytest.mark.parametrize("url", [
    TEST_URL.replace("ai_travel_planner_test", "ai_travel_planner"),
    TEST_URL.replace("127.0.0.1", "example.invalid"),
    TEST_URL.replace(":55432/", ":5432/"),
    TEST_URL.replace("ai_travel_app:", "postgres:"),
    TEST_URL + "?options=-csearch_path%3Dpublic",
    "not a PostgreSQL URL",
])
def test_test_url_rejects_unsafe_targets(url):
    with pytest.raises(ValueError, match="project test PostgreSQL database"):
        project_url(url)


def test_socket_guard_covers_external_connect_and_dns():
    assert external_socket("socket.connect", (None, ("192.0.2.1", 443)))
    assert external_socket("socket.getaddrinfo", ("example.invalid", 443, 0, 0, 0))
    assert external_socket("socket.gethostbyname", ("example.invalid",))
    assert not external_socket("socket.connect", (None, ("127.0.0.1", 55432)))
    assert not external_socket("socket.connect", (None, ("::1", 55432, 0, 0)))


def test_native_postgres_guard_rejects_overrides():
    parameters = {"dbname": "ai_travel_planner_test", "host": "127.0.0.1", "port": 55432, "user": "ai_travel_app"}
    assert not unsafe_postgres_destination(parameters)
    assert unsafe_postgres_destination(parameters | {"dbname": "ai_travel_planner"})
    assert unsafe_postgres_destination(parameters | {"hostaddr": "192.0.2.1"})
    assert unsafe_postgres_destination(parameters | {"service": "other_database"})


def test_clean_migrated_schema_and_provider_key_are_isolated(postgres_url):
    settings = Settings()
    assert settings.ai_gemini_api_key is None
    assert not settings.ai_gemini_free_tier_confirmed
    assert not settings.attraction_lookups_enabled
    assert isinstance(configured_provider(settings), FakeProvider)
    engine = create_engine(make_url(postgres_url), hide_parameters=True)
    try:
        with engine.connect() as db:
            database, schema = db.execute(text("SELECT current_database(), current_schema()")).one()
            assert database == "ai_travel_planner_test"
            assert schema.startswith("travel_test_")
            assert db.scalar(text("SELECT version_num FROM alembic_version")) is not None
            for table in ("users", "trips", "assistant_conversations", "ai_usage_events", "admin_audit_events"):
                assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0
    finally:
        engine.dispose()
