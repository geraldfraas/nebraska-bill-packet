# Nebraska Bill Packet

A local-first web app project for assembling Nebraska Legislature bill documents into a single PDF packet.

## Project status

**Initial repository scaffold only.** The scraper, browser interface, PDF validation, and merge/download features have not been implemented. This repository does not yet start a working application.

The next milestone is document discovery with automated tests, followed by the local API, availability checklist, and browser PDF merging.

## Approved phase-one scope

- Accept a full Nebraska Legislature bill-page URL.
- Retrieve source pages and PDFs through Python running on the user's computer.
- Show document availability before the user downloads a packet.
- Merge selected available documents in this fixed order: introduced bill, Statement of Intent, Committee Statement, latest Fiscal Note.
- Exclude amendments.
- Distinguish unavailable documents from retrieval or validation failures.
- Never silently substitute an older fiscal note when the newest fails.

GitHub stores the source code. Initial execution will be local on Windows; GitHub Pages alone is not the runtime for the Python component. No database, accounts, or external hosting are planned for phase one.

## Structure

```text
nebraska-bill-packet/
|-- README.md
|-- .gitignore
|-- pyproject.toml
|-- backend/
|   |-- __init__.py
|   `-- app/
|       |-- __init__.py
|       `-- services/
|           `-- __init__.py
|-- frontend/
|   `-- README.md
|-- tests/
|   `-- README.md
`-- docs/
    |-- architecture.md
    |-- document-rules.md
    `-- windows-setup.md
```

The planned `run.py` launcher and implementation modules will be added with the working application, not represented by nonfunctional stubs.

## Windows setup

See [Windows setup](docs/windows-setup.md). Python 3.11 or newer is the proposed baseline. Dependency installation prepares the development environment; it does not make the unimplemented app runnable.

## Design documents

- [Architecture](docs/architecture.md)
- [Document rules and source URLs](docs/document-rules.md)
- [Test plan](tests/README.md)
- [Frontend plan](frontend/README.md)

## Development sequence

1. Implement and test safe URL handling and HTML link discovery.
2. Implement bounded document retrieval and readable-PDF validation.
3. Add the local API and launcher.
4. Add the availability checklist, selection, and in-browser PDF merging.
5. Test the complete flow on Windows, including missing documents and failures.

## Data handling

Do not commit downloaded legislative PDFs, generated packets, credentials, or local environment files. The proposed app will use bounded temporary memory and will not retain a document library.
