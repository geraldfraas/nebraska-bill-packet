# Test plan

No automated tests have been implemented in this scaffold. Running pytest now would report that no tests were collected; it is not a passing feature-test suite.

## Discovery and URL safety

- Accept only supported HTTPS Legislature bill-page URLs.
- Validate host, path, port, query parameters, and every redirect.
- Reject embedded credentials, unexpected hosts, unsupported paths, and mismatched bill identity.
- Resolve relative links and deduplicate desktop/mobile copies.
- Select introduced text, not Final Reading or Slip Law.
- Match exact legislature and bill when selecting fiscal notes.
- Sort valid fiscal-note filename timestamps; never assume listing order.
- Distinguish a successfully parsed empty listing from an unexpected or incomplete HTML response.

## Retrieval and availability

- Handle successful PDFs, definitive absence, timeouts, rate limits, and server failures separately.
- Reject HTML error pages masquerading as PDF downloads.
- Check readable PDF content rather than trusting only the extension or content type.
- Enforce response-size, time, request-concurrency, and memory limits.
- Do not fall back silently to an older fiscal note.

## Packet behavior

- Keep fixed order: introduced bill, SOI, committee statement, latest fiscal note.
- Block if the introduced bill is unavailable or unreadable.
- Clearly disclose optional omissions and require acknowledgment before download.
- Merge the same validated bytes shown as Ready.
- Keep unavailable items unselected and nonselectable.

Use small, explicitly identified synthetic HTML fixtures for edge cases and sanitized real HTML excerpts for source-shape tests. Routine tests must not contact the live Legislature website. Live integration tests, when added, must be opt-in.
