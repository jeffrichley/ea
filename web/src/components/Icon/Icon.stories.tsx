import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Icon, iconNames } from "./Icon";

const meta = preview.meta({
  title: "Base/Icon",
  component: Icon,
  args: { name: "spark" },
});

export const Decorative = meta.story({
  play: async ({ canvasElement }) => {
    await expect(canvasElement.querySelector("svg")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
  },
});

export const Labelled = meta.story({
  args: { name: "mic", label: "Speak" },
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("img", { name: "Speak" })).toBeVisible();
  },
});

export const Large = meta.story({ args: { name: "chat", size: "lg" } });

export const All = meta.story({
  render: () => (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-4)" }}>
      {iconNames.map((name) => (
        <Icon key={name} name={name} label={name} size="lg" />
      ))}
    </div>
  ),
});
