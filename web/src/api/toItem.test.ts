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

test("a progress item is headed by its task's name, not its id", () => {
  const item = toItem(
    out({
      type: "progress",
      author: "assistant",
      body: {
        task: "a2ffb26fca4b401ba1397e483faea945",
        task_name: "Draft the plan",
        state: "running",
        text: "Half way",
      },
    }),
    "assistant",
  );

  expect(item).toMatchObject({
    task_id: "a2ffb26fca4b401ba1397e483faea945",
    step: "Draft the plan",
  });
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

const approvalBody = {
  task_id: "k1",
  action: {
    kind: "mail.send",
    summary: "Email Dr. Okafor",
    target: "Dr. Okafor's office",
    acts_as: "you",
    payload: "Can we move to Friday?",
    payload_editable: true,
  },
  why: "Tuesday clashes",
  needed_by: null,
  state: "open",
  answer: null,
};

test("an approval request carries its action, why and state", () => {
  const item = toItem(
    out({
      type: "approval_request",
      author: "assistant",
      body: approvalBody,
    }),
    "assistant",
  );

  expect(item).toMatchObject({
    type: "approval_request",
    agent_id: "assistant",
    why: "Tuesday clashes",
    state: "open",
    answer: null,
    action: { kind: "mail.send", acts_as: "you", payload_editable: true },
  });
});

test("an answered approval keeps the decision and the edited text", () => {
  const item = toItem(
    out({
      type: "approval_request",
      author: "assistant",
      body: {
        ...approvalBody,
        state: "answered",
        answer: {
          by: "principal",
          at: "2026-01-01T10:00:00+00:00",
          via: "pwa",
          decision: "approved",
          edited_payload: "Friday, please.",
          standing_rule_scope: null,
        },
      },
    }),
    "assistant",
  );

  expect(item).toMatchObject({
    state: "answered",
    answer: {
      decision: "approved",
      edited_payload: "Friday, please.",
      via: "pwa",
    },
  });
});

test("a choice carries its options, the recommended one and its answer", () => {
  const item = toItem(
    out({
      type: "choice",
      author: "assistant",
      body: {
        task_id: "k2",
        question: "Which flight?",
        options: [
          { id: "1", label: "Morning", detail: "07:10" },
          { id: "2", label: "Evening", detail: null },
        ],
        recommended_option_id: "1",
        allow_something_else: true,
        state: "answered",
        answer: {
          by: "principal",
          at: "2026-01-01T10:00:00+00:00",
          via: "pwa",
          something_else: "13:00",
        },
      },
    }),
    "assistant",
  );

  expect(item).toMatchObject({
    type: "choice",
    question: "Which flight?",
    recommended_option_id: "1",
    allow_something_else: true,
    answer: { something_else: "13:00" },
  });
});

test("an ask with a body the PWA can't read is kept as its gist", () => {
  const odd = toItem(out({ type: "choice", body: {} }), "assistant");

  expect(odd).not.toHaveProperty("question");
});

test("a progress item settled by its task reads cancelled or blocked", () => {
  const settled = (state: string) =>
    toItem(
      out({
        type: "progress",
        author: "assistant",
        body: { task: "t1", task_name: "Report", state, text: "x" },
      }),
      "assistant",
    );

  expect(settled("cancelled")).toMatchObject({ status: "cancelled" });
  expect(settled("blocked")).toMatchObject({ status: "blocked" });
});

test("the daemon's own notes become plain events carrying their gist", () => {
  const note = (kind: string, gist: string) =>
    toItem(
      out({ type: "event", author: "daemon", gist, body: { kind } }),
      "assistant",
    );

  expect(note("run_stopped", "You stopped the run")).toMatchObject({
    type: "event",
    event: { kind: "note", text: "You stopped the run" },
  });
  expect(note("limit_hit", "Usage limit reached")).toMatchObject({
    event: { kind: "note", text: "Usage limit reached" },
  });
});

test("an item of a known type the PWA can't read is marked unreadable", () => {
  const odd = toItem(
    out({ type: "event", gist: "a new kind", body: { kind: "teleported" } }),
    "assistant",
  );

  expect(odd).toMatchObject({ unreadable: true, gist: "a new kind" });
});

const secretBody = {
  task_id: "k5",
  state: "open",
  name: "agentmail-api-key",
  why: "Pepper's mailbox needs it",
  unlocks: "Pepper's own mailbox",
  help_url: "https://agentmail.to/keys",
  act: true,
  method: { kind: "paste" },
  needed_by: null,
  answer: null,
};

test("a secret request carries its name, why, unlocks and method", () => {
  const item = toItem(
    out({ type: "secret_request", author: "pepper", body: secretBody }),
    "assistant",
  );

  expect(item).toMatchObject({
    type: "secret_request",
    agent_id: "pepper",
    name: "agentmail-api-key",
    unlocks: "Pepper's own mailbox",
    help_url: "https://agentmail.to/keys",
    act: true,
    method: { kind: "paste" },
    state: "open",
    answer: null,
  });
});

test("an answered secret request is supplied or declined by how it was answered", () => {
  const answered = (how: string) =>
    toItem(
      out({
        type: "secret_request",
        body: {
          ...secretBody,
          state: "answered",
          answer: {
            by: "principal",
            at: "2026-01-01T09:00:00+00:00",
            via: "pwa",
            how,
          },
        },
      }),
      "assistant",
    );

  expect(answered("supplied")).toMatchObject({
    state: "supplied",
    answer: { how: "supplied" },
  });
  expect(answered("declined")).toMatchObject({ state: "declined" });
  expect(answered("linked")).toMatchObject({ state: "supplied" });
});

test("a help link that is not http(s) is dropped", () => {
  const item = toItem(
    out({
      type: "secret_request",
      body: { ...secretBody, help_url: "javascript:alert(1)" },
    }),
    "assistant",
  );

  expect(item).toMatchObject({ type: "secret_request", help_url: null });
});

test("a secret request whose body can't be read is drawn as its gist", () => {
  const odd = toItem(out({ type: "secret_request", body: {} }), "assistant");

  expect(odd).toMatchObject({ unreadable: true });
});

test("a Google connect request carries the account and how far it reaches", () => {
  const item = toItem(
    out({
      type: "secret_request",
      body: {
        ...secretBody,
        name: "google-me-read",
        method: {
          kind: "connect",
          provider: "Google",
          account: "me",
          access: "read",
        },
      },
    }),
    "assistant",
  );

  expect(item).toMatchObject({
    method: {
      kind: "connect",
      provider: "Google",
      account: "me",
      access: "read",
    },
  });
});
