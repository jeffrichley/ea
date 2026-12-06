import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, test, vi } from "vitest";
import { server } from "../test/server";
import { ConnectSheet, type ConnectRequest } from "./ConnectSheet";

const start = vi.hoisted(() => vi.fn());
vi.mock("./flow", async (original) => ({
  ...(await original<typeof import("./flow")>()),
  startConsent: start,
}));

// jsdom has no modal dialogs: opening one only sets the attribute.
HTMLDialogElement.prototype.showModal = function showModal() {
  this.setAttribute("open", "");
};

const steps = [
  { title: "Make a Google Cloud project", lines: ["Open the console."] },
];

function connections(client: boolean) {
  server.use(
    http.get("*/connect/google", () =>
      HttpResponse.json({ client, client_steps: steps, accounts: [] }),
    ),
  );
}

const fromCard: ConnectRequest = {
  account: "me",
  access: "read",
  agents: ["assistant"],
  ask: { thread_id: "t1", item_id: "ask1" },
};

test("with the client saved, a card's request goes to Google for its own account and agent", async () => {
  connections(true);
  start.mockResolvedValue(undefined);
  render(<ConnectSheet request={fromCard} onClose={() => undefined} />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Continue to Google" }),
  );

  expect(start).toHaveBeenCalledWith({
    account: "me",
    access: "read",
    agents: ["assistant"],
    ask: { thread_id: "t1", item_id: "ask1" },
  });
});

test("without a client the steps come first, then the client goes to the vault", async () => {
  connections(false);
  const saved: unknown[] = [];
  server.use(
    http.put("*/connect/google/client", async ({ request }) => {
      saved.push(await request.json());
      return new HttpResponse(null, { status: 204 });
    }),
  );
  render(<ConnectSheet request={fromCard} onClose={() => undefined} />);

  expect(await screen.findByText("Make a Google Cloud project")).toBeVisible();
  await userEvent.type(screen.getByLabelText("Client ID"), "cid.apps.example");
  await userEvent.type(screen.getByLabelText("Client secret"), "sek");
  await userEvent.click(screen.getByRole("button", { name: "Save client" }));

  expect(
    await screen.findByRole("button", { name: "Continue to Google" }),
  ).toBeVisible();
  expect(saved).toEqual([
    { client_id: "cid.apps.example", client_secret: "sek" },
  ]);
});

test("a recovery key the daemon returns is shown once, before going on", async () => {
  connections(false);
  server.use(
    http.put("*/connect/google/client", () =>
      HttpResponse.json({ recovery_key: "word-word-word-word" }),
    ),
  );
  render(<ConnectSheet request={fromCard} onClose={() => undefined} />);
  await userEvent.type(await screen.findByLabelText("Client ID"), "cid");
  await userEvent.type(screen.getByLabelText("Client secret"), "sek");
  await userEvent.click(screen.getByRole("button", { name: "Save client" }));

  expect(await screen.findByText("word-word-word-word")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: /saved it/ }));

  expect(
    await screen.findByRole("button", { name: "Continue to Google" }),
  ).toBeVisible();
  expect(screen.queryByText("word-word-word-word")).toBeNull();
});

test("from Settings the principal names the account, how far it reaches and which of the daemon's agents may use it", async () => {
  connections(true);
  server.use(
    http.get("*/secrets/agents", () =>
      HttpResponse.json(["assistant", "scout"]),
    ),
  );
  start.mockResolvedValue(undefined);
  render(
    <ConnectSheet
      request={{ account: null, access: null, agents: null, ask: null }}
      onClose={() => undefined}
    />,
  );
  const name = await screen.findByLabelText("Account name");
  await userEvent.clear(name);
  await userEvent.type(name, "work");
  await userEvent.click(screen.getByRole("checkbox", { name: /act too/ }));
  const agents = screen.getByRole("group", { name: "Agents" });
  await userEvent.click(
    await within(agents).findByRole("checkbox", { name: "scout" }),
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Continue to Google" }),
  );

  expect(start).toHaveBeenLastCalledWith({
    account: "work",
    access: "act",
    agents: ["scout"],
    ask: null,
  });
});

test("an account name Google would not take is refused before leaving", async () => {
  connections(true);
  render(
    <ConnectSheet
      request={{ account: null, access: null, agents: null, ask: null }}
      onClose={() => undefined}
    />,
  );
  const name = await screen.findByLabelText("Account name");
  await userEvent.clear(name);
  await userEvent.type(name, "Bad Name");

  expect(
    screen.getByRole("button", { name: "Continue to Google" }),
  ).toBeDisabled();
});
