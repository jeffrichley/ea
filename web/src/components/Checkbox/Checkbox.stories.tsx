import { useState } from "react";
import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Checkbox } from "./Checkbox";

const meta = preview.meta({
  title: "Base/Checkbox",
  component: Checkbox,
  args: { label: "On its own next time", checked: false, onChange: fn() },
});

export const Unchecked = meta.story();
export const Checked = meta.story({ args: { checked: true } });
export const Disabled = meta.story({ args: { disabled: true } });

export const Ticks = meta.story({
  tags: ["!dev"],
  render: function Render(args) {
    const [on, setOn] = useState(false);
    return <Checkbox {...args} checked={on} onChange={setOn} />;
  },
  play: async ({ canvas, userEvent }) => {
    const box = canvas.getByRole("checkbox", { name: "On its own next time" });
    await userEvent.click(canvas.getByText("On its own next time"));
    await expect(box).toBeChecked();
    await userEvent.click(box);
    await expect(box).not.toBeChecked();
  },
});
