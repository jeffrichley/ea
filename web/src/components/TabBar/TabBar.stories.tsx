import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { TabBar } from "./TabBar";

const meta = preview.meta({
  title: "Base/TabBar",
  component: TabBar,
  parameters: { layout: "fullscreen" },
  // Where a phone page puts it: along the bottom edge.
  decorators: [
    (Story) => (
      <div style={{ position: "fixed", insetInline: 0, bottom: 0 }}>
        <Story />
      </div>
    ),
  ],
  args: {
    label: "Main",
    current: "home",
    onSelect: fn(),
    tabs: [
      { id: "home", label: "Home", icon: "home", count: 4 },
      { id: "threads", label: "Threads", icon: "chat", count: 5 },
      { id: "ledger", label: "Ledger", icon: "ledger" },
    ],
  },
});

export const HomeCurrent = meta.story({
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("button", { name: /Home/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(
      canvas.getByRole("button", { name: /Threads/ }),
    ).not.toHaveAttribute("aria-current");
  },
});

export const CountIsRead = meta.story({
  tags: ["!dev"],
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("button", { name: /Home.*4 waiting/ }),
    ).toBeVisible();
  },
});

export const ThreadsCurrent = meta.story({ args: { current: "threads" } });

export const NoCounts = meta.story({
  args: {
    tabs: [
      { id: "home", label: "Home", icon: "home" },
      { id: "threads", label: "Threads", icon: "chat", count: 5 },
      { id: "ledger", label: "Ledger", icon: "ledger" },
    ],
  },
});

export const Selects = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Ledger" }));
    await expect(args.onSelect).toHaveBeenCalledWith("ledger");
  },
});
