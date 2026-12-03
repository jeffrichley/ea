import { useEffect, useState } from "react";
import type { ItemOut } from "../api/client";
import { followThread } from "../api/stream";

export interface LiveThread {
  /** Saved items, oldest first. */
  items: readonly ItemOut[];
  /** The reply being written, so far. Empty when nobody is writing. */
  writing: string;
}

/**
 * A thread's items and the reply being streamed into it, following it live. A screen
 * showing another thread mounts this afresh (`key={threadId}`), so one thread's items
 * never show under another.
 */
export function useThread(threadId: string): LiveThread {
  const [state, setState] = useState<LiveThread>({ items: [], writing: "" });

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
        onReconnect: () => {
          setState((now) => ({ ...now, writing: "" }));
        },
      },
      controller.signal,
    );
    return () => {
      controller.abort();
    };
  }, [threadId]);

  return state;
}
