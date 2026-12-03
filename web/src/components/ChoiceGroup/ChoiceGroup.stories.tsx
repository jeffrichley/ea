import { useState } from "react";
import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { ChoiceGroup } from "./ChoiceGroup";

const options = [
  {
    value: "dec12",
    label: "Dec 12, 23:59 AoE",
    detail: "From the workshop’s call for papers, read Nov 3",
  },
  {
    value: "dec15",
    label: "Dec 15, 23:59 AoE",
    detail: "From an email thread with your co-author, Nov 21",
  },
] as const;

const meta = preview.meta({
  title: "Base/ChoiceGroup",
  component: ChoiceGroup,
  parameters: { layout: "padded" },
  args: {
    label: "Which deadline is right?",
    options,
    value: "dec12",
    onChange: fn(),
  },
});

export const FirstChosen = meta.story({
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("radiogroup", { name: "Which deadline is right?" }),
    ).toBeVisible();
    await expect(canvas.getByRole("radio", { name: /Dec 12/ })).toBeChecked();
  },
});

export const WithRecommended = meta.story({
  args: { recommended: "dec15" },
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("radio", { name: /Dec 15.*Recommended/ }),
    ).toBeVisible();
    await expect(
      canvas.getByRole("radio", { name: /Dec 12/ }),
    ).not.toHaveAccessibleName(/Recommended/);
  },
});

export const NoRecommended = meta.story({
  tags: ["!dev"],
  play: async ({ canvas }) => {
    await expect(canvas.queryByText("Recommended")).toBeNull();
  },
});

export const NoneChosen = meta.story({ args: { value: undefined } });

export const LabelsOnly = meta.story({
  args: {
    options: [
      { value: "a", label: "Refund in full" },
      { value: "b", label: "Refund half and resend" },
    ],
    value: "a",
  },
});

export const Chooses = meta.story({
  tags: ["!dev"],
  render: function Render(args) {
    const [value, setValue] = useState<string | undefined>("dec12");
    return <ChoiceGroup {...args} value={value} onChange={setValue} />;
  },
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByText("Dec 15, 23:59 AoE"));
    await expect(canvas.getByRole("radio", { name: /Dec 15/ })).toBeChecked();
  },
});
