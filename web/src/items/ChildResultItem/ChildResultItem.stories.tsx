import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import type { ChildResultItem as ChildResultItemData } from "../types";
import { withTeam } from "../withTeam";
import { ChildResultItem } from "./ChildResultItem";

const done: ChildResultItemData = {
  id: "cr1",
  type: "child_result",
  schema_version: 1,
  gist: "All 18 listings rewritten and live.",
  posted_at: "2026-12-03T21:10:00Z",
  agent_id: "juno",
  child_thread: { id: "th-listings", title: "Rewrite the 18 listings" },
  outcome: "done",
  refs: [{ kind: "url", id: "u2", label: "Shop listings" }],
};

const meta = preview.meta({
  title: "Items/Child result",
  component: ChildResultItem,
  decorators: [withTeam],
  parameters: { layout: "padded" },
  args: { item: done },
});

export const Done = meta.story({
  play: async ({ canvas }) => {
    await expect(canvas.getByText("Done")).toBeVisible();
    await expect(canvas.getByText(/All 18 listings/)).toBeVisible();
    await expect(
      canvas.getByRole("link", { name: /Rewrite the 18 listings/ }),
    ).toBeVisible();
  },
});

export const Blocked = meta.story({
  args: {
    item: {
      ...done,
      outcome: "blocked",
      gist: "Etsy wants a new shop photo before it accepts bulk edits.",
      refs: [],
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("Blocked, needs input")).toBeVisible();
  },
});
