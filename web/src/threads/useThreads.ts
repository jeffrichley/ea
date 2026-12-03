import { useCallback, useEffect, useState } from "react";
import { listThreads, type ThreadOut } from "../api/client";

const POLL_MS = 4000;

export interface ThreadList {
  /** Most recently active first; null until the first answer. */
  threads: readonly ThreadOut[] | null;
  /** Whether the daemon couldn't be reached on the last try. */
  unreachable: boolean;
  refresh: () => void;
}

/** The thread list, kept fresh by asking again every few seconds. */
export function useThreads(): ThreadList {
  const [threads, setThreads] = useState<readonly ThreadOut[] | null>(null);
  const [unreachable, setUnreachable] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    listThreads(controller.signal).then(
      (list) => {
        setThreads(list);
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

  const refresh = useCallback(() => {
    setTick((n) => n + 1);
  }, []);
  return { threads, unreachable, refresh };
}
