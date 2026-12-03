import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import { SectionHeader } from "./SectionHeader";

const meta = preview.meta({
  title: "Base/SectionHeader",
  component: SectionHeader,
  parameters: { layout: "padded" },
  args: { title: "Needs you", count: 5 },
});

export const Heading = meta.story({
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("heading", { level: 2, name: /Needs you/ }),
    ).toBeVisible();
  },
});

export const HeadingWithNote = meta.story({
  args: { title: "Done for you", count: undefined, note: "since this morning" },
});

export const HeadingWithAction = meta.story({
  args: {
    title: "What the team is moving",
    count: 4,
    action: <a href="#ledger">Open Ledger</a>,
  },
});

export const Label = meta.story({
  args: { variant: "label", title: "Waiting on you", count: 5 },
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("heading", { level: 3, name: /Waiting on you/ }),
    ).toBeVisible();
  },
});

export const LabelNoCount = meta.story({
  args: { variant: "label", title: "Workforce", count: undefined },
});
