import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import { ProgressBar } from "./ProgressBar";

const meta = preview.meta({
  title: "Base/ProgressBar",
  component: ProgressBar,
  parameters: { layout: "padded" },
  args: { label: "Literature notes", value: 66 },
});

export const Partway = meta.story({
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("progressbar", { name: "Literature notes" }),
    ).toHaveAttribute("aria-valuenow", "66");
  },
});
export const Starting = meta.story({ args: { value: 0 } });
export const Done = meta.story({ args: { value: 100 } });
export const OutOfRange = meta.story({
  tags: ["!dev"],
  args: { value: 140 },
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("progressbar")).toHaveAttribute(
      "aria-valuenow",
      "100",
    );
  },
});
