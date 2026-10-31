"""Shared offline helpers: in-memory PDFs and a fake Legislature site (no live requests)."""

import io
from types import SimpleNamespace

import httpx
import pytest
from pypdf import PdfReader, PdfWriter

from backend.app.services.fetcher import DocumentFetcher

ROOT = "https://nebraskalegislature.gov"
BILL_URL = ROOT + "/bills/view_bill.php?DocumentID=63160&docnum=LB966&leg=109"
NEWEST_FN = "LB966_20260409-091211.pdf"
OLDER_FN = "LB966_20260213-132956.pdf"
# One page width per document type makes merge order observable in output bytes.
WIDTHS = {"Intro": 101, "SI": 202, "CS": 303, "FN": 404, "OLD_FN": 999}


def make_pdf(widths) -> bytes:
    writer = PdfWriter()
    for width in widths:
        writer.add_blank_page(width=width, height=792)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def page_widths(data: bytes) -> list[int]:
    return [int(page.mediabox.width) for page in PdfReader(io.BytesIO(data)).pages]


class FakeSite:
    """Routes by URL path; records every request so tests can prove what was fetched."""

    def __init__(self, document_id="63160", bill="LB966", leg="109"):
        self.document_id, self.bill, self.leg = document_id, bill, leg
        self.requests: list[str] = []
        self.overrides: dict[str, httpx.Response] = {}
        base = f"/FloorDocs/{leg}/PDF"
        self.pdfs = {
            f"{base}/Intro/{bill}.pdf": make_pdf([WIDTHS["Intro"]]),
            f"{base}/SI/{bill}.pdf": make_pdf([WIDTHS["SI"]]),
            f"{base}/FN/{bill}_20260409-091211.pdf": make_pdf([WIDTHS["FN"]]),
            f"{base}/FN/{bill}_20260213-132956.pdf": make_pdf([WIDTHS["OLD_FN"]]),
        }
        self.links = [
            f"{base}/Intro/{bill}.pdf",
            f"{base}/SI/{bill}.pdf",
            f"/bills/view_fiscal.php?DocumentID={document_id}",
        ]

    @property
    def bill_url(self):
        return f"{ROOT}/bills/view_bill.php?DocumentID={self.document_id}"

    def path(self, folder, name=None):
        return f"/FloorDocs/{self.leg}/PDF/{folder}/{name or self.bill + '.pdf'}"

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        if request.url.path in self.overrides:
            return self.overrides[request.url.path]
        path = request.url.path
        if path == "/bills/view_bill.php":
            anchors = "".join(f'<a href="{href}">doc</a>' for href in self.links)
            html = f"<html><body>{anchors}</body></html>"
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if path == "/bills/view_fiscal.php":
            names = [n for n in self.pdfs if "/FN/" in n]
            html = "".join(f'<a href="{n}">fiscal</a>' for n in names)
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if path in self.pdfs:
            return httpx.Response(
                200, content=self.pdfs[path], headers={"content-type": "application/pdf"}
            )
        return httpx.Response(404, text="missing", headers={"content-type": "text/html"})

    def factory(self):
        return lambda: DocumentFetcher(transport=httpx.MockTransport(self.handler))

    def count(self, fragment: str) -> int:
        return sum(fragment in url for url in self.requests)


@pytest.fixture
def site():
    return FakeSite()


@pytest.fixture
def helpers():
    return SimpleNamespace(
        make_pdf=make_pdf,
        page_widths=page_widths,
        WIDTHS=WIDTHS,
        BILL_URL=BILL_URL,
        NEWEST_FN=NEWEST_FN,
        OLDER_FN=OLDER_FN,
        FakeSite=FakeSite,
    )
