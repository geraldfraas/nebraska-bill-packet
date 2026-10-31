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

## Committee hearing flow

A second flow builds one packet for a committee's hearing. It reuses the single-bill retrieval, store and merge approach.

1. The user chooses a date (`POST /api/hearings/schedule`). Python builds the fixed URL `https://nebraskalegislature.gov/calendar/hearings.php?day=YYYY-MM-DD`, fetches it without following redirects (HTML only, at most 2 MiB) and parses each committee card into a hearing block: committee, room, time and items.
2. Each item is either a verified bill (its link is a plain bill page for the LB number it is labelled as, carrying the bill's DocumentID) or an "other" item such as an appointment. Other items are kept so they can be disclosed on the agenda, never silently dropped.
3. The user picks a committee (`POST /api/hearings/collect` with the date, the block position and the committee name). The schedule is fetched again and the position and name must still agree, otherwise the request fails with 409 so the user reloads the date.
4. The bills are retrieved sequentially with the existing `DocumentFetcher`, using the DocumentID and LB number from the schedule. A short pause separates bills. The retrieved bill must match the schedule's LB number and DocumentID or it is not used. A bill listed twice is fetched once. One failure never aborts the others.
5. The whole hearing is kept in the same bounded in-memory store under one opaque identifier. The browser receives statuses, reasons and links per bill, never document bytes.
6. The user reviews each bill and its documents. The planning rules (`plan_hearing`) are enforced again on the server: the introduced bill is required for any included bill, a ready document must be chosen explicitly to be left out, and any omission needs acknowledgment. A committee statement that is not available is expected before a hearing and is not an omission that needs acknowledgment.
7. `POST /api/hearing-results/{id}/packet` builds an agenda page with reportlab, then merges each included bill's chosen documents in schedule order and the fixed document order, with nested bookmarks. Only retained bytes are used; nothing is fetched again.

Hearing bounds: at most 25 distinct bills, a 10-minute collection deadline, one collection at a time, and the retained-bytes limit of the store. Hearing results count toward the same result-count and lifetime limits as single-bill results. A hearing result cannot be used with the single-bill packet route, and the reverse.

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
- `backend/app/schedule.py`: parses the Legislature's daily hearings page into committees and items.
- `backend/app/hearing.py`: schedule fetching, sequential hearing retrieval, hearing planning rules, agenda-plus-documents merge, filename.
- `backend/app/agenda.py`: renders the agenda page.
- `backend/app/hearing_service.py`: hearing workflow used by the routes (one collection at a time, store integration, error mapping).
- `backend/app/routes_hearing.py`: `/api/hearings/schedule`, `/api/hearings/collect`, `/api/hearing-results/{id}/packet`.
- `backend/app/guard.py`: Host/Origin checks and security headers; no CORS.
- `backend/app/settings.py`: local-service limits.
- `backend/app/models.py`, `config.py`, `services/*`: unchanged retrieval layer.
- `frontend/`: checklist page (plain HTML/CSS/JS). `hearing.js` and `hearing.css` hold the hearing screen; its selection rules are pure functions covered by `frontend/tests/hearing.test.js`.

## Safety boundaries

- No arbitrary-URL proxy. Only supported Legislature hosts, HTTPS URLs, paths and document identities are accepted. No endpoint accepts a file path or arbitrary URL for fetching. The hearing endpoints accept only a calendar date and a committee that is checked against a freshly fetched schedule; bill URLs are built by the server from the schedule's DocumentIDs.
- Redirect destinations are validated before they are followed. The schedule page is not allowed to redirect at all.
- The service binds to `127.0.0.1`. CORS is never enabled. Requests need an allowed Host (`127.0.0.1:<port>` or `localhost:<port>`); unsafe methods also need a same-origin Origin and a JSON content type.
- Retained memory, result count, result lifetime, active inspections, active hearing collections, request body size and merge concurrency are bounded (`backend/app/settings.py` and `backend/app/hearing.py`).
- Server errors, rate limits, timeouts, unexpected HTML and corrupt PDFs are verification failures, not proof of absence.
- PDFs, packets and submitted bill URLs are never written to disk or a database.
- Check source-site automation guidance before enabling unattended or high-volume access; fetching is user-initiated, either one bill at a time or one committee's hearing (at most 25 bills, fetched sequentially with a short pause).

## Not included

Amendments, bill-number-only lookup, accounts, database storage, automated crawling, external hosting, and production multi-user security hardening are outside phase one.
