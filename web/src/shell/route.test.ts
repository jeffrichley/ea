import { expect, test } from "vitest";
import { parseRoute, routeHash } from "./route";

test("a thread's hash opens it on the Threads tab", () => {
  expect(parseRoute("#/threads/abc")).toEqual({
    tab: "threads",
    threadId: "abc",
  });
  expect(routeHash({ tab: "threads", threadId: "abc" })).toBe("#/threads/abc");
});

test("no hash, or one that names nothing, is Home", () => {
  expect(parseRoute("")).toEqual({ tab: "home", threadId: null });
  expect(parseRoute("#/nowhere/x")).toEqual({ tab: "home", threadId: null });
});

test("only Threads has an open thread", () => {
  expect(parseRoute("#/ledger/abc").threadId).toBeNull();
});
