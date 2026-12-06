import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import type { Item, UnknownItem } from "../types";
import { withTeam } from "../withTeam";
import { ThreadItem } from "./ThreadItem";

const posted_at = "2026-12-03T15:40:00Z";

const meta = preview.meta({
  title: "Items/Thread item",
  component: ThreadItem,
  decorators: [withTeam],
  parameters: { layout: "padded" },
  args: {
    onApprovalAnswer: fn(),
    onChoiceAnswer: fn(),
    onSecretSupply: fn(),
    onSecretDecline: fn(),
  },
});

const unknown: UnknownItem = {
  id: "u1",
  type: "poll",
  schema_version: 1,
  gist: "Juno started a poll: which cover for the zine?",
  posted_at,
};

export const UnknownTypeShowsItsGist = meta.story({
  args: { item: unknown },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/which cover for the zine/)).toBeVisible();
  },
});

export const UnreadableKnownTypeShowsItsGist = meta.story({
  args: {
    item: {
      id: "e9",
      type: "event",
      schema_version: 1,
      gist: "Something the daemon noted",
      posted_at,
      unreadable: true,
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Something the daemon noted/)).toBeVisible();
  },
});

export const NewerSchemaShowsItsGist = meta.story({
  args: {
    item: {
      id: "m9",
      type: "message",
      schema_version: 99,
      gist: "Wren: a message this app is too old to draw",
      posted_at,
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/too old to draw/)).toBeVisible();
  },
});

export const RoutesAnAnswerWithItsItem = meta.story({
  tags: ["!dev"],
  args: {
    item: {
      id: "c7",
      type: "choice",
      schema_version: 1,
      gist: "Moss: which quote?",
      posted_at,
      agent_id: "moss",
      question: "Which gutter quote?",
      options: [
        { id: "a", label: "Clearline", detail: null },
        { id: "b", label: "Summit", detail: null },
      ],
      recommended_option_id: "a",
      allow_something_else: false,
      state: "open",
      answer: null,
    },
  },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Choose" }));
    await expect(args.onChoiceAnswer).toHaveBeenCalledWith("c7", {
      option_id: "a",
    });
  },
});

export const RoutesAnApprovalWithItsItem = meta.story({
  tags: ["!dev"],
  args: {
    item: {
      id: "a3",
      type: "approval_request",
      schema_version: 1,
      gist: "Juno: refund?",
      posted_at,
      agent_id: "juno",
      action: {
        kind: "shop.refund",
        summary: "Refund order #4417",
        target: "order #4417",
        acts_as: "agent",
        payload: null,
        payload_editable: false,
      },
      why: "Shipping damage.",
      waited_because: { kind: "no_rule" },
      proposed_rule_scope: null,
      needed_by: null,
      state: "open",
      answer: null,
    },
  },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Decline" }));
    await expect(args.onApprovalAnswer).toHaveBeenCalledWith("a3", {
      decision: "declined",
    });
  },
});

export const RoutesASecretWithItsItem = meta.story({
  tags: ["!dev"],
  args: {
    item: {
      id: "s4",
      type: "secret_request",
      schema_version: 1,
      gist: "Pepper needs a key",
      posted_at,
      agent_id: "pepper",
      name: "agentmail_api_key",
      why: "My mailbox moved to the vault.",
      unlocks: "reading the mailbox",
      help_url: null,
      act: false,
      method: { kind: "paste" },
      state: "open",
      answer: null,
    },
  },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.type(canvas.getByLabelText("agentmail_api_key"), "k1");
    await userEvent.click(
      canvas.getByRole("button", { name: "Save to vault" }),
    );
    await expect(args.onSecretSupply).toHaveBeenCalledWith("s4", "k1", []);
    await userEvent.click(canvas.getByRole("button", { name: "Decline" }));
    await expect(args.onSecretDecline).toHaveBeenCalledWith("s4");
  },
});

// A thread with one of each, to see them together.
const thread: (Item | UnknownItem)[] = [
  {
    id: "1",
    type: "message",
    schema_version: 1,
    gist: "You asked for agent-memory reading",
    posted_at,
    author: { kind: "principal" },
    markdown: "Can you get Wren to pull together what’s new on agent memory?",
    attachments: [],
    refs: [],
  },
  {
    id: "2",
    type: "handoff",
    schema_version: 1,
    gist: "Pepper handed the thread to Wren",
    posted_at,
    from: { kind: "agent", agent_id: "pepper" },
    to_agent_id: "wren",
    reason: "Research is Wren’s area.",
    brief: { gist: "Agent memory, 2026 only, for related work.", refs: [] },
    auto_written: false,
    messages_before: 1,
  },
  {
    id: "3",
    type: "event",
    schema_version: 1,
    gist: "Wren holds the thread",
    posted_at,
    event: {
      kind: "holder_changed",
      by: { kind: "agent", agent_id: "pepper" },
      from_agent_id: "pepper",
      to_agent_id: "wren",
    },
  },
  {
    id: "4",
    type: "progress",
    schema_version: 1,
    gist: "Wren: reading",
    posted_at,
    agent_id: "wren",
    task_id: "t212",
    step: "Reading the flagged papers",
    percent: 40,
    latest: "2 of 6 read",
    status: "running",
  },
  {
    id: "5",
    type: "choice",
    schema_version: 1,
    gist: "Wren: which deadline?",
    posted_at,
    agent_id: "wren",
    question: "Which workshop deadline is right?",
    options: [
      { id: "d12", label: "Dec 12, 23:59 AoE", detail: "From the CfP" },
      { id: "d15", label: "Dec 15, 23:59 AoE", detail: "From your co-author" },
    ],
    recommended_option_id: "d12",
    allow_something_else: true,
    state: "open",
    answer: null,
  },
  {
    id: "6",
    type: "mention_answer",
    schema_version: 1,
    gist: "Juno answered",
    posted_at,
    agent_id: "juno",
    mention_id: "m1",
    answer: "Yes, the listings are done by Friday.",
    not_taking_over: true,
  },
  unknown,
];

export const AThread = meta.story({
  args: { item: unknown },
  render: (args) => (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "var(--space-4)",
      }}
    >
      {thread.map((item) => (
        <ThreadItem key={item.id} {...args} item={item} />
      ))}
    </div>
  ),
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/handed this thread to/)).toBeVisible();
    await expect(
      canvas.getByRole("radiogroup", { name: /workshop deadline/ }),
    ).toBeVisible();
  },
});
