# Document discovery milestone

## Implemented

- Immutable bill identity and discovered-document records.
- HTTPS-only URL validation for the exact Nebraska Legislature host, supported paths,
  ordinary LB numbers, and unambiguous query parameters.
- DocumentID-only input URLs with optional legislature and bill hints.
- HTML link parsing, relative-link resolution, and desktop/mobile deduplication.
- Bill identity established from fixed-document links, checked against supplied hints.
- Fixed introduced / Statement of Intent / Committee Statement ordering.
- Fiscal-note listing DocumentID checks and exact bill/legislature filtering.
- Fiscal notes sorted by validated filename timestamps; malformed matching filenames
  raise an error instead of silently selecting an older note.

## Run the checks

From the repository root after installing development dependencies:

```text
python -m pip install -e ".[dev]"
python -m pytest -q
python -m ruff check backend tests
```

The offline suite contains 74 tests. Fixtures are explicitly reduced test pages,
not full snapshots; their LB966 document paths come from the supplied bill-page
HTML and the filenames documented in document-rules.md. Security and error cases
use deliberate test inputs, not claims about real bills. The supplied full LB966
HTML was also parsed successfully during implementation but is not committed.

## Important limits

Discovery does not download PDFs, make network requests, or establish availability.
A missing link or empty fiscal-note result is not a Ready / Not available decision.
The retrieval layer must check page shape, controlled fallback paths, HTTP results,
and readable PDFs before showing those statuses. URL policy must also be applied
 to each redirect before a network request, not just its initial address.

No support claim is made for resolutions, A bills, special-session paths, or all
historical page variants. DocumentID cannot be derived from the bill number, and
link evidence alone is not a trusted binding between a remote page and its ID;
the future fetcher must request and validate the correct page and redirect chain.

## Not implemented yet

Network retrieval, PDF validation, API, run.py, browser interface, and PDF merging.
The repository is not yet a runnable end-to-end application.
