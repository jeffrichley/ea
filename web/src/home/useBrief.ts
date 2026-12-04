import { useCallback, useEffect, useState } from "react";
import { followBrief } from "../api/briefStream";
import { getBrief, type BriefOut } from "../api/client";

export interface Brief {
  /** Null until the first answer. */
  brief: BriefOut | null;
  /** Whether the daemon couldn't be reached on the last try. */
  unreachable: boolean;
  /** Ask again now, after something the principal did. */
  refresh: () => void;
}

/** Home's brief, loaded once and asked for again whenever the daemon says it changed. */
export function useBrief(): Brief {
  const [brief, setBrief] = useState<BriefOut | null>(null);
  const [unreachable, setUnreachable] = useState(false);
  const [tick, setTick] = useState(0);
  const refresh = useCallback(() => {
    setTick((n) => n + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    getBrief(controller.signal).then(
      (next) => {
        setBrief(next);
        setUnreachable(false);
      },
      () => {
        if (!controller.signal.aborted) setUnreachable(true);
      },
    );
    return () => {
      controller.abort();
    };
  }, [tick]);

  useEffect(() => {
    const controller = new AbortController();
    void followBrief(refresh, controller.signal);
    return () => {
      controller.abort();
    };
  }, [refresh]);

  return { brief, unreachable, refresh };
}
