# ea runs its own routine loop, and the ledger holds only work that can start now

The daemon fires every **Routine** itself: each routine is a row in the daemon's store with its trigger (`at`, `every`, `cron` with a timezone, `silence`, `on <signal>`), an optional cheap check script, a job (`run` a worker session, `command` with no model, or `remind`), and its policies; the daemon keeps each routine's next fire time in SQLite and sleeps to the earliest. OS timer units only start the daemon. Anything meant to happen later, including the principal's reminders and "start this on Tuesday", is a one-shot routine that puts the task on the **Ledger** when it fires, because a ledger task starts the moment it exists. Decided in [Scheduling and timers: how routines and triggers fire](https://github.com/jeffrichley/ea/issues/37), from [Research: how agent systems express and fire schedules and triggers](https://github.com/jeffrichley/ea/issues/35).

## Considered options

- **OS schedulers** (systemd timers, launchd, cron): three different catch-up behaviours (systemd `Persistent=` only for calendar times, launchd coalesces, cron skips), no silence checks or signal triggers, and routines would live outside ea's store. Rejected.
- **APScheduler**: 4.x is still alpha; 3.x keeps its own job store, which would duplicate the routines table and needs explicit ids to avoid duplicates on restart. Rejected.
- **Start dates on ledger tasks** (a task hidden until it may start): contradicts "a task starts the moment it is on the ledger" and gives two ways to say "later". Rejected.

## Consequences

- ea owns catch-up after sleep (per routine: run once, default, or skip, with an optional staleness limit), DST handling, overlap skipping and retries, so they behave the same on Linux, WSL2 and macOS.
- Runs are tracked by run id and never re-sent on a timeout, which removes agent_core's re-dispatch of long runs.
- ea needs a maintained cron-expression parser, chosen at build time.
