import { expect } from "storybook/test";
import preview from "../../../.storybook/preview";
import { juno, wren } from "../sampleAgents";
import { Message } from "./Message";

const meta = preview.meta({
  title: "Composite/Message",
  component: Message,
  parameters: { layout: "padded" },
});

export const FromAgent = meta.story({
  render: () => (
    <Message kind="agent" from={wren} time="3:44 pm">
      Got it, I’ve read Pepper’s brief. I’m starting with the six papers I
      flagged last week.
    </Message>
  ),
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Wren · 3:44 pm/)).toBeVisible();
  },
});

export const FromYou = meta.story({
  render: () => (
    <Message kind="me">
      @Juno can the listings be updated by Friday either way?
    </Message>
  ),
  play: async ({ canvas }) => {
    await expect(canvas.getByText("@Juno")).toBeVisible();
  },
});

export const Consult = meta.story({
  render: () => (
    <Message kind="consult" from={juno}>
      Yes. 11 of 18 are rewritten and the rest are done tonight.
    </Message>
  ),
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/didn’t take the thread/)).toBeVisible();
  },
});

export const Typing = meta.story({
  render: () => <Message kind="typing" from={wren} />,
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("status", { name: "Wren is typing" }),
    ).toBeVisible();
  },
});

export const Conversation = meta.story({
  render: () => (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "var(--space-4)",
      }}
    >
      <Message kind="me">
        Can you get Wren to pull together what’s new on agent memory?
      </Message>
      <Message kind="agent" from={wren} time="3:44 pm">
        Got it. One thing first: I hold two different dates for the workshop
        deadline, and I won’t guess.
      </Message>
      <Message kind="me">@Juno can the listings be updated by Friday?</Message>
      <Message kind="consult" from={juno}>
        Yes. The sale price itself is one bulk change.
      </Message>
      <Message kind="typing" from={wren} />
    </div>
  ),
});
