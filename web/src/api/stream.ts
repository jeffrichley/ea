import type { ItemOut } from "./client";
import { SseParser } from "./sse";
import { apiUrl } from "./url";

export interface ThreadStreamHandlers {
  /** A saved item. Replays arrive first, then live ones; a reconnect may repeat some. */
  onItem: (item: ItemOut) => void;
  /** A piece of the reply being written. */
  onDelta: (text: string) => void;
  /** Whether the holder is in a turn: said on connecting, then at each start and end. */
  onTurn: (running: boolean) => void;
  /** The stream dropped and is being reopened: a partial reply is gone. */
  onReconnect: () => void;
}

const RETRY_MS = 1000;

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(timer);
      resolve();
    });
  });
}

/**
 * Follows a thread's stream until `signal` aborts, reopening it after a drop from the
 * last item seen, so no item is missed.
 */
export async function followThread(
  threadId: string,
  handlers: ThreadStreamHandlers,
  signal: AbortSignal,
): Promise<void> {
  let after = 0;
  // A function, so the compiler doesn't take the flag as fixed across the awaits.
  const aborted = () => signal.aborted;
  while (!aborted()) {
    try {
      const response = await fetch(
        apiUrl(`/threads/${threadId}/stream?after=${String(after)}`),
        {
          headers: { Accept: "text/event-stream" },
          signal,
        },
      );
      if (!response.ok || response.body === null) {
        throw new Error(`stream answered ${String(response.status)}`);
      }
      const parser = new SseParser();
      const decoder = new TextDecoder();
      const reader = response.body.getReader();
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        for (const event of parser.push(
          decoder.decode(value, { stream: true }),
        )) {
          if (event.event === "item") {
            const item = JSON.parse(event.data) as ItemOut;
            after = Math.max(after, item.seq);
            handlers.onItem(item);
          } else if (event.event === "delta") {
            handlers.onDelta((JSON.parse(event.data) as { text: string }).text);
          } else if (event.event === "turn") {
            handlers.onTurn(
              (JSON.parse(event.data) as { running: boolean }).running,
            );
          }
        }
      }
    } catch {
      // Dropped, refused or aborted: the loop's condition and the wait below decide.
    }
    if (aborted()) return;
    handlers.onReconnect();
    await sleep(RETRY_MS, signal);
  }
}
