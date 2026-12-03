# How Claude Code agents reach Google, a mailbox and GitHub

Research for [#36](https://github.com/jeffrichley/ea/issues/36). Researched 2026-12-02 from first-party docs only. Context: v1 integrations are Google mail/calendar/drive, Pepper's own mailbox, GitHub ([#18](https://github.com/jeffrichley/ea/issues/18)); untrusted text must be marked before it reaches a model ([#33](https://github.com/jeffrichley/ea/issues/33)); sessions run on Claude Code via the Agent SDK on the principal's subscription ([#11](https://github.com/jeffrichley/ea/issues/11)).

## Short answer

- **Google (mail, calendar, drive):** Google now ships official, GA remote MCP servers (Nov 2026) plus an official CLI `gwscli`. Both are OAuth user-delegated. Three real options: (a) Google's MCP servers, (b) `gwscli`, (c) own thin `ea` verbs on the Google REST APIs. Only (c) lets ea strip/cap/delimit mail bodies before a model sees them (see #33); (a) and (b) return raw content.
- **Own mailbox:** no first-party "agent mailbox" from Google. Options: a second Google account (same stack as above), a Fastmail account (JMAP token, simplest auth), or AgentMail (API built for agent inboxes; thin docs).
- **GitHub:** `gh` CLI is the lowest-burden option (token via `GH_TOKEN`, fine-grained PAT scoped to chosen repos). GitHub's MCP server is the alternative and has a documented best-effort "lockdown" filter for untrusted public content.
- **Untrusted marking:** none of the official servers/CLIs marks content as untrusted in a way Claude Code honours. Google only recommends screening (Model Armor); GitHub offers lockdown mode. Marking has to be done by ea (own verbs, or PostToolUse hook per #33).

## Google

### Official Google Workspace MCP servers

- Gmail, Drive, Calendar each have their own remote server, Streamable HTTP, listed GA: `https://gmailmcp.googleapis.com/mcp/v1`, `https://drivemcp.googleapis.com/mcp/v1`, `https://calendarmcp.googleapis.com/mcp/v1`; a `/mcp/v1self` variant for hosts without form elicitation. [Configure the Google Workspace MCP servers](https://developers.google.com/workspace/guides/configure-mcp-servers)
- GA announced 2026-11-24, covers Gmail, Drive, Docs, Sheets, Slides, Calendar, Chat, Tasks. [Google Workspace blog](https://workspace.google.com/blog/product-announcements/built-for-trust-and-control-new-ai-agent-protections-and-developer-tools-in-google-workspace). Gmail doc says it may take up to 10 days to reach an account ([Gmail MCP docs, via search result](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server)).
- **Auth:** OAuth 2.0 user-delegated. The OAuth client must have "Use this client for an AI-powered agent" ticked, else requests fail with a generic `invalid token`. Google states "External AI agents must use dedicated OAuth client IDs." Scopes e.g. Gmail `gmail.readonly`/`compose`/`modify`, Drive `drive.readonly`/`drive.file`, Calendar `calendar.events` etc. (same configure page, blog).
- **Set-up:** a "Personal mode onboarding" in the Cloud console creates project, enables APIs and MCP services, creates a client without app verification. Multi-user path: enable `gmailmcp`/`drivemcp`/`calendarmcp` services + the APIs, consent screen, scopes, client. (configure page)
- **Sensitive actions** (send mail, modify shared events, update/trash files) require user approval via elicitation; saved approvals expire after 90 days and users can't view/revoke them; `/mcp/v1self` exposes only tools that work without form elicitation. (configure page). Implication: unattended sends may stall waiting for an approval a headless daemon can't give; unverified how `v1self` handles it.
- **Limits (Gmail MCP):** free "Standard Tier" 5,000 requests/project/day (each call 1, but `search_threads`/`list_drafts` count 10), 15,000 cost units/min/user, HTTP 429 beyond; failed calls still count. From 2027-04-01 usage is billed on the Scaled Tier, unenrolled projects fall back to Standard limits. [Gmail API and MCP server quotas](https://developers.google.com/workspace/gmail/api/guides/quotas)
- `search_threads` returns up to 5 messages per thread, page size default 20, max 50; `create_draft` returns only the draft ID, no attachments. [search_threads](https://developers.google.com/workspace/gmail/api/reference/mcp/tools_list/search_threads), [create_draft](https://developers.google.com/workspace/gmail/api/reference/mcp/tools_list/create_draft) (via search result excerpt, tool pages not opened).
- Google recommends screening for indirect prompt injection, e.g. Model Armor (configure page). No content marking is documented.

### Official CLI `gwscli`

- Official, `curl -fsSL https://dl.google.com/workspace-cli/install.sh | bash` to `~/.local/bin`. OAuth 2.0: `gwscli auth setup` (your own client) + `gwscli auth login`, or `--oauth_token`. Interactive login needs a browser that can reach `localhost` on the same machine; automated jobs should pass a token. No support tier or SLA stated; doesn't auto-update; interfaces "might change without backward compatibility." The community `gws` (googleworkspace/cli) is "a separate, community-maintained project" whose users should migrate. [Use the Google Workspace CLI](https://developers.google.com/workspace/guides/workspace-cli)
- Community `gws` README: "not an officially supported Google product"; encrypted creds in OS keyring, `GOOGLE_WORKSPACE_CLI_CREDENTIALS_FILE` for headless; "expect breaking changes." [googleworkspace/cli](https://github.com/googleworkspace/cli)
- Fits ea if agents call it via Bash, but output is raw API JSON (untrusted text unmarked). Token refresh behaviour of `gwscli` is not documented on the page read.

### Direct Google REST APIs behind `ea` verbs

- Same OAuth scopes. Gmail API quotas: 6,000 units/min/user, 1.2M/min/project; `messages.list` 5, `messages.get` 20 (60 for full/raw), `messages.send` 100 units; 403 `User rate limit exceeded`, retry with backoff. [Gmail API usage limits](https://developers.google.com/workspace/gmail/api/reference/quota)
- Costs ea code, but the verb is where ea can fetch metadata-only, cap size, strip HTML, wrap body in delimiters, and apply the reader/actor split from #33. It also avoids MCP approval-elicitation stalls and the 2027 billing change (REST API has its own quota; billing terms for REST not checked).

### Auth, refresh and the headless daemon (applies to all Google options)

- Refresh tokens: a project in **Testing** status gets 7-day refresh tokens; also expire if unused 6 months; on password change if Gmail scopes; max 100 per account per client (oldest silently invalidated). [OAuth 2.0 overview](https://developers.google.com/identity/protocols/oauth2#expiration)
- Gmail scopes: `gmail.readonly`, `gmail.modify`, `gmail.compose`, `gmail.metadata` are **Restricted**; `gmail.send` is Sensitive. [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)
- OAuth audience types: **External/Testing**: up to 100 test users, warning screen, 7-day expiry. **In production** unverified: warning screen, 100-new-user cap. **Internal**: only with a Cloud Organization, members only. **Personal**: limited to the creating account, "skips verification, the user cap, and the 7-day test-token expiry"; chosen once at setup. [OAuth app audience](https://support.google.com/cloud/answer/15549945). This is the best fit for one principal per install: no 7-day expiry, no verification. Not verified: that the Workspace MCP "Personal mode onboarding" uses this type.
- Set-up burden for a non-developer (Doxie's principal, macOS): Cloud project + consent + client creation is the main hurdle. Personal mode onboarding (MCP route) is the only documented shortcut; ea could wrap it in `ea doctor`/a guided wizard. One consent click per Google account, then a long-lived refresh token the daemon stores.

### Via Claude Code

- Remote servers can be added with `claude mcp add --transport http`; OAuth tokens "stored securely and refreshed automatically"; **OAuth can't run in `-p`/SDK sessions**, sign in first with `claude mcp login <name>`; unauthenticated servers show `needs-auth`. [Claude Code MCP docs](https://code.claude.com/docs/en/mcp)
- `--client-id`, `--client-secret`, `--callback-port` allow pre-registered OAuth clients (needed because Google requires your own client with the agent flag). `headersHelper` runs a command at each connection to supply fresh headers (no caching by Claude Code), so ea could mint Google access tokens itself and hand them over. (same page)
- **claude.ai connectors** (including Gmail, Calendar, Drive tiles) load only when auth is a claude.ai subscription login; not when `ANTHROPIC_API_KEY`, `apiKeyHelper`, third-party providers, or a `claude setup-token` `CLAUDE_CODE_OAUTH_TOKEN` is the credential. Anthropic-hosted Gmail/Calendar/M365 connectors don't support local OAuth; connect them at claude.ai. (same page) Consequence: if ea's daemon authenticates with a setup-token (plausible for headless), the connectors vanish; and connector auth is the principal's claude.ai account, outside ea's control.
- Project `.mcp.json` servers load without a prompt in `-p`/SDK; `--strict-mcp-config`, `disabledMcpjsonServers`, `settingSources` constrain that. MCP results over 50,000 chars are saved to a file; `MAX_MCP_OUTPUT_TOKENS` adjustable. (same page)

## Agent's own mailbox

- **Second Google account:** inherits everything above; one more consent flow. Google's blog says agents are identified by dedicated OAuth client IDs; it says nothing about agent-owned accounts. App passwords exist but need 2-Step Verification and may be unavailable on organization accounts. [App passwords](https://support.google.com/accounts/answer/185833). IMAP/SMTP policy for Gmail not verified (page fetch redirected).
- **Fastmail:** JMAP API tokens ("for testing purposes, or building an app for just yourself"), app passwords for IMAP/SMTP/CalDAV, OAuth for distributed apps; JMAP scopes `jmap:core`, `mail`, `submission`. No general rate limits documented on the page; push not covered there. [Fastmail developer docs](https://www.fastmail.com/dev/). Simplest auth model: a static bearer token, no refresh. Paid account.
- **AgentMail:** "an email provider built for AI agents"; each agent gets its own inbox; free tier 3 inboxes, 100 emails/day. Docs page read does not cover MCP, auth, webhooks. [AgentMail docs](https://docs.agentmail.to/welcome). Third-party dependency holding the agent's mail.
- In all cases inbound mail is attacker-controlled text, so reading must go through an ea verb or hook that marks/caps it (#33).

## GitHub

- **`gh` CLI:** `gh auth login` (browser/device flow) or token from env; docs: env var "is most suitable for headless use"; recommends `GH_TOKEN` for fine-grained PATs; token stored in the system credential store with plaintext-file fallback. [gh auth login](https://cli.github.com/manual/gh_auth_login)
- **Fine-grained PAT:** limitable to specific repos, per-permission, can expire (org may cap lifetime); max 50 per account; not usable across multiple orgs at once; only classic tokens have write access to public repos you don't own; unused tokens deleted after a year. [Managing PATs](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)
- **GitHub MCP server:** remote `https://api.githubcopilot.com/mcp/` or local Docker/stdio; OAuth (local, token kept in memory) or PAT; `--toolsets`, `--read-only`. **Lockdown mode** ("`--lockdown-mode`", header `X-MCP-Lockdown: true`) only surfaces public-repo content from users with push access; docs call it "best-effort" and "not an authorization boundary." [github-mcp-server](https://github.com/github/github-mcp-server), [server configuration](https://github.com/github/github-mcp-server/blob/main/docs/server-configuration.md)
- **Rate limits:** PAT/user-on-behalf 5,000 req/h; GitHub App installation min 5,000/h (scales to 12,500). Secondary: 100 concurrent, 900 points/min REST (GET 1, writes 5). [REST rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)
- Set-up burden: lowest of the three (one token, repos chosen in browser). ea runs as the principal's GitHub identity unless a separate bot account/App is created (not researched).
- Untrusted marking: issue/PR/comment text is attacker-controlled on public repos; `gh` returns raw. Lockdown (MCP) is the only first-party filter found.

## Comparison

| Reach | Auth | Headless refresh | Non-dev setup | Untrusted marking |
|---|---|---|---|---|
| Google MCP (official) | OAuth, own client flagged for agents | Claude Code can't do OAuth in `-p`; use `claude mcp login` first, or `headersHelper`; refresh handling by Claude Code | Cloud console, eased by Personal mode | None; Model Armor suggested |
| `gwscli` | OAuth, own client | login needs localhost browser; else `--oauth_token`; refresh undocumented | Same Cloud client, plus CLI install | None |
| Own `ea` verbs on REST | OAuth, same scopes | ea stores refresh token, refreshes | Same Cloud client; ea hides the rest | ea decides (strip, cap, delimit) |
| `gh` + fine-grained PAT | PAT | Static token, expiry set by user | Easy | None (raw JSON) |
| GitHub MCP | OAuth or PAT | PAT static | Easy | Lockdown (best effort) |
| Fastmail JMAP | API token | Static | Easy, paid | None |

## Open / unverified

- Whether Google's MCP servers accept a non-claude.ai OAuth client via Claude Code (`--client-id`, `headersHelper`) in a daemon; docs only show Claude via the claude.ai custom connector redirect.
- How MCP approvals for sensitive actions behave with no human present, and whether `/mcp/v1self` avoids them.
- Whether "Personal mode onboarding" yields a Personal-audience client (no 7-day expiry) and that a Gmail-restricted-scope refresh token then lasts.
- `gwscli` token refresh, support tier, and agent-oriented output format; the blog calls the CLI GA, the CLI page states no tier.
- Billing for the REST path vs MCP after 2027-04-01.
- AgentMail MCP, auth, webhooks, pricing beyond free tier; Gmail IMAP/SMTP policy for a second account.
- Gmail MCP tool pages (list, body format) read only through search excerpts.
- Whether a separate GitHub bot identity (machine user or App) is advisable; not researched.
- Claude Code `managed-mcp` / allowlist details (referenced, page not read).
