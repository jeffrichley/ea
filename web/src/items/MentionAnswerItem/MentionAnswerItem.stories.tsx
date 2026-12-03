import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import { withTeam } from "../withTeam";
import { MentionAnswerItem } from "./MentionAnswerItem";

const base = {
  id: "ma1",
  type: "mention_answer",
  schema_version: 1,
  gist: "Juno answered your @mention",
  posted_at: "2026-12-03T15:46:00Z",
  agent_id: "juno",
  mention_id: "m1",
} as const;

const meta = preview.meta({
  title: "Items/Mention answer",
  component: MentionAnswerItem,
  decorators: [withTeam],
  parameters: { layout: "padded" },
});

export const Answer = meta.story({
  args: {
    item: {
      ...base,
      answer: "Yes. **11 of 18** are rewritten and the rest are done tonight.",
      not_taking_over: true,
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/didn’t take the thread/)).toBeVisible();
    await expect(canvas.getByText("11 of 18").tagName).toBe("STRONG");
  },
});

export const WorkInAChildThread = meta.story({
  args: {
    item: {
      ...base,
      child_thread: { id: "th-listings", title: "Rewrite the 18 listings" },
    },
  },
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("link", { name: /Rewrite the 18 listings/ }),
    ).toHaveAttribute("href", "/threads/th-listings");
  },
});
