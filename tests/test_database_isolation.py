"""Integration tests for database transaction isolation."""

from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.models import Court


def test_database_identity(db_session: Session):
    database, user = db_session.execute(
        text("SELECT current_database(), current_user")
    ).one()

    assert database == "caseflow_test"
    assert user == "caseflow_test"


def test_session_commit_remains_isolated(
    db_session: Session,
    test_engine: Engine,
):
    identifier = uuid4().hex

    court = Court(
        name=f"Isolation Court {identifier}",
        abbreviation=f"T-{identifier}",
        jurisdiction="US",
        level="test",
    )

    db_session.add(court)
    db_session.commit()

    statement = select(Court.id).where(
        Court.abbreviation == f"T-{identifier}"
    )

    assert db_session.scalar(statement) is not None

    with test_engine.connect() as connection:
        assert connection.scalar(statement) is None


def test_session_rollback_removes_pending_changes(
    db_session: Session,
):
    identifier = uuid4().hex

    court = Court(
        name=f"Rollback Court {identifier}",
        abbreviation=f"R-{identifier}",
        jurisdiction="US",
        level="test",
    )

    db_session.add(court)
    db_session.flush()

    statement = select(Court.id).where(
        Court.abbreviation == f"R-{identifier}"
    )

    assert db_session.scalar(statement) is not None

    db_session.rollback()

    assert db_session.scalar(statement) is None