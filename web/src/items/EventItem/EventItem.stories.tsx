import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import type { EventDetail, EventItem as EventItemData } from "../types";
import { withTeam } from "../withTeam";
import { EventItem } from "./EventItem";

function event(detail: EventDetail): EventItemData {
  return {
    id: "e1",
    type: "event",
    schema_version: 1,
    gist: "A thread event",
    posted_at: "2026-12-03T15:40:00Z",
    event: detail,
  };
}

const meta = preview.meta({
  title: "Items/Event",
  component: EventItem,
  decorators: [withTeam],
  parameters: { layout: "padded" },
});

export const HolderChanged = meta.story({
  args: {
    item: event({
      kind: "holder_changed",
      by: { kind: "agent", agent_id: "pepper" },
      from_agent_id: "pepper",
      to_agent_id: "wren",
    }),
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Wren holds this thread now/)).toBeVisible();
  },
});

export const MentionOpened = meta.story({
  args: {
    item: event({ kind: "mention_opened", mention_id: "m1", agent_id: "juno" }),
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/You asked Juno/)).toBeVisible();
  },
});

export const MentionWaiting = meta.story({
  args: {
    item: event({
      kind: "mention_waiting",
      mention_id: "m1",
      agent_id: "juno",
    }),
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Waiting on Juno/)).toBeVisible();
  },
});

export const MentionAnswered = meta.story({
  args: {
    item: event({
      kind: "mention_answered",
      mention_id: "m1",
      agent_id: "juno",
    }),
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Juno answered your @mention/)).toBeVisible();
  },
});

const listings = { id: "th-listings", title: "Rewrite the 18 listings" };

export const ChildThreadOpened = meta.story({
  args: {
    item: event({
      kind: "thread_linked",
      link: "child",
      direction: "to",
      thread: listings,
    }),
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Opened a child thread/)).toBeVisible();
    await expect(
      canvas.getByRole("link", { name: /Rewrite the 18 listings/ }),
    ).toBeVisible();
  },
});

export const OpenedFromParent = meta.story({
  args: {
    item: event({
      kind: "thread_linked",
      link: "child",
      direction: "from",
      thread: { id: "th-sale", title: "Holiday sale" },
    }),
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Opened from/)).toBeVisible();
  },
});

export const SplitOff = meta.story({
  args: {
    item: event({
      kind: "thread_linked",
      link: "split",
      direction: "to",
      thread: listings,
    }),
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Split off into/)).toBeVisible();
  },
});

export const SplitFrom = meta.story({
  args: {
    item: event({
      kind: "thread_linked",
      link: "split",
      direction: "from",
      thread: { id: "th-sale", title: "Holiday sale" },
    }),
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Split from/)).toBeVisible();
  },
});

export const RunFailed = meta.story({
  args: {
    item: event({
      kind: "run_failed",
      agent_id: "wren",
      reason: "the session exited with an error",
    }),
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Wren’s run failed/)).toBeVisible();
  },
});

export const CapHit = meta.story({
  args: {
    item: event({
      kind: "cap_hit",
      agent_id: "juno",
      cap: "today’s spend of $5",
    }),
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Juno hit its cap/)).toBeVisible();
  },
});

export const Note = meta.story({
  args: { item: event({ kind: "note", text: "You stopped the run" }) },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("You stopped the run")).toBeVisible();
  },
});
