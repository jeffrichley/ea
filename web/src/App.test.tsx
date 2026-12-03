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

test("the shell offers Home, Threads, Ledger and Settings", () => {
  render(<App />);

  const places = within(mainNav())
    .getAllByRole("button")
    .map((b) => b.textContent);
  expect(places).toEqual(["Home", "Threads", "Ledger", "Settings"]);
});

test("Home, Ledger and Settings are placeholders for now", async () => {
  render(<App />);

  await userEvent.click(within(mainNav()).getByText("Ledger"));

  expect(within(screen.getByRole("main")).getByText("Ledger")).toBeVisible();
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

  await userEvent.type(
    await screen.findByRole("textbox", { name: "Start a new thread" }),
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

test("the PWA shows the Assistant is writing between a message and its reply", async () => {
  daemonHas(thread());
  const stream = new FakeStream();
  stream.serve();
  openThread("t1");
  render(<App />);
  await screen.findByRole("log", { name: "Messages" });

  stream.send("item", item(1), 1);

  expect(await screen.findByText("Assistant is typing")).toBeInTheDocument();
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
  await userEvent.click(await screen.findByRole("button", { name: "Stop" }));

  await waitFor(() => {
    expect(stopped).toBe(1);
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
