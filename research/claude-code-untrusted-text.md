# What Claude Code already does with untrusted outside text

Research for [#33](https://github.com/jeffrichley/ea/issues/33). Checked 2026-12-02 against docs on code.claude.com, Anthropic posts, and the claude-code CHANGELOG.

## Short answer

Claude Code ships **one content-side defense** (WebFetch summarizer) and otherwise relies on **environment-side controls** (permissions, sandbox, hooks, isolation). It documents **no wrapping or "untrusted" tagging of Bash output, file reads or MCP results**. Anthropic's own position: model-layer protection "will never be 100% effective", so environment controls (egress blocking, filesystem boundaries) are what holds. ea should not rebuild any of this; it should configure it and add only the reader/actor policy and the per-source ingestion rules.

## What ships, by source

| Source | What Claude Code does | Source |
|---|---|---|
| WebFetch | "For most pages, Claude doesn't see the full text. It asks a question about the page, and a separate model call reads the page and returns an answer." Docs list this under "Additional safeguards" for prompt injection. Not for all pages ("most"; exceptions not documented). Also: hostname-only preflight check against an Anthropic blocklist (on by default, `skipWebFetchPreflight` turns it off); cross-host redirects return the new URL, not content; binary responses saved to disk. | [tools-reference](https://code.claude.com/docs/en/tools-reference) (WebFetch tool behavior), [security](https://code.claude.com/docs/en/security), [data-usage](https://code.claude.com/docs/en/data-usage) |
| WebSearch | Returns titles and URLs only, does not fetch pages. Agent SDK secure-deployment doc says "Search results are summarized rather than passing raw content directly into the context". Backend not configurable; swapping in an MCP search server loses this. | [tools-reference](https://code.claude.com/docs/en/tools-reference), [secure-deployment](https://code.claude.com/docs/en/agent-sdk/secure-deployment) |
| MCP results | Only a warning: "Verify you trust each server... Servers that fetch external content can expose you to prompt injection risk." Docs "encourage either writing your own MCP servers or using MCP servers from providers that you trust"; Anthropic "does not security-audit or manage any MCP server". No documented content marking or scanning. Large results truncated/persisted (size control, not security). Project `.mcp.json` servers load **without a prompt** in `claude -p` and Agent SDK sessions; block with `disabledMcpjsonServers`, `--strict-mcp-config`, or limiting `settingSources`. | [mcp](https://code.claude.com/docs/en/mcp), [security](https://code.claude.com/docs/en/security) |
| Bash / CLI output | No content defense documented. Controls are on the *call*: permission prompts, "command injection detection" (asks before a command it can't analyze), fail-closed matching, network commands (`curl`, `wget`) prompt, optional OS sandbox with filesystem and network isolation. Deny rules match the command "as written", so they are not network enforcement; sandbox is. | [security](https://code.claude.com/docs/en/security), [sandboxing](https://code.claude.com/docs/en/sandboxing) |
| File reads | No content defense documented. Working-directory boundary is a permission prompt, not a sandbox. The secure-deployment doc's own example: a README with unusual instructions can steer the agent. | [security](https://code.claude.com/docs/en/security), [secure-deployment](https://code.claude.com/docs/en/agent-sdk/secure-deployment) |
| Subagent output | Changelog 2.1.210: "Hardened the Agent tool against indirect prompt injection via content a subagent read". Details not published. | [CHANGELOG](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md) |
| Artifact tool | Changelog 2.1.265: summary "treats the page as untrusted content and flags embedded instructions rather than relaying them". Shows Anthropic does ad hoc per-tool handling, not a general mechanism. | CHANGELOG |
| Model layer | RL training on injected web content plus classifiers scanning "all untrusted content that enters the model's context window" (described for the browser agent; not documented as a Claude Code feature). Residual attack rate about 1% in their browser eval ("still represents meaningful risk"). | [Anthropic, prompt injection defenses](https://www.anthropic.com/research/prompt-injection-defenses) |
| Auto mode | Separate classifier reviews actions (shell, web fetch/search, network). Anthropic reports it catches roughly 83% of overeager actions, lets through about 17% of risky ones; "one layer inside a sandbox, not a replacement". | [How we contain Claude](https://www.anthropic.com/engineering/how-we-contain-claude) |
| Approval prompts | Users approved about 93% of prompts, so prompts are a weak layer. | same |

## Agent SDK specifics (matters for ea's daemon)

- SDK/`-p` sessions start in `default` mode and **deny** any call needing approval unless an allow rule, hook or `canUseTool` approves it ([agent-sdk/permissions](https://code.claude.com/docs/en/agent-sdk/permissions)).
- Evaluation order: hooks, deny rules, ask rules, mode, allow rules, `canUseTool`. Deny rules apply "even in `bypassPermissions` mode and when a hook returned `allow`". A `PreToolUse` hook `deny` also applies in `bypassPermissions`. This is the documented basis for "non-negotiables go in hooks and deny rules".
- `allowedTools` does not restrict `bypassPermissions`; use `disallowedTools` (supports globs like `mcp__*`, `*`; `Bash` bare name removes the tool). `allowedTools` + `permissionMode: "dontAsk"` is the documented "locked-down agent" pattern.
- Allow rules with MCP globs only work after a literal `mcp__<server>__` prefix; bare `*` / `mcp__*` allow entries are ignored.
- Auto-approved calls skip `canUseTool`; to check them use a `PreToolUse` hook.
- Hooks: `PostToolUse` can rewrite a result before Claude sees it via `hookSpecificOutput.updatedToolOutput` (all tools; was MCP-only before, CHANGELOG), and add `additionalContext` (delivered as a system reminder). Matchers: `mcp__<server>__.*`; plugin-bundled servers are `mcp__plugin_<plugin>_<server>__<tool>`. Caveat from docs: the tool has already run, and telemetry captures the original output. Agent SDK callback hooks exist ([agent-sdk/hooks](https://code.claude.com/docs/en/agent-sdk/hooks); not read in full).
- MCP tools can set `_meta["anthropic/requiresUserInteraction"]` to force a callback/deny even with an allow rule (v2.1.199+). Org-level `ask` on connectors likewise.
- Isolation guidance: run the agent inside a sandbox/container/VM; proxy outside the boundary injects credentials; egress allowlist. "Within your proxy's allowlist, the agent can send data to any allowed domain." Sandbox proxy does not inspect TLS (domain fronting caveat). Doc cites Simon Willison's lethal trifecta as further reading.
- MCP "custom tools" pattern: the agent calls a tool, the authenticated request happens outside its boundary, so credentials never enter the agent ([secure-deployment](https://code.claude.com/docs/en/agent-sdk/secure-deployment)).

## What is left for ea

Claude Code gives mechanisms, not policy. Candidate additions, smallest first:

1. **Reader/actor split enforced by config, not prompt.** Reader agents (touch email bodies, web pages): `disallowedTools` for Bash, Write/Edit, all send/modify MCP tools, plus `dontAsk` and an explicit narrow `allowedTools`. Actor agents never receive raw outside text. Nothing in Claude Code does this for ea; it is the core of the lethal-trifecta break (private data + untrusted content + exfil channel: no agent gets all three).
2. **Egress control for readers.** Sandbox network isolation or a proxy allowlist; WebFetch deny/allow `domain:` rules do not bind Bash `curl` outside the sandbox.
3. **Own ingestion CLI/MCP for email.** Claude Code does not mark MCP or Bash output, so the CLI/MCP that returns an email body should itself: strip HTML/hidden text, cap size, return structured fields (sender, subject, text) rather than raw MIME, and wrap the body in a clearly delimited untrusted block. Wrapping is a hint to the model, not a guarantee (Anthropic says the same of model-layer defenses). Mirror WebFetch's design: have a separate, tool-less model pass produce a typed summary, and give the actor only that. Caveat: Anthropic notes treating a sub-agent's output as higher-trust "creates a new vector for prompt injection", so the summary is still untrusted data to the actor; the safety comes from the actor's limited tools, not the summary.
4. **`PostToolUse` hook on reader tools.** Option for redaction, size limits, injection-pattern flagging via `updatedToolOutput`, and logging the original (telemetry keeps the original, per docs). Treat as best-effort.
5. **`PreToolUse` deny hook for actor actions** triggered after a reader ran in the same thread (e.g. send/delete/forward needs a human confirm). Hooks and deny rules are the layer that holds in `bypassPermissions`.
6. **Lock MCP config in the daemon.** Because SDK sessions auto-load project `.mcp.json` servers without approval, use `--strict-mcp-config`/explicit `mcpServers` and a controlled `settingSources`.
7. **Do not swap in a third-party search MCP for readers without replacement handling**: it loses the built-in summarization (inference from docs, see below).
8. **Audit trail.** Anthropic's post says once data leaves via an authorized call "the log just shows a successful, authorized API call", so log content-in as well as calls.

Do not rebuild: WebFetch summarizer, domain preflight, permission engine, sandbox, auto-mode classifier, workspace trust.

## Could not verify / gaps

- **No documented wrapping of untrusted tool results** (e.g. delimiters or system-reminder framing) for Bash, Read, or MCP output. Claude Code's own system prompt is not published, so any internal "treat tool results as data" instruction is unverifiable. Absence in docs is not proof of absence in the product.
- Which WebFetch pages bypass the summarizer ("most pages"). Exact summarizer model and prompt not documented. I did not test whether the summarizer output can itself carry injected text (it can in principle; same model class reads attacker text).
- Whether the SDK's built-in WebSearch summarization claim (secure-deployment page) matches the tools-reference description "returns result titles and URLs", which says nothing about summarization. Treat the two as slightly inconsistent.
- Claude Code behavior of the "classifier scanning untrusted content" is documented for Anthropic's browser agent, not Claude Code. Do not assume Claude Code does this.
- Agent SDK hooks page, `sandboxing` page and `permissions` page were not read in full; behavior of `PostToolUse` rewrite inside the SDK specifically (callback form) unconfirmed, only the settings/command hook form.
- Changelog 2.1.210 and 2.1.207 ("spurious prompt-injection warnings triggered by benign system-generated conversation updates") imply Claude Code has some injection-warning behavior in the transcript, but the mechanism is undocumented. Unverified.
- Numbers (83%, 93%, 0.1%/5-6%) come from Anthropic posts as reported; I read them via a page summarizer, not the raw text.

## Sources

- https://code.claude.com/docs/en/security
- https://code.claude.com/docs/en/agent-sdk/secure-deployment
- https://code.claude.com/docs/en/agent-sdk/permissions
- https://code.claude.com/docs/en/tools-reference
- https://code.claude.com/docs/en/mcp
- https://code.claude.com/docs/en/hooks
- https://code.claude.com/docs/en/data-usage
- https://www.anthropic.com/research/prompt-injection-defenses
- https://www.anthropic.com/engineering/how-we-contain-claude
- https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md
