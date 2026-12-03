import { useCallback, useEffect, useState } from "react";
import type { ItemOut } from "../api/client";
import { followThread } from "../api/stream";

export interface LiveThread {
  /** Saved items, oldest first. */
  items: readonly ItemOut[];
  /** The reply being written, so far. Empty when nobody is writing. */
  writing: string;
  /** Whether the holder is in a turn, as the daemon says. */
  running: boolean;
  /** Take in an item the daemon just answered with, ahead of the stream's copy. */
  apply: (item: ItemOut) => void;
}

type Held = Omit<LiveThread, "apply">;

/**
 * A thread's items and the reply being streamed into it, following it live. A screen
 * showing another thread mounts this afresh (`key={threadId}`), so one thread's items
 * never show under another.
 */
export function useThread(threadId: string): LiveThread {
  const [state, setState] = useState<Held>({
    items: [],
    writing: "",
    running: false,
  });

  useEffect(() => {
    const controller = new AbortController();
    void followThread(
      threadId,
      {
        onItem: (item) => {
          setState((now) => {
            // A seq already held is an item updated in place (progress): replace it.
            const seen = now.items.some((i) => i.seq === item.seq);
            const items = seen
              ? now.items.map((i) => (i.seq === item.seq ? item : i))
              : [...now.items, item];
            // A holder's saved message ends its streamed draft.
            const writing =
              seen || item.author === "principal" ? now.writing : "";
            return { ...now, items, writing };
          });
        },
        onDelta: (text) => {
          setState((now) => ({ ...now, writing: now.writing + text }));
        },
        onTurn: (running) => {
          setState((now) => ({ ...now, running }));
        },
        onReconnect: () => {
          setState((now) => ({ ...now, writing: "", running: false }));
        },
      },
      controller.signal,
    );
    return () => {
      controller.abort();
    };
  }, [threadId]);

  const apply = useCallback((item: ItemOut) => {
    setState((now) => ({
      ...now,
      items: now.items.map((i) => (i.id === item.id ? item : i)),
    }));
  }, []);

  return { ...state, apply };
}
