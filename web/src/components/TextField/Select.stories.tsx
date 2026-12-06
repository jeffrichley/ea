import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Select } from "./Select";

const meta = preview.meta({
  title: "Base/Select",
  component: Select,
  parameters: { layout: "padded" },
  args: {
    label: "Secret in the vault",
    onChange: fn(),
    children: (
      <>
        <option value="">Pick one</option>
        <option value="agentmail_api_key">agentmail_api_key</option>
        <option value="github_token">github_token</option>
      </>
    ),
  },
});

export const Closed = meta.story();

export const Picking = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.selectOptions(
      canvas.getByLabelText("Secret in the vault"),
      "github_token",
    );
    await expect(args.onChange).toHaveBeenCalled();
  },
});
