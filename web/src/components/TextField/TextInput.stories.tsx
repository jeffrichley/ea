import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { TextInput } from "./TextInput";

const meta = preview.meta({
  title: "Base/TextInput",
  component: TextInput,
  parameters: { layout: "padded" },
  args: {
    label: "Ask Pepper",
    placeholder: "Ask anything, or hand off a job",
    onChange: fn(),
  },
});

export const Empty = meta.story();

export const Typing = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.type(
      canvas.getByRole("textbox", { name: "Ask Pepper" }),
      "hi",
    );
    await expect(args.onChange).toHaveBeenCalledTimes(2);
  },
});

export const Filled = meta.story({
  args: { defaultValue: "Move the dentist to Thursday" },
});

export const HiddenLabel = meta.story({
  args: { hideLabel: true },
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("textbox", { name: "Ask Pepper" }),
    ).toBeVisible();
  },
});

export const WithHint = meta.story({
  args: { hint: "Pepper hands it to whoever owns the area." },
});

export const Invalid = meta.story({
  args: { defaultValue: "", error: "Say what you need first." },
  play: async ({ canvas }) => {
    const input = canvas.getByRole("textbox", { name: "Ask Pepper" });
    await expect(input).toBeInvalid();
    await expect(input).toHaveAccessibleDescription("Say what you need first.");
  },
});

export const Disabled = meta.story({ args: { disabled: true } });
