# One chat session per thread and holder, not one always-on session per agent

Each holder-and-thread pair gets its own chat session, started on demand, stopped after it goes quiet (compacted first while the cache is warm if large) and resumed by session id. This replaces Runtime's single always-on Assistant chat session. With threads ([ADR 0003](0003-threads-with-a-swappable-holder.md)), one session per agent would re-read every thread's history on every turn, let unrelated topics bleed together and need routing. One session per thread keeps each turn's context to one topic. Pepper stays "always on" in the sense that matters: the daemon keeps one pre-started, idle Pepper process ready for the next new thread, at no token cost.

Decided in [Threads at runtime: sessions, holders and briefs](https://github.com/jeffrichley/ea/issues/30).

## Considered options

- **One chat session per agent across all its threads**: one warm cache, but every turn pays for all threads, context rot from mixed topics, and message routing inside the session. Rejected.

## Consequences

- Every new thread, and every resume after about an hour, costs one cold turn (CLAUDE.md plus the index). Pepper's warm spare hides the process start, not the token cost.
- A thread returning to a past holder resumes that holder's old session for it, with a brief covering only what happened since.
- Notices follow their thread: one tied to a thread's task reaches that thread's holder at its next turn. Unthreaded notices go to Home plus a digest for Pepper's sessions.
