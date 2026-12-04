import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { server } from "../test/server";
import { ledgerHas, run, task } from "../test/daemon";

// Midday UTC, so "today" is the same calendar day in every time zone.
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-01-02T12:00:00Z"));
  window.location.hash = "#/ledger";
});
afterEach(() => {
  vi.useRealTimers();
});

function lane(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

test("each day has a lane per agent holding the tasks it worked", async () => {
  ledgerHas(
    [
      task({ id: "a", name: "Read the papers" }),
      task({
        id: "b",
        name: "File the taxes",
        created_at: "2026-01-02T08:00:00+00:00",
        updated_at: "2026-01-02T08:20:00+00:00",
      }),
    ],
    [
      run({ task_id: "a" }),
      run({
        id: "r2",
        task_id: "b",
        started_at: "2026-01-02T08:00:00+00:00",
        ended_at: "2026-01-02T08:20:00+00:00",
      }),
    ],
  );

  render(<App />);

  const today = await screen.findByRole("region", { name: "Today" });
  expect(within(today).getByText("File the taxes")).toBeVisible();
  expect(within(today).queryByText("Read the papers")).toBeNull();
  const yesterday = screen.getByRole("region", { name: "Yesterday" });
  expect(within(yesterday).getByText("Read the papers")).toBeVisible();
  expect(within(yesterday).getByText("Assistant")).toBeVisible();
});

test("a task's time runs from its first run's start to its last run's end", async () => {
  ledgerHas(
    [task({ id: "a" })],
    [
      run({
        id: "r1",
        task_id: "a",
        started_at: "2026-01-01T09:00:00+00:00",
        ended_at: "2026-01-01T09:10:00+00:00",
      }),
      run({
        id: "r2",
        task_id: "a",
        started_at: "2026-01-01T10:00:00+00:00",
        ended_at: "2026-01-01T10:30:00+00:00",
      }),
    ],
  );

  render(<App />);

  const row = (await screen.findByText("Read the papers")).closest("li");
  const [from, to] = within(row as HTMLElement)
    .getByRole("time")
    .textContent.split("–");
  // Wall-clock text depends on the zone; the span is 90 minutes whatever it is.
  const minutes = (text: string | undefined) => {
    const [h, m] = (text ?? "").trim().split(/[:\s]/);
    return Number(h) * 60 + Number(m);
  };
  expect(Math.abs(minutes(to) - minutes(from))).toBe(90);
});

test("a task with no run takes its time from its own timestamps", async () => {
  ledgerHas([task({ id: "a", name: "Quick note" })]);

  render(<App />);

  const row = (await screen.findByText("Quick note")).closest("li");
  expect(within(row as HTMLElement).getByRole("time")).toBeVisible();
});

test("tasks waiting on the principal are set apart as waiting on you", async () => {
  ledgerHas([
    task({
      id: "p",
      name: "Approve the invoice",
      assignee: "principal",
      requester: "assistant",
      status: "open",
      due: "2026-01-03T09:00:00+00:00",
    }),
    task({ id: "a", name: "Read the papers" }),
  ]);

  render(<App />);

  const waiting = await screen.findByRole("region", { name: "Waiting on you" });
  expect(within(waiting).getByText("Approve the invoice")).toBeVisible();
  expect(within(waiting).getByText(/due/i)).toBeVisible();
  expect(within(waiting).queryByText("Read the papers")).toBeNull();
  expect(waiting).toHaveAttribute("data-tone", "waiting");
});

test("a principal task already answered is history, not waiting", async () => {
  ledgerHas([
    task({
      id: "p",
      name: "Approve the invoice",
      assignee: "principal",
      status: "done",
    }),
  ]);

  render(<App />);

  await screen.findByRole("region", { name: "Yesterday" });
  expect(screen.queryByRole("region", { name: "Waiting on you" })).toBeNull();
  expect(within(lane("You")).getByText("Approve the invoice")).toBeVisible();
});

test("a task names what it waits for by name, with its id as a detail", async () => {
  ledgerHas([
    task({ id: "a", name: "Read the papers" }),
    task({
      id: "k-77",
      name: "Summarise them",
      status: "open",
      blocked_by: ["a"],
    }),
  ]);

  render(<App />);

  const row = (await screen.findByText("Summarise them")).closest("li");
  const inRow = within(row as HTMLElement);
  expect(inRow.getByText(/Read the papers/)).toBeVisible();
  expect(inRow.getByText("k-77")).toBeVisible();
  expect(inRow.queryByText("a")).toBeNull();
});

test("a blocked task shows its reason", async () => {
  ledgerHas([
    task({
      id: "a",
      status: "blocked",
      block_reason: "needs a login",
    }),
  ]);

  render(<App />);

  expect(await screen.findByText(/needs a login/)).toBeVisible();
});

test("an empty ledger says so", async () => {
  ledgerHas([]);

  render(<App />);

  expect(await screen.findByText("Nothing on the ledger yet")).toBeVisible();
});

test("a daemon that can't be reached is said so", async () => {
  server.use(http.get("*/tasks", () => HttpResponse.error()));

  render(<App />);

  expect(await screen.findByRole("alert")).toHaveTextContent(/daemon/);
});

test("the ledger is read in one request, not one per task", async () => {
  ledgerHas(
    [task({ id: "a" }), task({ id: "b", name: "File the taxes" })],
    [run({ task_id: "a" }), run({ id: "r2", task_id: "b" })],
  );
  const asked: string[] = [];
  server.events.on("request:start", ({ request }) => {
    asked.push(new URL(request.url).pathname);
  });

  render(<App />);
  await screen.findByText("File the taxes");

  server.events.removeAllListeners();
  expect(asked.filter((path) => path.startsWith("/tasks"))).toEqual(["/tasks"]);
});

test("a task waiting on you is closed from the Ledger with a note", async () => {
  const waiting = task({
    id: "w1",
    name: "Call the plumber",
    assignee: "principal",
    status: "open",
    due: "2026-01-02T09:00:00+00:00",
  });
  ledgerHas([waiting]);
  const sent: unknown[] = [];
  server.use(
    http.post("*/tasks/w1/done", async ({ request }) => {
      sent.push(await request.json());
      ledgerHas([{ ...waiting, status: "done" }]);
      return HttpResponse.json(waiting);
    }),
  );
  render(<App />);
  const card = await screen.findByRole("region", { name: "Waiting on you" });

  await userEvent.click(within(card).getByRole("button", { name: "Done" }));
  const note = within(card).getByRole("textbox", { name: /note/i });
  expect(note).toHaveFocus();
  await userEvent.type(note, "all sorted");
  await userEvent.click(
    within(card).getByRole("button", { name: "Mark done" }),
  );

  await waitFor(() => {
    expect(screen.queryByRole("region", { name: "Waiting on you" })).toBeNull();
  });
  expect(sent).toEqual([{ note: "all sorted" }]);
});

test("an agent's task has no Done control", async () => {
  ledgerHas([task({ id: "a", name: "Read the papers" })]);
  render(<App />);

  await screen.findByText("Read the papers");

  expect(screen.queryByRole("button", { name: "Done" })).toBeNull();
});
