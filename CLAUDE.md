# ea

Executive assistant. Set up and run per Jeff's handbook (`~/workspaces/handbook`); this file overrides it where they differ. Before changing the gate or project setup (`pyproject.toml`, `justfile`, hooks, CI), read its `python-standard.md`. The rules below are this project's own, or word-for-word copies of handbook rules an agent needs every session.

- Ticket start: a ticket is worked only once claimed. Claim it on GitHub before any work, with `gh issue edit <issue> --add-assignee jeffrichley`; under `/implement-spec`, the coordinator claims each ticket before its implementer starts. Already assigned to someone else? Stop and ask. Then branch off main (under `/implement-spec`, off the integration branch).
- Ticket done: verify before anything leaves the machine: `just check` green, every acceptance criterion checked against what was built, and the code-review skill run over the branch with its findings fixed or reported. Then push and open a PR for Jeff to review that closes the ticket with a Conventional Commits title (`fix: ...`), and wait for its checks with `gh pr checks <pr> --watch`; on "no checks reported", run it again. A job still queued after five minutes has a stuck runner: recreate it as the handbook's `infrastructure.md` says, then watch again. Checks red: fix, push, watch again. Checks green: stop and report the PR with its full URL, so Jeff can click straight to it. Merging is Jeff's, or an agent's on his chat instruction naming the PR. Under `/implement-spec`, a ticket ends pushed on its own branch and merged into the integration branch; the PR, the code-review skill and the checks run once, on the integration branch.
- Hand testing: when a spec's PR is ready, post what Jeff tests by hand as a checklist comment on the spec issue (each step: what to do, what he should see). In chat, give only its link.
- Renovate merges its own grouped non-major pull request once CI is green.
- Coding standards: `CODING_STANDARDS.md`, read when reviewing a diff. Test rules: `tests/CLAUDE.md`.

## Running it

Set up once with `just sync` and `just install-hooks`. `just check` is the gate: the Python steps, then `web-check` (the PWA's lint, format-check, tsc, vitest and build). The CLI always runs as `uv run ea <cmd>`; `uv run ea --help` lists the commands.

## Agent skills

### Issue tracker

GitHub Issues on `jeffrichley/ea`, via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five canonical roles under their default names. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the root, created lazily. See `docs/agents/domain.md`.

## Overrides of the handbook

- The PWA (`web/`) is React + TypeScript + Vite, not plain browser scripts: see `docs/adr/0002-react-pwa-over-plain-scripts.md`. Its tests follow the handbook's `testing.md` TypeScript and React section.
- Python ≥3.12, not ≥3.11.
- gitleaks scans on commit, on pre-push and in CI, beside the standard hooks.
- CI runs on GitHub-hosted runners (the repo is public): ubuntu on every PR, macOS too on the nightly run. Dependencies are kept current by the central Renovate run (`renovate.json`); Dependabot is off.
