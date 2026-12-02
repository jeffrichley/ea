# Research: talk-anywhere interfaces

Ticket: jeffrichley/ea#9 · Map: jeffrichley/ea#1 · Researched 2026-12-02 (New York)

## Question

How should a **principal** reach their **assistant** from phone, desktop and watch, given Discord felt clunky? Compare a self-hosted web app / PWA, Telegram, Slack, Signal/WhatsApp, native apps, and Claude's own Remote Control / mobile app on push, voice, rich UI, build effort, and macOS/iOS/Android reach; note what open-source assistant systems chose.

## Answer in one paragraph

No single surface wins. The strongest v1 shape is **two layers**: (1) a **thin, self-hosted PWA** that is ea's own look and feel (chat plus structured views of the workforce), reached over Tailscale, with Web Push for notifications and the phone's own dictation/TTS for voice so the box does no speech work; and (2) **Telegram as the zero-build fallback and "watch" path**, because Anthropic already ships an official Telegram channel for Claude Code and every open-source assistant system surveyed treats Telegram as the first channel. **Claude Remote Control + the Claude app** is free and excellent for steering a raw Claude Code session (with real push), but it is Anthropic's UI, not ea's, so it is a power-user escape hatch, not the principal's front door. Slack, Signal and WhatsApp are worse fits for a single-principal personal install. A native iOS/watchOS app is the only way to get a true watch experience but is too much build for v1.

## Why Discord hurt (from agent_core issues)

The agent_core tracker shows the pain is mostly the **bridge**, not chat itself: components/buttons silently dropped (agent_core#140, #154), messages dropped by metadata echo/validators (#133, #139), chunk and hard-length limits (#23, #51), typing indicator hacks (#13), attachments not downloaded or perceived (#76, #94), permission/intent setup (#52), and cross-being channel leakage (#132). Lesson: any third-party chat surface means owning a lossy translation layer between ea's rich output and the platform's message model. The more of ea's UI lives on a surface ea controls, the less of this.

## Options compared

| Surface | Push | Voice | Rich UI / look-and-feel | Build effort | iOS / Android / macOS / Linux | Watch |
|---|---|---|---|---|---|---|
| **Self-hosted PWA** | Web Push; iOS 16.4+ only once added to Home Screen, no Apple dev account needed [1] | Phone keyboard dictation (free, on device); Web Speech API where supported, on-device mode exists [2]; `speechSynthesis` for TTS | Total: ea's own design, workforce views, buttons, forms | Medium: web app + push + auth; ea already needs a daemon | All via browser; install to Home Screen / dock | Notifications mirror from iPhone; no watch app (unverified, see Gaps) |
| **Telegram bot** | Native, reliable | Voice notes in; needs STT on some box (cost) | Inline keyboards, commands, Mini Apps (full web UI inside Telegram) [3] | Very low: official Claude Code channel exists [4] | All; desktop apps for macOS/Linux | No official watch app today (pulled ~2022, status unclear) [5]; notifications still mirror |
| **Claude Remote Control + Claude app** | Real push: "when Claude decides" and "when actions required" toggles [6] | App-level only; not ea-controlled | Anthropic's UI; none of ea's | Zero | iOS, Android, web; the local `claude` process must stay running [6] | Not documented |
| **Claude Code channels (Telegram/Discord/iMessage)** | Via the platform | Via the platform | Via the platform | Zero for official ones [4] | Platform-dependent; iMessage needs macOS [4] | Via platform |
| **Slack** | Native | Weak for bots | Block Kit, good | Low-medium; Socket Mode avoids a public URL | All | Watch app dropped 2018, notifications only [7] |
| **Signal** | Native | Not supported by bridges surveyed [8] | Plain text + attachments | Medium; unofficial `signal-cli`, needs its own number, breaks if not kept current [9] | All | Mirror only |
| **WhatsApp** | Native | Cloud API supports it [8] | Templates, lists | High friction: business number, opt-in, 24-hour window then templates only [10]; unofficial bridges risk bans | All | Mirror only |
| **iMessage** | Native | Via Messages | Plain text | Low on macOS (official channel reads `chat.db`, needs Full Disk Access) [4] | Apple only; ea host must be a Mac | Yes, Messages is on the watch |
| **Native iOS/watchOS app** | APNs | Best (on-device speech, Siri shortcuts, watch dictation) | Total | High: Swift, App Store or sideload, APNs keys | Per-platform | Yes |

## What Claude's own stack gives for free

- **Remote Control** connects claude.ai/code or the Claude iOS/Android app to a session running on the box; files, MCP servers and tools stay local; works on Pro/Max/Ultra/Team/Enterprise, **not API keys** [6]. Server mode (`claude remote-control`) serves up to 32 sessions, can spawn per-session worktrees, and survives sleep/network blips [6]. Push notifications arrive through the Claude app [6]. Downside: it is Anthropic's UI, sessions-as-code-chats, and forking is declined for sessions hosted by Agent SDK apps [6].
- **Channels** (research preview) push events into an already-running Claude Code session over an MCP server declaring `claude/channel`; two-way bridges expose a `reply` tool; a channel can also relay permission prompts (`claude/channel/permission`) so the principal can approve tool use from the phone [11]. Official set: Telegram, Discord, iMessage, plus `fakechat`, a localhost web chat demo [4].
- **Catch for a custom ea channel:** custom channels are not on the allowlist and need `--dangerously-load-development-channels`, which is **ignored under `-p` or the Agent SDK** and shows a warning dialog each start [11]. So a PWA should not plug into Claude Code as a channel; the ea daemon should own the session (Agent SDK or a managed interactive process) and the PWA talks to the daemon. Telegram, being on the allowlist, can ride the official channel as-is.
- Events from channels queue and arrive together on the next turn while Claude is busy [11]; this conflicts with the map's "assistant session must stay responsive" preference unless the daemon fronts the session and answers acknowledgements itself.

## What open-source assistant systems chose

(Sibling ticket #4's branch did not exist on origin when this was written; checked directly.)

- **OpenClaw**: a gateway with many channels. Telegram is the recommended first (bot token only); WebChat ships in core; WhatsApp, Signal, iMessage, Slack, Discord as plugins [12]. It *also* ships native companion apps: macOS menu bar, Windows, Linux, iOS/Android "nodes" [13]. The iOS app (App Store, iOS 26.2+) does Voice Wake, Talk mode (realtime WebRTC), Siri shortcut, push via a hosted APNs relay, camera, and an **Apple Watch** "Talk to Claw" / "Talk on Watch" path; connects over LAN/tailnet with Tailscale Serve recommended [14].
- **Hermes Agent (Nous Research)**: one gateway process, 20+ platforms, Telegram listed first and described as "usually a mobile inbox"; voice memo transcription; a native Hermes Desktop app and a dashboard; ntfy as a push-only target [8].
- Pattern: both lead with **Telegram for reach**, add a **web chat they own**, and the more mature one (OpenClaw) eventually built **native apps for voice and watch**. Signal and WhatsApp are supported but have the thinnest feature sets [8].

## Push without a native app

- **Web Push** on iOS needs iOS 16.4+, a manifest with `display: standalone`, Home Screen install, and permission asked from a user tap; badges work; no Apple Developer Program membership [1].
- **ntfy** (self-hostable push, iOS/Android apps) is a fallback for alerts: a self-hosted server sends ntfy.sh only a poll request (message ID + topic hash), and the iOS app fetches the content from your server [15]. Good for one-way pings; no rich reply.

## Voice, given "far lighter on the box"

- Cheapest: let the device do it. Phone keyboard dictation and OS TTS cost the box nothing and work in the PWA, Telegram and the Claude app alike.
- Web Speech API can be forced on-device (`processLocally`) where the browser supports it; Chrome's default may use a server [2].
- Telegram voice notes push audio to the box, so the box (or a cloud STT) must transcribe: heavier.
- Hands-free, wake-word or watch voice needs native code (OpenClaw's iOS/watch app is the reference [14]); defer past v1.

## Recommendation for the spec

1. **v1 front door: ea PWA** served by the ea daemon, reached over Tailscale (HTTPS for service workers, no public exposure), Web Push for notifications, device dictation for voice. Same code on iPhone, Android, macOS, Linux/WSL.
2. **v1 fallback: Telegram**, via the official Claude Code Telegram channel or ea's own bot in the daemon, for quick asks, watch-mirrored notifications and when the PWA is not installed. Keep its message model deliberately plain to avoid rebuilding the Discord bridge's lossy layer.
3. **Document, don't build: Remote Control** as the principal's "open the raw session" escape hatch; it is free and gives push.
4. **Drop Discord** as primary; **skip Slack, Signal, WhatsApp** for v1 (team-oriented, unofficial, or business-gated respectively). iMessage is an optional macOS-only extra.
5. **Later: native iOS/watch app** if watch voice becomes a must; OpenClaw shows the shape.

## Gaps and uncertainties

- Whether Home Screen web app notifications mirror to Apple Watch was not confirmed from an Apple primary source; general iOS behavior suggests they do when the phone is locked.
- Telegram's official Apple Watch status is unclear (secondhand reports only) [5].
- Whether the Agent SDK can run on the Claude subscription (affects how the daemon owns sessions) belongs to another ticket.
- Channels are a research preview; flags and contract may change [4].

## Sources

1. WebKit, "Web Push for Web Apps on iOS and iPadOS": https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/
2. MDN, Web Speech API: https://developer.mozilla.org/en-US/docs/Web/API/Web_Speech_API
3. Telegram, Bot features: https://core.telegram.org/bots/features
4. Claude Code docs, Channels: https://code.claude.com/docs/en/channels
5. Apple Support Community thread and Telegram bug tracker on the missing watch app: https://discussions.apple.com/thread/254236505 , https://bugs.telegram.org/c/20891/33
6. Claude Code docs, Remote Control: https://code.claude.com/docs/en/remote-control
7. MacRumors, "Slack removes standalone Apple Watch app" (2018): https://www.macrumors.com/2018/01/31/slack-removes-standalone-apple-watch-app/
8. Hermes Agent docs, Messaging Gateway: https://hermes-agent.nousresearch.com/docs/user-guide/messaging/
9. signal-cli README: https://github.com/AsamK/signal-cli
10. Meta, WhatsApp Cloud API send messages: https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-messages
11. Claude Code docs, Channels reference: https://code.claude.com/docs/en/channels-reference
12. OpenClaw docs, Channels: https://docs.openclaw.ai/channels
13. OpenClaw docs, Platforms: https://docs.openclaw.ai/platforms
14. OpenClaw docs, iOS: https://docs.openclaw.ai/platforms/ios
15. ntfy docs, Configuration (iOS upstream): https://docs.ntfy.sh/config/
16. agent_core Discord issues (private): `gh issue list -R jeffrichley/agent_core --search discord --state all`
