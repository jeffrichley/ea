import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import type { ApprovalRequestItem } from "../types";
import { withTeam } from "../withTeam";
import { ApprovalRequest } from "./ApprovalRequest";

const asJuno: ApprovalRequestItem = {
  id: "n1",
  type: "approval_request",
  schema_version: 1,
  gist: "Juno wants to refund order #4417 in full",
  posted_at: "2026-12-03T15:32:00Z",
  agent_id: "juno",
  action: {
    kind: "shop.refund",
    summary: "Refund order #4417 in full ($38.50)",
    target: "order #4417",
    acts_as: "agent",
    payload: null,
    payload_editable: false,
  },
  why: "The print arrived with a crease across the corner. The sleeve was the thin one we stopped using in October.",
  waited_because: { kind: "rule", rule: "Anything with money waits" },
  proposed_rule_scope: "Refunds under $50 for shipping damage",
  needed_by: null,
  state: "open",
  answer: null,
};

const asYou: ApprovalRequestItem = {
  id: "n2",
  type: "approval_request",
  schema_version: 1,
  gist: "Pepper wants to reply to Dr. Okafor’s office as you",
  posted_at: "2026-12-03T15:04:00Z",
  agent_id: "pepper",
  action: {
    kind: "mail.reply",
    summary: "Reply to Dr. Okafor’s office",
    target: "Dr. Okafor’s office",
    acts_as: "you",
    payload: "Thursday at 2:30 works. See you then.",
    payload_editable: true,
  },
  why: "They offered Thursday at 2:30 and your calendar is clear.",
  waited_because: { kind: "no_rule" },
  proposed_rule_scope: "Scheduling replies to Dr. Okafor’s office",
  needed_by: "2026-12-04T17:00:00Z",
  state: "open",
  answer: null,
};

const answered = { at: "2026-12-03T15:40:00Z", via: "pwa" };

const meta = preview.meta({
  title: "Items/Approval request",
  component: ApprovalRequest,
  decorators: [withTeam],
  parameters: { layout: "padded" },
  args: { item: asJuno, onAnswer: fn() },
});

export const OpenAsAgent = meta.story({
  play: async ({ canvas }) => {
    await expect(canvas.getByText("As Juno")).toBeVisible();
    await expect(canvas.getByText(/Anything with money waits/)).toBeVisible();
    await expect(canvas.getByRole("button", { name: "Approve" })).toBeEnabled();
  },
});

export const OpenAsYou = meta.story({
  args: { item: asYou },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("As you")).toBeVisible();
    await expect(canvas.getByText(/no rule covers it/)).toBeVisible();
    await expect(canvas.getByText(/Thursday at 2:30 works/)).toBeVisible();
  },
});

export const WaitedOnLevel = meta.story({
  args: {
    item: {
      ...asJuno,
      waited_because: { kind: "level", level: "Balanced" },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("Balanced")).toBeVisible();
  },
});

export const WaitedInTraining = meta.story({
  args: { item: { ...asJuno, waited_because: { kind: "in_training" } } },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/in training/)).toBeVisible();
  },
});

export const Overdue = meta.story({
  args: { item: { ...asYou, state: "overdue" } },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("Overdue")).toBeVisible();
    await expect(canvas.getByRole("button", { name: "Approve" })).toBeEnabled();
  },
});

export const Approved = meta.story({
  args: {
    item: {
      ...asJuno,
      state: "answered",
      answer: {
        ...answered,
        decision: "approved",
        edited_payload: null,
        standing_rule_scope: null,
      },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/You approved/)).toBeVisible();
    await expect(canvas.queryByRole("button")).toBeNull();
  },
});

export const ApprovedOnItsOwnNextTime = meta.story({
  args: {
    item: {
      ...asJuno,
      state: "answered",
      answer: {
        ...answered,
        decision: "approved",
        edited_payload: null,
        standing_rule_scope: "Refunds under $50 for shipping damage",
      },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/on its own next time/i)).toBeVisible();
  },
});

export const EditedAndApproved = meta.story({
  args: {
    item: {
      ...asYou,
      state: "answered",
      answer: {
        ...answered,
        decision: "approved",
        edited_payload: "Thursday at 2:30 works. Thank you!",
        standing_rule_scope: null,
      },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/You edited and approved/)).toBeVisible();
    await expect(canvas.getByText(/Thank you!/)).toBeVisible();
    await expect(canvas.queryByText(/See you then/)).toBeNull();
  },
});

export const Declined = meta.story({
  args: {
    item: {
      ...asJuno,
      state: "answered",
      answer: { ...answered, decision: "declined" },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/You declined/)).toBeVisible();
  },
});

export const Withdrawn = meta.story({
  args: { item: { ...asJuno, state: "withdrawn" } },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/Withdrawn by Juno/)).toBeVisible();
    await expect(canvas.queryByRole("button")).toBeNull();
  },
});

export const Approves = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(
      canvas.getByRole("checkbox", { name: /On its own next time/ }),
    );
    await userEvent.click(canvas.getByRole("button", { name: "Approve" }));
    await expect(args.onAnswer).toHaveBeenCalledWith({
      decision: "approved",
      edited_payload: null,
      standing_rule_scope: "Refunds under $50 for shipping damage",
    });
  },
});

export const EditsAndApproves = meta.story({
  tags: ["!dev"],
  args: { item: asYou },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Edit" }));
    const box = canvas.getByRole("textbox", { name: /What it sends/ });
    await userEvent.clear(box);
    await userEvent.type(box, "Thursday at 2:30 works. Thank you!");
    await userEvent.click(
      canvas.getByRole("button", { name: "Approve edited" }),
    );
    await expect(args.onAnswer).toHaveBeenCalledWith({
      decision: "approved",
      edited_payload: "Thursday at 2:30 works. Thank you!",
      standing_rule_scope: null,
    });
  },
});

export const EditUnchangedApprovesTheOriginal = meta.story({
  tags: ["!dev"],
  args: { item: asYou },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Edit" }));
    await userEvent.click(
      canvas.getByRole("button", { name: "Approve edited" }),
    );
    await expect(args.onAnswer).toHaveBeenCalledWith(
      expect.objectContaining({ edited_payload: null }),
    );
  },
});

export const BlankEditCannotBeApproved = meta.story({
  tags: ["!dev"],
  args: { item: asYou },
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Edit" }));
    await userEvent.clear(
      canvas.getByRole("textbox", { name: /What it sends/ }),
    );
    await expect(
      canvas.getByRole("button", { name: "Approve edited" }),
    ).toBeDisabled();
  },
});

export const Declines = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Decline" }));
    await expect(args.onAnswer).toHaveBeenCalledWith({ decision: "declined" });
  },
});

export const NoEditForFixedPayload = meta.story({
  tags: ["!dev"],
  args: {
    item: { ...asYou, action: { ...asYou.action, payload_editable: false } },
  },
  play: async ({ canvas }) => {
    await expect(canvas.queryByRole("button", { name: "Edit" })).toBeNull();
  },
});

export const EditPutsTheCursorAtTheEndOfTheText = meta.story({
  tags: ["!dev"],
  args: { item: asYou },
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Edit" }));
    const box: HTMLTextAreaElement = canvas.getByRole("textbox", {
      name: /What it sends/,
    });
    await expect(box).toHaveFocus();
    await expect(box.selectionStart).toBe(box.value.length);
  },
});
