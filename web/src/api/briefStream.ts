import { SseParser } from "./sse";
import { apiUrl } from "./url";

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
 * Follows the daemon's brief stream until `signal` aborts, calling `onChange` after
 * every write to the store, and again on each reopening after a drop (what changed
 * meanwhile is unknown). The first opening is not a change: the caller has loaded.
 */
export async function followBrief(
  onChange: () => void,
  signal: AbortSignal,
): Promise<void> {
  let opened = false;
  // A function, so the compiler doesn't take the flag as fixed across the awaits.
  const aborted = () => signal.aborted;
  while (!aborted()) {
    try {
      const response = await fetch(apiUrl("/brief/stream"), {
        headers: { Accept: "text/event-stream" },
        signal,
      });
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
          if (event.event === "changed") onChange();
          else if (event.event === "hello") {
            if (opened) onChange();
            opened = true;
          }
        }
      }
    } catch {
      // Dropped, refused or aborted: the loop's condition and the wait below decide.
    }
    if (aborted()) return;
    await sleep(RETRY_MS, signal);
  }
}
