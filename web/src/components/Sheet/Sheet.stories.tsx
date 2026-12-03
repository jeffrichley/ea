import { useState } from "react";
import { expect, fn, waitFor } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Button } from "../Button/Button";
import { Sheet } from "./Sheet";

const meta = preview.meta({
  title: "Base/Sheet",
  component: Sheet,
  args: {
    open: true,
    title: "How much can the team do alone?",
    description: "Pick a level. You can always tighten it later.",
    onClose: fn(),
    children: (
      <p style={{ margin: 0, color: "var(--color-text-soft)" }}>
        On Balanced, anything about money, cancelling, or writing to someone new
        as you waits for you.
      </p>
    ),
  },
});

export const Open = meta.story({
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("dialog", { name: "How much can the team do alone?" }),
    ).toBeVisible();
  },
});

export const Closed = meta.story({
  tags: ["!dev"],
  args: { open: false },
  play: async ({ canvas }) => {
    await expect(canvas.queryByRole("dialog")).toBeNull();
  },
});

export const ClosesOnEscape = meta.story({
  tags: ["!dev"],
  play: async ({ args, userEvent }) => {
    await userEvent.keyboard("{Escape}");
    await expect(args.onClose).toHaveBeenCalledOnce();
  },
});

export const ClosesOnCloseButton = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Close" }));
    await expect(args.onClose).toHaveBeenCalledOnce();
  },
});

export const ClosesOnScrim = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    const dialog = canvas.getByRole("dialog");
    // The dialog element fills the screen behind the panel; its edge is the scrim.
    await userEvent.pointer({
      keys: "[MouseLeft]",
      target: dialog,
      coords: { x: 2, y: 2 },
    });
    await expect(args.onClose).toHaveBeenCalledOnce();
  },
});

export const Toggled = meta.story({
  tags: ["!dev"],
  args: { open: false },
  render: function Render(args) {
    const [open, setOpen] = useState(false);
    return (
      <>
        <Button
          onClick={() => {
            setOpen(true);
          }}
        >
          Open sheet
        </Button>
        <Sheet
          {...args}
          open={open}
          onClose={() => {
            setOpen(false);
          }}
        />
      </>
    );
  },
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Open sheet" }));
    await expect(canvas.getByRole("dialog")).toBeVisible();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(canvas.queryByRole("dialog")).toBeNull());
  },
});
