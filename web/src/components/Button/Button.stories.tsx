import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Button } from "./Button";

const meta = preview.meta({
  title: "Base/Button",
  component: Button,
  args: { children: "Refund", onClick: fn() },
});

export const Primary = meta.story({ args: { variant: "primary" } });

export const Ghost = meta.story({
  args: { variant: "ghost", children: "Why?" },
});

export const Small = meta.story({ args: { variant: "primary", size: "sm" } });

export const SmallGhost = meta.story({
  args: { variant: "ghost", size: "sm", children: "Not now" },
});

export const Disabled = meta.story({
  args: { variant: "primary", disabled: true },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Refund" }));
    await expect(args.onClick).not.toHaveBeenCalled();
  },
});

export const Clicked = meta.story({
  tags: ["!dev"],
  args: { variant: "primary" },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Refund" }));
    await expect(args.onClick).toHaveBeenCalledOnce();
  },
});
