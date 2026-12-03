# Agents run full out in v1: no approval gating and no fence, with blocking added later

In v1 every agent may use every `ea` verb it has a grant for, with no approval gating: the principal wants agents running full out and blocking added later. The daemon still runs every verb, tags each read, own, change or outbound, and logs every use, so gating can later be switched on per agent, verb or tier with standing rules matched on exact arguments. The only things refused are about ea itself: agents never change rules or grants, add or see secrets, or `forget`. Agents may still ask the principal on their own with `ea ask approval`. On the machine itself, agents run as Claude Code runs them, with full Bash and scripts, in `bypassPermissions` by default (a per-agent setting); ea writes no sandbox, deny lists or network allowlist of its own in v1. Decided in [Agent permissions: what each agent may do unattended](https://github.com/jeffrichley/ea/issues/40).

## Considered options

- **An ea-written fence per agent** (`dontAsk`, Bash sandbox with deny lists, absolute-path tool denies, network allowlist): an experiment showed it holds on macOS, but it adds set-up and failure modes the principal doesn't want for one person on their own machine. Deferred to [Optional agent fence](https://github.com/jeffrichley/ea/issues/41).
- **Hooks as the security boundary**: a regex hook is evaded by split strings, base64 or script files, and an unprotected hook script can be rewritten by the agent. Rejected; hooks stay for rules and lint.
- **Approval gating by default** (change and outbound actions wait for approval until a standing rule covers them): the principal doesn't want agents blocked in v1. Deferred to [Optional agent fence](https://github.com/jeffrichley/ea/issues/41).
- **Taint tracking** (outbound actions always need approval once a run has read outside text): nearly every run reads mail, so it would gate everything. Rejected.

## Consequences

- Anything an agent decides to do in the principal's name (send mail, accept invites, share files, `gh` writes including merge) happens without a check; the log and Home's Done list are how the principal sees it.

- An agent tricked by outside text could read files on the box and send them out with raw network calls; secrets stay safe because they never enter a session (ADR 0005).
