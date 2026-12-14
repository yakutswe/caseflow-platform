"""Offline regression tests for PDF and HTML parsing."""

from pathlib import Path

import pytest
from pypdf.errors import PdfReadError

from ingestion.parsers.pdf_parser import extract_pdf_text
from ingestion.sources.html_legal_source import HtmlLegalSource


PDF = Path(__file__).parent / "fixtures" / "caseflow-opinion.pdf"

URL = "https://example.com/cases"


def test_pdf_keeps_page_order_and_skips_blank_page():
    text = extract_pdf_text(PDF.read_bytes())

    assert text.split() == ["Alpha", "Omega"]
    assert "\n\n" in text


def test_empty_pdf_rejected():
    with pytest.raises(PdfReadError):
        extract_pdf_text(b"")


def test_html_extracts_fields_and_skips_incomplete_cards(
    monkeypatch: pytest.MonkeyPatch,
):
    html = """
    <article class="case-card" data-case-id="missing">
        <h2 class="case-name">Incomplete</h2>
    </article>

    <article class="case-card" data-case-id="abc">
        <h2 class="case-name">Alpha <em>v.</em> Beta</h2>
        <time class="decision-date">2026-01-02</time>
        <span class="docket-number">A-10</span>
        <p class="opinion-text">The <strong>court</strong> ruled.</p>
        <a class="case-link" href="https://example.com/abc">
            Opinion
        </a>
    </article>
    """

    source = HtmlLegalSource(URL, court_id=42)

    monkeypatch.setattr(
        source,
        "_fetch_html",
        lambda: html,
    )

    assert source.fetch() == [
        {
            "external_id": "abc",
            "case_name": "Alpha v. Beta",
            "court_id": 42,
            "decision_date": "2026-01-02",
            "docket_number": "A-10",
            "opinion_text": "The court ruled.",
            "source_url": "https://example.com/abc",
        }
    ]


def test_html_optional_fields_and_url_fallback(
    monkeypatch: pytest.MonkeyPatch,
):
    html = """
    <div class="case-card" data-case-id="xyz">
        <h2 class="case-name">Example</h2>
        <p class="opinion-text">Opinion</p>
    </div>
    """

    source = HtmlLegalSource(URL)

    monkeypatch.setattr(
        source,
        "_fetch_html",
        lambda: html,
    )

    record, = source.fetch()

    assert record["decision_date"] is None
    assert record["docket_number"] is None
    assert record["source_url"] == URL


def test_html_rejects_unrecognized_layout(
    monkeypatch: pytest.MonkeyPatch,
):
    source = HtmlLegalSource(URL)

    monkeypatch.setattr(
        source,
        "_fetch_html",
        lambda: "<main>Changed layout</main>",
    )

    with pytest.raises(
        RuntimeError,
        match="zero legal records",
    ):
        source.fetch()
