# The daemon gates what is done in the principal's name; agents otherwise run unfenced

ea's permission system covers only actions done in the principal's name, all of which go through `ea` verbs the daemon runs: each verb is tagged read, own, change or outbound, and the daemon checks the calling agent's buckets (allowed, approval, never) and standing rules against the exact arguments before running it. On the machine itself, agents run as Claude Code runs them, with full Bash and scripts, in `bypassPermissions` by default (a per-agent setting); ea writes no sandbox, deny lists or network allowlist of its own in v1. Decided in [Agent permissions: what each agent may do unattended](https://github.com/jeffrichley/ea/issues/40).

## Considered options

- **An ea-written fence per agent** (`dontAsk`, Bash sandbox with deny lists, absolute-path tool denies, network allowlist): an experiment showed it holds on macOS, but it adds set-up and failure modes the principal doesn't want for one person on their own machine. Deferred to [Optional agent fence](https://github.com/jeffrichley/ea/issues/41).
- **Hooks as the security boundary**: a regex hook is evaded by split strings, base64 or script files, and an unprotected hook script can be rewritten by the agent. Rejected; hooks stay for rules and lint.
- **Taint tracking** (outbound actions always need approval once a run has read outside text): nearly every run reads mail, so it would gate everything. Rejected.

## Consequences

- An agent tricked by outside text could read files on the box and send them out with raw network calls; secrets stay safe because they never enter a session (ADR 0005).
- Narrow standing-rule scopes are the main limit on what an injected agent can do in the principal's name.
