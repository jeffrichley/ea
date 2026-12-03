import { expect, test } from "vitest";
import type { ItemOut } from "./client";
import { toItem } from "./toItem";

function out(overrides: Partial<ItemOut>): ItemOut {
  return {
    seq: 1,
    id: "i1",
    thread_id: "t1",
    type: "message",
    schema_version: 1,
    gist: "hello",
    author: "principal",
    body: { text: "hello" },
    created_at: "2026-01-01T00:00:00+00:00",
    ...overrides,
  };
}

test("the principal's message is drawn as theirs", () => {
  expect(toItem(out({}), "assistant")).toMatchObject({
    type: "message",
    author: { kind: "principal" },
    markdown: "hello",
  });
});

test("an agent's message names the agent", () => {
  expect(toItem(out({ author: "assistant" }), "assistant")).toMatchObject({
    author: { kind: "agent", agent_id: "assistant" },
  });
});

test("a failed run becomes an event of the thread's holder", () => {
  const item = toItem(
    out({
      type: "event",
      author: "daemon",
      body: { kind: "run_failed", reason: "boom" },
    }),
    "assistant",
  );

  expect(item).toMatchObject({
    type: "event",
    event: { kind: "run_failed", agent_id: "assistant", reason: "boom" },
  });
});

test("a type or body the PWA can't read is kept as its gist", () => {
  const odd = toItem(
    out({ type: "hologram", gist: "a hologram" }),
    "assistant",
  );
  const empty = toItem(out({ body: {} }), "assistant");

  expect(odd).toMatchObject({ type: "hologram", gist: "a hologram" });
  expect(empty.type).toBe("message");
  expect(empty).not.toHaveProperty("markdown");
});

test("a progress item carries its task, state and latest line", () => {
  const item = toItem(
    out({
      type: "progress",
      author: "assistant",
      body: { task: "Draft the plan", state: "running", text: "Half way" },
    }),
    "assistant",
  );

  expect(item).toMatchObject({
    type: "progress",
    agent_id: "assistant",
    step: "Draft the plan",
    latest: "Half way",
    status: "running",
  });
});
