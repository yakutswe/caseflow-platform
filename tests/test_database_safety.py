"""Regression tests for database configuration safety."""

import pytest

from tests.database_safety import (
    UnsafeTestDatabaseError,
    validate_test_database_url,
)


VALID_URL = (
    "postgresql+psycopg://"
    "caseflow_test@127.0.0.1:5547/caseflow_test"
)


def test_accepts_valid_test_database():
    url = validate_test_database_url(VALID_URL)

    assert url.database == "caseflow_test"
    assert url.username == "caseflow_test"
    assert url.host == "127.0.0.1"
    assert url.port == 5547


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "   ",
        "invalid-url",
        "sqlite:///temporary.db",
        VALID_URL.replace("5547", "5433"),
        VALID_URL.replace("5547", "5432"),
        VALID_URL.replace("127.0.0.1", "example.com"),
        VALID_URL.replace("/caseflow_test", "/caseflow"),
        VALID_URL.replace("caseflow_test@", "admin@"),
        VALID_URL + "?host=example.com",
        VALID_URL + "?port=5433",
    ],
)
def test_rejects_unsafe_database_configuration(value):
    with pytest.raises(UnsafeTestDatabaseError):
        validate_test_database_url(value)


def test_error_does_not_expose_password():
    unsafe_url = (
        "postgresql+psycopg://"
        "admin:example-secret@127.0.0.1:5433/caseflow"
    )

    with pytest.raises(UnsafeTestDatabaseError) as exc:
        validate_test_database_url(unsafe_url)

    assert "example-secret" not in str(exc.value)