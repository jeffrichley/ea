import { useState } from "react";
import { expect, fn, waitFor } from "storybook/test";
import preview from "../../../.storybook/preview";
import { team, wren } from "../sampleAgents";
import { Holder } from "./Holder";

const meta = preview.meta({
  title: "Composite/Holder",
  component: Holder,
  parameters: { layout: "padded" },
  globals: { viewport: { value: "desktop", isRotated: false } },
  decorators: [
    (Story) => (
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "flex-end",
          minHeight: 420,
        }}
      >
        <Story />
      </div>
    ),
  ],
  args: { holder: wren, agents: team, onHandTo: fn() },
});

export const Closed = meta.story({
  play: async ({ canvas }) => {
    await expect(canvas.getByText("Wren")).toBeVisible();
    await expect(
      canvas.getByRole("button", { name: /Hand to/ }),
    ).toHaveAttribute("aria-expanded", "false");
  },
});

export const MenuOpen = meta.story({
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: /Hand to/ }));
    await expect(canvas.getByRole("menu")).toBeVisible();
  },
});

export const OnPhone = meta.story({
  globals: { viewport: { value: "phone", isRotated: false } },
});

export const MenuLeavesOutHolder = meta.story({
  tags: ["!dev"],
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: /Hand to/ }));
    await expect(canvas.getAllByRole("menuitem")).toHaveLength(4);
    await expect(canvas.queryByRole("menuitem", { name: /Wren/ })).toBeNull();
  },
});

export const HandsTo = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: /Hand to/ }));
    await userEvent.click(canvas.getByRole("menuitem", { name: /Penny/ }));
    await expect(args.onHandTo).toHaveBeenCalledWith("penny");
    await waitFor(() => expect(canvas.queryByRole("menu")).toBeNull());
  },
});

export const ArrowKeysMove = meta.story({
  tags: ["!dev"],
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: /Hand to/ }));
    await expect(
      canvas.getByRole("menuitem", { name: /Pepper/ }),
    ).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    await expect(canvas.getByRole("menuitem", { name: /Juno/ })).toHaveFocus();
    await userEvent.keyboard("{End}");
    await expect(canvas.getByRole("menuitem", { name: /Penny/ })).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    await expect(
      canvas.getByRole("menuitem", { name: /Pepper/ }),
    ).toHaveFocus();
  },
});

export const TabCloses = meta.story({
  tags: ["!dev"],
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: /Hand to/ }));
    await userEvent.tab();
    await expect(canvas.queryByRole("menu")).toBeNull();
  },
});

export const EscapeCloses = meta.story({
  tags: ["!dev"],
  play: async ({ canvas, userEvent }) => {
    const trigger = canvas.getByRole("button", { name: /Hand to/ });
    await userEvent.click(trigger);
    await userEvent.keyboard("{Escape}");
    await expect(canvas.queryByRole("menu")).toBeNull();
    await expect(trigger).toHaveFocus();
  },
});

export const Swaps = meta.story({
  tags: ["!dev"],
  render: function Render(args) {
    const [holder, setHolder] = useState(wren);
    return (
      <Holder
        {...args}
        holder={holder}
        onHandTo={(id) => {
          setHolder(team.find((a) => a.id === id) ?? wren);
        }}
      />
    );
  },
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: /Hand to/ }));
    await userEvent.click(canvas.getByRole("menuitem", { name: /Moss/ }));
    await expect(canvas.getByText("Home & family")).toBeVisible();
  },
});
