import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Chip } from "./Chip";

const meta = preview.meta({
  title: "Base/Chip",
  component: Chip,
  args: { children: "Pause the holiday sale", onClick: fn() },
});

export const Default = meta.story();

export const Row = meta.story({
  render: (args) => (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-2)" }}>
      <Chip {...args}>Pause the holiday sale</Chip>
      <Chip {...args}>Quotes for the deck</Chip>
      <Chip {...args}>The paper’s related work</Chip>
    </div>
  ),
});

export const Clicked = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(
      canvas.getByRole("button", { name: "Pause the holiday sale" }),
    );
    await expect(args.onClick).toHaveBeenCalledOnce();
  },
});
