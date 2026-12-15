"""Source ingestion pipeline with record-level failure recovery."""

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.models.ingestion_job import IngestionJob
from ingestion.pipelines.case_pipeline import ingest_case
from ingestion.sources.base import LegalSource


def parse_date(value: str | None) -> date | None:
    """Parse supported date formats."""

    if value is None:
        return None

    value = value.strip()

    for fmt in ("%Y-%m-%d", "%m/%d/%y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue

    raise ValueError(
        f"Unsupported date format: {value}"
    )


def ingest_source(
    db: Session,
    source: LegalSource,
    *,
    min_expected_records: int = 1,
) -> list[dict[str, Any]]:
    """Ingest source records while isolating record failures."""

    job = IngestionJob(
        source_name=source.__class__.__name__,
        status="running",
    )

    db.add(job)
    db.commit()
    db.refresh(job)

    results: list[dict[str, Any]] = []

    fetched_count = 0
    created_count = 0
    updated_count = 0
    duplicate_count = 0
    failed_count = 0

    try:
        raw_records = source.fetch()
        fetched_count = len(raw_records)

        if fetched_count < min_expected_records:
            job.fetched_count = fetched_count
            job.status = "suspicious"
            job.finished_at = datetime.now(UTC)

            db.commit()

            raise RuntimeError(
                f"Suspiciously low record count: "
                f"{fetched_count} < {min_expected_records}"
            )

        for record in raw_records:
            try:
                result = ingest_case(
                    db,
                    external_id=record["external_id"],
                    case_name=record["case_name"],
                    court_id=record["court_id"],
                    decision_date=parse_date(
                        record.get("decision_date")
                    ),
                    docket_number=record.get(
                        "docket_number"
                    ),
                    opinion_text=record["opinion_text"],
                    source_url=record["source_url"],
                )

            except (KeyError, ValueError, DataError, IntegrityError) as exc:
                db.rollback()

                failed_count += 1

                results.append(
                    {
                        "status": "failed",
                        "external_id": record.get(
                            "external_id"
                        ),
                        "error": (
                            "Database rejected record"
                            if isinstance(exc, (DataError, IntegrityError))
                            else str(exc)
                        ),
                    }
                )

                continue

            results.append(result)

            if result["status"] == "created":
                created_count += 1

            elif result["status"] == "updated":
                updated_count += 1

            elif result["status"] == "duplicate":
                duplicate_count += 1

        job.fetched_count = fetched_count
        job.created_count = created_count
        job.updated_count = updated_count
        job.duplicate_count = duplicate_count
        job.failed_count = failed_count

        job.status = (
            "completed"
            if failed_count == 0
            else "completed_with_errors"
        )

        job.finished_at = datetime.now(UTC)

        db.commit()

        return results

    except Exception:
        db.rollback()

        if job.status != "suspicious":
            job.status = "failed"
            job.fetched_count = fetched_count
            job.created_count = created_count
            job.updated_count = updated_count
            job.duplicate_count = duplicate_count
            job.failed_count = failed_count
            job.finished_at = datetime.now(UTC)

            db.commit()

        raise