import { http, HttpResponse } from "msw";
import type { ItemOut, ThreadOut } from "../api/client";
import { server } from "./server";

export function thread(overrides: Partial<ThreadOut> = {}): ThreadOut {
  return {
    id: "t1",
    title: "Plan the week",
    holder: "assistant",
    created_at: "2026-01-01T09:00:00+00:00",
    updated_at: "2026-01-01T09:05:00+00:00",
    latest_gist: "Here is the plan",
    ...overrides,
  };
}

export function item(seq: number, overrides: Partial<ItemOut> = {}): ItemOut {
  return {
    seq,
    id: `i${String(seq)}`,
    thread_id: "t1",
    type: "message",
    schema_version: 1,
    gist: "hello",
    author: "principal",
    body: { text: "hello" },
    created_at: "2026-01-01T09:00:00+00:00",
    ...overrides,
  };
}

/** A thread's stream the test drives: send frames, then end it. */
export class FakeStream {
  private controller: ReadableStreamDefaultController<Uint8Array> | null = null;
  private readonly encoder = new TextEncoder();
  /** The `after` of each time the PWA opened the stream. */
  readonly opened: string[] = [];

  send(event: string, data: unknown, id?: number): void {
    const head = id === undefined ? "" : `id: ${String(id)}\n`;
    this.write(`${head}event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
  }

  write(text: string): void {
    this.controller?.enqueue(this.encoder.encode(text));
  }

  end(): void {
    this.controller?.close();
    this.controller = null;
  }

  /** Answer `GET /threads/:id/stream` from this stream. */
  serve(threadId = "t1"): void {
    server.use(
      http.get(`*/threads/${threadId}/stream`, ({ request }) => {
        this.opened.push(new URL(request.url).searchParams.get("after") ?? "");
        const body = new ReadableStream<Uint8Array>({
          start: (controller) => {
            this.controller = controller;
            this.write(": subscribed\n\n");
          },
        });
        return new HttpResponse(body, {
          headers: { "Content-Type": "text/event-stream" },
        });
      }),
    );
  }
}
