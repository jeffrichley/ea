import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import type { ProgressItem as ProgressItemData } from "../types";
import { withTeam } from "../withTeam";
import { ProgressItem } from "./ProgressItem";

const running: ProgressItemData = {
  id: "p1",
  type: "progress",
  schema_version: 1,
  gist: "Wren: reading papers, 4 of 6",
  posted_at: "2026-12-03T15:50:00Z",
  agent_id: "wren",
  task_id: "t212",
  step: "Reading the flagged papers",
  percent: 66,
  latest: "4 of 6 read · MemGPT revisited next",
  status: "running",
};

const meta = preview.meta({
  title: "Items/Progress",
  component: ProgressItem,
  decorators: [withTeam],
  parameters: { layout: "padded" },
  args: { item: running },
});

export const Running = meta.story({
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("progressbar")).toHaveAttribute(
      "aria-valuenow",
      "66",
    );
    await expect(canvas.getByText(/4 of 6 read/)).toBeVisible();
  },
});

export const RunningWithoutPercent = meta.story({
  args: { item: { ...running, percent: null } },
  play: async ({ canvas }) => {
    await expect(canvas.queryByRole("progressbar")).toBeNull();
    await expect(canvas.getByText("Working")).toBeVisible();
  },
});

export const Done = meta.story({
  args: {
    item: { ...running, status: "done", percent: 100, latest: "All 6 read" },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("Done")).toBeVisible();
    await expect(canvas.queryByRole("progressbar")).toBeNull();
  },
});

export const Failed = meta.story({
  args: {
    item: {
      ...running,
      status: "failed",
      latest: "The arXiv mirror timed out three times",
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("Failed")).toBeVisible();
    await expect(canvas.getByText(/timed out/)).toBeVisible();
  },
});

export const Cancelled = meta.story({
  args: { item: { ...running, status: "cancelled", latest: "Cancelled" } },
  play: async ({ canvas }) => {
    await expect(
      canvas.getByText("Cancelled", { selector: "span" }),
    ).toBeVisible();
    await expect(canvas.queryByRole("progressbar")).toBeNull();
  },
});

export const Blocked = meta.story({
  args: {
    item: { ...running, status: "blocked", latest: "No access to the archive" },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("Blocked")).toBeVisible();
    await expect(canvas.getByText(/No access/)).toBeVisible();
  },
});
