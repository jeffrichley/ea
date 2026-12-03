import type { RunOut, TaskDetail, TaskOut } from "../api/client";

/** The principal's id on the ledger: tasks assigned to it wait on a person, not an agent. */
export const PRINCIPAL = "principal";

/** A task as a lane shows it: where it sits in time, with names in place of ids. */
export interface Entry {
  task: TaskOut;
  /** When the work began, from its first run, else when the task was made. */
  start: string;
  /** When it ended; null while a run is still going. */
  end: string | null;
  /** The names of the tasks it waits for. */
  waitsFor: string[];
}

export interface Lane {
  /** An agent id, or `principal`. */
  who: string;
  entries: Entry[];
}

export interface Day {
  /** `2026-01-02` in the viewer's zone. */
  key: string;
  lanes: Lane[];
}

export interface LedgerModel {
  /** Tasks the principal has yet to act on, soonest due first. */
  waiting: Entry[];
  /** Newest day first. */
  days: Day[];
}

/** A task is closed once it is done or cancelled; it never reopens. */
function isClosed(task: TaskOut): boolean {
  return task.status === "done" || task.status === "cancelled";
}

/** Whether a task's runs could exist, so its detail is worth asking for. */
export function hasRuns(task: TaskOut): boolean {
  return task.assignee !== PRINCIPAL && task.status !== "open";
}

export function dayKey(iso: string): string {
  const d = new Date(iso);
  const month = String(d.getMonth() + 1).padStart(2, "0");
  const date = String(d.getDate()).padStart(2, "0");
  return `${String(d.getFullYear())}-${month}-${date}`;
}

function span(task: TaskOut, runs: readonly RunOut[]) {
  const first = runs.reduce<RunOut | undefined>(
    (a, r) => (a === undefined || r.started_at < a.started_at ? r : a),
    undefined,
  );
  if (first === undefined) {
    return { start: task.created_at, end: task.updated_at };
  }
  const last = runs.reduce((a, r) => (r.started_at > a.started_at ? r : a));
  return { start: first.started_at, end: last.ended_at };
}

/**
 * Lay the ledger out by day, then by who did the work. Task time comes from the runs'
 * timestamps; a task with no run (a principal task, one that never started) from its
 * own created and updated times.
 */
export function buildLedger(
  tasks: readonly TaskOut[],
  details: ReadonlyMap<string, TaskDetail>,
): LedgerModel {
  const names = new Map(tasks.map((t) => [t.id, t.name]));
  const entries = tasks.map<Entry>((task) => ({
    task,
    ...span(task, details.get(task.id)?.runs ?? []),
    waitsFor: task.blocked_by.map((id) => names.get(id) ?? id),
  }));

  const waiting = entries
    .filter((e) => e.task.assignee === PRINCIPAL && !isClosed(e.task))
    .sort((a, b) => (a.task.due ?? "￿").localeCompare(b.task.due ?? "￿"));

  const byDay = new Map<string, Map<string, Entry[]>>();
  for (const entry of entries) {
    if (waiting.includes(entry)) continue;
    const key = dayKey(entry.start);
    const lanes = byDay.get(key) ?? new Map<string, Entry[]>();
    const who = entry.task.assignee;
    lanes.set(who, [...(lanes.get(who) ?? []), entry]);
    byDay.set(key, lanes);
  }

  const days = [...byDay.entries()]
    .sort(([a], [b]) => b.localeCompare(a))
    .map<Day>(([key, lanes]) => ({
      key,
      lanes: [...lanes.entries()]
        .map(([who, list]) => ({
          who,
          entries: list.sort((a, b) => a.start.localeCompare(b.start)),
        }))
        .sort((a, b) => a.who.localeCompare(b.who)),
    }));
  return { waiting, days };
}
