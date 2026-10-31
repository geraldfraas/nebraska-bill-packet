# Architecture

## Phase-one deployment

Source control lives in a private GitHub repository. Execution is local on Windows. A single Python process serves the frontend and the API from the same loopback origin (`http://127.0.0.1:<port>`). No externally hosted service is required.

GitHub Pages is static hosting, not the runtime for the Python service. A later public deployment may use a hosted Python service; that is outside the initial milestone.

## Flow

1. User submits a full bill-page URL in the local browser interface (`POST /api/inspect`).
2. Python validates the URL and fetches the bill page.
3. The discovery service resolves and deduplicates source links.
4. Python fetches the fiscal-note listing and selects the newest matching filename timestamp.
5. Python retrieves PDFs with bounded resource usage and validates them in a killable subprocess.
6. Validated bytes are retained temporarily in bounded memory under an opaque result identifier. The browser receives only statuses, reasons and links.
7. User reviews omissions and selects available optional documents. The introduced bill is always required.
8. The browser asks for the packet (`POST /api/results/{id}/packet`). The server merges the retained bytes in the fixed order and returns the PDF, which the browser checks for a `%PDF-` header and saves.

Documents are not fetched again after the checklist is accepted. No older fiscal note is substituted without explicit disclosure and a separate user decision; phase one simply reports a failure.

## Deviation from the original plan: merge location

The original plan merged PDFs in the browser with pdf-lib and validated each PDF in the browser. This milestone merges on the server with pypdf (already a dependency) instead. Reasons: pdf-lib could not be vendored or checksum-pinned during implementation, there is no npm/CDN dependency policy yet, and the browser-side path could not be executed or tested. Consequences: merge code is covered by automated tests; there is no independent browser-side PDF load check beyond the `%PDF-` header test. Moving the merge back to the browser remains possible once a pdf-lib delivery method is chosen.

## Components

- `run.py`: launcher (loopback-only socket, port fallback, readable errors, browser open).
- `start.bat`: Windows wrapper that creates `.venv`, installs dependencies once and runs `run.py`.
- `backend/app/main.py`: FastAPI app and static frontend serving (fixed file list only).
- `backend/app/routes.py`: `/api/inspect`, `/api/results/{id}/packet`, `DELETE /api/results/{id}`.
- `backend/app/service.py`: inspection and packet workflow, active-job bound, friendly reasons.
- `backend/app/store.py`: bounded in-memory result store with expiry and eviction.
- `backend/app/packet.py`: selection rules, partial-packet acknowledgment, ordered merge, filename.
- `backend/app/guard.py`: Host/Origin checks and security headers; no CORS.
- `backend/app/settings.py`: local-service limits.
- `backend/app/models.py`, `config.py`, `services/*`: unchanged retrieval layer.
- `frontend/`: checklist page (plain HTML/CSS/JS).

## Safety boundaries

- No arbitrary-URL proxy. Only supported Legislature hosts, HTTPS URLs, paths and document identities are accepted. No endpoint accepts a file path or arbitrary URL for fetching.
- Redirect destinations are validated before they are followed.
- The service binds to `127.0.0.1`. CORS is never enabled. Requests need an allowed Host (`127.0.0.1:<port>` or `localhost:<port>`); unsafe methods also need a same-origin Origin and a JSON content type.
- Retained memory, result count, result lifetime, active inspections, request body size and merge concurrency are bounded (`backend/app/settings.py`).
- Server errors, rate limits, timeouts, unexpected HTML and corrupt PDFs are verification failures, not proof of absence.
- PDFs, packets and submitted bill URLs are never written to disk or a database.
- Check source-site automation guidance before enabling unattended or high-volume access; phase one is user-initiated, one bill at a time.

## Not included

Amendments, bill-number-only lookup, accounts, database storage, automated crawling, external hosting, and production multi-user security hardening are outside phase one.
