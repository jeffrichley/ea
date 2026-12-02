# The PWA is React + TypeScript + Vite, not plain browser scripts

Jeff's handbook (`browser-scripts.md`) says a Python repo that serves its own pages keeps them as plain JavaScript with no build step, type-checked with `tsc --checkJs`. ea overrides that: the PWA in `web/` is React + TypeScript + Vite, built into static files that the daemon serves. The PWA is the principal's front door (chat, ledger, dashboard, graph view, voice later), and Jeff wants a full UI built his way, not a minimal one. Toolchain: npm with a committed lock, strict TypeScript, ESLint + Prettier, Vitest + Testing Library + MSW per the handbook's `testing.md`, and an API client generated from the daemon's OpenAPI schema with a drift check; `just check` chains a `web-check` after the Python steps. Decided in [Stack and language: what ea is built in](https://github.com/jeffrichley/ea/issues/15).

## Consequences

- Install and CI need Node to build the PWA (or ship a prebuilt bundle); that's for Distribution and updates to settle.
- When the repo is set up, ea gets a column in the handbook's "Where other repos differ" table, and its CLAUDE.md carries this override.
