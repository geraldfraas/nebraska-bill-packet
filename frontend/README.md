# Frontend plan

This folder will contain a small HTML/CSS/JavaScript interface served by the local Python application. No interface has been implemented in this scaffold.

## Planned modules

- `index.html`: accessible bill URL form and document checklist.
- `src/app.js`: application state and flow.
- `src/api.js`: local API calls, never direct Legislature fetches.
- `src/checklist.js`: selection, warnings, and document statuses.
- `src/pdf.js`: readable-PDF checks and merging with pdf-lib.
- `src/styles.css`: responsive presentation.

The interface must distinguish Ready, Not available, and Could not verify. It must disclose every omission before downloading a packet. A missing introduced bill blocks packet creation.

Merge the exact PDF bytes validated during the checklist step; do not refetch after confirmation. Preserve document order regardless of selection order.

Dependency delivery for pdf-lib will be decided during implementation; this scaffold does not add npm, a CDN script, or a frontend build requirement.
