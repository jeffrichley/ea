import {
  answerAsk,
  answerHeldAsk,
  beginGoogle,
  finishGoogle,
} from "../api/client";

/** Where an answered request lives: its thread, or (no thread) its task's id. */
export interface AskRef {
  thread_id: string;
  item_id: string;
}

interface Pending {
  state: string;
  /** The page to go back to, as a URL hash. */
  back: string;
  /** The secret request to answer once Google is connected. */
  ask: AskRef | null;
}

const KEY = "ea.connect.pending";

/** Where Google sends the browser back to: this page, with no hash or query. */
export function redirectUri(): string {
  return `${window.location.origin}${window.location.pathname}`;
}

/** Why this page cannot send the principal to Google, with the fix; else null. */
function refusal(): string | null {
  const { protocol, hostname } = window.location;
  const here = hostname === "localhost" || hostname === "127.0.0.1";
  if (protocol === "https:" || here) return null;
  return "Google only sends you back to an https address. Open ea at its https address, then connect.";
}

export class ConsentRefused extends Error {}

export interface Consent {
  account: string;
  access: "read" | "act";
  agents: string[];
  ask: AskRef | null;
}

/** Starts one consent and leaves for Google; the page comes back through `finishReturn`. */
export async function startConsent(consent: Consent): Promise<void> {
  const refused = refusal();
  if (refused !== null) throw new ConsentRefused(refused);
  const { url, state } = await beginGoogle({
    account: consent.account,
    access: consent.access,
    redirect_uri: redirectUri(),
    agents: consent.agents,
  });
  const pending: Pending = {
    state,
    back: window.location.hash,
    ask: consent.ask,
  };
  window.sessionStorage.setItem(KEY, JSON.stringify(pending));
  window.location.assign(url);
}

export type ReturnResult =
  | { kind: "connected"; account: string; answered: boolean }
  | { kind: "denied" }
  | { kind: "failed" };

function readPending(state: string): Pending | null {
  const raw = window.sessionStorage.getItem(KEY);
  if (raw === null) return null;
  const pending = JSON.parse(raw) as Pending;
  return pending.state === state ? pending : null;
}

/**
 * If this page load is Google sending the browser back from a consent this tab started,
 * finish it (the daemon trades the code; no token reaches the page), answer the secret
 * request that asked, and put the address back as it was. Otherwise null.
 */
export async function finishReturn(): Promise<ReturnResult | null> {
  const query = new URLSearchParams(window.location.search);
  const state = query.get("state");
  if (state === null) return null;
  const pending = readPending(state);
  if (pending === null) return null;
  const code = query.get("code");
  window.sessionStorage.removeItem(KEY);
  window.history.replaceState(
    null,
    "",
    `${window.location.pathname}${pending.back}`,
  );
  if (code === null) return { kind: "denied" };
  try {
    const status = await finishGoogle(state, code);
    if (pending.ask === null) {
      return { kind: "connected", account: status.account, answered: false };
    }
    const body = { decision: "connected" } as const;
    await (pending.ask.thread_id === ""
      ? answerHeldAsk(pending.ask.item_id, body)
      : answerAsk(pending.ask.thread_id, pending.ask.item_id, body));
    return { kind: "connected", account: status.account, answered: true };
  } catch {
    return { kind: "failed" };
  }
}
