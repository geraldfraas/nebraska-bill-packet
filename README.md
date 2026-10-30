# Nebraska Bill Packet

A local-first project for assembling Nebraska Legislature bill documents into a single PDF packet.

## Implemented

- Document discovery, strict source URL policy, exact bill identity checks, and latest fiscal-note selection.
- Python source-page and PDF retrieval with manually validated redirects, network and total deadlines, streamed size limits, controlled concurrency, and a per-packet download budget.
- Readable-PDF checks in a killable subprocess: strict parsing, page/content-stream checks, encryption rejection, page and decoded-content limits.
- Explicit Ready / Not available / Could not verify results, retained validated bytes, and no automatic older-fiscal-note fallback.
- Offline automated tests. The API, launcher, browser checklist, and browser PDF merging are **not implemented**; this is not yet a runnable web app.

## Development

Python 3.11 or newer:

```text
python -m pip install -e ".[dev]"
python -m pytest -q
python -m ruff check backend tests
```

A GitHub Actions workflow checks Python 3.11/3.12 on Ubuntu and Windows. Local test results are distinct from CI results.

## Python retrieval

```python
import asyncio

from backend.app.services.fetcher import DocumentFetcher


async def inspect_bill():
    async with DocumentFetcher() as fetcher:
        packet = await fetcher.retrieve_bill(
            "https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=63160"
        )
    for document in packet.documents:
        print(document.kind.value, document.status.value, document.reason)
    return packet


packet = asyncio.run(inspect_bill())
```

This example initiates live requests; routine tests use mocked HTTP transports and PDFs generated in memory. `retrieve_bill` raises `RetrievalError` when the bill source cannot be verified; individual PDF and fiscal-source failures are recorded in the four fixed-order result rows. Invalid input URLs raise `UnsafeUrlError` before network access.

`FetchLimits` in `backend/app/config.py` controls per-PDF/HTML bytes, total packet bytes, concurrency, redirects, page count, decoded PDF bytes, network timeouts, and PDF validation time. Defaults are 15 MiB per PDF, 2 MiB per HTML source, a 40 MiB packet download budget, two concurrent network/validation operations, three redirects, a 30-second request deadline across redirects, and 10 seconds for validation. Store/merge `DocumentResult.data` without fetching again; only Ready results contain bytes. `introduced_ready` is a readiness signal for the future packet UI, not an implemented merge endpoint.

## Failure semantics

Only HTTP 404/410 from an identity-bound PDF URL is Not available. Access denials, rate limits, server errors, network/time limits, malformed sources, unsafe redirects, size-limit failures, and unreadable PDFs are Could not verify. Missing fixed-document links are probed at their exact supported paths only after successful bill discovery. Empty or undiscovered fiscal listings remain Could not verify until source-shape evidence can establish definitive absence; no fiscal timestamp is guessed.

Redirects must preserve the exact PDF URL, including fiscal-note timestamp. Bill-page redirects must preserve DocumentID and original bill/legislature constraints. Fiscal-listing redirects must preserve DocumentID. Automatic redirects, environment proxies, retries, and HTTP content compression are disabled deliberately. The newest selected fiscal note is the only fiscal PDF requested, even when it is missing, corrupt, or redirects to an older version.

## Remaining limits

- PDF validation is structural/content-stream parsing, not visual rendering, font/image verification, or a malware scan. Encrypted or nonconforming PDFs may be rejected conservatively.
- The parser subprocess has a hard address-space cap on POSIX. Windows has byte/page/decoded-content limits and a killable validation deadline, but no OS-enforced process-memory cap yet.
- Limits apply to a fetcher/one-bill operation, not a future multi-user server. No unattended or high-volume crawling is implemented or authorized by this milestone.
- Routine tests do not contact the live Legislature site. Live-site compatibility and Windows runtime behavior require separate validation; adding a CI matrix does not claim those checks have run.
- Existing discovery coverage is ordinary LB bills and supported paths, not every historical legislature, resolution, or special session.

## Design and data handling

See [Architecture](docs/architecture.md), [document rules](docs/document-rules.md), and the previous [discovery milestone](docs/discovery.md) for original scope and contracts. Their planned-component and old test-count statements describe earlier milestones; this README and executable tests describe current retrieval behavior.

GitHub stores source; Python runs locally (initial target: Windows). GitHub Pages alone is not the Python runtime. No database, accounts, external hosting, persistent document library, or downloaded PDFs are added. Do not commit PDFs, generated packets, credentials, or local environment files.
