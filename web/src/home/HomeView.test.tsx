import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, expect, test } from "vitest";

HTMLDialogElement.prototype.showModal = function showModal() {
  this.setAttribute("open", "");
};
import { App } from "../App";
import { server } from "../test/server";
import { brief, briefIs, FakeBriefStream, item, task } from "../test/daemon";

const approval = item(1, {
  id: "ask1",
  type: "approval_request",
  author: "assistant",
  gist: "Email Dr. Okafor to move the meeting",
  body: {
    task_id: "k9",
    state: "open",
    action: {
      kind: "mail.send",
      summary: "Email Dr. Okafor to move the meeting",
      target: "Dr. Okafor's office",
      acts_as: "you",
      payload: "Hello, can we move to Friday?",
      payload_editable: true,
    },
    why: "Tuesday clashes with the board call",
    needed_by: null,
    answer: null,
  },
});

const choice = item(2, {
  id: "ask2",
  type: "choice",
  author: "assistant",
  gist: "Which flight?",
  body: {
    task_id: "k10",
    state: "open",
    question: "Which flight?",
    options: [
      { id: "1", label: "Morning", detail: "07:10, direct" },
      { id: "2", label: "Evening", detail: "19:40, one stop" },
    ],
    recommended_option_id: "1",
    allow_something_else: false,
    answer: null,
  },
});

const secret = item(3, {
  id: "ask3",
  type: "secret_request",
  author: "assistant",
  gist: "Secret: agentmail-api-key",
  body: {
    task_id: "k11",
    state: "open",
    name: "agentmail-api-key",
    why: "Pepper's mailbox needs it",
    unlocks: "Pepper's own mailbox",
    help_url: null,
    act: false,
    method: { kind: "paste" },
    needed_by: null,
    answer: null,
  },
});

beforeEach(() => {
  window.location.hash = "";
  new FakeBriefStream().serve();
  server.use(
    http.get("*/secrets/agents", () =>
      HttpResponse.json(["assistant", "penny"]),
    ),
    http.get("*/secrets", () =>
      HttpResponse.json([{ name: "shared-mail-key", agents: ["penny"] }]),
    ),
  );
});

function needsYou(): HTMLElement {
  return screen.getByRole("region", { name: "Needs you" });
}

test("with nothing waiting the headline says all clear", async () => {
  briefIs(brief());

  render(<App />);

  expect(
    await screen.findByRole("heading", { level: 1, name: /All clear/ }),
  ).toBeVisible();
});

test("the headline counts what needs you and what the team handled", async () => {
  briefIs(
    brief({
      asks: [approval, choice],
      done: [task({ id: "d1" }), task({ id: "d2", name: "File the taxes" })],
      handled: 1, // the daemon counts the last day; the list below holds older work too
    }),
  );

  render(<App />);

  const headline = await screen.findByRole("heading", { level: 1 });
  expect(headline).toHaveTextContent("Two things need you.");
  expect(headline).toHaveTextContent("The team handled 1");
});

test("an open approval request is a card answered from Home", async () => {
  briefIs(brief({ asks: [approval] }));
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads/t1/items/ask1/answer", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json({
        ...approval,
        body: {
          ...approval.body,
          state: "answered",
          answer: {
            decision: "approved",
            by: "principal",
            at: "2026-01-01T09:00:00+00:00",
            via: "pwa",
          },
        },
      });
    }),
  );
  render(<App />);

  await userEvent.click(
    await within(
      await screen.findByRole("region", { name: "Needs you" }),
    ).findByRole("button", { name: /^Approve$/ }),
  );

  await waitFor(() => {
    expect(sent).toEqual([
      { decision: "approved", edited_payload: null, via: "pwa" },
    ]);
  });
});

test("a choice is answered from Home too", async () => {
  briefIs(brief({ asks: [choice] }));
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads/t1/items/ask2/answer", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(choice);
    }),
  );
  render(<App />);
  await screen.findByRole("region", { name: "Needs you" });

  await userEvent.click(
    within(needsYou()).getByRole("radio", { name: /Evening/ }),
  );
  await userEvent.click(
    within(needsYou()).getByRole("button", { name: "Choose" }),
  );

  await waitFor(() => {
    expect(sent).toEqual([{ option_id: "2", via: "pwa" }]);
  });
});

test("a secret request is supplied from Home and the value is sent once", async () => {
  briefIs(brief({ asks: [secret] }));
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads/t1/items/ask3/answer", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(secret);
    }),
  );
  render(<App />);
  await screen.findByRole("region", { name: "Needs you" });

  await userEvent.type(
    within(needsYou()).getByLabelText("agentmail-api-key"),
    "am_live_123",
  );
  await userEvent.click(
    within(needsYou()).getByRole("button", { name: "Save to vault" }),
  );

  await waitFor(() => {
    expect(sent).toEqual([
      { value: "am_live_123", also_grant: [], via: "pwa" },
    ]);
  });
});

test("a secret request widens the grant to another agent from Home", async () => {
  briefIs(brief({ asks: [secret] }));
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads/t1/items/ask3/answer", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(secret);
    }),
  );
  render(<App />);
  await screen.findByRole("region", { name: "Needs you" });

  await userEvent.type(
    within(needsYou()).getByLabelText("agentmail-api-key"),
    "am_live_123",
  );
  await userEvent.click(await within(needsYou()).findByLabelText("penny"));
  await userEvent.click(
    within(needsYou()).getByRole("button", { name: "Save to vault" }),
  );

  await waitFor(() => {
    expect(sent).toEqual([
      { value: "am_live_123", also_grant: ["penny"], via: "pwa" },
    ]);
  });
});

test("a secret request links one already in the vault, sending no value", async () => {
  briefIs(brief({ asks: [secret] }));
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads/t1/items/ask3/answer", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(secret);
    }),
  );
  render(<App />);
  await screen.findByRole("region", { name: "Needs you" });

  await userEvent.click(
    await within(needsYou()).findByLabelText("Use one in the vault"),
  );
  await userEvent.selectOptions(
    within(needsYou()).getByLabelText("Secret in the vault"),
    "shared-mail-key",
  );
  await userEvent.click(
    within(needsYou()).getByRole("button", { name: "Link it" }),
  );

  await waitFor(() => {
    expect(sent).toEqual([
      { link: "shared-mail-key", also_grant: [], via: "pwa" },
    ]);
  });
});

test("a secret request is declined from Home", async () => {
  briefIs(brief({ asks: [secret] }));
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads/t1/items/ask3/answer", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(secret);
    }),
  );
  render(<App />);
  await screen.findByRole("region", { name: "Needs you" });

  await userEvent.click(
    within(needsYou()).getByRole("button", { name: "Decline" }),
  );

  await waitFor(() => {
    expect(sent).toEqual([{ decision: "declined", via: "pwa" }]);
  });
});

test("Connect on a Google request opens the connect sheet for its account", async () => {
  const google = {
    ...secret,
    body: {
      ...secret.body,
      name: "google-me-read",
      method: {
        kind: "connect",
        provider: "Google",
        account: "me",
        access: "read",
      },
    },
  };
  briefIs(brief({ asks: [google] }));
  server.use(
    http.get("*/connect/google", () =>
      HttpResponse.json({ client: true, client_steps: [], accounts: [] }),
    ),
  );
  render(<App />);
  await screen.findByRole("region", { name: "Needs you" });

  await userEvent.click(
    within(needsYou()).getByRole("button", { name: "Connect Google" }),
  );

  expect(
    await screen.findByRole("button", { name: "Continue to Google" }),
  ).toBeVisible();
});

test("a refused answer says so", async () => {
  briefIs(brief({ asks: [approval] }));
  server.use(
    http.post("*/threads/t1/items/ask1/answer", () =>
      HttpResponse.json({ detail: "already answered" }, { status: 409 }),
    ),
  );
  render(<App />);

  await userEvent.click(
    await within(
      await screen.findByRole("region", { name: "Needs you" }),
    ).findByRole("button", { name: /^Approve$/ }),
  );

  expect(await screen.findByText(/didn’t go through/)).toBeVisible();
});

test("a failed run is a card naming what failed, with a way to its thread", async () => {
  briefIs(
    brief({
      failures: [
        {
          task: task({
            id: "f1",
            name: "Read the papers",
            assignee: "wren",
            status: "blocked",
            thread_id: "t7",
          }),
          run_id: "r1",
          outcome: "cap_turns",
          what: "the run hit its turn cap",
          at: "2026-01-01T09:30:00+00:00",
        },
      ],
    }),
  );
  render(<App />);

  const card = await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByRole("article", { name: /Read the papers/ });

  expect(within(card).getByText("Hit its cap")).toBeVisible();
  expect(within(card).getByText(/turn cap/)).toBeVisible();
  await userEvent.click(
    within(card).getByRole("button", { name: "Open thread" }),
  );
  expect(window.location.hash).toBe("#/threads/t7");
});

test("a failure with no thread offers only the ledger", async () => {
  briefIs(
    brief({
      failures: [
        {
          task: task({ id: "f1", status: "blocked", thread_id: null }),
          run_id: "r1",
          outcome: "error",
          what: "the run ended in error",
          at: "2026-01-01T09:30:00+00:00",
        },
      ],
    }),
  );
  render(<App />);

  const card = await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByRole("article");

  expect(within(card).getByText("Failed")).toBeVisible();
  expect(
    within(card).queryByRole("button", { name: "Open thread" }),
  ).toBeNull();
  expect(
    within(card).getByRole("button", { name: "Open Ledger" }),
  ).toBeVisible();
});

test("an unthreaded notice is a card that goes once seen", async () => {
  briefIs(
    brief({
      notices: [
        {
          id: "n1",
          gist: "The lease expired",
          urgent: true,
          created_at: "2026-01-01T09:00:00+00:00",
          count: 1,
        },
      ],
    }),
  );
  const seen: string[] = [];
  server.use(
    http.post("*/brief/notices/n1/seen", () => {
      seen.push("n1");
      briefIs(brief());
      return HttpResponse.json({ id: "n1" });
    }),
  );
  render(<App />);
  await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByText("The lease expired");

  await userEvent.click(screen.getByRole("button", { name: "Got it" }));

  await waitFor(() => {
    expect(screen.queryByText("The lease expired")).toBeNull();
  });
  expect(seen).toEqual(["n1"]);
});

test("a task held for the principal is a card", async () => {
  briefIs(
    brief({
      held: [
        task({
          id: "h1",
          name: "Sign the lease",
          assignee: "principal",
          status: "open",
          brief: "Page three needs initials",
        }),
      ],
    }),
  );
  render(<App />);

  const card = await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByRole("article", { name: /Sign the lease/ });

  expect(within(card).getByText("Page three needs initials")).toBeVisible();
});

test("what the team is moving shows each task with its status", async () => {
  briefIs(
    brief({
      moving: [
        task({ id: "m1", name: "Read the papers", status: "running" }),
        task({
          id: "m2",
          name: "Write it up",
          status: "open",
          blocked_by: ["m1"],
        }),
      ],
    }),
  );
  render(<App />);

  const moving = await screen.findByRole("region", {
    name: "What the team is moving",
  });

  expect(within(moving).getByText("Read the papers")).toBeVisible();
  expect(within(moving).getByText("Working on it")).toBeVisible();
  expect(within(moving).getByText("Write it up")).toBeVisible();
  expect(within(moving).getByText("Waits for another task")).toBeVisible();
});

test("finished work is listed with its result", async () => {
  briefIs(
    brief({
      done: [
        task({ id: "d1", name: "Read the papers", result_gist: "Six read" }),
      ],
    }),
  );
  render(<App />);

  const done = await screen.findByRole("region", { name: "Done for you" });

  expect(within(done).getByText("Read the papers")).toBeVisible();
  expect(within(done).getByText("Six read")).toBeVisible();
});

test("a wake after sleep is one summary line under Done", async () => {
  briefIs(
    brief({
      wakes: [
        {
          at: "2026-12-03T09:00:00+00:00",
          gist: "Slept 9h: ran 4, skipped 3, failed 1",
          kind: "slept",
          ran: 4,
          skipped: 3,
          failed: 1,
        },
      ],
    }),
  );
  render(<App />);

  const done = await screen.findByRole("region", { name: "Done for you" });

  expect(
    within(done).getByText("Slept 9h: ran 4, skipped 3, failed 1"),
  ).toBeVisible();
});

test("Home asks again when the daemon says something changed", async () => {
  const stream = new FakeBriefStream();
  stream.serve();
  briefIs(brief());
  render(<App />);
  await screen.findByRole("heading", { level: 1, name: /All clear/ });

  briefIs(brief({ asks: [approval] }));
  stream.send("changed", {});

  expect(
    await screen.findByRole("heading", {
      level: 1,
      name: /One thing needs you/,
    }),
  ).toBeVisible();
});

test("a daemon that can't be reached is said so", async () => {
  server.use(http.get("*/brief", () => HttpResponse.error()));

  render(<App />);

  expect(await screen.findByRole("alert")).toHaveTextContent(/daemon/);
});

test("an ask filed with no thread is answered in place on its card", async () => {
  const held = { ...approval, thread_id: "", id: "k9", seq: 0 };
  briefIs(brief({ asks: [held] }));
  const sent: unknown[] = [];
  server.use(
    http.post("*/tasks/k9/answer", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(held);
    }),
  );
  render(<App />);

  await userEvent.click(
    await within(
      await screen.findByRole("region", { name: "Needs you" }),
    ).findByRole("button", { name: /^Approve$/ }),
  );

  await waitFor(() => {
    expect(sent).toEqual([
      { decision: "approved", edited_payload: null, via: "pwa" },
    ]);
  });
});

test("a failure card goes once marked Got it, without touching the task", async () => {
  const failed = {
    task: task({ id: "f1", name: "Read the papers", status: "blocked" }),
    run_id: "r1",
    outcome: "error",
    what: "the run ended in error",
    at: "2026-01-01T09:30:00+00:00",
  };
  briefIs(brief({ failures: [failed] }));
  const seen: string[] = [];
  server.use(
    http.post("*/brief/failures/f1/seen", () => {
      seen.push("f1");
      briefIs(brief());
      return HttpResponse.json({ id: "f1" });
    }),
  );
  render(<App />);
  const card = await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByRole("article", { name: /Read the papers/ });

  await userEvent.click(within(card).getByRole("button", { name: "Got it" }));

  await waitFor(() => {
    expect(screen.queryByText("the run ended in error")).toBeNull();
  });
  expect(seen).toEqual(["f1"]);
});

function heldTask() {
  return task({
    id: "h1",
    name: "Call the plumber",
    assignee: "principal",
    requester: "assistant",
    status: "open",
  });
}

test("Mark done closes a held task with no note and the card leaves", async () => {
  briefIs(brief({ held: [heldTask()] }));
  const sent: unknown[] = [];
  server.use(
    http.post("*/tasks/h1/done", async ({ request }) => {
      sent.push(await request.json());
      briefIs(brief());
      return HttpResponse.json(heldTask());
    }),
  );
  render(<App />);
  const card = await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByRole("article", { name: /Call the plumber/ });

  await userEvent.click(
    within(card).getByRole("button", { name: "Mark done" }),
  );

  await waitFor(() => {
    expect(screen.queryByText("Call the plumber")).toBeNull();
  });
  expect(sent).toEqual([{ note: null }]);
});

test("the note box is there from the start, names who gets it, and keeps the cursor out", async () => {
  briefIs(brief({ held: [heldTask()] }));
  render(<App />);
  const card = await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByRole("article", { name: /Call the plumber/ });

  const note = within(card).getByRole("textbox", {
    name: /note for .*optional/i,
  });

  expect(note).toBeVisible();
  expect(note).not.toHaveFocus();
  expect(within(card).queryByRole("button", { name: "Done" })).toBeNull();
});

test("a typed note is sent with Mark done", async () => {
  briefIs(brief({ held: [heldTask()] }));
  const sent: unknown[] = [];
  server.use(
    http.post("*/tasks/h1/done", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(heldTask());
    }),
  );
  render(<App />);
  const card = await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByRole("article", { name: /Call the plumber/ });

  await userEvent.type(
    within(card).getByRole("textbox", { name: /note/i }),
    "he comes Tuesday",
  );
  await userEvent.click(
    within(card).getByRole("button", { name: "Mark done" }),
  );

  await waitFor(() => {
    expect(sent).toEqual([{ note: "he comes Tuesday" }]);
  });
});

test("Enter in the note box marks the task done; Shift+Enter does not", async () => {
  briefIs(brief({ held: [heldTask()] }));
  const sent: unknown[] = [];
  server.use(
    http.post("*/tasks/h1/done", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(heldTask());
    }),
  );
  render(<App />);
  const card = await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByRole("article", { name: /Call the plumber/ });
  const note = within(card).getByRole("textbox", { name: /note/i });

  await userEvent.type(note, "line one{Shift>}{Enter}{/Shift}line two");
  expect(sent).toEqual([]);
  await userEvent.type(note, "{Enter}");

  await waitFor(() => {
    expect(sent).toEqual([{ note: "line one\nline two" }]);
  });
});

test("Mark done is disabled while the daemon is closing the task", async () => {
  briefIs(brief({ held: [heldTask()] }));
  let release: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  server.use(
    http.post("*/tasks/h1/done", async () => {
      await gate;
      return HttpResponse.json(heldTask());
    }),
  );
  render(<App />);
  const card = await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByRole("article", { name: /Call the plumber/ });

  await userEvent.click(
    within(card).getByRole("button", { name: "Mark done" }),
  );

  expect(
    within(card).getByRole("button", { name: "Mark done" }),
  ).toBeDisabled();
  release();
});

test("a task the daemon refuses to close says so and stays", async () => {
  briefIs(brief({ held: [heldTask()] }));
  server.use(
    http.post("*/tasks/h1/done", () =>
      HttpResponse.json({ detail: "already done" }, { status: 403 }),
    ),
  );
  render(<App />);
  const card = await within(
    await screen.findByRole("region", { name: "Needs you" }),
  ).findByRole("article", { name: /Call the plumber/ });

  await userEvent.type(
    within(card).getByRole("textbox", { name: /note/i }),
    "he comes Tuesday",
  );
  await userEvent.click(
    within(card).getByRole("button", { name: "Mark done" }),
  );

  expect(await screen.findByText(/didn’t go through/)).toBeVisible();
  expect(screen.getByText("Call the plumber")).toBeVisible();
  expect(within(card).getByRole("textbox", { name: /note/i })).toHaveValue(
    "he comes Tuesday",
  );
  expect(within(card).getByRole("button", { name: "Mark done" })).toBeEnabled();
});
