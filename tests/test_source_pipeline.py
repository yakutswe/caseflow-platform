"""Integration tests for source ingestion and job tracking."""

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Case, Court, IngestionJob
from ingestion.pipelines.source_pipeline import ingest_source
from ingestion.sources.base import LegalSource


class StubSource(LegalSource):
    """Provide controlled records without external requests."""

    def __init__(self, records: list[dict[str, Any]]) -> None:
        self.records = records

    def fetch(self) -> list[dict[str, Any]]:
        return self.records


class FailingSource(LegalSource):
    """Simulate an unavailable external source."""

    def fetch(self) -> list[dict[str, Any]]:
        raise ConnectionError("Source unavailable")


@pytest.fixture
def source_record(court: Court) -> dict[str, Any]:
    """Create a valid and independent source record."""

    identifier = uuid4().hex

    return {
        "external_id": f"pytest-source-{identifier}",
        "case_name": "Source Pipeline Test Case",
        "court_id": court.id,
        "decision_date": "2026-01-01",
        "docket_number": f"TEST-{identifier}",
        "opinion_text": f"Legal opinion {identifier}.",
        "source_url": f"https://example.com/{identifier}",
    }


@pytest.fixture
def existing_job_ids(db_session: Session) -> set[int]:
    """Capture jobs that existed before the test."""

    return set(
        db_session.scalars(select(IngestionJob.id))
    )


def get_new_job(
    db_session: Session,
    existing_job_ids: set[int],
) -> IngestionJob:
    """Retrieve exactly one job created by the test."""

    db_session.expire_all()

    statement = select(IngestionJob).where(
        IngestionJob.id.not_in(existing_job_ids)
    )

    return db_session.scalars(statement).one()


def test_empty_source_is_suspicious(
    db_session: Session,
    existing_job_ids: set[int],
) -> None:
    source = StubSource([])

    with pytest.raises(
        RuntimeError,
        match="Suspiciously low record count",
    ):
        ingest_source(db_session, source)

    job = get_new_job(db_session, existing_job_ids)

    assert job.status == "suspicious"
    assert job.fetched_count == 0
    assert job.created_count == 0
    assert job.failed_count == 0
    assert job.finished_at is not None


def test_insufficient_records_are_suspicious(
    db_session: Session,
    source_record: dict[str, Any],
    existing_job_ids: set[int],
) -> None:
    source = StubSource([source_record])

    with pytest.raises(
        RuntimeError,
        match="Suspiciously low record count",
    ):
        ingest_source(
            db_session,
            source,
            min_expected_records=2,
        )

    job = get_new_job(db_session, existing_job_ids)

    assert job.status == "suspicious"
    assert job.fetched_count == 1
    assert job.created_count == 0
    assert job.finished_at is not None

    statement = select(Case.id).where(
        Case.external_id == source_record["external_id"]
    )

    assert db_session.scalar(statement) is None


def test_successful_source_ingestion(
    db_session: Session,
    source_record: dict[str, Any],
    existing_job_ids: set[int],
) -> None:
    source = StubSource([source_record])

    results = ingest_source(db_session, source)

    assert len(results) == 1
    assert results[0]["status"] == "created"

    job = get_new_job(db_session, existing_job_ids)

    assert job.status == "completed"
    assert job.source_name == "StubSource"
    assert job.fetched_count == 1
    assert job.created_count == 1
    assert job.updated_count == 0
    assert job.duplicate_count == 0
    assert job.failed_count == 0
    assert job.finished_at is not None


def test_duplicate_records_are_counted(
    db_session: Session,
    source_record: dict[str, Any],
    existing_job_ids: set[int],
) -> None:
    source = StubSource(
        [source_record, source_record.copy()]
    )

    results = ingest_source(db_session, source)

    assert [result["status"] for result in results] == [
        "created",
        "duplicate",
    ]

    job = get_new_job(db_session, existing_job_ids)

    assert job.status == "completed"
    assert job.fetched_count == 2
    assert job.created_count == 1
    assert job.duplicate_count == 1
    assert job.updated_count == 0
    assert job.failed_count == 0


def test_updated_records_are_counted(
    db_session: Session,
    source_record: dict[str, Any],
    existing_job_ids: set[int],
) -> None:
    updated_record = {
        **source_record,
        "opinion_text": f"Updated opinion {uuid4().hex}.",
    }

    source = StubSource([source_record, updated_record])

    results = ingest_source(db_session, source)

    assert [result["status"] for result in results] == [
        "created",
        "updated",
    ]

    assert results[0]["case_id"] == results[1]["case_id"]

    job = get_new_job(db_session, existing_job_ids)

    assert job.status == "completed"
    assert job.fetched_count == 2
    assert job.created_count == 1
    assert job.updated_count == 1
    assert job.duplicate_count == 0
    assert job.failed_count == 0


def test_invalid_date_is_recorded_as_failure(
    db_session: Session,
    source_record: dict[str, Any],
    existing_job_ids: set[int],
) -> None:
    invalid_record = {
        **source_record,
        "decision_date": "invalid-date",
    }

    results = ingest_source(
        db_session,
        StubSource([invalid_record]),
    )

    assert len(results) == 1
    assert results[0]["status"] == "failed"
    assert "Unsupported date format" in results[0]["error"]

    job = get_new_job(db_session, existing_job_ids)

    assert job.status == "completed_with_errors"
    assert job.fetched_count == 1
    assert job.failed_count == 1
    assert job.created_count == 0
    assert job.finished_at is not None


def test_invalid_record_does_not_block_valid_record(
    db_session: Session,
    source_record: dict[str, Any],
    existing_job_ids: set[int],
) -> None:
    invalid_record = {
        **source_record,
        "external_id": f"invalid-{uuid4().hex}",
        "decision_date": "invalid-date",
    }

    source = StubSource([invalid_record, source_record])

    results = ingest_source(db_session, source)

    assert [result["status"] for result in results] == [
        "failed",
        "created",
    ]

    job = get_new_job(db_session, existing_job_ids)

    assert job.status == "completed_with_errors"
    assert job.fetched_count == 2
    assert job.created_count == 1
    assert job.failed_count == 1

    statement = select(Case.id).where(
        Case.external_id == source_record["external_id"]
    )

    assert db_session.scalar(statement) is not None


def test_source_fetch_failure_marks_job_failed(
    db_session: Session,
    existing_job_ids: set[int],
) -> None:
    with pytest.raises(
        ConnectionError,
        match="Source unavailable",
    ):
        ingest_source(db_session, FailingSource())

    job = get_new_job(db_session, existing_job_ids)

    assert job.status == "failed"
    assert job.source_name == "FailingSource"
    assert job.created_count == 0
    assert job.finished_at is not None

def test_database_failure_does_not_block_next_record(
    db_session: Session,
    source_record: dict[str, Any],
    existing_job_ids: set[int],
) -> None:
    """A database write failure must not interrupt valid records."""

    identifier = uuid4().hex

    first_record = source_record.copy()
    invalid_record = {
        **source_record,
        "external_id": f"pytest-invalid-{identifier}",
        "case_name": "X" * 501,
        "opinion_text": f"Invalid opinion {identifier}.",
    }

    last_record = {
        **source_record,
        "external_id": f"pytest-last-{identifier}",
        "case_name": "Final Valid Case",
        "opinion_text": f"Final opinion {identifier}.",
    }

    source = StubSource(
        [first_record, invalid_record, last_record]
    )

    results = ingest_source(db_session, source)

    assert len(results) == 3

    assert [result["status"] for result in results] == [
        "created",
        "failed",
        "created",
    ]

    assert results[1]["external_id"] == invalid_record["external_id"]

    job = get_new_job(db_session, existing_job_ids)

    assert job.status == "completed_with_errors"
    assert job.fetched_count == 3
    assert job.created_count == 2
    assert job.failed_count == 1
    assert job.updated_count == 0
    assert job.duplicate_count == 0
    assert job.finished_at is not None

    statement = select(Case.external_id).where(
        Case.external_id.in_(
            [
                first_record["external_id"],
                invalid_record["external_id"],
                last_record["external_id"],
            ]
        )
    )

    stored_ids = set(db_session.scalars(statement))

    assert stored_ids == {
        first_record["external_id"],
        last_record["external_id"],
    }
