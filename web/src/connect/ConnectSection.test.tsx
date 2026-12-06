import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";
import { server } from "../test/server";
import { ConnectSection } from "./ConnectSection";

HTMLDialogElement.prototype.showModal = function showModal() {
  this.setAttribute("open", "");
};

test("Settings lists each account with its standing, and offers to add or re-add one", async () => {
  server.use(
    http.get("*/connect/google", () =>
      HttpResponse.json({
        client: true,
        client_steps: [],
        accounts: [
          {
            account: "me",
            email: "me@example.com",
            read: { access: "read", state: "ok", at: "t", detail: null },
            act: {
              access: "act",
              state: "reconnect",
              at: "t",
              detail: null,
            },
          },
        ],
      }),
    ),
  );
  render(<ConnectSection />);

  expect(await screen.findByText("me@example.com")).toBeVisible();
  expect(screen.getByText("read: connected")).toBeVisible();
  expect(screen.getByText("act: reconnect")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Connect again" }));
  expect(await screen.findByText(/Account/)).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Continue to Google" }),
  ).toBeVisible();
});

test("an unreachable daemon is said, not shown as no accounts", async () => {
  server.use(
    http.get("*/connect/google", () => new HttpResponse(null, { status: 500 })),
  );
  render(<ConnectSection />);

  expect(await screen.findByText(/Couldn.t read the accounts/)).toBeVisible();
});
