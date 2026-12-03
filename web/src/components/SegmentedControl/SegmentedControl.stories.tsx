import { useState } from "react";
import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { SegmentedControl } from "./SegmentedControl";

const options = [
  { value: "careful", label: "Careful" },
  { value: "balanced", label: "Balanced" },
  { value: "trusting", label: "Trusting" },
] as const;

const meta = preview.meta({
  title: "Base/SegmentedControl",
  component: SegmentedControl,
  parameters: { layout: "padded" },
  args: { label: "Autonomy", options, value: "balanced", onChange: fn() },
});

export const MiddleSelected = meta.story({
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("radiogroup", { name: "Autonomy" }),
    ).toBeVisible();
    await expect(canvas.getByRole("radio", { name: "Balanced" })).toBeChecked();
  },
});

export const FirstSelected = meta.story({ args: { value: "careful" } });

export const Picks = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("radio", { name: "Trusting" }));
    await expect(args.onChange).toHaveBeenCalledWith("trusting");
  },
});

export const Controlled = meta.story({
  tags: ["!dev"],
  render: function Render(args) {
    const [value, setValue] = useState<string>("balanced");
    return <SegmentedControl {...args} value={value} onChange={setValue} />;
  },
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("radio", { name: "Careful" }));
    await expect(canvas.getByRole("radio", { name: "Careful" })).toBeChecked();
    await expect(
      canvas.getByRole("radio", { name: "Balanced" }),
    ).not.toBeChecked();
  },
});
