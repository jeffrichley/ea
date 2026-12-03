import preview from "../../../.storybook/preview";
import { Badge } from "./Badge";

const meta = preview.meta({
  title: "Base/Badge",
  component: Badge,
  args: { children: "Waiting on Lakeside" },
});

export const Neutral = meta.story({ args: { tone: "neutral" } });
export const Accent = meta.story({
  args: { tone: "accent", children: "Working" },
});
export const Warning = meta.story({
  args: { tone: "warning", children: "As me" },
});
export const Success = meta.story({
  args: { tone: "success", children: "Done" },
});
export const Danger = meta.story({
  args: { tone: "danger", children: "Blocked by #207" },
});
export const PillCount = meta.story({
  args: { tone: "accent", shape: "pill", children: "4" },
});
