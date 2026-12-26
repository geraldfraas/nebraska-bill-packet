# Bill Packet

One PDF of a committee hearing's (or one bill's) introduced copy, statement of intent,
committee statement and newest fiscal note. Part of Cameron's Toolkit.

- `index.html`: the page, built by `python3 tools/build.py` from `src/`.
- `relay/worker.js`: Cloudflare Worker that reads a fixed list of addresses on
  nebraskalegislature.gov. Deployed by pasting it into the Cloudflare dashboard.
- `tests/e2e.cjs`: page and relay together, with the Legislature's site simulated.

## Hosting
- GitHub Pages from `main`, custom domain in `CNAME`; DNS record `packet`, DNS only.
- Relay: Cloudflare Worker with the custom domain `relay.cameronstoolkit.com`.

The earlier local Windows app is in this repository's history, before the web version.
