"""Search the real PostgreSQL test database through the isolated API client."""

from uuid import uuid4

import pytest

pytestmark = pytest.mark.anyio


@pytest.fixture
def term():
    # A single alphabetic token, unique even when the database contains seed data.
    return "caseflow" + uuid4().hex.translate(str.maketrans("0123456789", "ghijklmnop")) + "x"


async def search(client, query, **params):
    response = await client.get("/search", params={"q": query, **params})
    assert response.status_code == 200, response.text
    rows = response.json()
    assert isinstance(rows, list)
    return rows


async def test_matching_case_fields(api_client, case_factory, term):
    case = case_factory(opinion_text=f"The opinion discusses {term}.")
    row, = await search(api_client, term)
    assert row["case_id"] == case.id
    assert row["case_name"] == case.case_name
    assert row["decision_date"] == case.decision_date.isoformat()
    assert row["source_url"] == case.source_url
    assert row["rank"] > 0


async def test_no_matches(api_client, case_factory, term):
    case_factory()
    assert await search(api_client, term) == []


async def test_case_insensitive(api_client, case_factory, term):
    case = case_factory(opinion_text=term)
    row, = await search(api_client, term.upper())
    assert row["case_id"] == case.id


async def test_excludes_title_only_matches(api_client, case_factory, term):
    case_factory(case_name=term)
    expected = case_factory(opinion_text=term)
    rows = await search(api_client, term)
    assert [row["case_id"] for row in rows] == [expected.id]


async def test_all_terms_required(api_client, case_factory, term):
    case_factory(opinion_text=f"{term} jurisdiction")
    expected = case_factory(opinion_text=f"Evidence supports {term}.")
    row, = await search(api_client, f"{term} evidence")
    assert row["case_id"] == expected.id


async def test_snippet_highlights_match(api_client, case_factory, term):
    case_factory(opinion_text=f"The court considered {term} today.")
    row, = await search(api_client, term)
    assert f"<mark>{term}</mark>" in row["snippet"]


@pytest.fixture
def ranked_cases(case_factory, term):
    # Insert the least relevant case first to distinguish rank from insertion order.
    low = case_factory(opinion_text=term)
    mid = case_factory(opinion_text=f"{term} {term}")
    high = case_factory(opinion_text=f"{term} {term} {term}")
    return [high.id, mid.id, low.id]


async def test_relevance_order(api_client, ranked_cases, term):
    rows = await search(api_client, term)
    assert [r["case_id"] for r in rows] == ranked_cases
    assert rows[0]["rank"] > rows[1]["rank"] > rows[2]["rank"]


async def test_limit(api_client, ranked_cases, term):
    rows = await search(api_client, term, limit=2)
    assert [r["case_id"] for r in rows] == ranked_cases[:2]


async def test_offset(api_client, ranked_cases, term):
    rows = await search(api_client, term, limit=1, offset=1)
    assert [r["case_id"] for r in rows] == ranked_cases[1:2]


async def test_tied_ranks_across_pages(api_client, case_factory, term):
    cases = [
        case_factory(opinion_text=f"{term} document {i}")
        for i in range(6)
    ]
    rows = []
    for offset in (0, 2, 4):
        page = await search(api_client, term, limit=2, offset=offset)
        assert len(page) == 2
        rows.extend(page)
    assert len({r["rank"] for r in rows}) == 1
    assert [r["case_id"] for r in rows] == sorted(c.id for c in cases)


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({}, "q"),
        ({"q": "x"}, "q"),
        ({"q": "court", "limit": 0}, "limit"),
        ({"q": "court", "limit": 101}, "limit"),
        ({"q": "court", "offset": -1}, "offset"),
    ],
    ids=["missing-query", "short-query", "zero-limit", "large-limit", "negative-offset"],
)
async def test_invalid_parameters(api_client, params, field):
    response = await api_client.get("/search", params=params)
    assert response.status_code == 422
    assert any(
        error["loc"] == ["query", field]
        for error in response.json()["detail"]
    )
