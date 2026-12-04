import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import type { ChoiceItem as ChoiceItemData } from "../types";
import { withTeam } from "../withTeam";
import { ChoiceItem } from "./ChoiceItem";

const gutters: ChoiceItemData = {
  id: "n5",
  type: "choice",
  schema_version: 1,
  gist: "Moss needs you to pick a gutter quote",
  posted_at: "2026-12-03T14:20:00Z",
  agent_id: "moss",
  question: "Lakeside never replied. Book one of the two gutter quotes?",
  options: [
    {
      id: "clearline",
      label: "Clearline Gutters, $640",
      detail: "Can start Dec 9 · 4.8★ from 210 reviews",
    },
    {
      id: "summit",
      label: "Summit Exteriors, $780",
      detail: "Can start Dec 5 · includes guards · 4.9★ from 88 reviews",
    },
  ],
  recommended_option_id: "clearline",
  allow_something_else: true,
  state: "open",
  answer: null,
};

const answered = { at: "2026-12-03T14:31:00Z", via: "pwa" };

const meta = preview.meta({
  title: "Items/Choice",
  component: ChoiceItem,
  decorators: [withTeam],
  parameters: { layout: "padded" },
  args: { item: gutters, onAnswer: fn() },
});

export const Open = meta.story({
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("radio", { name: /Clearline.*Recommended/ }),
    ).toBeChecked();
    await expect(canvas.getByText(/^Can start Dec 9/)).toBeVisible();
    await expect(
      canvas.getByRole("button", { name: "Something else…" }),
    ).toBeVisible();
  },
});

export const OpenWithoutSomethingElse = meta.story({
  args: { item: { ...gutters, allow_something_else: false } },
  play: async ({ canvas }) => {
    await expect(
      canvas.queryByRole("button", { name: "Something else…" }),
    ).toBeNull();
  },
});

export const Answered = meta.story({
  args: {
    item: {
      ...gutters,
      state: "answered",
      answer: { ...answered, option_id: "summit" },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/You chose/)).toHaveTextContent(
      "Summit Exteriors",
    );
    await expect(canvas.getByText("Chosen").closest("li")).toHaveTextContent(
      "Summit Exteriors",
    );
    await expect(canvas.queryByRole("button")).toBeNull();
  },
});

export const AnsweredWithSomethingElse = meta.story({
  args: {
    item: {
      ...gutters,
      state: "answered",
      answer: {
        ...answered,
        something_else: "Wait until Lakeside calls back on Monday.",
      },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Lakeside calls back/)).toBeVisible();
  },
});

export const Overdue = meta.story({
  args: { item: { ...gutters, state: "overdue" } },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("Overdue")).toBeVisible();
  },
});

export const Withdrawn = meta.story({
  args: { item: { ...gutters, state: "withdrawn" } },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Withdrawn by Moss/)).toBeVisible();
  },
});

export const PicksAChoice = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByText("Summit Exteriors, $780"));
    await userEvent.click(canvas.getByRole("button", { name: "Choose" }));
    await expect(args.onAnswer).toHaveBeenCalledWith({ option_id: "summit" });
  },
});

export const TypesSomethingElse = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(
      canvas.getByRole("button", { name: "Something else…" }),
    );
    await userEvent.type(
      canvas.getByRole("textbox", { name: /Something else/ }),
      "Wait for Lakeside",
    );
    await userEvent.click(canvas.getByRole("button", { name: "Send" }));
    await expect(args.onAnswer).toHaveBeenCalledWith({
      something_else: "Wait for Lakeside",
    });
  },
});

export const BlankSomethingElseCannotBeSent = meta.story({
  tags: ["!dev"],
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(
      canvas.getByRole("button", { name: "Something else…" }),
    );
    await userEvent.type(
      canvas.getByRole("textbox", { name: /Something else/ }),
      "   ",
    );
    await expect(canvas.getByRole("button", { name: "Send" })).toBeDisabled();
  },
});

export const SomethingElsePutsTheCursorInItsBox = meta.story({
  tags: ["!dev"],
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(
      canvas.getByRole("button", { name: "Something else…" }),
    );
    await expect(
      canvas.getByRole("textbox", { name: /Something else/ }),
    ).toHaveFocus();
  },
});
