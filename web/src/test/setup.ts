import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterAll, afterEach, beforeAll } from "vitest";
import { server } from "./server";

// A request no handler answers is an error, never a silent pass-through.
beforeAll(() => {
  server.listen({ onUnhandledFrame: "error" });
});
afterEach(() => {
  cleanup();
  window.location.hash = "";
  server.resetHandlers();
});
afterAll(() => {
  server.close();
});

// jsdom has no layout, so nothing scrolls.
Element.prototype.scrollIntoView = () => undefined;

// jsdom has no screen either: every media query reads as a phone's. ea reads only
// `matches`, so the stand-in carries no listeners.
window.matchMedia = (query: string) =>
  Object.assign(new EventTarget(), {
    matches: false,
    media: query,
    onchange: null,
  }) as unknown as MediaQueryList;
