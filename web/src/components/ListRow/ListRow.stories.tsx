import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { AgentAvatar } from "../AgentAvatar/AgentAvatar";
import { Badge } from "../Badge/Badge";
import { ListRow } from "./ListRow";

const meta = preview.meta({
  title: "Base/ListRow",
  component: ListRow,
  parameters: { layout: "padded" },
  args: {
    title: "Memory paper: what’s new in 2026",
    subtitle: "Wren is reading papers · 4 of 6",
    leading: <AgentAvatar name="Wren" icon="book" palette="teal" size="sm" />,
  },
});

export const Static = meta.story({ args: { trailing: "3:44 pm" } });

export const TitleOnly = meta.story({
  args: { subtitle: undefined, leading: undefined },
});

export const WithBadge = meta.story({
  args: {
    trailing: (
      <Badge tone="warning" shape="pill">
        1
      </Badge>
    ),
  },
});

export const Interactive = meta.story({
  args: { onClick: fn() },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button"));
    await expect(args.onClick).toHaveBeenCalledOnce();
  },
});

export const Selected = meta.story({
  args: { onClick: fn(), selected: true },
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("button")).toHaveAttribute(
      "aria-current",
      "true",
    );
  },
});

export const LongText = meta.story({
  args: {
    title:
      "A thread whose title runs much longer than any phone could ever show on one line",
    subtitle:
      "And a subtitle that keeps going well past the edge of the row as well",
    trailing: "Yesterday",
  },
});
