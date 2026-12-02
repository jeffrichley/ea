# Research: commercial executive-assistant products

Ticket: jeffrichley/ea#6 (map #1). Researched 2026-12-02.

Question: what do commercial AI executive-assistant and agent-workforce products offer? Features, how the principal talks to them, how they hand work to sub-agents, pricing as a signal of what's valued, and what users rave about. Ideas only.

**How sure we are:** vendor pages (`llms.txt`, pricing pages) are first-party but they're marketing. Most "reviews" in this space are competitors' blogs (Lindy, Carly, Enrich Labs, Zapier) or affiliate roundups, so I count them as weak evidence and flag them where they're cited. Prices here are as of 2026-12-02, and third-party sources disagree on them often.

## Summary

- **The market has split into three shapes.** (1) **One assistant you text**: Martin, Poke, Ohai, Howie, and Lindy's current product. (2) **A roster of named role agents**: Sintra's 12 "AI Employees", Motion's Alfred, Chip, Millie and others. (3) **Calendar and time engines**: Reclaim, Motion's core product. ea's design (one Assistant, a workforce behind it) combines shapes 1 and 2. No commercial product here shows the principal one front door with a workforce behind it, except open-source OpenClaw and, partly, Lindy's agent-to-agent messaging.
- **Messaging apps are the interface.** Products meet the principal in iMessage, SMS, Telegram, WhatsApp, Slack, email and phone, rarely in a new app. "No app to download" is a selling point.
- **Proactivity is the feature users rave about most**: unprompted reminders, flagged important email, morning briefings, a heartbeat that wakes up and checks things. Martin's pricing tiers are built on the number of "proactive actions".
- **Memory sells, especially shared memory**: Sintra's "Brain AI", Lindy's persistent workspace context, Reclaim's "AI Memories".
- **Pricing: a seat plus metered usage.** Credits are the most common complaint (Lindy, Sintra). Plans from $10 to $50 a month buy proactivity, better models, how many tasks run at once, and integrations.
- **Approval before writes or sends is standard.** Lindy lets admins require a person's approval before external sends.

## Products

### Lindy (lindy.ai): an AI employee for the team, reached by messaging
- **Positioning:** "an AI employee for your whole team". It clears inboxes, preps meetings, updates the CRM, pulls reports and makes phone calls. [lindy llms.txt]
- **Channels:** Slack, iMessage, email, the browser. Phone calls are among the tasks it does. [lindy llms.txt] Zapier says you "message or call" it in Slack, email, text or by phone. [Zapier review, a competitor]
- **Features:** 3,000+ integrations plus MCP; computer use (it drives a browser "like a person would") where no integration exists; scheduled routines; 40+ skills; meeting recording and notes; inbox management; model chosen per task; approvals. [lindy pricing.md]
- **Memory:** one Lindy shared across the team, so "what it learns about the company builds over time"; each person's DMs stay private. [lindy llms.txt]
- **Delegation:** its docs describe Lindy-to-Lindy messaging: an "Agent Message Received" trigger plus a "Send Message" action, used for handoffs ("one Lindy finishes initial processing and passes work to a specialist"). [docs.lindy.ai talk-with-other-lindy] This is explicit message passing between agents, not an autonomous swarm.
- **Pricing:** Free gives $50 of one-time credits for 7 days. Team is from $29.99 per user per month for 3,000 pooled credits, rising in tiers to $9,999.50 for 1.75M; top-ups are $10 per 1,000. Enterprise adds HIPAA BAA, SSO and SCIM, and audit logs. iMessage, computer use and model choice come with Team. [lindy pricing.md] Guide to credit costs: everyday asks 2 to 250 credits, deep work 250 to 1,000. Phone calls cost at least 25 credits a minute. [Zapier review]
- **Criticisms:** about 90 seconds per reply whatever the task; credits run out fast on research; conditions live in prompts, so you get less control over each step. [Zapier review, a competitor]

### Martin (trymartin.com): a "Jarvis" for one person
- **Channels:** text, call, email and Slack; a voice mode in the iOS app; WhatsApp. Wake-up calls are "an alarm that talks". [trymartin.com]
- **Features:** calendar on autopilot; inbox drafts and labels aimed at inbox zero; reminders, to-dos, a "second brain"; it texts contacts on the principal's behalf. [trymartin.com]
- **Proactive:** unprompted reminders about meetings and pending tasks, and follow-up offers ("found these papers, want me to email them?"). [trymartin.com]
- **Pricing:** Basic is $21 a month billed yearly or $35 monthly, with basic models, *limited proactive actions*, and *2 tasks at a time*. Pro is $30 yearly or $49 monthly, with the best models, *unlimited proactive actions*, and *unlimited custom tasks*. 7-day trial. [trymartin.com/pricing] The tiers show what's valued: how much it does unprompted, and how much runs at once.
- **Sentiment:** Product Hunt 4.6 from 7 reviews; reviewers praise its proactivity and that it remembers preferences. [Product Hunt] One review notes some actions wait for the user's approval, which slows automation. [completeaitraining.com]

### Poke (poke.com, The Interaction Company): an assistant you text, with recipes
- **Channels:** iMessage, SMS, Telegram; WhatsApp is limited where Meta bars general-purpose bots. [TechCrunch 2026-04-08] It's reported as the first third-party AI agent officially available in iMessage. [AppleInsider 2026-06-04]
- **Setup:** no app; just a phone number and an email connection. [Unite.ai, affiliate]
- **Features:** daily planning, calendar, health and fitness, smart home, photo editing. "Recipes" are one-click bundles in areas like health, finance, travel and dev tools, linking Gmail, Calendar, Notion, Strava, Oura, Hue and GitHub. Users write automations in plain text and share them. Each task is routed to the model that suits it best. [TechCrunch]
- **Proactive:** important-email alerts, morning umbrella reminders, medication reminders, automations triggered by incoming email or flight check-in. [TechCrunch]
- **Pricing:** usage-based and personalized. In beta, users *negotiated their monthly price with the agent* ($10 to $30). Recipe creators earn $0.10 to $1 per signup. [TechCrunch]
- Unite.ai claims Cognition acquired Poke in 2026; that claim has a single source and is unconfirmed.

### Sintra (sintra.ai): a bundle of 12 named role agents for small businesses
- **Roster:** 12 "AI Employees": Soshie (social), Seomi (SEO), Milli (sales), Gigi (growth coach / personal assistant), Commet (websites), Penn (copy), Emmie (email marketing), Cassie (support), Vizzy (exec / virtual assistant), plus data analyst, recruiter and strategist roles. Dexter is named as a helper that "checks results". [sintra.ai/pricing]
- **Memory:** "Brain AI" is shared memory across the whole team. It learns brand voice, colors and images, and asks the owner questions about the business. Each workspace gets its own. [sintra.ai/pricing]
- **Channels:** web plus iOS and Android apps; 1,000+ integrations (Gmail, Drive, Shopify, QuickBooks, Meta). [sintra.ai/pricing]
- **Pricing:** one bundle only, since single-helper plans were dropped [Capterra]. $15.60 a month yearly, $23.60 quarterly, $48.50 monthly, each with 250 credits a month (a social post costs about 1 credit, a 15-second video about 40). No trial; 14-day money-back guarantee. [sintra.ai/pricing]
- **Sentiment: poor.** G2 rates it 2.4/5 from 28 reviews, with complaints about the cancellation flow and value for money; some praise for automations that run reliably once set up. [via Enrich Labs, a competitor; G2 blocked direct fetch] Takeaway: a cute roster of personas without depth doesn't keep customers.

### Motion (usemotion.com): an auto-scheduling workplace plus "AI Employees"
- **Core:** an AI calendar and task manager that schedules tasks around deadlines, priorities and dependencies and reshuffles them when plans change; turns SOPs into projects; creates tasks from forwarded email, Slack or Teams messages, and Siri. [usemotion.com llms.txt, ai-executive-assistant page]
- **AI Employees:** Alfred (EA), Chip (sales), Suki (marketing), Millie (PM), Clide (support), Dot (recruiting), Spec (research). Customers also build custom agents from natural-language instructions. [Motion startups page; Sacra]
- **Pricing:** AI Workplace $19 per seat per month; AI Employees $29 per seat; custom agents pay credits on top. [Sacra] Sacra estimates about $50M ARR (Aug 2025), with growth speeding up after AI Employees launched. [Sacra] Neither first-party page describes how the agents hand work to each other.

### Reclaim (reclaim.ai, now "from Dropbox"): the time engine
- **Features:** Habits (recurring blocks that move when meetings land on them), Focus Time (a weekly goal it schedules and defends), Smart Meetings (finds the best recurring slot across calendars), buffers, an AI Assistant chat that fixes conflicts and sets up agents, "AI Memories" of preferences, an AI Planner. [reclaim.ai/pricing; Morgen review]
- **Pricing:** Lite is free (1 user, 1-week horizon). Starter $10 yearly or $12 monthly; Business $15 or $18; Enterprise $22 (yearly only). Paying more buys a longer scheduling horizon, more calendar syncs, more "Organizer Meetings (AI agents)", webhooks, and delegated access for human EAs. [reclaim.ai/pricing]
- **Lesson:** its features are rules the user sets once and the engine keeps enforcing, not tasks the user asks for. "Defend my focus time" is a standing order.

### Howie (howie.com): an assistant you CC
- CC Howie on an email thread and it proposes times, confirms with every party, sends invites and adds meeting links. Plans include an iMessage agent, calendar audits, briefings and follow-ups. Basic is about $35 a month ($25 yearly); a custom assistant email costs $20 a month more. [Sacra; Carly blog, a competitor] Raised $6M at public launch with 1,000+ paying customers. [GeekWire 2025] Sacra says Howie markets its **human review layer** (people check the AI's work) as a feature, and puts accuracy ahead of speed. [Sacra] Calendly's Callie (May 2026) copies the CC pattern. [Carly blog]

### Ohai (ohai.ai): a household assistant called "O"
- Works mostly over text and email: forward a school email or screenshot it and O puts it on the family calendar; aimed at the family organizer. Founded by Care.com's founder. [Fortune 2024-02-02; Wikipedia] Premium is $10 to $30 a month depending on features and how many accounts. [Wikipedia] Relevant because ea serves a principal's *life*, not only work.

### OpenClaw (openclaw.ai): an open-source, self-hosted personal agent, the closest analogue
- Not commercial, but it has the most traction among personal agents and is the closest to ea's shape. It's a local "gateway" you talk to from Telegram, iMessage, WhatsApp and others; it runs on your own machine (e.g. a Mac mini), with only the LLM in the cloud. [MacStories]
- Memory is folders of Markdown, with daily memory logs. [MacStories] (Note: Jeff's preferences call for structured data over sprawling markdown.)
- **Heartbeat** wakes it at intervals (e.g. every 30 minutes) to check for things that need attention; **cron** runs things like daily briefings. [freeCodeCamp; Udemy blog] It builds new skills itself on request; ClawHub lists 3,000+ community skills. [MacStories; dev.to]
- **Downsides:** cost (one reviewer "burned through 180 million tokens"); third-party skills are executable code and need review; WhatsApp runs on an unofficial library; "exhilarating and scary at the same time". [MacStories; freeCodeCamp; MakeTechEasier]

## Patterns across products

| Theme | What the market does | Evidence |
|---|---|---|
| Interface | Existing messaging apps (iMessage, SMS, Telegram, WhatsApp, Slack, email); voice and phone calls on top; mobile apps optional | Lindy, Martin, Poke, Ohai, OpenClaw |
| Front door | Either one named assistant (Martin, Poke, O, Lindy) or a roster the user chooses from (Sintra, Motion). One assistant handing work to many agents is rare | all |
| Delegation | Explicit agent-to-agent messages (Lindy's trigger plus send action); a checker agent (Sintra's Dexter); a human review layer (Howie); mostly undocumented | Lindy docs, Sintra, Sacra/Howie |
| Proactivity | Heartbeats, morning briefings, important-email alerts, reminders, triggers on incoming email or events; sold as a paid tier | Martin pricing, Poke, OpenClaw, Lindy routines |
| Standing orders | Rules the engine keeps enforcing (focus goals, habits, buffers) | Reclaim, Motion |
| Memory | Shared business memory and per-person private memory; preference memory | Sintra Brain AI, Lindy, Reclaim |
| Extensibility | Skills / recipes / MCP; written in natural language; shareable; the agent writes its own skills | Lindy, Poke, OpenClaw |
| Trust | Approval before writes or sends; audit logs, SSO and HIPAA in enterprise tiers; SOC 2 | Lindy, Howie |
| Pricing | $10 to $50 a month for a person; a seat plus credits; tiers gate proactivity, model quality, tasks running at once, scheduling horizon, integrations | Martin, Lindy, Sintra, Reclaim, Poke |
| Complaints | Credits run out unpredictably; slow replies (~90 s); hard to cancel; personas without depth; privacy (humans reading email) | Zapier/Lindy, Sintra G2, Carly/Howie |

## Ideas for ea

Recommendations drawn from the evidence above.

1. **Meet the principal where they already talk.** The leaders all live in messaging apps. A custom look and feel (Jeff's preference) can sit beside one messaging channel for reach; it shouldn't replace it.
2. **Make proactivity central, and make it adjustable.** Martin charges for it, and Poke and OpenClaw are loved for it. ea needs a heartbeat, scheduled briefings and event triggers (this feeds the map's *Scheduling and timers* item). Let the principal set how often it speaks up unprompted.
3. **Standing orders as data.** Reclaim's habits and focus goals are rules the system keeps enforcing. ea could store them as structured records an agent keeps watching, which fits the JSONL/CLI preference.
4. **One Assistant, workforce behind it, but let the principal see who's who.** Sintra and Motion show named role agents are easy to understand; Sintra's reviews show a roster alone isn't enough. ea's Assistant-as-front-door plus named agents in the background (with handoffs visible in *Observability*) avoids both failures.
5. **Delegation as explicit messages between agents, plus a checker.** Lindy's agent-message trigger with a send action is simple and easy to audit. Sintra's "Dexter checks results" and Howie's review layer suggest a check step before anything goes out.
6. **Approval on external writes, adjustable per agent.** This is standard across products; it feeds *Agent permissions*.
7. **Skills the principal can extend, and that agents can write.** Poke's recipes and OpenClaw's self-built skills are loved. Mind OpenClaw's warning: skills are code, so they need review.
8. **Life, not only work.** Ohai (family logistics) and Martin (wake-up calls, texting contacts) show the personal side is a real market. ea's workforce should cover household and company alike.
9. **Watch cost and speed.** Users hate credit anxiety and 90-second replies. Running on Jeff's subscription removes metered credits; keeping the session the principal talks to responsive (a standing preference) answers the speed complaint directly.

## Sources

First-party:
- Lindy: https://lindy.ai/llms.txt ; https://www.lindy.ai/pricing.md ; https://docs.lindy.ai/skills/by-lindy/talk-with-other-lindy.md
- Martin: https://www.trymartin.com/ ; https://www.trymartin.com/pricing
- Sintra: https://sintra.ai/pricing
- Motion: https://usemotion.com/llms.txt ; https://usemotion.com/ai-employees/ai-executive-assistant ; https://www.usemotion.com/use-cases/startups
- Reclaim: https://reclaim.ai/pricing
- OpenClaw: https://www.openclaw.ai

Press, analysts, reviews (weaker; bias noted inline):
- TechCrunch on Poke (2026-04-08): https://techcrunch.com/2026/04/08/poke-makes-ai-agents-as-easy-as-sending-a-text/
- AppleInsider on Poke in iMessage (2026-06-04): https://appleinsider.com/articles/26/06/04/first-ai-agent-for-messages-business-chat-approved-by-apple
- Unite.ai Poke review (affiliate): https://www.unite.ai/poke-review/
- MacStories on OpenClaw: https://www.macstories.net/stories/clawdbot-showed-me-what-the-future-of-personal-ai-assistants-looks-like/
- freeCodeCamp on OpenClaw: https://www.freecodecamp.org/news/how-to-build-and-secure-a-personal-ai-agent-with-openclaw
- MakeTechEasier on OpenClaw: https://maketecheasier.com/self-hosted-clawdbot-ai-assistant/
- Sacra on Motion: https://sacra.com/c/motion ; on Howie: https://sacra.com/c/howie/
- GeekWire on Howie: https://www.geekwire.com/2025/ai-scheduling-assistant-howie-raises-6m-launches-publicly-with-1000-paying-customers/
- Zapier Lindy review (Zapier competes with Lindy): https://zapier.com/blog/lindy-review/
- Carly blog on Howie (Carly competes with Howie): https://www.usecarly.com/blog/howie-ai-review/
- Enrich Labs Sintra review (Enrich Labs competes with Sintra): https://www.enrichlabs.ai/blog/sintra-ai-review
- Capterra Sintra: https://www.capterra.com/p/10129220/sintra-ai/
- Product Hunt Martin reviews: https://www.producthunt.com/products/martin/reviews
- completeaitraining Martin: https://completeaitraining.com/ai-tools/martin/
- Morgen on Reclaim pricing: https://www.morgen.so/blog-posts/reclaim-pricing
- Fortune on Ohai (2024-02-02): https://fortune.com/2024/02/02/ohai-ai-care-personal-assistant-organizer/ ; Wikipedia: https://en.wikipedia.org/wiki/Ohai.ai
