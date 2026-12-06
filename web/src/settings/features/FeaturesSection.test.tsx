import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, expect, test } from "vitest";
import { server } from "../../test/server";
import { FeaturesSection } from "./FeaturesSection";

interface Row {
  name: string;
  state: string;
  missing?: string | null;
}

let rows: Row[] = [];
let calls: string[] = [];

beforeEach(() => {
  calls = [];
  rows = [
    { name: "mail", state: "on" },
    {
      name: "calendar",
      state: "pending",
      missing: "connect a calendar: `ea connect google`",
    },
    { name: "drive", state: "off" },
  ];
  server.use(
    http.get("*/features", () => HttpResponse.json(rows)),
    http.post("*/features/:name/:verb", ({ params }) => {
      const name = String(params.name);
      const verb = String(params.verb);
      calls.push(`${name} ${verb}`);
      const row = rows.find((r) => r.name === name);
      if (!row) return new HttpResponse(null, { status: 404 });
      row.state = verb === "on" ? (name === "drive" ? "pending" : "on") : "off";
      row.missing = row.state === "pending" ? "connect a drive" : null;
      return HttpResponse.json(row);
    }),
  );
});

test("each feature shows its state, and a pending one its missing step", async () => {
  render(<FeaturesSection />);

  expect(await screen.findByRole("switch", { name: "mail" })).toBeChecked();
  expect(screen.getByRole("switch", { name: "drive" })).not.toBeChecked();
  expect(screen.getByRole("switch", { name: "calendar" })).toBeChecked();
  expect(screen.getByText(/ea connect google/)).toBeVisible();
});

test("turning a feature off asks the daemon and shows it off", async () => {
  render(<FeaturesSection />);

  await userEvent.click(await screen.findByRole("switch", { name: "mail" }));

  await waitFor(() => {
    expect(screen.getByRole("switch", { name: "mail" })).not.toBeChecked();
  });
  expect(calls).toEqual(["mail off"]);
});

test("turning on a feature whose connection is unverified leaves it pending with the step", async () => {
  render(<FeaturesSection />);

  await userEvent.click(await screen.findByRole("switch", { name: "drive" }));

  expect(await screen.findByText("connect a drive")).toBeVisible();
  expect(screen.getByRole("switch", { name: "drive" })).toBeChecked();
});

test("checking again asks the daemon to verify, and a connected feature turns on", async () => {
  render(<FeaturesSection />);
  await screen.findByText(/ea connect google/);
  const calendar = rows[1];
  if (calendar) calendar.state = "on";

  await userEvent.click(screen.getByRole("button", { name: "Check again" }));

  await waitFor(() => {
    expect(screen.queryByText(/ea connect google/)).toBeNull();
  });
  expect(calls).toEqual(["calendar on"]);
});

test("a refused change says so and leaves the switch where it was", async () => {
  server.use(
    http.post(
      "*/features/:name/:verb",
      () => new HttpResponse(null, { status: 500 }),
    ),
  );
  render(<FeaturesSection />);

  await userEvent.click(await screen.findByRole("switch", { name: "mail" }));

  expect(await screen.findByText(/Couldn't reach features/)).toBeVisible();
  expect(screen.getByRole("switch", { name: "mail" })).toBeChecked();
});
