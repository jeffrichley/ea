# Agents never hold secrets; the daemon makes every credentialed call

ea keeps every secret in one encrypted vault per install, owned by the daemon, with its key in the OS keyring (a principal-only key file where there is none). Agents never see a secret's value: the daemon hands it only to the process that uses it (an `ea` verb it runs for the agent, or an integration process it launches), and deny rules block the vault, the key and environment dumps. Each secret is granted to named agents, with read and act access split into separate secrets where the provider allows it. Only the principal adds secrets, via the terminal, the PWA's Settings or a Connect button for OAuth. Decided in [Credentials: how agents hold and use secrets](https://github.com/jeffrichley/ea/issues/39).

## Considered options

- **OS keyring alone**: headless Linux/WSL often has no keyring running. Rejected.
- **KeePass per agent (agent_core)**: a master password at every start, and secrets leaked into env and stdout. Rejected.
- **Agents using vendor MCP servers or CLIs with their own tokens** (e.g. Google's official MCP, `gwscli`): the token sits where the agent can read it, OAuth can't run in headless sessions, outside text arrives unmarked, and vendor approvals collide with ea's. Not ruled out as daemon-side machinery behind `ea` verbs; that choice is Integrations'.

## Consequences

- Every integration that needs a secret goes through the daemon, so ea builds or wraps each one.
- Backups carry only the encrypted vault; restoring needs the recovery key shown once at set-up. Lose it and every secret is re-entered or reconnected.
- Every use is logged (agent, secret, verb, outcome), so a misbehaving agent shows up.
