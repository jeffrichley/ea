import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import { AgentAvatar } from "./AgentAvatar";

const meta = preview.meta({
  title: "Base/AgentAvatar",
  component: AgentAvatar,
  args: { name: "Pepper", icon: "spark", palette: "violet" },
});

export const NoStatus = meta.story({
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("img", { name: "Pepper" })).toBeVisible();
  },
});

export const Idle = meta.story({
  args: { status: "idle" },
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("img", { name: "Pepper, idle" }),
    ).toBeVisible();
  },
});

export const Busy = meta.story({
  args: { name: "Juno", icon: "shop", palette: "coral", status: "busy" },
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("img", { name: "Juno, busy" })).toBeVisible();
  },
});

export const Sizes = meta.story({
  render: (args) => (
    <div
      style={{ display: "flex", alignItems: "center", gap: "var(--space-3)" }}
    >
      <AgentAvatar {...args} size="xs" />
      <AgentAvatar {...args} size="sm" />
      <AgentAvatar {...args} size="md" />
      <AgentAvatar {...args} size="lg" />
    </div>
  ),
});

export const Team = meta.story({
  render: () => (
    <div style={{ display: "flex", gap: "var(--space-3)" }}>
      <AgentAvatar name="Pepper" icon="spark" palette="violet" status="idle" />
      <AgentAvatar name="Juno" icon="shop" palette="coral" status="busy" />
      <AgentAvatar name="Wren" icon="book" palette="teal" status="busy" />
      <AgentAvatar name="Moss" icon="home" palette="lime" status="idle" />
      <AgentAvatar name="Penny" icon="coin" palette="gold" status="idle" />
    </div>
  ),
});
