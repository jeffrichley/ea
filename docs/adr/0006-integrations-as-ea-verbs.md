# Integrations are ea's own provider-neutral verbs, not vendor MCP servers or CLIs

Agents reach mail, calendars, files and GitHub only through `ea` verbs that the daemon runs: `ea mail`, `ea calendar` and `ea files` are provider-neutral nouns with providers plugged in behind them (Google's REST APIs via its Python client first, AgentMail for Pepper's own mailbox), and `ea github` runs `gh` for the agent with a per-agent subcommand allowlist. The daemon holds the tokens ([ADR 0005](0005-agents-never-hold-secrets.md)), returns metadata first and outside text stripped, capped and marked untrusted, and tags every verb read or act so acting verbs always pass the permission check. Decided in [Integrations: how agents reach mail, calendar, drive and GitHub](https://github.com/jeffrichley/ea/issues/38), from [Research: how Claude Code agents reach Google, a mailbox and GitHub](https://github.com/jeffrichley/ea/issues/36).

## Considered options

- **Google's official MCP servers** (GA Nov 2026): OAuth can't run in headless Claude Code sessions, sensitive actions wait on human approval prompts (saved 90 days), raw content reaches the model, billing from 2027-04-01. Rejected for agents; fine for a principal's own interactive use.
- **Google's `gwscli`** run by agents or the daemon: the agent could read its token file, raw JSON output, and interfaces "might change without backward compatibility". Rejected.
- **Bare `gh` with `GH_TOKEN`** in the agent's environment: the agent could print the token. Rejected.

## Consequences

- ea writes and maintains each provider adapter and covers less than the vendors' tools do; a new provider (e.g. for Doxie's principal) is an adapter behind the same verbs.
- Google set-up needs the principal's own Personal-audience OAuth client, so `ea connect google` must be a very clear guided wizard.
- New mail and calendar changes are found by polling (no push without webhooks in v1).

## Amendment: GitHub through `gh` directly, files renamed drive

Decided in [Optional features: how a principal turns features on and off](https://github.com/jeffrichley/ea/issues/48).

- **GitHub**: agents run `gh` directly, logged in on the box with a fine-grained PAT; there is no `ea github` wrapper in v1. With full Bash and no fence ([ADR 0008](0008-daemon-gates-actions-claude-code-runs-the-box.md)) the wrapper protected little. Accepted costs: the agent can read the token (`gh auth token`), so GitHub is an exception to [ADR 0005](0005-agents-never-hold-secrets.md); issue and PR text reaches the model unmarked; `gh` writes don't appear in ea's action log and can't be gated. `ea setup` and `ea doctor` check `gh auth status`. Marking GitHub text and a wrapper for gating are deferred to [Later security](https://github.com/jeffrichley/ea/issues/41).
- **`ea files` is renamed `ea drive`**, still provider-neutral, Google Drive first.
