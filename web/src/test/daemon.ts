import { http, HttpResponse } from "msw";
import type {
  BriefOut,
  ItemOut,
  RunOut,
  TaskOut,
  ThreadOut,
} from "../api/client";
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

/** A task as `GET /tasks` answers. */
export function task(overrides: Partial<TaskOut> = {}): TaskOut {
  return {
    id: "k1",
    name: "Read the papers",
    kind: "task",
    assignee: "assistant",
    requester: "assistant",
    status: "done",
    brief: "",
    due: null,
    not_before: null,
    not_before_reason: null,
    thread_id: null,
    parent_id: null,
    result_gist: null,
    result_refs: [],
    block_reason: null,
    max_turns: null,
    max_seconds: null,
    model: null,
    created_at: "2026-01-01T09:00:00+00:00",
    updated_at: "2026-01-01T09:30:00+00:00",
    blocked_by: [],
    ...overrides,
  };
}

export function run(overrides: Partial<RunOut> = {}): RunOut {
  return {
    id: "r1",
    task_id: "k1",
    agent: "assistant",
    kind: "worker",
    trigger: "task",
    model: null,
    started_at: "2026-01-01T09:00:00+00:00",
    ended_at: "2026-01-01T09:30:00+00:00",
    turns: 3,
    input_tokens: 0,
    output_tokens: 0,
    cost_usd: null,
    outcome: "done",
    error_gist: null,
    session_id: null,
    transcript: null,
    ...overrides,
  };
}

/** The ledger as the daemon holds it: the list, and each task's runs. */
export function ledgerHas(
  tasks: readonly TaskOut[],
  runs: readonly RunOut[] = [],
): void {
  server.use(
    http.get("*/tasks", () => HttpResponse.json(tasks)),
    http.get("*/tasks/:id", ({ params }) => {
      const found = tasks.find((t) => t.id === params.id);
      if (found === undefined) return new HttpResponse(null, { status: 404 });
      return HttpResponse.json({
        ...found,
        runs: runs.filter((r) => r.task_id === found.id),
      });
    }),
  );
}

/** A thread's stream the test drives: send frames, then end it. */
export class FakeStream {
  protected controller: ReadableStreamDefaultController<Uint8Array> | null =
    null;
  private readonly encoder = new TextEncoder();
  /** The `after` of each time the PWA opened the stream. */
  readonly opened: string[] = [];

  send(event: string, data: unknown, id?: number): void {
    const head = id === undefined ? "" : `id: ${String(id)}\n`;
    this.write(`${head}event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
  }

  protected attach(
    controller: ReadableStreamDefaultController<Uint8Array>,
  ): void {
    this.controller = controller;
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

/** The Home brief as `GET /brief` answers: empty unless a test fills a part. */
export function brief(parts: Partial<BriefOut> = {}): BriefOut {
  return {
    asks: [],
    held: [],
    failures: [],
    notices: [],
    moving: [],
    done: [],
    ...parts,
  };
}

/** `GET /brief` answers with `answer` until the test calls this again. */
export function briefIs(answer: BriefOut): void {
  server.use(http.get("*/brief", () => HttpResponse.json(answer)));
}

/** The brief's change stream, driven like a thread's: `send("changed", {})`. */
export class FakeBriefStream extends FakeStream {
  override serve(): void {
    server.use(
      http.get("*/brief/stream", () => {
        const body = new ReadableStream<Uint8Array>({
          start: (controller) => {
            this.attach(controller);
            this.send("hello", {});
          },
        });
        return new HttpResponse(body, {
          headers: { "Content-Type": "text/event-stream" },
        });
      }),
    );
  }
}
