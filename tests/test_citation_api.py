"""Integration tests for the case citations API."""

from collections.abc import Callable

import pytest
from httpx import AsyncClient
from sqlalchemy.orm import Session

from app.models import Case, Citation


@pytest.fixture
def citation_factory(
    db_session: Session,
) -> Callable[..., Citation]:
    """Create a citation for a specific case."""

    def create_citation(
        case: Case,
        *,
        page: int = 436,
    ) -> Citation:
        citation = Citation(
            citing_case_id=case.id,
            cited_case_name="Miranda v. Arizona",
            volume=384,
            reporter="U.S.",
            page=page,
            pin_cite=None,
            year=1966,
        )

        db_session.add(citation)
        db_session.flush()

        return citation

    return create_citation


@pytest.mark.anyio
async def test_returns_case_citations(
    api_client: AsyncClient,
    case_record: Case,
    citation_factory: Callable[..., Citation],
) -> None:
    citation = citation_factory(case_record)

    response = await api_client.get(
        f"/cases/{case_record.id}/citations"
    )

    assert response.status_code == 200

    assert response.json() == [
        {
            "id": citation.id,
            "citing_case_id": case_record.id,
            "cited_case_name": "Miranda v. Arizona",
            "volume": 384,
            "reporter": "U.S.",
            "page": 436,
            "pin_cite": None,
            "year": 1966,
        }
    ]


@pytest.mark.anyio
async def test_case_without_citations_returns_empty_list(
    api_client: AsyncClient,
    case_record: Case,
) -> None:
    response = await api_client.get(
        f"/cases/{case_record.id}/citations"
    )

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.anyio
async def test_missing_case_returns_404(
    api_client: AsyncClient,
    db_session: Session,
    case_record: Case,
) -> None:
    missing_id = case_record.id

    db_session.delete(case_record)
    db_session.flush()

    response = await api_client.get(
        f"/cases/{missing_id}/citations"
    )

    assert response.status_code == 404
    assert response.json() == {
        "detail": "Case not found"
    }


@pytest.mark.anyio
async def test_invalid_case_id_returns_422(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get(
        "/cases/invalid-id/citations"
    )

    assert response.status_code == 422

    errors = response.json()["detail"]

    assert any(
        error["loc"] == ["path", "case_id"]
        for error in errors
    )


@pytest.mark.anyio
async def test_excludes_citations_from_other_cases(
    api_client: AsyncClient,
    case_record: Case,
    case_factory: Callable[..., Case],
    citation_factory: Callable[..., Citation],
) -> None:
    other_case = case_factory(
        case_name="Another Legal Case"
    )

    expected = citation_factory(case_record)
    unrelated = citation_factory(other_case, page=999)

    response = await api_client.get(
        f"/cases/{case_record.id}/citations"
    )

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["id"] == expected.id
    assert data[0]["id"] != unrelated.id
    assert data[0]["citing_case_id"] == case_record.id


@pytest.mark.anyio
async def test_citations_are_ordered_by_id(
    api_client: AsyncClient,
    case_record: Case,
    citation_factory: Callable[..., Citation],
) -> None:
    first = citation_factory(case_record, page=900)
    second = citation_factory(case_record, page=200)
    third = citation_factory(case_record, page=100)

    response = await api_client.get(
        f"/cases/{case_record.id}/citations"
    )

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 3

    assert [item["id"] for item in data] == [
        first.id,
        second.id,
        third.id,
    ]

    assert [item["page"] for item in data] == [
        900,
        200,
        100,
    ]
