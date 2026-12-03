import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Badge } from "../Badge/Badge";
import { Button } from "../Button/Button";
import { Card } from "./Card";

const body = (
  <>
    <Badge tone="warning">As me</Badge>
    <h3
      style={{
        margin: "var(--space-3) 0 var(--space-2)",
        fontSize: "var(--text-lg)",
      }}
    >
      Refund order #4417 in full ($38.50)
    </h3>
    <p
      style={{ margin: "0 0 var(--space-4)", color: "var(--color-text-mute)" }}
    >
      It waited because it’s about money.
    </p>
    <div style={{ display: "flex", gap: "var(--space-2)" }}>
      <Button>Refund</Button>
      <Button variant="ghost">Not now</Button>
    </div>
  </>
);

const meta = preview.meta({
  title: "Base/Card",
  component: Card,
  parameters: { layout: "padded" },
  args: { as: "article", children: body },
});

export const Default = meta.story();
export const Lead = meta.story({ args: { lead: true } });

// The card sizes itself to the room it is given, not to the screen: a card in a
// narrow column on a desktop keeps its phone padding.
const padding = (canvasElement: HTMLElement) => {
  const card = canvasElement.querySelector("article");
  const inner = card?.firstElementChild;
  if (!(inner instanceof HTMLElement)) throw new Error("card has no body");
  return getComputedStyle(inner).paddingLeft;
};

export const InNarrowColumn = meta.story({
  decorators: [
    (Story) => (
      <div style={{ width: 320 }}>
        <Story />
      </div>
    ),
  ],
  globals: { viewport: { value: "desktop", isRotated: false } },
  play: async ({ canvasElement }) => {
    await expect(padding(canvasElement)).toBe("16px");
  },
});

export const InWideColumn = meta.story({
  decorators: [
    (Story) => (
      <div style={{ width: 640 }}>
        <Story />
      </div>
    ),
  ],
  play: async ({ canvasElement }) => {
    await expect(padding(canvasElement)).toBe("24px");
  },
});
