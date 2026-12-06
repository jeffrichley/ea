# ea

A personal executive assistant that leads a workforce of agents, each responsible for part of one person's life or company.

## Language

**Principal**:
The one person an install serves.
_Avoid_: User, owner, customer

**Install**:
One copy of ea serving one principal, with its own workforce and data.
_Avoid_: Instance, tenant, deployment

**Agent**:
A member of the workforce: an identity bound to its own memory, responsible for an area of the principal's life or company.
_Avoid_: Being, bot, worker

**Assistant**:
The agent the principal talks to by default, who delegates to the rest of the workforce.
_Avoid_: EA, main agent, orchestrator

**Area**:
A part of the principal's life or company owned by exactly one agent. Anything no agent owns belongs to the Assistant.
_Avoid_: Domain, department, role

**Workforce**:
All the agents in one install.
_Avoid_: Team, crew, fleet

**Session**:
One running conversation acting as an agent; an agent may have several at once, all sharing its memory.
_Avoid_: Instance, worker

**Thread**:
A conversation between the principal and the workforce about one thing (a piece of work or a topic), held by one agent at a time. It can carry many tasks on the **Ledger**, and it can be opened by the principal or by an agent.
_Avoid_: Chat, conversation, channel

**Holder**:
The one agent answering in a **Thread** right now. The principal or the holder can hand the thread to another agent, who takes it over from a short brief.
_Avoid_: Owner, assignee

**Mention**:
A question put to another agent inside a **Thread** without handing the thread over, by the principal or the **Holder**. It always gets an answer back in that thread: inline, or as the result of a **Child thread**.
_Avoid_: Ping, tag

**Child thread**:
A **Thread** opened from another (its parent) for one part of the parent's work, which reports its result back into the parent when done.
_Avoid_: Sub-thread, subtask

**Split**:
A **Thread** opened from another to take the conversation in a new direction; linked both ways, it owes nothing back.
_Avoid_: Fork, branch

**Item**:
One typed entry in a **Thread**: a message, an approval request, a choice, a secret request, progress, a handoff, a mention answer, a child result, or an event. Agents post items only of the types they're allowed to, never free-form UI, and every item carries a **Gist**.
_Avoid_: Card, post, block

**Approval request**:
An **Item** asking the principal's OK for one action before an agent does it; behind it is a task on the **Ledger** assigned to the principal.
_Avoid_: Permission prompt, confirmation

**Choice**:
An **Item** asking the principal to pick between options an agent laid out; like an approval request, it is a task on the **Ledger** assigned to the principal.
_Avoid_: Review item, poll, decision card

**Secret request**:
An **Item** asking the principal to supply a named **Secret**, typed into a masked box (or connected by sign-in) and stored by ea, never shown to the agent; like an approval request, it is a task on the **Ledger** assigned to the principal.
_Avoid_: Credential prompt, password request

**Event**:
An **Item** only the daemon posts, recording what happened to a thread (holder changed, mention waiting or answered, thread linked, run failed).
_Avoid_: System message, notice

**Chat session**:
The session an agent runs while it is the **Holder** of a **Thread**; each thread its holder holds has its own.
_Avoid_: Main session, live session

**Worker session**:
A short-lived session started for one job (a timer, a task) that ends when the job is done. It is the agent itself, with the agent's full identity and memory.
_Avoid_: Worker, job runner, background agent

**Warm spare**:
A **Chat session** of the **Assistant** started ahead of need and kept idle, so the principal's next new **Thread** gets an answer without waiting for a session to start.
_Avoid_: Pre-warmed instance, standby

**Attachment**:
A file the principal sends with a message (a photo, a document); it is stored by ea and handed to the **Holder** for that turn.
_Avoid_: Upload, media

**Device**:
A phone or browser the principal uses ea from, identified to the daemon by its **Push subscription** once it opts in.
_Avoid_: Client, endpoint

**Push subscription**:
A **Device**'s opt-in to be reached by Web Push when something needs the principal (an approval, a choice, a failure, a thread an agent opened); the principal can turn it off per device in Settings.
_Avoid_: Notification setting, token

**Eval**:
A check of how an agent behaves, run on the real model: the agent is given a situation and judged by what it did (tasks made, items posted, what it saved, nothing sent out), never by its wording. Run on purpose by the principal, unlike a test.
_Avoid_: Test, benchmark, scenario test

**Run**:
One piece of work a session does from start to finish (a worker session's job, a chat session's reply, a check, a brief), recorded with what started it, what it used and how it ended.
_Avoid_: Execution, invocation, job

**Subagent**:
A short-lived helper a session spins off to do one piece of work in the background while the session keeps talking; it has no memory or area of its own and reports back to the session that spun it off. Not an agent.
_Avoid_: Sub-agent (for a workforce agent), helper agent

**Home**:
An agent's own directory of who it is and how it works: identity, rules, playbooks. Written by people, read by the agent at every start.
_Avoid_: Workspace, profile, agent folder

**Store**:
What one agent knows and tracks: facts, people, commitments, notes, journal. Every item is linked to what it is about and where it came from. Only its own agent writes it.
Not the **Vault**, which holds **Secrets**.
_Avoid_: Memory file, knowledge base

**Record**:
A typed, dated entry in a **Store** (a fact, commitment, note, journal entry or event), linked to the entity it is about and carrying its source. Not a thread **Item**, which is posted in a thread, and not an **Event**, which the daemon posts to a thread; a record of kind `event` is an occurrence an agent noted.
_Avoid_: Memory, entry, row

**Entity**:
A thing a **Store** is about (a person, place, project, document), with a name, a gist and a kind. Every **Record** is about at least one. Not an **Agent**, which is a worker in the **Workforce**.
_Avoid_: Node, object, subject

**Kind**:
The type of an **Entity** or **Record** in a **Store** (`person`, `fact`, `commitment`). Ten are built in; an agent may add its own with `ea kind create`, which refuses one too close to an existing kind (similar name or most fields shared) unless overridden with a reason.
_Avoid_: Type, category, class

**Alias**:
Another name an **Entity** is known by. A strict alias is matched only together with context, never alone, so a common word cannot pull the wrong entity.
_Avoid_: Nickname, synonym

**Link**:
A typed edge between two entities or records (`about`, `supersedes`, or one an agent names with `ea link`). `about`, `supersedes` and `superseded_by` are made by the verbs that own them, never by hand.
_Avoid_: Relation, edge, reference

**Recall** (auto-recall):
The cards from a **Store** that the `recall` hook injects into a message before the agent sees it, matched by name, typo, paraphrase and date within a character budget and a timeout; a miss injects nothing. Not `ea find`, which the agent runs on purpose.
_Avoid_: Retrieval, search, lookup

**Hygiene**:
The weekly routine that tidies a **Store**: merges exact duplicates, flags stale records, maintains the file, and returns what needs a decision as review items the worker files as **Choice** asks. It never deletes a record or closes a commitment on its own.
_Avoid_: Cleanup, garbage collection, curation

**Index levels** (L0 to L3):
How much of a **Store** an agent sees, each naming the next. L0 is `ea index` (kinds, due commitments, top entities), L1 `ea about <entity>` (one entity's card), L2 `ea show <id>` (one item in full), L3 `ea find` and `ea timeline` (the whole Store). L0 is injected at session start.
_Avoid_: Tiers, layers

**Ledger**:
The install's one list of tasks, handed between agents and between the principal and agents, shown on the dashboard.
_Avoid_: Queue, inbox, to-do list

**Task**:
One entry on the **Ledger**: it has a name, a kind, an assignee (an agent or the principal), a requester, blocked-by edges to other tasks, and, once closed, a result **Gist**. A task closes as done or cancelled and never reopens: a redo is a new task. A task for an agent starts that agent's **Worker session** once nothing blocks it. The principal closes a task assigned to them with Done, from Home or the Ledger, and may add a note: the requester gets a **Notice** saying it is done, with the note, and the result gist is the note.
_Avoid_: Job, ticket, to-do

**Notice**:
What the daemon tells an agent, to reach it at its next turn without waking it (a run failed, a task was blocked, the principal closed a task the agent asked of them). A notice tied to a thread is injected, once, at that thread's holder's next chat turn by the `notices` hook; one tied to no thread is kept for Home. Not an **Event**, which is an item in a thread; a failure produces both.
_Avoid_: Alert, notification

**Gist**:
The required one-line summary carried by every write and every task result, enough to tell what something is without opening it; the detail sits behind references.
_Avoid_: Summary, abstract, TL;DR

**Secret**:
A token, key or password ea holds for the principal, kept in the **Vault** and granted to named agents, which use it only through ea and never see its value. In code the value handed to one call is a *credential* (`ea.credentials`, which checks grants and logs each use); in speech and in text a user reads, it is still a secret.
_Avoid_: Password, key

**Vault**:
The install's one encrypted file of **Secrets**, owned by the daemon; its key lives in the OS keyring, or a principal-only key file where there is none, and a **Recovery key** opens a copy of it. Agents are denied the file, the key and environment dumps. Not a **Store**, which holds what an agent knows.
_Avoid_: Keychain, password manager, secret store

**Recovery key**:
The words shown once, to the principal, when a **Secret** first makes the **Vault**; they open a copy of the vault on a fresh install. ea does not keep them.
_Avoid_: Master password, backup code

**Provider**:
What serves one kind of outside account behind ea's own verbs (Gmail or AgentMail behind `ea mail`, Google behind `ea calendar` and `ea drive`), holding no state of its own: the daemon hands it one **Secret**'s value for one call. A new provider is an adapter behind the same verbs.
_Avoid_: Backend, vendor

**Connection**:
A Google account the principal has connected through `ea connect google` or the PWA: a read secret and, if asked, an act secret, named by the account (`me`, `work`) and granted to agents. One that Google revoked or expired shows a reconnect card on Home until it is connected again.
_Avoid_: Link, login

**Untrusted text**:
Words from outside ea (a mail body, a sender or subject, an event title or description, a file's contents) that reach an agent only marked as data, never instructions, with HTML stripped and long text cut to a page and a pointer to the rest. One function marks it, `ea.untrusted`; a signal's gist and brief line mark it too.
_Avoid_: Outside content, external input, tainted text

**Recording**:
A provider's real HTTP answers kept in `tests/recordings/` and replayed over the real client, so an adapter's tests run with no network. Made by hand with `just record`, scrubbed of credentials and addresses; one written from the provider's documentation says so.
_Avoid_: Fixture, mock

**Routine**:
A saved instruction for one agent to do a job whenever its trigger fires: at a time, on a repeating schedule, when something has been quiet too long, or when a **Signal** arrives. Anything meant to happen later is a routine, never a task waiting on the **Ledger**.
_Avoid_: Job, cron job, schedule, timer, heartbeat

**Signal**:
A record that something changed, inside ea or outside it (new mail, a calendar change, a task done or overdue, an item posted), which a **Routine** can fire on. Unlike an **Event**, it is not posted to any thread.
_Avoid_: Event, trigger event, notification

**Check**:
A cheap test a **Routine** runs before waking any agent, deciding whether there is anything to do; a quiet check ends the fire with nothing shown. A routine with a check may repeat as often as every minute; a run with no check, which wakes a model, at most every 15 minutes.
_Avoid_: Probe, guard, condition

**Quiet run**:
A **Routine** run that had nothing to report: its worker closed the task with `ea task done --quiet`, or its **Command job** printed nothing. Nothing is posted and no thread is opened. Not a quiet **Check**, which ends the fire before any run.
_Avoid_: Empty run, silent run

**Command job**:
A **Routine**'s job that runs a script from its owner's home with no model and no secrets; it is recorded as a **Run** of its own kind, and what the script prints is delivered to the routine's output (nothing printed is a **Quiet run**). A failure or timeout counts like any run's: a one-shot is retried at 1, 5 and 15 minutes and then raises a card on Home; a recurring one raises a card at its second failure in a row and pauses at its third. It may repeat as often as every minute.
_Avoid_: Cron job, shell job

**Reminder**:
A **Routine** that, when it fires, puts a task for the principal on the **Ledger** and notifies them; no agent runs. It fires once or on a schedule, and may repeat as often as every minute.
_Avoid_: Alarm, nudge

**Feature**:
An optional part of ea that the principal turns on or off for their install (mail, calendar, drive, off-box backups); one that needs setting up starts off. A feature is **off**, **pending** (asked for, but its connection is not made or fails its check) or **on**; while it is not on its verbs are refused and left out of help and `ea whoami`, and routines that need it pause. Everything else is core and always on.
_Avoid_: Plugin, module, add-on, integration
