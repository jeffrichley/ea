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
      { id: "home", label: "Home", icon: "home", count: 4 },
      { id: "threads", label: "Threads", icon: "chat" },
      { id: "ledger", label: "Ledger", icon: "ledger" },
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
      canvas.getByRole("button", { name: /Home.*4 waiting/ }),
    ).toBeVisible();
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
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Ledger" }));
    await expect(args.onSelect).toHaveBeenCalledWith("ledger");
  },
});
