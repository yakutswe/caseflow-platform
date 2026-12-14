"""Shared database fixtures for CaseFlow integration tests."""

import os
from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.models import Court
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


@pytest.fixture
def court(db_session: Session) -> Court:
    """Create an independent court for each test."""

    identifier = uuid4().hex

    court_record = Court(
        name=f"Test Court {identifier}",
        abbreviation=f"TC-{identifier}",
        jurisdiction="US",
        level="test",
    )

    db_session.add(court_record)
    db_session.flush()

    return court_record