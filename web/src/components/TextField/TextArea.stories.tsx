import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { TextArea } from "./TextArea";

const meta = preview.meta({
  title: "Base/TextArea",
  component: TextArea,
  parameters: { layout: "padded" },
  args: { label: "Message", placeholder: "Write to Wren", onChange: fn() },
});

export const Empty = meta.story();

export const Typing = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.type(
      canvas.getByRole("textbox", { name: "Message" }),
      "ok",
    );
    await expect(args.onChange).toHaveBeenCalledTimes(2);
  },
});

export const Filled = meta.story({
  args: {
    defaultValue:
      "Focus on 2026. Start with the six papers you flagged last week.",
  },
});

export const HiddenLabel = meta.story({ args: { hideLabel: true } });

export const WithHint = meta.story({
  args: { hint: "Enter sends; Shift+Enter starts a new line." },
});

export const Invalid = meta.story({
  args: { error: "A message can’t be empty." },
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("textbox", { name: "Message" }),
    ).toBeInvalid();
  },
});

export const Disabled = meta.story({ args: { disabled: true } });
