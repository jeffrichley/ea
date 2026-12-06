import { http, HttpResponse } from "msw";
import { afterEach, expect, test, vi } from "vitest";
import { server } from "../test/server";
import { ConsentRefused, finishReturn, startConsent } from "./flow";

afterEach(() => {
  vi.unstubAllGlobals();
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

test("starting a consent begins it at the daemon, remembers it, and leaves for Google", async () => {
  const begun: unknown[] = [];
  server.use(
    http.post("*/connect/google/begin", async ({ request }) => {
      begun.push(await request.json());
      return HttpResponse.json({
        url: "https://accounts.example/o",
        state: "s1",
      });
    }),
  );
  const assign = vi.fn();
  vi.stubGlobal("location", {
    origin: "http://127.0.0.1:8788",
    protocol: "http:",
    hostname: "127.0.0.1",
    href: "http://127.0.0.1:8788/#/home",
    pathname: "/",
    hash: "#/home",
    search: "",
    assign,
  });

  await startConsent({
    account: "me",
    access: "read",
    agents: ["assistant"],
    ask: { thread_id: "t1", item_id: "ask1" },
  });

  expect(begun).toEqual([
    {
      account: "me",
      access: "read",
      redirect_uri: "http://127.0.0.1:8788/",
      agents: ["assistant"],
    },
  ]);
  expect(assign).toHaveBeenCalledWith("https://accounts.example/o");
});

test("opened over plain http on another address, it refuses before asking the daemon or leaving", async () => {
  const begun: unknown[] = [];
  server.use(
    http.post("*/connect/google/begin", async ({ request }) => {
      begun.push(await request.json());
      return HttpResponse.json({
        url: "https://accounts.example/o",
        state: "s1",
      });
    }),
  );
  const assign = vi.fn();
  vi.stubGlobal("location", {
    origin: "http://192.168.1.20:8788",
    protocol: "http:",
    hostname: "192.168.1.20",
    pathname: "/",
    hash: "",
    search: "",
    assign,
  });

  await expect(
    startConsent({ account: "me", access: "read", agents: [], ask: null }),
  ).rejects.toBeInstanceOf(ConsentRefused);

  expect(begun).toEqual([]);
  expect(assign).not.toHaveBeenCalled();
});

test("over https the page's own origin is the redirect", async () => {
  const begun: { redirect_uri: string }[] = [];
  server.use(
    http.post("*/connect/google/begin", async ({ request }) => {
      begun.push((await request.json()) as { redirect_uri: string });
      return HttpResponse.json({
        url: "https://accounts.example/o",
        state: "s1",
      });
    }),
  );
  vi.stubGlobal("location", {
    origin: "https://ea.example.net",
    href: "https://ea.example.net/",
    protocol: "https:",
    hostname: "ea.example.net",
    pathname: "/",
    hash: "",
    search: "",
    assign: vi.fn(),
  });

  await startConsent({ account: "me", access: "read", agents: [], ask: null });

  expect(begun[0]?.redirect_uri).toBe("https://ea.example.net/");
});

function comingBack(query: string, pending: object | null) {
  window.history.replaceState(null, "", `/?${query}`);
  if (pending !== null) {
    window.sessionStorage.setItem(
      "ea.connect.pending",
      JSON.stringify(pending),
    );
  }
}

const account = {
  account: "me",
  email: "me@example.com",
  read: null,
  act: null,
};

test("coming back from Google finishes the consent, answers the request connected and restores the address", async () => {
  const finished: unknown[] = [];
  const answered: unknown[] = [];
  server.use(
    http.post("*/connect/google/finish", async ({ request }) => {
      finished.push(await request.json());
      return HttpResponse.json(account);
    }),
    http.post("*/threads/t1/items/ask1/answer", async ({ request }) => {
      answered.push(await request.json());
      return HttpResponse.json({});
    }),
  );
  comingBack("state=s1&code=c1", {
    state: "s1",
    back: "#/threads/t1",
    ask: { thread_id: "t1", item_id: "ask1" },
  });

  const result = await finishReturn();

  expect(result).toEqual({ kind: "connected", account: "me", answered: true });
  expect(finished).toEqual([{ state: "s1", code: "c1" }]);
  expect(answered).toEqual([{ decision: "connected", via: "pwa" }]);
  expect(window.location.search).toBe("");
  expect(window.location.hash).toBe("#/threads/t1");
  expect(window.sessionStorage.getItem("ea.connect.pending")).toBeNull();
});

test("a request held for Home is answered by its task", async () => {
  const answered: unknown[] = [];
  server.use(
    http.post("*/connect/google/finish", () => HttpResponse.json(account)),
    http.post("*/tasks/k1/answer", async ({ request }) => {
      answered.push(await request.json());
      return HttpResponse.json({});
    }),
  );
  comingBack("state=s1&code=c1", {
    state: "s1",
    back: "#/home",
    ask: { thread_id: "", item_id: "k1" },
  });

  await finishReturn();

  expect(answered).toEqual([{ decision: "connected", via: "pwa" }]);
});

test("a connection from Settings answers no request", async () => {
  server.use(
    http.post("*/connect/google/finish", () => HttpResponse.json(account)),
  );
  comingBack("state=s1&code=c1", {
    state: "s1",
    back: "#/settings",
    ask: null,
  });

  expect(await finishReturn()).toEqual({
    kind: "connected",
    account: "me",
    answered: false,
  });
});

test("denying on Google's screen leaves the request open", async () => {
  comingBack("state=s1&error=access_denied", {
    state: "s1",
    back: "#/home",
    ask: { thread_id: "t1", item_id: "ask1" },
  });

  expect(await finishReturn()).toEqual({ kind: "denied" });
});

test("a failed trade says so and does not answer", async () => {
  server.use(
    http.post("*/connect/google/finish", () =>
      HttpResponse.json({ detail: "no" }, { status: 502 }),
    ),
  );
  comingBack("state=s1&code=c1", {
    state: "s1",
    back: "#/home",
    ask: { thread_id: "t1", item_id: "ask1" },
  });

  expect(await finishReturn()).toEqual({ kind: "failed" });
});

test("a page load Google did not send back is left alone", async () => {
  comingBack("state=other&code=c1", {
    state: "s1",
    back: "#/home",
    ask: null,
  });

  expect(await finishReturn()).toBeNull();
  expect(window.location.search).toBe("?state=other&code=c1");
});

test("a plain page load has nothing to finish", async () => {
  expect(await finishReturn()).toBeNull();
});
