import type {
  Attachment,
  EventDetail,
  Item,
  UnknownItem,
} from "../items/types";
import { attachmentUrl, type ItemOut } from "./client";
import { toApproval, toChoice, toSecret } from "./toAsk";

/**
 * The daemon's item, as the item components draw it. A type the daemon posts that
 * this PWA has no component for yet (or a body it can't read) comes back as an
 * `UnknownItem`, drawn as its gist.
 *
 * `holder` is the agent holding the thread, which the daemon's own events speak for.
 */
const PROGRESS_STATES = [
  "running",
  "done",
  "failed",
  "cancelled",
  "blocked",
] as const;

function isProgressState(
  value: unknown,
): value is (typeof PROGRESS_STATES)[number] {
  return PROGRESS_STATES.some((state) => state === value);
}

export function toItem(out: ItemOut, holder: string): Item | UnknownItem {
  const base = {
    id: out.id,
    schema_version: out.schema_version,
    gist: out.gist,
    posted_at: out.created_at,
  };
  if (out.type === "message" && typeof out.body.text === "string") {
    return {
      ...base,
      type: "message",
      author:
        out.author === "principal"
          ? { kind: "principal" }
          : { kind: "agent", agent_id: out.author },
      markdown: out.body.text,
      attachments: toAttachments(out),
      refs: [],
    };
  }
  if (out.type === "progress") {
    const { task, task_name, state, text } = out.body;
    if (
      typeof task === "string" &&
      typeof text === "string" &&
      isProgressState(state)
    ) {
      return {
        ...base,
        type: "progress",
        agent_id: out.author,
        task_id: task,
        step: typeof task_name === "string" ? task_name : task,
        percent: null,
        latest: text,
        status: state,
      };
    }
  }
  if (out.type === "approval_request" || out.type === "choice") {
    const ask =
      out.type === "choice" ? toChoice(out, base) : toApproval(out, base);
    if (ask !== null) return ask;
  }
  if (out.type === "secret_request") {
    const ask = toSecret(out, base);
    if (ask !== null) return ask;
  }
  if (out.type === "event") {
    const event = toEvent(out.body, out.gist, holder);
    if (event !== null) return { ...base, type: "event", event };
  }
  // A known type whose body this PWA can't read is drawn as its gist, like an unknown one.
  return { ...base, type: out.type, unreadable: true };
}

/** The daemon's notes that need nothing but their gist to read. */
const NOTES = ["run_stopped", "limit_hit", "compact_failed"];

function toEvent(
  body: Record<string, unknown>,
  gist: string,
  holder: string,
): EventDetail | null {
  if (body.kind === "run_failed" && typeof body.reason === "string") {
    return { kind: "run_failed", agent_id: holder, reason: body.reason };
  }
  if (typeof body.kind === "string" && NOTES.includes(body.kind)) {
    return { kind: "note", text: gist };
  }
  return null;
}

function toAttachments(out: ItemOut): Attachment[] {
  const listed = out.body.attachments;
  if (!Array.isArray(listed)) return [];
  return listed.flatMap((entry: unknown) => {
    const a = entry as Record<string, unknown>;
    if (
      typeof a.id !== "string" ||
      typeof a.name !== "string" ||
      typeof a.media_type !== "string" ||
      typeof a.size_bytes !== "number"
    ) {
      return [];
    }
    return [
      {
        id: a.id,
        name: a.name,
        media_type: a.media_type,
        size_bytes: a.size_bytes,
        url: attachmentUrl(out.thread_id, a.id),
      },
    ];
  });
}
