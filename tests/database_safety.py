"""Safety checks for the CaseFlow test database."""

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


class UnsafeTestDatabaseError(RuntimeError):
    """Raised when a database is unsafe for testing."""


def validate_test_database_url(value: str | None) -> URL:
    """Validate the dedicated local test database configuration."""

    if not value or not value.strip():
        raise UnsafeTestDatabaseError(
            "TEST_DATABASE_URL is required."
        )

    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise UnsafeTestDatabaseError(
            "Invalid test database URL."
        ) from None

    if url.drivername != "postgresql+psycopg":
        raise UnsafeTestDatabaseError(
            "Unexpected database driver."
        )

    if url.host != "127.0.0.1":
        raise UnsafeTestDatabaseError(
            "Unexpected database host."
        )

    if url.port != 5547:
        raise UnsafeTestDatabaseError(
            "Unexpected database port."
        )

    if url.database != "caseflow_test":
        raise UnsafeTestDatabaseError(
            "Unexpected database name."
        )

    if url.username != "caseflow_test":
        raise UnsafeTestDatabaseError(
            "Unexpected database user."
        )

    if url.query:
        raise UnsafeTestDatabaseError(
            "Database URL parameters are not permitted."
        )

    return url