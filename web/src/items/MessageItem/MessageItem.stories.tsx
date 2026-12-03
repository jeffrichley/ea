import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import { withTeam } from "../withTeam";
import { MessageItem } from "./MessageItem";

const base = {
  id: "i1",
  schema_version: 1,
  posted_at: "2026-12-03T15:44:00Z",
  attachments: [],
  refs: [],
} as const;

const meta = preview.meta({
  title: "Items/Message",
  component: MessageItem,
  decorators: [withTeam],
  parameters: { layout: "padded" },
});

export const FromAgent = meta.story({
  args: {
    item: {
      ...base,
      type: "message",
      gist: "Wren: starting on the six flagged papers",
      author: { kind: "agent", agent_id: "wren" },
      markdown:
        "Got it, I’ve read Pepper’s brief. I’m starting with the **six papers** I flagged last week:\n\n1. MemGPT, revisited\n2. Episodic memory for agents\n\nMore in `notes/memory.md`.",
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("six papers").tagName).toBe("STRONG");
    await expect(canvas.getAllByRole("listitem")).toHaveLength(2);
  },
});

export const FromYou = meta.story({
  args: {
    item: {
      ...base,
      type: "message",
      gist: "You: can the listings be updated by Friday?",
      author: { kind: "principal" },
      markdown: "@Juno can the listings be updated by Friday either way?",
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/listings be updated/)).toBeVisible();
  },
});

export const WithAttachmentsAndRefs = meta.story({
  args: {
    item: {
      ...base,
      type: "message",
      gist: "Juno: the two crease photos",
      author: { kind: "agent", agent_id: "juno" },
      markdown:
        "The buyer sent two photos. Both show the crease on the corner.",
      attachments: [
        {
          id: "a1",
          name: "crease-front.jpg",
          media_type: "image/jpeg",
          size_bytes: 482_000,
          url: "/threads/t1/attachments/a1",
        },
        {
          id: "a2",
          name: "crease-back.jpg",
          media_type: "image/jpeg",
          size_bytes: 1_730_000,
        },
      ],
      refs: [
        { kind: "task", id: "t212", label: "Refund #4417" },
        { kind: "url", id: "u1", label: "Etsy order page" },
      ],
    },
  },
  play: async ({ canvas }) => {
    const files = canvas.getByRole("list", { name: "Attachments" });
    await expect(files).toHaveTextContent("crease-front.jpg");
    await expect(
      canvas.getByRole("link", { name: "crease-front.jpg" }),
    ).toHaveAttribute("href", "/threads/t1/attachments/a1");
    const refs = canvas.getByRole("list", { name: "Refs" });
    await expect(refs).toHaveTextContent("Refund #4417");
  },
});

export const RawHtmlIsNotRendered = meta.story({
  tags: ["!dev"],
  args: {
    item: {
      ...base,
      type: "message",
      gist: "Wren: a page",
      author: { kind: "agent", agent_id: "wren" },
      markdown:
        "Look: <button>click me</button> ![tracker](https://example.com/p.png)",
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.queryByRole("button")).toBeNull();
    await expect(canvas.queryByRole("img", { name: "tracker" })).toBeNull();
  },
});
