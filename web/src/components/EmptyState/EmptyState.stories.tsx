import preview from "../../../.storybook/preview";
import { Button } from "../Button/Button";
import { EmptyState } from "./EmptyState";

const meta = preview.meta({
  title: "Base/EmptyState",
  component: EmptyState,
  parameters: { layout: "padded" },
  args: { title: "All clear" },
});

export const TitleOnly = meta.story();
export const WithBody = meta.story({
  args: {
    children: "Nothing needs you. The team will ask when something does.",
  },
});
export const WithAction = meta.story({
  args: {
    title: "No threads yet",
    children: "Start one and Pepper will route it.",
    action: <Button size="sm">New thread</Button>,
  },
});
