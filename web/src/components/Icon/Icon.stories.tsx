import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Icon, iconNames } from "./Icon";

const meta = preview.meta({
  title: "Base/Icon",
  component: Icon,
  args: { name: "spark" },
});

export const Decorative = meta.story({
  name: "Spark, decorative (hidden from screen readers)",
  play: async ({ canvasElement }) => {
    await expect(canvasElement.querySelector("svg")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
  },
});

export const Labelled = meta.story({
  name: "Mic, labelled “Speak” for screen readers",
  args: { name: "mic", label: "Speak" },
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("img", { name: "Speak" })).toBeVisible();
  },
});

export const Large = meta.story({
  name: "Chat, large",
  args: { name: "chat", size: "lg" },
});

export const All = meta.story({
  name: "All icons",
  render: () => (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-4)" }}>
      {iconNames.map((name) => (
        <Icon key={name} name={name} label={name} size="lg" />
      ))}
    </div>
  ),
});
