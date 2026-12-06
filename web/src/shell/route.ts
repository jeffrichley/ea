import { useCallback, useSyncExternalStore } from "react";

export type TabId = "home" | "threads" | "ledger" | "memory" | "settings";

/** Where the app is: a tab, and on Threads possibly one open thread. */
export interface Route {
  tab: TabId;
  threadId: string | null;
}

const tabs: readonly TabId[] = [
  "home",
  "threads",
  "ledger",
  "memory",
  "settings",
];

/** `#/threads/abc` is the Threads tab with thread abc open; anything unknown is Home. */
export function parseRoute(hash: string): Route {
  const [tab, threadId] = hash.replace(/^#\/?/, "").split("/");
  const known = tabs.find((id) => id === tab) ?? "home";
  return {
    tab: known,
    threadId: known === "threads" && threadId ? threadId : null,
  };
}

export function routeHash(route: Route): string {
  return route.threadId === null
    ? `#/${route.tab}`
    : `#/${route.tab}/${route.threadId}`;
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener("hashchange", onChange);
  return () => {
    window.removeEventListener("hashchange", onChange);
  };
}

/**
 * The route, kept in the URL's hash so a reload, a link and a phone's back button all
 * land where they should. The daemon serves one page; it needs no routes of its own.
 */
export function useRoute(): [Route, (route: Route) => void] {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  const go = useCallback((route: Route) => {
    window.location.hash = routeHash(route);
  }, []);
  return [parseRoute(hash), go];
}
