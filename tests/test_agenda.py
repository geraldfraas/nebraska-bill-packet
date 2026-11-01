import io

from pypdf import PdfReader

from backend.app.agenda import AgendaItem, build_agenda_pdf, text_width, wrap
from backend.app.services.pdf_validation import validate_pdf


def text_of(data):
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


def build(items=None, **kwargs):
    items = items if items is not None else [
        AgendaItem("LB829 - Lonowski", "Change provisions relating to audit examinations"),
        AgendaItem("Appointment", "Cassels, Scott - Game and Parks", ("No documents included.",)),
    ]
    return build_agenda_pdf(
        kwargs.get("title", "Judiciary Committee"),
        kwargs.get("subtitle", ["Thursday, January 29, 2026", "Room 1525 - 1:30 PM"]),
        items,
        kwargs.get("footnote", "Order listed may not be the order heard."),
    )


def test_agenda_is_a_valid_pdf_that_passes_the_apps_own_validator():
    data = build()
    validate_pdf(data, 500, 32 * 1024 * 1024)
    assert data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")


def test_agenda_text_is_present_in_order():
    text = text_of(build())
    positions = [
        text.index(part)
        for part in (
            "Judiciary Committee",
            "Room 1525",
            "1. LB829 - Lonowski",
            "audit examinations",
            "2. Appointment",
            "No documents included.",
            "Order listed may not be the order heard.",
        )
    ]
    assert positions == sorted(positions)


def test_special_characters_cannot_break_the_pdf():
    items = [AgendaItem("LB1 (A) \\ test", "Caf\u00e9 \u2013 \u201cquoted\u201d \u4e2d")]
    data = build(items)
    validate_pdf(data, 500, 32 * 1024 * 1024)
    text = text_of(data)
    assert "LB1 (A) \\ test" in text and "Caf" in text


def test_long_agendas_paginate_and_stay_on_the_page():
    items = [AgendaItem(f"LB{n} - Senator", "word " * 80) for n in range(1, 41)]
    data = build(items)
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) > 1
    assert "40. LB40" in text_of(data)
    validate_pdf(data, 500, 32 * 1024 * 1024)


def test_wrap_respects_width_and_splits_unbreakable_words():
    lines = wrap("alpha beta gamma delta " * 10, 10.5, 200)
    assert len(lines) > 1 and all(text_width(line, 10.5) <= 200 for line in lines)
    long = wrap("x" * 300, 10.5, 200)
    assert len(long) > 1 and all(text_width(line, 10.5) <= 200 for line in long)
    assert "".join(long) == "x" * 300
    assert wrap("", 10, 100) == [""]


def test_empty_agenda_still_produces_a_readable_page():
    data = build([], title="Empty", subtitle=[], footnote="")
    validate_pdf(data, 500, 32 * 1024 * 1024)
    assert "Empty" in text_of(data)
