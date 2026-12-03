import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import type { HandoffItem as HandoffItemData } from "../types";
import { withTeam } from "../withTeam";
import { HandoffItem } from "./HandoffItem";

const handoff: HandoffItemData = {
  id: "h1",
  type: "handoff",
  schema_version: 1,
  gist: "Pepper handed the thread to Wren",
  posted_at: "2026-12-03T15:40:00Z",
  from: { kind: "agent", agent_id: "pepper" },
  to_agent_id: "wren",
  reason: "Research is Wren’s area.",
  brief: {
    gist: "Jeff wants what’s new on agent memory, 2026 only, for the paper’s related work.",
    refs: [{ kind: "task", id: "t212", label: "Ledger #212" }],
  },
  auto_written: false,
  messages_before: 2,
};

const meta = preview.meta({
  title: "Items/Handoff",
  component: HandoffItem,
  decorators: [withTeam],
  parameters: { layout: "padded" },
  args: { item: handoff },
});

export const ByAgent = meta.story({
  play: async ({ canvas, userEvent }) => {
    await expect(
      canvas.getByText(/Pepper handed this thread to/),
    ).toHaveTextContent("Wren");
    await userEvent.click(canvas.getByText("Brief for Wren"));
    await expect(canvas.getByText(/agent memory, 2026 only/)).toBeVisible();
    await expect(canvas.getByText(/Research is Wren’s area/)).toBeVisible();
  },
});

export const ByYou = meta.story({
  args: { item: { ...handoff, from: { kind: "principal" } } },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/You handed this thread to/)).toBeVisible();
  },
});

export const AutoWrittenBrief = meta.story({
  args: { item: { ...handoff, auto_written: true } },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("Written by ea")).toBeVisible();
  },
});
