import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Toast } from "./Toast";

const meta = preview.meta({
  title: "Base/Toast",
  component: Toast,
  args: { children: "Refunded order #4417" },
});

export const MessageOnly = meta.story({
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("status")).toHaveTextContent(
      "Refunded order #4417",
    );
  },
});

export const WithAction = meta.story({
  args: { actionLabel: "Undo", onAction: fn() },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Undo" }));
    await expect(args.onAction).toHaveBeenCalledOnce();
  },
});
