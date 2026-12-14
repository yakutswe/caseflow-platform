"""Shared database fixtures for CaseFlow integration tests."""

import os
from collections.abc import Generator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from tests.database_safety import (
    UnsafeTestDatabaseError,
    validate_test_database_url,
)


@pytest.fixture(scope="session")
def test_engine() -> Generator[Engine, None, None]:
    """Create and verify the dedicated test database engine."""

    url = validate_test_database_url(
        os.getenv("TEST_DATABASE_URL")
    )

    for variable in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"):
        if os.getenv(variable):
            raise UnsafeTestDatabaseError(
                f"Unexpected connection override: {variable}"
            )

    engine = create_engine(
        url,
        poolclass=NullPool,
    )

    try:
        with engine.connect() as connection:
            database, user = connection.execute(
                text("SELECT current_database(), current_user")
            ).one()

            if (database, user) != (
                "caseflow_test",
                "caseflow_test",
            ):
                raise UnsafeTestDatabaseError(
                    "Unexpected test database identity."
                )

        yield engine

    finally:
        engine.dispose()


@pytest.fixture
def db_session(
    test_engine: Engine,
) -> Generator[Session, None, None]:
    """Provide an isolated database session for each test."""

    with test_engine.connect() as connection:
        transaction = connection.begin()

        try:
            with Session(
                bind=connection,
                autoflush=False,
                join_transaction_mode="create_savepoint",
            ) as session:
                yield session

        finally:
            if transaction.is_active:
                transaction.rollback()