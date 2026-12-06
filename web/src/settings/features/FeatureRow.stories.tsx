import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { FeatureRow } from "./FeatureRow";

const meta = preview.meta({
  title: "Settings/FeatureRow",
  component: FeatureRow,
  parameters: { layout: "padded" },
  args: {
    name: "mail",
    state: "off",
    onToggle: fn(),
    onRecheck: fn(),
  },
});

export const Off = meta.story({
  play: async ({ args, canvas, userEvent }) => {
    const sw = canvas.getByRole("switch", { name: "mail" });
    await expect(sw).not.toBeChecked();
    await userEvent.click(sw);
    await expect(args.onToggle).toHaveBeenCalledWith(true);
  },
});

export const Pending = meta.story({
  args: {
    state: "pending",
    missing: "connect a mailbox: `ea secret set mail-<account> --for <agent>`",
  },
  play: async ({ args, canvas, userEvent }) => {
    await expect(canvas.getByText(/connect a mailbox/)).toBeVisible();
    await userEvent.click(canvas.getByRole("button", { name: "Check again" }));
    await expect(args.onRecheck).toHaveBeenCalled();
  },
});

export const On = meta.story({
  args: { state: "on" },
  play: async ({ args, canvas, userEvent }) => {
    const sw = canvas.getByRole("switch", { name: "mail" });
    await expect(sw).toBeChecked();
    await userEvent.click(sw);
    await expect(args.onToggle).toHaveBeenCalledWith(false);
  },
});

export const Busy = meta.story({ args: { state: "on", busy: true } });
