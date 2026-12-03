import type { EventDetail, Item, UnknownItem } from "../items/types";
import type { ItemOut } from "./client";

/**
 * The daemon's item, as the item components draw it. A type the daemon posts that
 * this PWA has no component for yet (or a body it can't read) comes back as an
 * `UnknownItem`, drawn as its gist.
 *
 * `holder` is the agent holding the thread, which the daemon's own events speak for.
 */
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
      attachments: [],
      refs: [],
    };
  }
  if (out.type === "progress") {
    const { task, state, text } = out.body;
    if (
      typeof task === "string" &&
      typeof text === "string" &&
      (state === "running" || state === "done" || state === "failed")
    ) {
      return {
        ...base,
        type: "progress",
        agent_id: out.author,
        task_id: task,
        step: task,
        percent: null,
        latest: text,
        status: state,
      };
    }
  }
  if (out.type === "event") {
    const event = toEvent(out.body, holder);
    if (event !== null) return { ...base, type: "event", event };
  }
  return { ...base, type: out.type };
}

function toEvent(
  body: Record<string, unknown>,
  holder: string,
): EventDetail | null {
  if (body.kind === "run_failed" && typeof body.reason === "string") {
    return { kind: "run_failed", agent_id: holder, reason: body.reason };
  }
  return null;
}
