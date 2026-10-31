"""Bounded async retrieval layered on pure discovery; never substitute fiscal notes."""

import asyncio
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

from backend.app.config import FetchLimits
from backend.app.models import (
    PACKET_ORDER,
    BillDiscovery,
    BillIdentity,
    DocumentKind,
    DocumentLink,
)
from backend.app.services.legislature import DiscoveryError, parse_bill_page, parse_fiscal_page
from backend.app.services.security import (
    BASE_URL,
    UnsafeUrlError,
    resolve_link,
    validate_bill_url,
    validate_fiscal_url,
    validate_pdf_url,
)


class Availability(str, Enum):
    READY = "ready"
    NOT_AVAILABLE = "not_available"
    COULD_NOT_VERIFY = "could_not_verify"


class RetrievalError(Exception):
    def __init__(self, code: str, message: str, http_status: int | None = None):
        super().__init__(message)
        self.code = code
        self.http_status = http_status


class DocumentMissing(RetrievalError):
    """Only a PDF's HTTP 404/410, never a failed/empty source listing."""


@dataclass(frozen=True)
class DocumentResult:
    kind: DocumentKind
    url: str | None
    status: Availability
    code: str
    reason: str
    data: bytes | None = field(default=None, repr=False)
    final_url: str | None = None
    http_status: int | None = None


@dataclass(frozen=True)
class PacketRetrieval:
    bill: BillIdentity
    documents: tuple[DocumentResult, ...]

    @property
    def introduced_ready(self) -> bool:
        return self.documents[0].status == Availability.READY


@dataclass
class _Budget:
    remaining: int

    def consume(self, count: int):
        # No await: atomic within this fetcher's event loop, shared by a packet's tasks.
        if count > self.remaining:
            raise RetrievalError("packet_too_large", "Packet download byte budget exceeded")
        self.remaining -= count


_FOLDERS = {
    DocumentKind.INTRODUCED: "Intro",
    DocumentKind.STATEMENT_OF_INTENT: "SI",
    DocumentKind.COMMITTEE_STATEMENT: "CS",
}
_REDIRECTS = {301, 302, 303, 307, 308}


def _bound_pdf(link: DocumentLink, bill: BillIdentity) -> str:
    url = validate_pdf_url(link.url)
    prefix = f"/FloorDocs/{bill.legislature}/PDF/"
    folder = "FN" if link.kind == DocumentKind.FISCAL_NOTE else _FOLDERS[link.kind]
    name = f"{bill.bill_number}_" if folder == "FN" else f"{bill.bill_number}.pdf"
    path = urlsplit(url).path
    expected = prefix + folder + "/" + name
    if (folder == "FN" and not path.startswith(expected)) or (folder != "FN" and path != expected):
        raise UnsafeUrlError("PDF does not match the requested bill and document kind")
    if folder == "FN":
        # Reuse timestamp validation even for caller-supplied discovery records.
        listing = BASE_URL + "/bills/view_fiscal.php?DocumentID=" + bill.document_id
        parse_fiscal_page(f'<a href="{url}">Fiscal note</a>', listing, bill)
    return url


def _fiscal_note_link(url: str, bill: BillIdentity) -> DocumentLink | None:
    """A fiscal-note PDF for exactly this bill and legislature with a valid timestamp, else None."""
    try:
        canonical = validate_pdf_url(url)
    except UnsafeUrlError:
        return None
    if not urlsplit(canonical).path.startswith(
        f"/FloorDocs/{bill.legislature}/PDF/FN/{bill.bill_number}_"
    ):
        return None
    listing = BASE_URL + "/bills/view_fiscal.php?DocumentID=" + bill.document_id
    try:
        notes = parse_fiscal_page(f'<a href="{canonical}">Fiscal note</a>', listing, bill).notes
    except (DiscoveryError, UnsafeUrlError):
        return None
    return notes[0] if notes else None


def _safe_path(url: str) -> str:
    """Path only (never query or credentials), for error messages."""
    try:
        return urlsplit(url).path[:80] or "(empty)"
    except ValueError:
        return "(unparseable)"


def _check_fiscal_links(html: str, page_url: str, bill: BillIdentity) -> None:
    """Do not let discovery's ignored unsafe links mask a potentially newer note."""
    prefix = f"/FloorDocs/{bill.legislature}/PDF/FN/{bill.bill_number}_"
    for anchor in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        href = anchor["href"]
        # Reject ambiguous fiscal sources conservatively, rather than certify an
        # older candidate after ignoring a malformed or off-host matching link.
        if prefix in href or (f"{bill.bill_number}_" in href and "/FN/" in href):
            resolved = resolve_link(page_url, href)
            validate_pdf_url(resolved)


class DocumentFetcher:
    """Use as an async context manager; injected transports are for offline tests.

    The owned client disables automatic redirects and environment proxies. There
    are no retries: failures must remain visible, especially for the latest note.
    """

    def __init__(
        self,
        limits: FetchLimits | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.limits = limits or FetchLimits()
        self._slots = asyncio.Semaphore(self.limits.concurrency)
        self._client = httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(
                self.limits.read_timeout,
                connect=self.limits.connect_timeout,
            ),
            limits=httpx.Limits(
                max_connections=self.limits.concurrency,
                max_keepalive_connections=self.limits.concurrency,
            ),
            headers={
                "Accept-Encoding": "identity",
                "User-Agent": "nebraska-bill-packet/0.1 (user-initiated local retrieval)",
            },
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self._client.aclose()

    async def _read(
        self,
        url: str,
        validator: Callable[[str], str],
        *,
        pdf: bool,
        budget: _Budget | None = None,
        stop: Callable[[str], bool] | None = None,
    ) -> tuple[bytes, str]:
        try:
            current = validator(url)
            # Covers queueing, all redirect hops and streaming, not just idle socket time.
            async with asyncio.timeout(self.limits.request_timeout):
                async with self._slots:
                    seen = set()
                    for hop in range(self.limits.max_redirects + 1):
                        if current in seen:
                            raise RetrievalError("redirect_loop", "Redirect loop detected")
                        seen.add(current)
                        async with self._client.stream("GET", current) as response:
                            if response.status_code in _REDIRECTS:
                                locations = response.headers.get_list("location")
                                if len(locations) != 1 or not locations[0]:
                                    raise RetrievalError(
                                        "invalid_redirect", "Missing or ambiguous redirect Location"
                                    )
                                # Resolve AND validate before issuing any next request.
                                current = validator(resolve_link(current, locations[0]))
                                if stop is not None and stop(current):
                                    # A validated destination the caller handles itself;
                                    # it is deliberately not requested here.
                                    return b"", current
                                if hop == self.limits.max_redirects:
                                    raise RetrievalError("redirect_limit", "Too many redirects")
                                continue
                            status = response.status_code
                            if pdf and status in (404, 410):
                                raise DocumentMissing(
                                    "missing", f"Source returned HTTP {status}", status
                                )
                            if status != 200:
                                raise RetrievalError(
                                    "http_error", f"Source returned HTTP {status}", status
                                )
                            encoding = response.headers.get("content-encoding", "identity").lower()
                            if encoding != "identity":
                                raise RetrievalError(
                                    "content_encoding", "Compressed HTTP responses are unsupported"
                                )
                            media = response.headers.get("content-type", "").split(";", 1)[0]
                            media = media.strip().lower()
                            accepted = (
                                {"application/pdf", "application/octet-stream", ""}
                                if pdf
                                else {"text/html", "application/xhtml+xml"}
                            )
                            if media not in accepted:
                                raise RetrievalError(
                                    "content_type", "Unexpected response content type"
                                )
                            limit = self.limits.max_pdf_bytes if pdf else self.limits.max_html_bytes
                            length = response.headers.get("content-length")
                            if length is not None:
                                if (
                                    len(length) > 20
                                    or not length.isascii()
                                    or not length.isdecimal()
                                ):
                                    raise RetrievalError("content_length", "Invalid Content-Length")
                                if int(length) > limit:
                                    raise RetrievalError("too_large", "Response exceeds byte limit")
                            data = bytearray()
                            async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                                if len(data) + len(chunk) > limit:
                                    raise RetrievalError("too_large", "Response exceeds byte limit")
                                if budget is not None:
                                    budget.consume(len(chunk))
                                data.extend(chunk)
                            if length is not None and len(data) != int(length):
                                raise RetrievalError(
                                    "incomplete_response",
                                    "Body length does not match Content-Length",
                                )
                            return bytes(data), current
        except UnsafeUrlError as exc:
            raise RetrievalError("unsafe_url", str(exc)) from exc
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise RetrievalError("timeout", "Source request timed out") from exc
        except httpx.HTTPError as exc:
            raise RetrievalError("network_error", f"Network failure: {type(exc).__name__}") from exc
        raise RetrievalError("redirect_limit", "Too many redirects")

    async def _validate_pdf(self, data: bytes):
        # An actual killable process, not a thread that keeps parsing after timeout.
        script = Path(__file__).with_name("pdf_validation.py")
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            str(script),
            str(self.limits.max_pdf_pages),
            str(self.limits.max_pdf_decoded_bytes),
            str(self.limits.max_parser_memory_bytes),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(self.limits.validation_timeout):
                await process.communicate(data)
        except BaseException:
            if process.returncode is None:
                process.kill()
            await process.wait()
            raise
        if process.returncode != 0:
            raise RetrievalError("invalid_pdf", "PDF is unreadable, encrypted, or unsupported")

    async def fetch_pdf(
        self, link: DocumentLink, bill: BillIdentity, *, _budget: _Budget | None = None
    ) -> DocumentResult:
        try:
            requested = _bound_pdf(link, bill)

            def same_pdf(candidate: str) -> str:
                canonical = validate_pdf_url(candidate)
                # Includes exact FN timestamp: an older version is never an allowed redirect.
                if canonical != requested:
                    raise UnsafeUrlError(
                        "Redirect changes document identity or fiscal-note version"
                    )
                return canonical

            data, final_url = await self._read(requested, same_pdf, pdf=True, budget=_budget)
            async with self._slots:
                await self._validate_pdf(data)
            return DocumentResult(
                link.kind,
                requested,
                Availability.READY,
                "ready",
                "Readable PDF validated",
                data,
                final_url,
                200,
            )
        except DocumentMissing as exc:
            return self._failure(link.kind, link.url, exc, Availability.NOT_AVAILABLE)
        except (UnsafeUrlError, DiscoveryError) as exc:
            return self._failure(link.kind, link.url, RetrievalError("unsafe_url", str(exc)))
        except RetrievalError as exc:
            return self._failure(link.kind, link.url, exc)
        except TimeoutError:
            return self._failure(
                link.kind,
                link.url,
                RetrievalError("validation_timeout", "PDF validation timed out"),
            )
        except OSError as exc:
            return self._failure(
                link.kind,
                link.url,
                RetrievalError("validator_error", f"PDF validator failed: {type(exc).__name__}"),
            )

    @staticmethod
    def _failure(kind, url, error, status=Availability.COULD_NOT_VERIFY):
        return DocumentResult(
            kind, url, status, error.code, str(error), http_status=error.http_status
        )

    async def fetch_bill_page(self, url: str) -> BillDiscovery:
        request = validate_bill_url(url)

        def same_bill(candidate: str) -> str:
            target = validate_bill_url(candidate)
            if target.document_id != request.document_id or any(
                supplied is not None and redirected not in (None, supplied)
                for supplied, redirected in (
                    (request.legislature, target.legislature),
                    (request.bill_number, target.bill_number),
                )
            ):
                raise UnsafeUrlError("Bill redirect changes identity")
            return target.url

        data, final_url = await self._read(request.url, same_bill, pdf=False)
        try:
            discovery = parse_bill_page(data.decode("utf-8-sig"), final_url)
            # A redirect that drops hints must not discard their identity constraints.
            for supplied, actual in (
                (request.legislature, discovery.bill.legislature),
                (request.bill_number, discovery.bill.bill_number),
            ):
                if supplied is not None and supplied != actual:
                    raise DiscoveryError("Fetched bill does not match original URL hints")
            return discovery
        except (UnicodeError, ValueError) as exc:
            raise RetrievalError(
                "invalid_source", "Cannot verify fetched bill-page identity"
            ) from exc

    async def retrieve_bill(self, url: str) -> PacketRetrieval:
        """Retrieve four rows, fixed order; source fetch errors never mean absence.

        Bill-page failure raises RetrievalError. A fiscal-source failure affects only
        its row. Missing fixed links receive deterministic, identity-bound probes.
        """
        discovery = await self.fetch_bill_page(url)
        bill = discovery.bill
        links = {link.kind: link for link in discovery.documents}
        fiscal_failure = None
        fiscal_url = discovery.fiscal_listing_url
        if fiscal_url is None:
            fiscal_failure = RetrievalError(
                "unverified_source", "Fiscal-note listing not discovered"
            )
        else:
            try:

                def validator(candidate):
                    # A bill with a single fiscal note may send its listing straight to
                    # that note's PDF. Any other destination must be the same listing.
                    note = _fiscal_note_link(candidate, bill)
                    if note is not None:
                        return note.url
                    try:
                        return validate_fiscal_url(candidate, bill.document_id)
                    except UnsafeUrlError as exc:
                        raise UnsafeUrlError(
                            f"{exc} (redirect target: {_safe_path(candidate)})"
                        ) from exc

                html, final_url = await self._read(
                    fiscal_url,
                    validator,
                    pdf=False,
                    stop=lambda candidate: _fiscal_note_link(candidate, bill) is not None,
                )
                single = _fiscal_note_link(final_url, bill)
                if single is not None:
                    links[DocumentKind.FISCAL_NOTE] = single
                else:
                    text = html.decode("utf-8-sig")
                    _check_fiscal_links(text, final_url, bill)
                    fiscal = parse_fiscal_page(text, final_url, bill)
                    if fiscal.latest is None:
                        # Discovery does not yet certify empty-listing page shape.
                        raise RetrievalError(
                            "unverified_source", "Empty fiscal listing is not definitive absence"
                        )
                    links[DocumentKind.FISCAL_NOTE] = fiscal.latest
            except RetrievalError as exc:
                fiscal_failure = exc
            except (UnicodeError, ValueError) as exc:
                fiscal_failure = RetrievalError("invalid_source", str(exc))
        for kind, folder in _FOLDERS.items():
            if kind not in links:
                path = f"/FloorDocs/{bill.legislature}/PDF/{folder}/{bill.bill_number}.pdf"
                links[kind] = DocumentLink(kind, BASE_URL + path)
        budget = _Budget(self.limits.max_packet_bytes)
        selected = [links[kind] for kind in PACKET_ORDER if kind in links]
        results = await asyncio.gather(
            *(self.fetch_pdf(link, bill, _budget=budget) for link in selected)
        )
        by_kind = {result.kind: result for result in results}
        if fiscal_failure is not None:
            by_kind[DocumentKind.FISCAL_NOTE] = self._failure(
                DocumentKind.FISCAL_NOTE, fiscal_url, fiscal_failure
            )
        return PacketRetrieval(bill, tuple(by_kind[kind] for kind in PACKET_ORDER))
