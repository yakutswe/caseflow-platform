"""Shared database fixtures for CaseFlow integration tests."""

import hashlib
import os
from collections.abc import AsyncGenerator, Callable, Generator
from datetime import date
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.models import Case, Court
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


@pytest.fixture
def case_factory(
    db_session: Session,
    court: Court,
) -> Callable[..., Case]:
    """Create independent case records."""

    def create_case(
        *,
        opinion_text: str | None = None,
        case_name: str = "Test Legal Case",
    ) -> Case:
        identifier = uuid4().hex

        opinion = (
            opinion_text
            if opinion_text is not None
            else f"Test opinion {identifier}."
        )

        content_hash = hashlib.sha256(
            " ".join(opinion.split()).encode("utf-8")
        ).hexdigest()

        record = Case(
            external_id=f"pytest-{identifier}",
            case_name=case_name,
            court_id=court.id,
            decision_date=date(2026, 1, 1),
            docket_number=f"TEST-{identifier}",
            opinion_text=opinion,
            source_url=f"https://example.com/{identifier}",
            content_hash=content_hash,
        )

        db_session.add(record)
        db_session.flush()

        return record

    return create_case


@pytest.fixture
def case_record(
    case_factory: Callable[..., Case],
) -> Case:
    """Provide an independent case."""

    return case_factory()


@pytest.fixture
async def api_client(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[AsyncClient, None]:
    """Use the isolated database session for API requests."""

    from app.db.deps import get_db
    from app.main import app

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    monkeypatch.setitem(
        app.dependency_overrides,
        get_db,
        override_get_db,
    )

    transport = ASGITransport(app=app)

    async with AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        yield client
