import pytest

from postgres_fixture import migrated_schema
from regression_environment import offline_environment, resolve_test_url


def pytest_sessionstart(session):
    try:
        session.regression_environment = offline_environment(resolve_test_url())
        session.blocked_regression_access = session.regression_environment.__enter__()
    except ValueError as error:
        pytest.exit(str(error), returncode=pytest.ExitCode.USAGE_ERROR)


def pytest_sessionfinish(session, exitstatus):
    if not hasattr(session, "blocked_regression_access"):
        return
    session.regression_environment.__exit__(None, None, None)
    if session.blocked_regression_access:
        terminal = session.config.pluginmanager.get_plugin("terminalreporter")
        if terminal:
            terminal.write_line(f"Blocked unexpected database or network attempts: {len(session.blocked_regression_access)}")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture
def postgres_url():
    with migrated_schema() as url:
        yield url
