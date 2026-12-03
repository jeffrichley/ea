import { useState } from "react";
import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Switch } from "./Switch";

const meta = preview.meta({
  title: "Base/Switch",
  component: Switch,
  parameters: { layout: "padded" },
  args: { label: "Learn from what I approve", checked: false, onChange: fn() },
});

export const Off = meta.story({
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("switch", { name: "Learn from what I approve" }),
    ).not.toBeChecked();
  },
});

export const On = meta.story({
  args: { checked: true },
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("switch")).toBeChecked();
  },
});

export const Disabled = meta.story({ args: { disabled: true } });

export const Flips = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("switch"));
    await expect(args.onChange).toHaveBeenCalledWith(true);
  },
});

export const Controlled = meta.story({
  tags: ["!dev"],
  render: function Render(args) {
    const [on, setOn] = useState(false);
    return <Switch {...args} checked={on} onChange={setOn} />;
  },
  play: async ({ canvas, userEvent }) => {
    const sw = canvas.getByRole("switch");
    await userEvent.click(sw);
    await expect(sw).toBeChecked();
    await userEvent.keyboard(" ");
    await expect(sw).not.toBeChecked();
  },
});
