import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import { Composer } from "./Composer";

const meta = preview.meta({
  title: "Composite/Composer",
  component: Composer,
  parameters: { layout: "padded" },
  args: {
    label: "Message",
    placeholder: "Message Wren, or @ someone for a quick answer",
    to: "Wren",
    onSend: fn(),
    onVoice: fn(),
  },
});

export const InThread = meta.story();

export const AskBar = meta.story({
  args: {
    label: "Ask Pepper",
    placeholder: "Ask Pepper anything, or hand something off…",
    to: undefined,
    onAttach: fn(),
  },
});

export const WithAttachments = meta.story({
  args: {
    onAttach: fn(),
    onDetach: fn(),
    attachments: [
      { key: "1", name: "crease-front.jpg", state: "ready" },
      { key: "2", name: "invoice.pdf", state: "uploading" },
      { key: "3", name: "huge.mov", state: "failed" },
    ],
  },
  play: async ({ args, canvas, userEvent }) => {
    await expect(
      canvas.getByRole("list", { name: "Attached" }),
    ).toHaveTextContent("crease-front.jpg");
    await expect(canvas.getByRole("button", { name: "Send" })).toBeDisabled();
    await userEvent.click(
      canvas.getByRole("button", { name: "Remove huge.mov" }),
    );
    await expect(args.onDetach).toHaveBeenCalledWith("3");
  },
});

export const SendOnly = meta.story({
  args: { to: undefined, onVoice: undefined, placeholder: "Write a reply" },
});

export const OnDesktop = meta.story({
  globals: { viewport: { value: "desktop", isRotated: false } },
  args: { onAttach: fn() },
});

export const SendsOnEnter = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    const box = canvas.getByRole("textbox", { name: "Message" });
    await userEvent.type(box, "  Start with the six papers  {Enter}");
    await expect(args.onSend).toHaveBeenCalledWith("Start with the six papers");
    await expect(box).toHaveValue("");
  },
});

export const SendsOnButton = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.type(
      canvas.getByRole("textbox", { name: "Message" }),
      "ok",
    );
    await userEvent.click(canvas.getByRole("button", { name: "Send" }));
    await expect(args.onSend).toHaveBeenCalledWith("ok");
  },
});

export const SendsNothingEmpty = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.type(
      canvas.getByRole("textbox", { name: "Message" }),
      "   {Enter}",
    );
    await userEvent.click(canvas.getByRole("button", { name: "Send" }));
    await expect(args.onSend).not.toHaveBeenCalled();
  },
});

const roomy = (Story: () => React.JSX.Element) => (
  <div style={{ width: 640 }}>
    <Story />
  </div>
);

export const NarrowKeepsOnlySend = meta.story({
  tags: ["!dev"],
  decorators: [
    (Story) => (
      <div style={{ width: 320 }}>
        <Story />
      </div>
    ),
  ],
  play: async ({ canvas }) => {
    await expect(canvas.queryByRole("button", { name: "Talk" })).toBeNull();
    await expect(canvas.getByRole("button", { name: "Send" })).toBeVisible();
  },
});

export const Talks = meta.story({
  tags: ["!dev"],
  decorators: [roomy],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Talk" }));
    await expect(args.onVoice).toHaveBeenCalledOnce();
  },
});

export const GrowsAsLinesWrapThenScrolls = meta.story({
  tags: ["!dev"],
  play: async ({ canvas, userEvent }) => {
    const box = canvas.getByRole("textbox", { name: "Message" });
    const oneLine = box.getBoundingClientRect().height;

    await userEvent.type(box, "word ".repeat(40));
    const wrapped = box.getBoundingClientRect().height;
    await expect(wrapped).toBeGreaterThan(oneLine * 1.5);

    // Pasted, not typed: 2,000 keystrokes outrun the story timeout on CI.
    await userEvent.click(box);
    await userEvent.paste("word ".repeat(400));
    const capped = box.getBoundingClientRect().height;
    await expect(capped).toBeLessThan(oneLine * 7);
    await expect(box.scrollHeight).toBeGreaterThan(box.clientHeight);

    await userEvent.clear(box);
    await expect(box.getBoundingClientRect().height).toBe(oneLine);
  },
});

export const ShiftEnterStartsANewLine = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    const box = canvas.getByRole("textbox", { name: "Message" });
    await userEvent.type(box, "first{Shift>}{Enter}{/Shift}second{Enter}");
    await expect(args.onSend).toHaveBeenCalledWith("first\nsecond");
  },
});

export const StopTakesSendsPlaceDuringARun = meta.story({
  tags: ["!dev"],
  args: { onStop: fn() },
  play: async ({ args, canvas, userEvent }) => {
    await expect(canvas.queryByRole("button", { name: "Send" })).toBeNull();
    await userEvent.click(canvas.getByRole("button", { name: "Stop" }));
    await expect(args.onStop).toHaveBeenCalled();

    await userEvent.type(
      canvas.getByRole("textbox", { name: "Message" }),
      "and also",
    );
    await expect(canvas.queryByRole("button", { name: "Stop" })).toBeNull();
    await expect(canvas.getByRole("button", { name: "Send" })).toBeVisible();
  },
});
