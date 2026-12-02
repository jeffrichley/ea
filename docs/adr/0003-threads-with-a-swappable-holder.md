# The principal talks to ea in threads, each with one swappable holder, and agents post only typed items

The principal doesn't get a chat per agent. Each conversation is a **thread** about one thing (a piece of work or a topic), and one agent, the **holder**, answers in it at a time. Pepper holds every new thread and hands it on when it belongs to another agent's area. The principal can also hand a thread to any agent from its header. On a handoff the new holder reads a short brief, and can read the full thread on request, the same "gist plus references" pattern used for task results. One thread can carry many ledger tasks; when they're all done it goes quiet, but it never closes on its own. Agents can open threads themselves when they need the principal.

An @mention brings another agent in without moving the thread. It gets the question, a brief and read access. A quick answer comes back inline, marked as not taking over the thread. Real work becomes a new thread that the mentioned agent opens, linked both ways. Questions between agents stay as ledger tasks of kind "question", with no thread of their own, so Workforce shape is unchanged. The **Flow** view of a thread draws the tree of tasks behind it from the ledger.

Agents never draw UI. They post a fixed set of **typed items** through the `ea` CLI: approval request, review item (a choice between options), @mention answer, handoff, and progress. The PWA draws each type with its own component, and Telegram renders the same item as text with buttons. Because agents can only post these types, an agent can't fake an approval with prose that looks like a card.

Decided in [Interface prototype: how the principal talks to ea](https://github.com/jeffrichley/ea/issues/16), over four prototype rounds on branch `prototype/interface-16`.

## Considered options

- **One long chat per agent** (round 2, and how Jeff uses Claude today). Rejected: Jeff runs several long conversations a day, each about one thing. With a chat per agent, a topic that crosses areas gets split across chats, and each chat fills up with unrelated topics.
- **Several agents talking freely in one thread.** Rejected in favour of one holder. It keeps one voice per thread, and avoids the token cost and looping of open-ended agent chatter.

## Consequences

- One agent may be holder of many threads at once, each with its own chat session. How sessions map to threads, and where briefs come from, is a follow-up ticket.
- The set of typed items, and the CLI calls behind them, is a follow-up ticket.
