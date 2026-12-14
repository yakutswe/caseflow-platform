"""Integration tests for case ingestion and deduplication."""

from datetime import date
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Case, Court
from ingestion.pipelines.case_pipeline import ingest_case


@pytest.fixture
def case_payload(court: Court) -> dict[str, Any]:
    """Create unique case data for each test."""

    identifier = uuid4().hex

    return {
        "external_id": f"pytest-{identifier}",
        "case_name": "Example Legal Case",
        "court_id": court.id,
        "decision_date": date(2026, 1, 1),
        "docket_number": f"TEST-{identifier}",
        "opinion_text": f"Original opinion {identifier}.",
        "source_url": f"https://example.com/{identifier}",
    }


def test_create_case(
    db_session: Session,
    case_payload: dict[str, Any],
) -> None:
    result = ingest_case(db_session, **case_payload)

    assert result["status"] == "created"

    db_session.expire_all()

    case = db_session.get(Case, result["case_id"])

    assert case is not None
    assert case.external_id == case_payload["external_id"]
    assert case.case_name == case_payload["case_name"]
    assert case.court_id == case_payload["court_id"]
    assert case.opinion_text == case_payload["opinion_text"]
    assert case.content_hash == result["content_hash"]


def test_duplicate_case_is_not_created_twice(
    db_session: Session,
    case_payload: dict[str, Any],
) -> None:
    first = ingest_case(db_session, **case_payload)
    duplicate = ingest_case(db_session, **case_payload)

    assert first["status"] == "created"
    assert duplicate["status"] == "duplicate"
    assert duplicate["reason"] == "unchanged"
    assert duplicate["case_id"] == first["case_id"]

    statement = select(Case.id).where(
        Case.external_id == case_payload["external_id"]
    )

    case_ids = db_session.scalars(statement).all()

    assert case_ids == [first["case_id"]]


def test_updated_case_preserves_identity(
    db_session: Session,
    case_payload: dict[str, Any],
) -> None:
    original = ingest_case(db_session, **case_payload)

    updated_payload = {
        **case_payload,
        "opinion_text": f"Updated opinion {uuid4().hex}.",
    }

    updated = ingest_case(db_session, **updated_payload)

    assert original["status"] == "created"
    assert updated["status"] == "updated"
    assert updated["case_id"] == original["case_id"]
    assert updated["content_hash"] != original["content_hash"]

    db_session.expire_all()

    case = db_session.get(Case, original["case_id"])

    assert case is not None
    assert case.opinion_text == updated_payload["opinion_text"]
    assert case.content_hash == updated["content_hash"]


def test_whitespace_changes_do_not_create_duplicates(
    db_session: Session,
    case_payload: dict[str, Any],
) -> None:
    original = ingest_case(db_session, **case_payload)

    modified_payload = {
        **case_payload,
        "opinion_text": (
            f"   {case_payload['opinion_text']}   \n"
        ),
    }

    result = ingest_case(db_session, **modified_payload)

    assert result["status"] == "duplicate"
    assert result["reason"] == "unchanged"
    assert result["case_id"] == original["case_id"]