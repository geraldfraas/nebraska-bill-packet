# Nebraska Bill Packet

A local Windows app that takes a Nebraska Legislature bill-page URL, shows which of four documents were found (introduced bill, statement of intent, committee statement, newest fiscal note), lets you choose the available ones, and downloads one merged PDF packet. It can also build a committee hearing packet: pick a hearing date and committee, and get one PDF with an agenda page followed by every listed bill's documents.

## To-do

Things still to do, in no particular order. Add new items as they come up.

- [ ] **Support legislative resolutions (LR) and constitutional amendments (LR...CA).** Today the app handles ordinary LB bills only. The hearing schedule reader collects only links labelled `LB<number>`, so an LR on a hearing agenda is listed as an item without documents, and the bill-number box is documented for LB numbers only. The Legislature's site uses the same bill-page address for LRs, and its search offers an LR prefix with an A or CA suffix. Still to settle before building: which of the four documents an LR or CA actually has (the one LR page checked lists an introduced copy and a statement of intent; fiscal notes and committee statements are unconfirmed), how their document links are named (a CA introduced copy sits under `FloorDocs/<legislature>/PDF/Intro/LR<number>CA.pdf`), and what the hearing page links for them.

## Windows quick start

1. Install Python 3.11 or newer from https://www.python.org/downloads/ . On the first installer screen tick **Add python.exe to PATH**.
2. Get the project folder. Either run `git clone https://github.com/geraldfraas/nebraska-bill-packet.git` and then `git checkout feature/local-app` (until the pull request is merged), or open the repository on GitHub, choose the branch, then **Code > Download ZIP**, and extract it.
3. Open the folder and double-click `start.bat`. The first run creates a private `.venv` folder and installs the dependencies (internet needed, a minute or two). Later runs start immediately.
4. Your browser opens at http://127.0.0.1:8000 (the window prints the exact address; it moves to the next free port if 8000 is busy).

No administrator rights, accounts, database or external hosting are used. Nothing is copied into PowerShell by hand.

### Using it

1. Paste a full bill-page URL, for example `https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=63160&docnum=LB966&leg=109`, and press **Check documents**.
2. Review the four rows. Each shows Ready, Not available or Could not verify, with a reason and a source link.
3. Tick the optional documents you want. The introduced bill is required. If anything is left out, read the list and tick the acknowledgment box.
4. Press **Download merged PDF**. The file is named like `LB966_109th-Legislature_packet.pdf`, with documents in the order introduced bill, statement of intent, committee statement, newest fiscal note.

### Committee hearing packets

The **Committee hearing packet** section below the bill form builds one PDF for a committee's hearing.

1. Choose a hearing date and press **Show hearings**. The page lists each committee hearing on that date with its room, time and bill count.
2. Press **Collect these bills** for one committee. The app fetches that hearing's bills one at a time, which can take several minutes for a large hearing. A progress timer is shown.
3. Review each bill. Tick or untick the bill itself and its optional documents. The introduced bill is required for any bill that is included. Bills that could not be collected are shown with the reason and cannot be selected. Appointments and other items that are not bills appear on the agenda page only.
4. If anything is left out, read the list and tick the acknowledgment box. A committee statement that does not exist yet is expected before a hearing and does not need acknowledgment. A missing or unverifiable fiscal note, an unticked document, or a bill left out does.
5. Press **Download hearing packet PDF**. The file is named like `Judiciary_2026-01-29_hearing-packet.pdf`. It starts with an agenda page (committee, date, room, time, every listed item with what is and is not included), then each included bill's documents in schedule order and the usual document order. The PDF bookmarks list each bill with its documents beneath it.

The agenda follows the order on the Legislature's schedule page, which may not be the order bills are heard.

### Stop and restart

Press Ctrl+C in the black window (answer Y if Windows asks to terminate the batch job) or close the window. To restart, double-click `start.bat` again. After updating the project files run `start.bat --reinstall` once so new dependencies are installed.

### If it will not start

The window explains the problem and waits for a key. Typical causes: Python is not installed or older than 3.11; the package install failed (check the internet connection); another copy is using the port (close it, or run `start.bat --port 8100`).

## Manual acceptance test

These steps have to be done by a person on Windows against the live site; they have not been run by the author of this change.

1. Double-click `start.bat` from a fresh folder. Confirm the browser opens and no PowerShell commands were needed.
2. Paste the LB966 bill-page URL and check. Confirm the heading reads "LB966 \u2014 109th Legislature", four rows appear, and each row has a status, a reason and, where known, a source link.
3. Press **Download merged PDF** with everything available selected (acknowledge if prompted). Open the PDF. Confirm the order (introduced bill first, newest fiscal note last), that the bookmarks pane lists the included documents, and that the fiscal note is the newest timestamp on https://nebraskalegislature.gov/bills/view_fiscal.php?DocumentID=63160 .
4. Repeat with the LB650 bill-page URL.
5. Untick an optional document and confirm the omission list and acknowledgment box appear and the button stays disabled until you tick the box.
6. Paste `https://example.com/` and confirm a readable error appears and nothing is requested from that site.
7. Check a bill, wait 15 minutes, then press Download. Confirm the message says the results expired.
8. Close the window and confirm http://127.0.0.1:8000 no longer responds.
9. In the hearing section, choose a date with hearings and press **Show hearings**. Compare the committees, rooms, times and bill counts with https://nebraskalegislature.gov/calendar/hearings.php for the same date.
10. Collect one small committee's bills. Confirm each bill lists its documents with the right statuses, and that appointments or resolutions show as agenda-only.
11. Download the hearing packet. Confirm the agenda page is first, the bills follow in the schedule's order, each bill's documents are in the usual order, and the bookmarks pane nests documents under each bill.
12. Untick a bill's fiscal note (or a whole bill) and confirm the omission list names it, the acknowledgment box appears, and the agenda page lists it under "Not included".
13. Choose a date with no hearings and confirm a readable message appears.

## Development

Python 3.11 or newer:

```text
python -m pip install -e ".[dev]"
python -m pytest -q
python -m ruff check backend tests run.py
node --test frontend/tests/checklist.test.js
node --test frontend/tests/hearing.test.js
python run.py --self-test
```

GitHub Actions runs these on Python 3.11, 3.12 and 3.13 on Ubuntu and Windows. Local results and CI results are different evidence; the live Legislature site is not contacted by any automated test.

## How it works

`run.py` binds a loopback-only socket and starts one FastAPI process that serves both the page and the API. `POST /api/inspect` validates the URL, runs the existing `DocumentFetcher` (URL allowlist, redirect validation, size/time limits, subprocess PDF validation), and keeps the validated bytes in memory under an unguessable identifier. `POST /api/results/{id}/packet` merges those exact bytes with pypdf in the fixed order. Nothing is fetched again at that step.

Limits (`backend/app/settings.py`): 15 minutes result lifetime, at most 3 retained results and 96 MiB retained bytes (oldest evicted first), 2 concurrent inspections, one merge at a time, 16 KiB request bodies.

The local API accepts only requests whose Host is `127.0.0.1:<port>` or `localhost:<port>`; POST/DELETE also need a same-origin Origin and `application/json`. No CORS headers are sent.

### Committee hearings

Three more endpoints support the hearing screen:

- `POST /api/hearings/schedule` takes `{"day": "YYYY-MM-DD"}`, reads the Legislature's fixed hearings page for that date (`/calendar/hearings.php?day=...`) and returns the committees with room, time and counts.
- `POST /api/hearings/collect` takes the date, the committee's position on the page and its name. It reads the schedule again and refuses with HTTP 409 if the committee is no longer at that position. It then retrieves each of the hearing's bills one at a time through the same `DocumentFetcher`, with a short pause between bills, and keeps the validated bytes in the same in-memory store.
- `POST /api/hearing-results/{id}/packet` takes `{"selected": {"<DocumentID>": ["introduced", ...]}, "acknowledge_partial": false}` and merges an agenda page plus the chosen documents from the retained bytes. Nothing is fetched again.

Hearing limits: at most 25 distinct bills per hearing, a 10-minute overall collection deadline, one collection at a time (a second request gets HTTP 429), the schedule page must be HTML of at most 2 MiB with no redirects, and the retained bytes for one hearing must fit the 96 MiB store limit. A bill page that does not match the schedule's bill number and DocumentID is not used. A bill listed twice is fetched once. One bill failing never stops the others; it is listed with its reason and counted as an omission.

### Merge location

The earlier architecture planned merging in the browser with pdf-lib. This version merges on the local server with pypdf because pdf-lib could not be vendored or verified here. See [Architecture](docs/architecture.md). The browser only checks that the returned file starts with `%PDF-` before saving it.

## Python retrieval API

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

`retrieve_bill` raises `RetrievalError` when the bill source cannot be verified; individual PDF and fiscal-source failures are recorded in the four fixed-order result rows. Invalid input URLs raise `UnsafeUrlError` before network access. `FetchLimits` in `backend/app/config.py` controls per-PDF/HTML bytes, total packet bytes, concurrency, redirects, page count, decoded PDF bytes, network timeouts and PDF validation time (defaults: 15 MiB per PDF, 2 MiB per HTML source, 40 MiB packet budget, two concurrent operations, three redirects, 30-second request deadline, 10 seconds validation).

## Failure semantics

Only HTTP 404/410 from an identity-bound PDF URL is Not available. Access denials, rate limits, server errors, network/time limits, malformed sources, unsafe redirects, size-limit failures and unreadable PDFs are Could not verify. Missing fixed-document links are probed at their exact supported paths only after successful bill discovery. Empty or undiscovered fiscal listings remain Could not verify; no fiscal timestamp is guessed. Redirects must preserve the exact PDF URL, including the fiscal-note timestamp. The newest fiscal note is the only fiscal PDF requested, and an older one is never substituted.

## Remaining limits

- PDF validation is structural/content-stream parsing, not visual rendering, font/image verification, or a malware scan. Encrypted or nonconforming PDFs may be rejected conservatively.
- The parser subprocess has a hard address-space cap on POSIX. Windows has byte/page/decoded-content limits and a killable validation deadline, but no OS-enforced memory cap. Merging runs in-process on already validated bytes.
- The merge happens on the server, not in the browser (see above); there is no browser-side PDF load check beyond the `%PDF-` header.
- The interface and `start.bat` were not executed in a browser or on Windows by the author; see the manual acceptance test. This includes the hearing section, which has automated route and rule tests but has not been used in a browser or against the live schedule page.
- The hearing schedule is read from the Legislature's hearings page by its current HTML structure. If that page changes shape, the app reports that the page could not be read rather than guessing. Only links that point at a plain bill page for the bill they are labelled as are collected; everything else is listed on the agenda as an item without documents.
- Hearing packets cover at most 25 bills and the retained-memory limit; a hearing larger than that is refused with a message, not truncated.
- The agenda lists items in the schedule's order, which may differ from the order the committee hears them.
- Limits are for one local user, not a multi-user server. No unattended or high-volume crawling is implemented or authorized. A hearing packet is a user-initiated, sequential, paced fetch of one committee's bills.
- Coverage is ordinary LB bills and supported paths, not every historical legislature, resolution or special session.

## Data handling

No database, accounts, external hosting, persistent document library or downloaded PDFs. Retained documents live only in process memory until they expire or the app is closed. Do not commit PDFs, generated packets, credentials or local environment files. See also [document rules](docs/document-rules.md) and the earlier [discovery milestone](docs/discovery.md).
