# Frontend

Plain HTML, CSS and JavaScript served by the local Python app. There is no npm, bundler, CDN or build step.

- `index.html`: URL form, progress indicator, document checklist, omission acknowledgment.
- `app.js`: page behavior. Talks only to the local `/api/` endpoints and never contacts the Legislature directly.
- `checklist.js`: pure selection and acknowledgment rules, also run under Node.
- `styles.css`: presentation.
- `tests/checklist.test.js`: Node tests for `checklist.js` (`node --test frontend/tests/checklist.test.js`).

The page shows Ready / Not available / Could not verify for each of the four documents, always requires the introduced bill, and requires acknowledgment before a partial packet is created. The server enforces the same rules again.

## Merge location

The architecture originally planned browser-side merging with pdf-lib. This milestone merges on the local server with pypdf, using the exact retained bytes, because pdf-lib could not be vendored or checksum-pinned here and could not be verified in a browser. The browser checks that the response starts with `%PDF-` before saving it. The change is described in `docs/architecture.md`.
