# Document rules

## Input and identity

Phase one accepts a full Nebraska Legislature bill-page URL. Example:

https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=63160&docnum=LB966&leg=109

For this example:

- Legislature: `109`.
- Bill identifier: `LB966`.
- Internal document identifier: `63160`.

The legislature path component is not a calendar year. DocumentID must be discovered or taken from the bill URL; it cannot be derived from the bill number. Validate the resolved page identity and discovered links rather than trusting query-string labels alone. Do not assume additional bill prefixes or special-session path variants work without tests.

## Fixed packet order

1. Introduced bill.
2. Statement of Intent (SOI).
3. Committee Statement.
4. Latest Fiscal Note.

Bill means introduced text, not Final Reading, engrossed text, or Slip Law. Amendments are excluded. SOI and Committee Statement are treated as single-version documents for this phase.

## URL schemas

Base: `https://nebraskalegislature.gov`

| Document | Path |
| --- | --- |
| Introduced bill | `/FloorDocs/{leg}/PDF/Intro/{docnum}.pdf` |
| Statement of Intent | `/FloorDocs/{leg}/PDF/SI/{docnum}.pdf` |
| Committee Statement | `/FloorDocs/{leg}/PDF/CS/{docnum}.pdf` |
| Fiscal-note listing | `/bills/view_fiscal.php?DocumentID={DocumentID}` |
| Fiscal-note PDF | `/FloorDocs/{leg}/PDF/FN/{docnum}_{YYYYMMDD-HHMMSS}.pdf` |

Read actual page links first. Relative links must be resolved against the page URL; repeated desktop/mobile links must be deduplicated. Expected fixed paths can be checked as controlled fallbacks when the listing is reliably parsed, not used to mask a failed page fetch.

## Fiscal-note selection

Source listing:

https://nebraskalegislature.gov/bills/view_fiscal.php?DocumentID=63160

LB966 examples observed during planning:

- `LB966_20260409-091211.pdf`.
- `LB966_20260213-132956.pdf`.

Filter to the exact legislature and bill, validate and parse filename timestamps, and select the greatest timestamp. In this example, the April 9 file is newer. Do not infer a time zone or rely on visual listing order. Never guess the timestamp or select the first unrelated PDF.

Latest example URL:

https://nebraskalegislature.gov/FloorDocs/109/PDF/FN/LB966_20260409-091211.pdf

## Availability contract

- **Ready:** successful retrieval and readable PDF validation. Content type and a `%PDF` signature are useful checks, but not a complete readable-PDF test.
- **Not available:** the expected document is absent from a successfully checked source and controlled fallback checks provide definitive absence where applicable.
- **Could not verify:** timeout, rate limit, access denial, server error, unexpected source shape, invalid PDF, or unresolved ambiguity. Never equate this status with absence.

Before download, display all four rows, statuses, source links when known, and specific omission reasons. Optional unavailable documents are skipped with explicit disclosure. Require acknowledgment when downloading a partial packet. If the introduced bill is missing or invalid, block packet creation. If the newest fiscal note fails retrieval or validation, flag that failure without silently using an older note.

Merge the exact validated bytes in fixed order. Do not commit retrieved PDFs or generated packets to this repository.

## Verification limits

These schemas were established using LB966 in the 109th Legislature. They are not a claim of compatibility with every historical legislature, resolution, or special session. Additional support requires fixtures and explicit tests.
