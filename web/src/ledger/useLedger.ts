import { useEffect, useState } from "react";
import {
  getTask,
  listTasks,
  type TaskDetail,
  type TaskOut,
} from "../api/client";
import { buildLedger, hasRuns, type LedgerModel } from "./model";

const POLL_MS = 5000;

export interface Ledger {
  /** Null until the first answer. */
  model: LedgerModel | null;
  /** Whether the daemon couldn't be reached on the last try. */
  unreachable: boolean;
}

async function load(signal: AbortSignal): Promise<LedgerModel> {
  const tasks: TaskOut[] = await listTasks(signal);
  const details = new Map<string, TaskDetail>();
  await Promise.all(
    tasks.filter(hasRuns).map(async (task) => {
      details.set(task.id, await getTask(task.id, signal));
    }),
  );
  return buildLedger(tasks, details);
}

/** The ledger laid out for the view, kept fresh by asking again every few seconds. */
export function useLedger(): Ledger {
  const [model, setModel] = useState<LedgerModel | null>(null);
  const [unreachable, setUnreachable] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal).then(
      (next) => {
        setModel(next);
        setUnreachable(false);
      },
      () => {
        if (!controller.signal.aborted) setUnreachable(true);
      },
    );
    const timer = setTimeout(() => {
      setTick((n) => n + 1);
    }, POLL_MS);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [tick]);

  return { model, unreachable };
}
