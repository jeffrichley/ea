import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { SideNav } from "./SideNav";

const meta = preview.meta({
  title: "Base/SideNav",
  component: SideNav,
  parameters: { layout: "padded" },
  globals: { viewport: { value: "desktop", isRotated: false } },
  decorators: [
    (Story) => (
      <div style={{ width: 236 }}>
        <Story />
      </div>
    ),
  ],
  args: {
    label: "Main",
    current: "home",
    onSelect: fn(),
    tabs: [
      { id: "home", label: "Home", icon: "home", count: 5 },
      {
        id: "threads",
        label: "Threads",
        icon: "chat",
        count: 5,
        countTone: "quiet",
      },
      {
        id: "ledger",
        label: "Ledger",
        icon: "ledger",
        count: 9,
        countTone: "quiet",
      },
      { id: "memory", label: "Memory", icon: "memory", disabled: true },
    ],
  },
});

export const HomeCurrent = meta.story({
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("navigation", { name: "Main" }),
    ).toBeVisible();
    await expect(canvas.getByRole("button", { name: /Home/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(
      canvas.getByRole("button", { name: /Home.*5 waiting/ }),
    ).toBeVisible();
  },
});

export const QuietCount = meta.story({
  tags: ["!dev"],
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("button", { name: /Ledger.*9 open/ }),
    ).toBeVisible();
  },
});

export const DisabledItem = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    const memory = canvas.getByRole("button", { name: "Memory" });
    await expect(memory).toBeDisabled();
    await userEvent.click(memory);
    await expect(args.onSelect).not.toHaveBeenCalled();
  },
});

export const ThreadsCurrent = meta.story({ args: { current: "threads" } });

export const NoCounts = meta.story({
  args: {
    tabs: [
      { id: "home", label: "Home", icon: "home" },
      { id: "threads", label: "Threads", icon: "chat" },
      { id: "ledger", label: "Ledger", icon: "ledger" },
    ],
  },
});

export const Selects = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: /Ledger/ }));
    await expect(args.onSelect).toHaveBeenCalledWith("ledger");
  },
});
