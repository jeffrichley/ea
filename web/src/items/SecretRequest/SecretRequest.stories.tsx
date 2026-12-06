import { expect, fn } from "storybook/test";
import preview from "../../../.storybook/preview";
import type { SecretRequestItem } from "../types";
import { withTeam } from "../withTeam";
import { SecretRequest } from "./SecretRequest";

const paste: SecretRequestItem = {
  id: "s1",
  type: "secret_request",
  schema_version: 1,
  gist: "Pepper needs the AgentMail API key",
  posted_at: "2026-12-03T09:12:00Z",
  agent_id: "pepper",
  name: "agentmail_api_key",
  why: "My mailbox moved to the vault and I can’t read it without the key.",
  unlocks: "reading and sending from pepper_ai@agentmail.to",
  help_url: "https://agentmail.to/dashboard",
  act: true,
  method: { kind: "paste" },
  state: "open",
  answer: null,
};

const connect: SecretRequestItem = {
  ...paste,
  id: "s2",
  gist: "Penny needs your Google calendar",
  agent_id: "penny",
  name: "google_calendar",
  why: "I want to put bill due dates on your calendar.",
  unlocks: "reading and adding events on your Google calendar",
  help_url: null,
  method: {
    kind: "connect",
    provider: "Google",
    account: "me",
    access: "read",
  },
};

const answered = { at: "2026-12-03T09:20:00Z", via: "pwa" };

const meta = preview.meta({
  title: "Items/Secret request",
  component: SecretRequest,
  decorators: [withTeam],
  parameters: { layout: "padded" },
  args: {
    item: paste,
    onSupply: fn(),
    onLink: fn(),
    onConnect: fn(),
    onDecline: fn(),
  },
});

export const OpenMaskedBox = meta.story({
  play: async ({ canvas }) => {
    const box = canvas.getByLabelText("agentmail_api_key");
    await expect(box).toHaveAttribute("type", "password");
    await expect(canvas.getByText("Lets it act")).toBeVisible();
    await expect(
      canvas.getByRole("link", { name: /Where to find it/ }),
    ).toHaveAttribute("href", "https://agentmail.to/dashboard");
  },
});

export const OpenConnectButton = meta.story({
  args: { item: connect },
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("button", { name: "Connect Google" }),
    ).toBeVisible();
    await expect(canvas.queryByLabelText("google_calendar")).toBeNull();
  },
});

export const Supplied = meta.story({
  args: {
    item: {
      ...paste,
      state: "supplied",
      answer: { ...answered, how: "supplied" },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/You added it to the vault/)).toBeVisible();
    await expect(canvas.queryByRole("button")).toBeNull();
  },
});

export const SuppliedByConnecting = meta.story({
  args: {
    item: {
      ...connect,
      state: "supplied",
      answer: { ...answered, how: "connected" },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/You connected Google/)).toBeVisible();
  },
});

export const Declined = meta.story({
  args: {
    item: {
      ...paste,
      state: "declined",
      answer: { ...answered, how: "declined" },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/You declined/)).toBeVisible();
  },
});

export const Withdrawn = meta.story({
  args: { item: { ...paste, state: "withdrawn" } },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/withdrew this request/)).toBeVisible();
    await expect(canvas.queryByRole("button")).toBeNull();
  },
});

export const SuppliesAndForgets = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    const box = canvas.getByLabelText("agentmail_api_key");
    await userEvent.type(box, "am_live_123");
    await userEvent.click(
      canvas.getByRole("button", { name: "Save to vault" }),
    );
    await expect(args.onSupply).toHaveBeenCalledWith("am_live_123", []);
    await expect(box).toHaveValue("");
  },
});

export const EmptyCannotBeSaved = meta.story({
  tags: ["!dev"],
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("button", { name: "Save to vault" }),
    ).toBeDisabled();
  },
});

export const WidensTheGrant = meta.story({
  tags: ["!dev"],
  args: { agents: ["pepper", "juno", "wren"] },
  play: async ({ args, canvas, userEvent }) => {
    // The asking agent already has it: only the others are offered.
    await expect(canvas.queryByRole("checkbox", { name: "Pepper" })).toBeNull();
    await userEvent.type(
      canvas.getByLabelText("agentmail_api_key"),
      "am_live_1",
    );
    await userEvent.click(canvas.getByLabelText("Juno"));
    await userEvent.click(canvas.getByLabelText("Wren"));
    await userEvent.click(canvas.getByLabelText("Wren"));
    await userEvent.click(
      canvas.getByRole("button", { name: "Save to vault" }),
    );
    await expect(args.onSupply).toHaveBeenCalledWith("am_live_1", ["juno"]);
  },
});

export const OffersAgentsToWiden = meta.story({
  args: { agents: ["pepper", "juno", "wren"] },
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("group", { name: "Also let these agents use it" }),
    ).toBeVisible();
    await expect(canvas.getByLabelText("Juno")).not.toBeChecked();
  },
});

export const OffersToLink = meta.story({
  args: { vaultSecrets: ["github_token", "shared_mail_key"] },
  play: async ({ canvas }) => {
    await expect(
      canvas.getByRole("radiogroup", { name: "Where the secret comes from" }),
    ).toBeVisible();
    await expect(canvas.getByLabelText("agentmail_api_key")).toBeVisible();
  },
});

export const LinksAnExistingSecret = meta.story({
  tags: ["!dev"],
  args: {
    agents: ["pepper", "juno"],
    vaultSecrets: ["github_token", "shared_mail_key"],
  },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByLabelText("Use one in the vault"));
    // No masked box while linking: there is no value to type, and none is shown.
    await expect(canvas.queryByLabelText("agentmail_api_key")).toBeNull();
    const link = canvas.getByRole("button", { name: "Link it" });
    await expect(link).toBeDisabled();
    await userEvent.selectOptions(
      canvas.getByLabelText("Secret in the vault"),
      "shared_mail_key",
    );
    await userEvent.click(canvas.getByLabelText("Juno"));
    await userEvent.click(link);
    await expect(args.onLink).toHaveBeenCalledWith("shared_mail_key", ["juno"]);
    await expect(args.onSupply).not.toHaveBeenCalled();
  },
});

export const Linked = meta.story({
  args: {
    item: {
      ...paste,
      state: "supplied",
      answer: { ...answered, how: "linked" },
    },
  },
  play: async ({ canvas }) => {
    await expect(canvas.getByText(/You linked a secret/)).toBeVisible();
    await expect(canvas.queryByRole("button")).toBeNull();
  },
});

export const Connects = meta.story({
  tags: ["!dev"],
  args: { item: connect },
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(
      canvas.getByRole("button", { name: "Connect Google" }),
    );
    await expect(args.onConnect).toHaveBeenCalled();
  },
});

export const Declines = meta.story({
  tags: ["!dev"],
  play: async ({ args, canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("button", { name: "Decline" }));
    await expect(args.onDecline).toHaveBeenCalled();
  },
});
