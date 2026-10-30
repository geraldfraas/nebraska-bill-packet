# Architecture

## Phase-one deployment

Source control lives in a private GitHub repository. Initial execution is local on Windows. A single Python process will serve the frontend and the API from the same loopback origin. This design does not require an externally hosted service.

GitHub Pages is static hosting, not the runtime for the Python service. A later public deployment may use a hosted Python service; that is outside the initial milestone.

## Planned flow

1. User submits a full bill-page URL in the local browser interface.
2. Python validates and fetches the bill page.
3. The discovery service resolves and deduplicates source links.
4. Python fetches the fiscal-note listing and selects the newest matching filename timestamp.
5. Python retrieves PDFs with bounded resource usage.
6. The browser loads each PDF and presents its final validation status.
7. User reviews omissions and selects available optional documents.
8. The browser merges the validated bytes in the fixed order and downloads the packet.

Do not fetch documents again after the checklist is accepted. No older fiscal note may be substituted without explicit disclosure and a separate user decision; phase one simply reports a failure.

## Planned components

- `run.py`: local launcher, added when runnable.
- `backend/app/main.py`: FastAPI app and static frontend serving.
- `backend/app/routes.py`: inspection and constrained document retrieval.
- `backend/app/models.py`: bill identity, document type, and status data contracts.
- `backend/app/config.py`: limits and local runtime settings.
- `backend/app/services/legislature.py`: source-specific HTML parsing and fiscal-note selection.
- `backend/app/services/fetcher.py`: timeouts, size limits, controlled concurrency, and retrieval errors.
- `backend/app/services/security.py`: supported URL allowlist and redirect validation.
- `frontend/`: checklist, browser PDF validation, merging, and download.

The above modules are planned; this scaffold includes only the package initializers and documentation.

## Safety boundaries

- No arbitrary-URL proxy. Accept only supported Legislature hosts, HTTPS URLs, paths, and document identities.
- Validate redirect destinations before following them.
- Bind to `127.0.0.1` by default. Do not enable permissive CORS.
- Validate local request Host and Origin as appropriate to reduce cross-site abuse of the local service.
- Bound total response sizes, document count, request durations, concurrency, and temporary memory.
- Treat server errors, rate limits, timeouts, unexpected HTML, and corrupt PDFs as verification failures, not proof of absence.
- Do not retain PDFs, packets, or submitted bill URLs in a persistent database or document library.
- Check source-site automation guidance before enabling unattended or high-volume access; phase one is user-initiated, one bill at a time.

## Not included

Amendments, bill-number-only lookup, accounts, database storage, automated crawling, external hosting, and production multi-user security hardening are outside phase one.
