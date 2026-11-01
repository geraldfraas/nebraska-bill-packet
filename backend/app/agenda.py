"""A plain agenda cover for a hearing packet, drawn with core PDF fonts (no extra dependency)."""

import io
from dataclasses import dataclass, field

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

PAGE_WIDTH, PAGE_HEIGHT, MARGIN = 612, 792, 54
_NARROW = set("ijlI.,:;'!|")
_MEDIUM = set("ftr()-[] ")
_WIDE = set("mwMW")


@dataclass(frozen=True)
class AgendaItem:
    heading: str
    detail: str = ""
    notes: tuple[str, ...] = field(default_factory=tuple)


def text_width(text: str, size: float) -> float:
    """Conservative Helvetica width estimate in points."""
    total = 0.0
    for char in text:
        if char in _NARROW:
            total += 250
        elif char in _MEDIUM:
            total += 330
        elif char in _WIDE:
            total += 830
        elif char.isupper():
            total += 700
        else:
            total += 580
    return total * size / 1000


def wrap(text: str, size: float, width: float) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        while text_width(word, size) > width and len(word) > 1:
            cut = len(word) - 1
            while cut > 1 and text_width(word[:cut], size) > width:
                cut -= 1
            if current:
                lines.append(current)
                current = ""
            lines.append(word[:cut])
            word = word[cut:]
        candidate = f"{current} {word}".strip()
        if current and text_width(candidate, size) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines or [""]


def _pdf_string(text: str) -> bytes:
    encoded = text.encode("cp1252", "replace")
    return encoded.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _layout(title, subtitle, items, footnote):
    """Return pages, each a list of (x, y, font, size, text)."""
    width = PAGE_WIDTH - 2 * MARGIN
    pages: list[list[tuple[float, float, str, float, str]]] = [[]]
    y = PAGE_HEIGHT - MARGIN

    def put(text, font, size, indent=0.0, before=0.0):
        nonlocal y
        for line in wrap(text, size, width - indent):
            step = size * 1.3
            if y - before - step < MARGIN:
                pages.append([])
                y = PAGE_HEIGHT - MARGIN
                before = 0.0
            y -= before + step
            before = 0.0
            pages[-1].append((MARGIN + indent, y, font, size, line))

    put(title, "F2", 18)
    for line in subtitle:
        put(line, "F1", 11, before=2)
    for number, item in enumerate(items, start=1):
        put(f"{number}. {item.heading}", "F2", 11.5, before=12)
        if item.detail:
            put(item.detail, "F1", 10.5, indent=16, before=2)
        for note in item.notes:
            put(note, "F1", 9.5, indent=16, before=2)
    if footnote:
        put(footnote, "F1", 9, before=18)
    return pages


def build_agenda_pdf(
    title: str, subtitle: list[str], items: list[AgendaItem], footnote: str = ""
) -> bytes:
    writer = PdfWriter()
    fonts = DictionaryObject()
    for key, base in (("/F1", "/Helvetica"), ("/F2", "/Helvetica-Bold")):
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject(base),
                NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
            }
        )
        fonts[NameObject(key)] = writer._add_object(font)
    for lines in _layout(title, subtitle, items, footnote):
        page = writer.add_blank_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
        content = b""
        for x, y, font, size, text in lines:
            content += (
                f"BT /{font} {size} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm (".encode()
                + _pdf_string(text)
                + b") Tj ET\n"
            )
        stream = DecodedStreamObject()
        stream.set_data(content)
        page[NameObject("/Contents")] = writer._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
