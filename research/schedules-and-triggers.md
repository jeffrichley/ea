# How agent systems express and fire schedules and triggers

Ticket: [#35](https://github.com/jeffrichley/ea/issues/35). Feeds the Runtime and Routines fog under the map [#1](https://github.com/jeffrichley/ea/issues/1). Researched 2026-12-02 from first-party docs only (fetched pages, not secondary write-ups).

## Answer in brief

- Every comparable system splits **schedule kind** (one-shot, fixed interval, calendar/cron) from **what runs** (agent turn, plain command, script). Only OpenClaw also has **condition watchers** and event kinds. None of the OS schedulers has a notion of silence checks; that is always built on top.
- **Catch-up after sleep is a per-system policy, not a universal.** Three behaviours exist: skip (cron), run once (launchd, systemd `Persistent=`, APScheduler with `coalesce`, OpenClaw default), and run each missed slot (APScheduler without coalesce). ea should store the policy per routine.
- **A cheap script check before any model** is first-class in OpenClaw (condition trigger, command payload, script payload). Same shape fits ea.
- For a Python daemon with a SQLite store, routines as data, and one code path on Linux, WSL2 and macOS, the daemon should own the scheduling loop and persist `next_fire_at` itself. OS timers (systemd, launchd) are only needed for `ea autostart`.

## Findings per system

### OpenClaw (closest comparable)

- Schedule kinds: `at` (one-shot ISO 8601 or relative like `20m`), `every`, `cron`, `on-exit`, `stream`. Cron without a tz uses the gateway host timezone; stamps without tz are UTC. Top-of-hour recurring jobs are auto-staggered up to 5 min (`--exact` disables). [schedules](https://docs.openclaw.ai/automation/cron-jobs/schedules)
- Payload kinds, exactly one per job: system event (turn in main session), agent message (model turn), command (process on the host, no model), script (headless code-mode script). Session target: `main` (shared context) or `isolated` (fresh `cron:<jobId>` session per run). [payloads](https://docs.openclaw.ai/automation/cron-jobs/payloads)
- Silence/quiet: docs recommend moving "nothing to do" decisions into code (condition trigger, command or script payload) so quiet fires skip the model. The scheduler runs the payload "only when the script returns `fire: true`"; a quiet result saves state but creates no run history; minimum trigger interval 30 s. Script payload state: JSON up to 16 KB, saved only after a successful run, handed back next run as `trigger.state`. [schedules](https://docs.openclaw.ai/automation/cron-jobs/schedules), [payloads](https://docs.openclaw.ai/automation/cron-jobs/payloads)
- Heartbeat is retired: the old periodic "check in" is now an ordinary job, disabled by default, 30 min cadence when enabled, with `activeHours` (tz-aware window) as a per-job policy. Quiet result is `NO_REPLY`, or `record_result` with `no_change` to suppress delivery. [heartbeat](https://docs.openclaw.ai/gateway/heartbeat)
- Storage: jobs, run history and quarantined malformed jobs live in a shared SQLite state DB. [managing-jobs](https://docs.openclaw.ai/automation/cron-jobs/managing-jobs)
- Catch-up: after sleep "each elapsed deadline runs once". `cron.skipMissedJobs` false (default) catches up recurring slots missed while offline; true skips to the next future slot ("avoids stale reminders but drops the missed work"). One-shots keep catch-up either way. Quiet condition evaluations count as completed occurrences during restart catch-up. [managing-jobs](https://docs.openclaw.ai/automation/cron-jobs/managing-jobs), [schedules](https://docs.openclaw.ai/automation/cron-jobs/schedules)
- Retry: one-shot transient errors retried 3x (30 s, 60 s, 5 min), permanent errors not; recurring jobs back off 30 s, 60 s, 5 m, 15 m, 60 m, reset on success. Run record separates execution status (`ok`/`error`/`skipped`) from completion status; a delivery failure can leave execution `ok` and completion `failed`. History kept 7 days, newest 2,000 rows per job. [managing-jobs](https://docs.openclaw.ai/automation/cron-jobs/managing-jobs)

### APScheduler

- Triggers: `date` (once), `interval`, `cron`. 3.x default store is in memory; persistent stores need explicit job ids and `replace_existing=True` or a duplicate is added on every restart; job stores must never be shared between schedulers. [3.x guide](https://apscheduler.readthedocs.io/en/3.x/userguide.html)
- Missed runs: after downtime each missed time is checked against `misfire_grace_time`; with `coalesce` the job runs once, otherwise it "can lead into the job being executed several times in succession". Default `max_instances` is 1; overlap counts as a misfire. [3.x guide](https://apscheduler.readthedocs.io/en/3.x/userguide.html)
- 4.x separates *schedule* (task + trigger + config) from *job* (a request to run a task); `CoalescePolicy` is `earliest` / `latest` / `all`; jobs past their start deadline get a `missed_start_deadline` outcome. [master guide](https://apscheduler.readthedocs.io/en/master/userguide.html)
- 4.0 is still pre-release: only alphas to 4.0.0a6, warned "may change in a backwards incompatible fashion"; latest 3.x is 3.9.1. [version history](https://apscheduler.readthedocs.io/en/master/versionhistory.html)

### systemd timers (Linux, WSL2 with systemd)

- `OnCalendar=` is wallclock; `OnBootSec=` / `OnUnitActiveSec=` are relative (monotonic). `Persistent=true` stores last-trigger time on disk and fires once on reactivation if a run was missed; only for `OnCalendar=`. Several elapses during one suspend produce a single activation. Monotonic timers pause in suspend unless `WakeSystem=` is set. `RandomizedDelaySec=` and `AccuracySec=` blur firing time. [systemd.timer(5)](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)

### launchd (macOS)

- `StartCalendarInterval`: "Unlike cron which skips job invocations when the computer is asleep, launchd will start the job" on next wake; multiple missed events "coalesced into one event". `StartInterval` same (starts at next wake, coalesced). `WatchPaths` starts a job on path modification; `QueueDirectories` only when the directory is non-empty. `RunAtLoad` defaults false. [launchd.plist(5)](https://www.manpagez.com/man/5/launchd.plist/)

### cron / anacron

- cron: non-existent DST-gap times "will never match", repeated times run twice; if both day-of-month and day-of-week are restricted, either matching fires. The page does not say what happens to jobs missed while off; launchd's man page states cron skips them. [crontab(5)](https://man7.org/linux/man-pages/man5/crontab.5.html), [launchd.plist(5)](https://www.manpagez.com/man/5/launchd.plist/)
- anacron: for machines not running continuously; per-job period in days, timestamp (date only, no hour) stored per job, runs if not executed in n days or more, after a configured delay. [anacron(8)](https://man7.org/linux/man-pages/man8/anacron.8.html)

### WSL2

- systemd needs `[boot] systemd=true` in `/etc/wsl.conf`. `.wslconfig` has `vmIdleTimeout` (default 60000 ms, Windows 11) and `[general] instanceIdleTimeout` (default 15000 ms, -1 disables) after which an idle VM/distro is shut down. [WSL config](https://learn.microsoft.com/en-us/windows/wsl/wsl-config)

## Implications for ea

1. **Routine as a data row**, kind-tagged like OpenClaw: `at`, `every`, `cron` (+ tz), `silence` (clock-fired, "nothing since X"), `ledger-event`. Payload is one of: fixed pipeline only, check-then-agent. One routine, one payload kind.
2. **Cheap check contract**: a script returns `{fire: bool, state?: json}`; state persisted only on success; a quiet result is stored as a completed occurrence and logged without a Needs-you card or a model wake. A silence check is a clock-fired check whose script queries the ledger/store.
3. **Catch-up per routine**, default run-once (coalesce, latest run time as the occurrence), with `skip` for time-sensitive output (reminders, "good morning"). Record catch-up runs as such. Evidence for both choices: OpenClaw `skipMissedJobs`, APScheduler `coalesce`/`misfire_grace_time`, launchd vs cron.
4. **Own the loop**: daemon computes `next_fire_at`, persists it in SQLite, on wake sleeps to the earliest due. The same code covers Linux, WSL2 and macOS, because OS timers differ (systemd calendar-only `Persistent=`, launchd coalescing, cron skipping). OS units only start the daemon (`ea autostart`, #14).
5. **Library choice**: APScheduler 4 is pre-release, so it is not a safe base; 3.x or a small in-house loop plus a cron-expression parser are the options. A scheduler's own job store would duplicate the routines table and its restart-duplicate caveat (explicit ids, `replace_existing`), which argues for in-house.
6. **Failure and retry**: backoff ladder for recurring routines and a retry-once-style ladder for one-shots as OpenClaw does; separate "ran" from "delivered" status. Any redelivery timeout must exceed the 15 min run cap from [#24](https://github.com/jeffrichley/ea/issues/24).
7. **Timezone**: store tz per routine; decide DST-gap and repeat behaviour explicitly (cron semantics: gap never fires, repeat fires twice, which ea should not copy blindly).
8. **Active hours** as a per-routine window (OpenClaw `activeHours`), useful for quiet hours.

## Not verified

- Whether a running daemon keeps a WSL2 distro alive past `instanceIdleTimeout`, and what happens to the VM when Windows sleeps (fetched page gives the settings, not the keepalive rule). Needs a test on the actual box.
- systemd `--user` linger and where `Persistent=` keeps its stamp (page names no path); not needed if ea owns the loop.
- OpenClaw: the exact `fire: true` condition-trigger contract and `on-exit`/`stream` semantics (Event triggers section not in fetched pages); whether the 30 s minimum or stagger would matter for ea.
- APScheduler 3.x default `misfire_grace_time` (docs give none; 1 s in code from memory, not verified). Cron-expression parser library not evaluated.
- Event-trigger design from the ledger (debounce, loop prevention) is not covered by any source above.
