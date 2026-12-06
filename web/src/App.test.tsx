import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";
import { App } from "./App";
import { server } from "./test/server";
import { FakeStream, item, thread } from "./test/daemon";

function daemonHas(...threads: ReturnType<typeof thread>[]) {
  server.use(http.get("*/threads", () => HttpResponse.json(threads)));
}

/** The sidebar and the tab bar both name "Main"; either one will do. */
function mainNav(): HTMLElement {
  const [nav] = screen.getAllByRole("navigation", { name: "Main" });
  if (nav === undefined) throw new Error("no navigation");
  return nav;
}

function openThread(id: string) {
  window.location.hash = `#/threads/${id}`;
}

test("the shell offers Home, Threads, Ledger, Memory and Settings", () => {
  render(<App />);

  const places = within(mainNav())
    .getAllByRole("button")
    .map((b) => b.textContent);
  expect(places).toEqual(["Home", "Threads", "Ledger", "Memory", "Settings"]);
});

test("Settings opens from the nav", async () => {
  render(<App />);

  await userEvent.click(within(mainNav()).getByText("Settings"));

  expect(
    within(screen.getByRole("main")).getByRole("heading", { name: "Settings" }),
  ).toBeVisible();
});

test("the threads list shows each thread with its latest gist", async () => {
  daemonHas(
    thread(),
    thread({ id: "t2", title: "Taxes", latest_gist: "Which year?" }),
  );
  window.location.hash = "#/threads";

  render(<App />);

  expect(await screen.findByText("Plan the week")).toBeVisible();
  expect(screen.getByText("Here is the plan")).toBeVisible();
  expect(screen.getByText("Which year?")).toBeVisible();
});

test("with no threads the list says how to start one", async () => {
  daemonHas();
  window.location.hash = "#/threads";

  render(<App />);

  expect(await screen.findByText("No threads yet")).toBeVisible();
});

test("a daemon that can't be reached is said so", async () => {
  server.use(http.get("*/threads", () => HttpResponse.error()));
  window.location.hash = "#/threads";

  render(<App />);

  expect(await screen.findByRole("alert")).toHaveTextContent(/daemon/);
});

test("starting a thread sends the text and opens the new thread", async () => {
  daemonHas();
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(thread({ id: "new1", title: "Buy milk" }), {
        status: 201,
      });
    }),
  );
  new FakeStream().serve("new1");
  window.location.hash = "#/threads";
  render(<App />);

  await userEvent.click(
    await screen.findByRole("button", { name: /New thread/ }),
  );
  await userEvent.type(
    await screen.findByRole("textbox", { name: "Message" }),
    "Buy milk{Enter}",
  );

  await waitFor(() => {
    expect(window.location.hash).toBe("#/threads/new1");
  });
  expect(sent).toEqual([{ text: "Buy milk" }]);
});

test("a thread shows its items and streams the reply as it is written", async () => {
  daemonHas(thread());
  const stream = new FakeStream();
  stream.serve();
  openThread("t1");
  render(<App />);
  await screen.findByRole("log", { name: "Messages" });

  stream.send("item", item(1, { body: { text: "Hi there" } }), 1);
  expect(await screen.findByText("Hi there")).toBeVisible();

  stream.send("delta", { text: "Good " });
  stream.send("delta", { text: "day" });
  expect(await screen.findByText("Good day")).toBeVisible();

  stream.send(
    "item",
    item(2, { author: "assistant", body: { text: "Good day" } }),
    2,
  );
  await waitFor(() => {
    expect(screen.getAllByText("Good day")).toHaveLength(1);
  });
});

test("the PWA shows the Assistant is writing while the daemon says its turn runs", async () => {
  daemonHas(thread());
  const stream = new FakeStream();
  stream.serve();
  openThread("t1");
  render(<App />);
  await screen.findByRole("log", { name: "Messages" });

  stream.send("item", item(1), 1);
  expect(screen.queryByText("Assistant is typing")).toBeNull();
  stream.send("turn", { running: true });

  expect(await screen.findByText("Assistant is typing")).toBeInTheDocument();
  stream.send("turn", { running: false });
  await waitFor(() => {
    expect(screen.queryByText("Assistant is typing")).toBeNull();
  });
});

test("a dropped stream reopens after the last item it saw", async () => {
  daemonHas(thread());
  const stream = new FakeStream();
  stream.serve();
  openThread("t1");
  render(<App />);
  await screen.findByRole("log", { name: "Messages" });
  stream.send("item", item(7), 7);
  await screen.findByText("hello");

  stream.end();

  await waitFor(
    () => {
      expect(stream.opened).toEqual(["0", "7"]);
    },
    { timeout: 3000 },
  );
});

test("an item of a type the PWA doesn't know is drawn as its gist", async () => {
  daemonHas(thread());
  const stream = new FakeStream();
  stream.serve();
  openThread("t1");
  render(<App />);
  await screen.findByRole("log", { name: "Messages" });

  stream.send(
    "item",
    item(1, { type: "hologram", gist: "A hologram appeared", body: {} }),
    1,
  );

  expect(await screen.findByText("A hologram appeared")).toBeVisible();
});

test("a failed run shows in the thread", async () => {
  daemonHas(thread());
  const stream = new FakeStream();
  stream.serve();
  openThread("t1");
  render(<App />);
  await screen.findByRole("log", { name: "Messages" });

  stream.send(
    "item",
    item(1, {
      type: "event",
      author: "daemon",
      gist: "The run failed",
      body: { kind: "run_failed", reason: "the session ended in error" },
    }),
    1,
  );

  expect(await screen.findByText(/the session ended in error/)).toBeVisible();
});

test("Stop interrupts the turn being written", async () => {
  daemonHas(thread());
  const stream = new FakeStream();
  stream.serve();
  let stopped = 0;
  server.use(
    http.post("*/threads/t1/stop", () => {
      stopped += 1;
      return HttpResponse.json({ stopped: true });
    }),
  );
  openThread("t1");
  render(<App />);
  await screen.findByRole("log", { name: "Messages" });
  expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();

  stream.send("item", item(1), 1);
  expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  stream.send("turn", { running: true });
  await userEvent.click(await screen.findByRole("button", { name: "Stop" }));

  await waitFor(() => {
    expect(stopped).toBe(1);
  });
  stream.send("turn", { running: false });
  await waitFor(() => {
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });
});

test("a message written in a thread is posted to it", async () => {
  daemonHas(thread());
  new FakeStream().serve();
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads/t1/messages", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(item(2), { status: 201 });
    }),
  );
  openThread("t1");
  render(<App />);

  await userEvent.type(
    await screen.findByRole("textbox", { name: "Message" }),
    "And then?{Enter}",
  );

  await waitFor(() => {
    expect(sent).toEqual([{ text: "And then?" }]);
  });
});

test("a message that fails to send says so", async () => {
  daemonHas(thread());
  new FakeStream().serve();
  server.use(
    http.post("*/threads/t1/messages", () =>
      HttpResponse.json({}, { status: 500 }),
    ),
  );
  openThread("t1");
  render(<App />);

  await userEvent.type(
    await screen.findByRole("textbox", { name: "Message" }),
    "hi{Enter}",
  );

  expect(await screen.findByText(/didn’t send/)).toBeVisible();
});

test("an item updated in place replaces what was drawn", async () => {
  daemonHas(thread());
  const stream = new FakeStream();
  stream.serve();
  openThread("t1");
  render(<App />);
  await screen.findByRole("log", { name: "Messages" });
  stream.send("item", item(1, { type: "hologram", gist: "Step one" }), 1);
  await screen.findByText("Step one");

  stream.send("item", item(1, { type: "hologram", gist: "Step two" }));

  expect(await screen.findByText("Step two")).toBeVisible();
  expect(screen.queryByText("Step one")).not.toBeInTheDocument();
});

function daemonSavesAttachments(
  uploads: { name: string | null; type: string }[],
) {
  server.use(
    http.post("*/threads/t1/attachments", ({ request }) => {
      const name = new URL(request.url).searchParams.get("name");
      uploads.push({ name, type: request.headers.get("content-type") ?? "" });
      return HttpResponse.json(
        {
          id: `a${String(uploads.length)}`,
          name,
          media_type: request.headers.get("content-type"),
          size_bytes: 3,
        },
        { status: 201 },
      );
    }),
  );
}

async function openThreadWithComposer() {
  daemonHas(thread());
  new FakeStream().serve();
  openThread("t1");
  render(<App />);
  await screen.findByRole("textbox", { name: "Message" });
}

const photo = () => new File(["abc"], "photo.png", { type: "image/png" });

/** The open thread's file picker, not the new-thread box's beside it. */
const threadPicker = () =>
  within(screen.getByRole("region", { name: "Thread" })).getByLabelText(
    "Files to attach",
  );

test("a file picked in the composer is uploaded and listed under it", async () => {
  await openThreadWithComposer();
  const uploads: { name: string | null; type: string }[] = [];
  daemonSavesAttachments(uploads);

  await userEvent.upload(threadPicker(), photo());

  const attached = await screen.findByRole("list", { name: "Attached" });
  expect(attached).toHaveTextContent("photo.png");
  expect(uploads).toEqual([{ name: "photo.png", type: "image/png" }]);
});

test("a message is sent with the ids of its attachments, even with no words", async () => {
  await openThreadWithComposer();
  daemonSavesAttachments([]);
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads/t1/messages", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(item(2), { status: 201 });
    }),
  );
  await userEvent.upload(threadPicker(), photo());
  await waitFor(() => {
    expect(screen.queryByText("Uploading…")).not.toBeInTheDocument();
  });

  await userEvent.click(
    within(screen.getByRole("region", { name: "Thread" })).getByRole("button", {
      name: "Send",
    }),
  );

  await waitFor(() => {
    expect(sent).toEqual([{ text: "", attachments: ["a1"] }]);
  });
  expect(
    screen.queryByRole("list", { name: "Attached" }),
  ).not.toBeInTheDocument();
});

test("a message can't be sent while a file is still uploading", async () => {
  await openThreadWithComposer();
  server.use(
    http.post("*/threads/t1/attachments", async () => {
      await new Promise(() => undefined);
    }),
  );

  await userEvent.upload(threadPicker(), photo());

  expect(await screen.findByText("Uploading…")).toBeVisible();
  expect(
    within(screen.getByRole("region", { name: "Thread" })).getByRole("button", {
      name: "Send",
    }),
  ).toBeDisabled();
});

test("a file taken off the message is not sent with it", async () => {
  await openThreadWithComposer();
  daemonSavesAttachments([]);
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads/t1/messages", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(item(2), { status: 201 });
    }),
  );
  await userEvent.upload(threadPicker(), photo());
  await userEvent.click(
    await screen.findByRole("button", { name: "Remove photo.png" }),
  );

  await userEvent.type(
    screen.getByRole("textbox", { name: "Message" }),
    "hi{Enter}",
  );

  await waitFor(() => {
    expect(sent).toEqual([{ text: "hi" }]);
  });
});

test("a file that fails to upload says so and is left out", async () => {
  await openThreadWithComposer();
  server.use(
    http.post("*/threads/t1/attachments", () =>
      HttpResponse.json({}, { status: 413 }),
    ),
  );

  await userEvent.upload(threadPicker(), photo());

  expect(await screen.findByText("Didn’t upload")).toBeVisible();
  const sent: unknown[] = [];
  server.use(
    http.post("*/threads/t1/messages", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(item(2), { status: 201 });
    }),
  );
  await userEvent.type(
    screen.getByRole("textbox", { name: "Message" }),
    "hi{Enter}",
  );
  await waitFor(() => {
    expect(sent).toEqual([{ text: "hi" }]);
  });
});

test("a message's attachments are listed with a link to the file", async () => {
  daemonHas(thread());
  const stream = new FakeStream();
  stream.serve();
  openThread("t1");
  render(<App />);
  await screen.findByRole("log", { name: "Messages" });

  stream.send(
    "item",
    item(1, {
      body: {
        text: "look",
        attachments: [
          {
            id: "a1",
            name: "photo.png",
            media_type: "image/png",
            size_bytes: 3,
          },
        ],
      },
    }),
    1,
  );

  const link = await screen.findByRole("link", { name: "photo.png" });
  expect(link).toHaveAttribute(
    "href",
    expect.stringContaining("/threads/t1/attachments/a1"),
  );
});

const approval = {
  task_id: "k1",
  action: {
    kind: "mail.send",
    summary: "Email Dr. Okafor",
    target: "Dr. Okafor's office",
    acts_as: "you",
    payload: "Can we move to Friday?",
    payload_editable: true,
  },
  why: "Tuesday clashes",
  needed_by: null,
  state: "open",
  answer: null,
};

const flightChoice = {
  task_id: "k2",
  question: "Which flight?",
  options: [
    { id: "1", label: "Morning", detail: "07:10" },
    { id: "2", label: "Evening", detail: null },
  ],
  recommended_option_id: "1",
  allow_something_else: true,
  state: "open",
  answer: null,
};

/** Answer `POST .../items/:id/answer` the way the daemon does, recording what came. */
function daemonTakesAnswers(
  asked: ReturnType<typeof item>,
  answered: unknown[],
) {
  server.use(
    http.post("*/threads/t1/items/:id/answer", async ({ request }) => {
      const sent = (await request.json()) as Record<string, unknown>;
      answered.push(sent);
      return HttpResponse.json({
        ...asked,
        body: {
          ...asked.body,
          state: "answered",
          answer: {
            by: "principal",
            at: "2026-01-01T10:00:00+00:00",
            via: "pwa",
            ...sent,
          },
        },
      });
    }),
  );
}

async function openAsk(asked: ReturnType<typeof item>) {
  daemonHas(thread());
  const stream = new FakeStream();
  stream.serve();
  openThread("t1");
  render(<App />);
  await screen.findByRole("log", { name: "Messages" });
  stream.send("item", asked, asked.seq);
}

test("approving an approval request sends the decision and shows it answered", async () => {
  const asked = item(1, {
    type: "approval_request",
    author: "assistant",
    body: approval,
  });
  const answered: unknown[] = [];
  daemonTakesAnswers(asked, answered);
  await openAsk(asked);

  await userEvent.click(await screen.findByRole("button", { name: "Approve" }));

  await waitFor(() => {
    expect(answered).toEqual([
      { decision: "approved", edited_payload: null, via: "pwa" },
    ]);
  });
  expect(await screen.findByText(/You approved/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
});

test("editing and approving sends the edited text", async () => {
  const asked = item(1, {
    type: "approval_request",
    author: "assistant",
    body: approval,
  });
  const answered: unknown[] = [];
  daemonTakesAnswers(asked, answered);
  await openAsk(asked);

  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const box = screen.getByRole("textbox", { name: "What it sends" });
  await userEvent.clear(box);
  await userEvent.type(box, "Friday works.");
  await userEvent.click(screen.getByRole("button", { name: "Approve edited" }));

  await waitFor(() => {
    expect(answered).toEqual([
      { decision: "approved", edited_payload: "Friday works.", via: "pwa" },
    ]);
  });
});

test("declining an approval sends a decline", async () => {
  const asked = item(1, {
    type: "approval_request",
    author: "assistant",
    body: approval,
  });
  const answered: unknown[] = [];
  daemonTakesAnswers(asked, answered);
  await openAsk(asked);

  await userEvent.click(await screen.findByRole("button", { name: "Decline" }));

  await waitFor(() => {
    expect(answered).toEqual([{ decision: "declined", via: "pwa" }]);
  });
});

test("picking an option on a choice sends its id", async () => {
  const asked = item(1, {
    type: "choice",
    author: "assistant",
    body: flightChoice,
  });
  const answered: unknown[] = [];
  daemonTakesAnswers(asked, answered);
  await openAsk(asked);

  await userEvent.click(await screen.findByRole("radio", { name: /Evening/ }));
  await userEvent.click(screen.getByRole("button", { name: "Choose" }));

  await waitFor(() => {
    expect(answered).toEqual([{ option_id: "2", via: "pwa" }]);
  });
});

test("an answer the daemon refuses says so and leaves the ask open", async () => {
  const asked = item(1, {
    type: "approval_request",
    author: "assistant",
    body: approval,
  });
  server.use(
    http.post("*/threads/t1/items/:id/answer", () =>
      HttpResponse.json({ detail: "final" }, { status: 409 }),
    ),
  );
  await openAsk(asked);

  await userEvent.click(await screen.findByRole("button", { name: "Approve" }));

  expect(await screen.findByText(/answer didn.t go through/)).toBeVisible();
});

test("a new thread can start with files picked before it exists", async () => {
  daemonHas();
  const staged: (string | null)[] = [];
  const sent: unknown[] = [];
  server.use(
    http.post("*/attachments", ({ request }) => {
      const name = new URL(request.url).searchParams.get("name");
      staged.push(name);
      return HttpResponse.json(
        { id: "s1", name, media_type: "image/png", size_bytes: 3 },
        { status: 201 },
      );
    }),
    http.post("*/threads", async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(thread({ id: "new1", title: "photo.png" }), {
        status: 201,
      });
    }),
  );
  new FakeStream().serve("new1");
  window.location.hash = "#/threads";
  render(<App />);
  await userEvent.click(
    await screen.findByRole("button", { name: /New thread/ }),
  );
  const start = await screen.findByRole("textbox", { name: "Message" });

  await userEvent.upload(screen.getByLabelText("Files to attach"), photo());
  await waitFor(() => {
    expect(screen.queryByText("Uploading…")).not.toBeInTheDocument();
  });
  await userEvent.type(start, "What is this?{Enter}");

  await waitFor(() => {
    expect(window.location.hash).toBe("#/threads/new1");
  });
  expect(staged).toEqual(["photo.png"]);
  expect(sent).toEqual([{ text: "What is this?", attachments: ["s1"] }]);
});
