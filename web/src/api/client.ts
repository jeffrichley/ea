import type { components } from "./schema";
import { apiUrl } from "./url";

/** The daemon's shapes, as generated from its OpenAPI schema (`npm run api`). */
export type ThreadOut = components["schemas"]["ThreadOut"];
export type ItemOut = components["schemas"]["ItemOut"];
export type AttachmentOut = components["schemas"]["AttachmentOut"];
export type SecretOut = components["schemas"]["SecretOut"];
export type UseOut = components["schemas"]["UseOut"];

/** The daemon answered, but not with success. */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, url: string) {
    super(`${url} answered ${String(status)}`);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(apiUrl(path), init);
  if (!response.ok) throw new ApiError(response.status, path);
  return (await response.json()) as T;
}

function post<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function listThreads(signal?: AbortSignal): Promise<ThreadOut[]> {
  return request<ThreadOut[]>("/threads", signal ? { signal } : undefined);
}

/** Interrupts the thread's current turn at once. */
export function stopThread(threadId: string): Promise<{ stopped: boolean }> {
  return post<{ stopped: boolean }>(`/threads/${threadId}/stop`, {});
}

/** Starts a thread held by the Assistant, which answers at once. */
/** Starts a thread; `attachments` are ids from `stageAttachment`. */
export function createThread(
  text: string,
  attachments: readonly string[] = [],
): Promise<ThreadOut> {
  const body = attachments.length > 0 ? { text, attachments } : { text };
  return post<ThreadOut>("/threads", body);
}

/** Holds a file picked before its thread exists, for `createThread` to name. */
export function stageAttachment(file: File): Promise<AttachmentOut> {
  return request<AttachmentOut>(
    `/attachments?name=${encodeURIComponent(file.name)}`,
    {
      method: "POST",
      headers: { "Content-Type": file.type || "application/octet-stream" },
      body: file,
    },
  );
}

/** Sends a message; `attachments` are ids from `uploadAttachment` on this thread. */
export function postMessage(
  threadId: string,
  text: string,
  attachments: readonly string[] = [],
): Promise<ItemOut> {
  const body = attachments.length > 0 ? { text, attachments } : { text };
  return post<ItemOut>(`/threads/${threadId}/messages`, body);
}

/** Saves a file with the thread, to be named in its next message. */
export function uploadAttachment(
  threadId: string,
  file: File,
): Promise<AttachmentOut> {
  return request<AttachmentOut>(
    `/threads/${threadId}/attachments?name=${encodeURIComponent(file.name)}`,
    {
      method: "POST",
      headers: { "Content-Type": file.type || "application/octet-stream" },
      body: file,
    },
  );
}

/** Where an attachment's bytes are. */
export function attachmentUrl(threadId: string, attachmentId: string): string {
  return apiUrl(`/threads/${threadId}/attachments/${attachmentId}`);
}

export type TaskOut = components["schemas"]["TaskOut"];
export type RunOut = components["schemas"]["RunOut"];
export type TaskDetail = components["schemas"]["TaskDetail"];

export type GraphOut = components["schemas"]["GraphOut"];

/** The agents' Stores as nodes and edges: one agent's, or (no `agent`) every one's. */
export function getGraph(
  agent: string | null,
  signal?: AbortSignal,
): Promise<GraphOut> {
  const query = agent === null ? "" : `?agent=${encodeURIComponent(agent)}`;
  return request<GraphOut>(
    `/memory/graph${query}`,
    signal ? { signal } : undefined,
  );
}

/** Every task on the ledger, any assignee, any status, each with its runs. */
export function listTasks(signal?: AbortSignal): Promise<TaskDetail[]> {
  return request<TaskDetail[]>("/tasks", signal ? { signal } : undefined);
}

/** What the principal sends to answer an approval request, a choice or a secret request. */
export type AskAnswer =
  | { decision: "approved"; edited_payload: string | null }
  | { decision: "declined" }
  | { option_id: string }
  | { something_else: string }
  | { value: string; also_grant?: string[] }
  | { link: string; also_grant?: string[] }
  | { decision: "connected" };

/** Answers an ask once; the daemon refuses (409) one already answered or withdrawn. */
export function answerAsk(
  threadId: string,
  itemId: string,
  answer: AskAnswer,
): Promise<ItemOut> {
  return post<ItemOut>(`/threads/${threadId}/items/${itemId}/answer`, {
    ...answer,
    via: "pwa",
  });
}

/** Answers an ask that was filed with no thread, by the task behind it. */
export function answerHeldAsk(
  taskId: string,
  answer: AskAnswer,
): Promise<ItemOut> {
  return post<ItemOut>(`/tasks/${taskId}/answer`, { ...answer, via: "pwa" });
}

/** Closes a task assigned to the principal; the note goes to the agent that asked for it. */
export function closeTask(
  taskId: string,
  note: string | null,
): Promise<TaskOut> {
  return post<TaskOut>(`/tasks/${taskId}/done`, { note });
}

export type BriefOut = components["schemas"]["BriefOut"];
export type FailureOut = components["schemas"]["FailureOut"];
export type BriefNotice = components["schemas"]["HomeNoticeOut"];

/** What Home shows: what needs the principal, what is moving, what got done. */
export function getBrief(signal?: AbortSignal): Promise<BriefOut> {
  return request<BriefOut>("/brief", signal ? { signal } : undefined);
}

/** Marks an unthreaded notice seen, so Home stops showing it. */
export function markNoticeSeen(noticeId: string): Promise<{ id: string }> {
  return post<{ id: string }>(`/brief/notices/${noticeId}/seen`, {});
}

/** Stops Home showing a task's failure; the task itself is untouched. */
export function markFailureSeen(taskId: string): Promise<{ id: string }> {
  return post<{ id: string }>(`/brief/failures/${taskId}/seen`, {});
}

/** The daemon's VAPID public key (base64url), which a browser subscribes with. */
export function getPushKey(): Promise<string> {
  return request<{ public_key: string }>("/push/key").then((k) => k.public_key);
}

/** Opts this device in: keeps the browser's push subscription on the daemon. */
export function savePushSubscription(subscription: {
  endpoint: string;
  keys: { p256dh: string; auth: string };
}): Promise<{ subscribed: boolean }> {
  return post<{ subscribed: boolean }>("/push/subscriptions", subscription);
}

/** Opts this device out: the daemon forgets the subscription. */
export function removePushSubscription(
  endpoint: string,
): Promise<{ subscribed: boolean }> {
  return post<{ subscribed: boolean }>("/push/subscriptions/remove", {
    endpoint,
  });
}

/** A call the daemon answers with no body (204). */
async function send(path: string, init: RequestInit): Promise<void> {
  const response = await fetch(apiUrl(path), init);
  if (!response.ok) throw new ApiError(response.status, path);
}

/** Every secret's name, grants, last use and 90-day flag; never a value. */
export function listSecrets(signal?: AbortSignal): Promise<SecretOut[]> {
  return request<SecretOut[]>("/secrets", signal ? { signal } : undefined);
}

/** The agents a secret can be granted to. */
export function listSecretAgents(signal?: AbortSignal): Promise<string[]> {
  return request<string[]>("/secrets/agents", signal ? { signal } : undefined);
}

/** The recovery key in a response, if it carries one: only when the vault was just made. */
async function recoveryKeyOf(response: Response): Promise<string | null> {
  const text = await response.text();
  if (text === "") return null;
  const body = JSON.parse(text) as { recovery_key?: string | null };
  return body.recovery_key ?? null;
}

/**
 * Stores a secret and grants it to `agents`; the value goes nowhere else. If that made
 * the vault, the daemon answers with its recovery key, to be shown once.
 */
export async function addSecret(secret: {
  name: string;
  value: string;
  agents: string[];
}): Promise<{ recovery_key: string | null }> {
  const path = "/secrets";
  const response = await fetch(apiUrl(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(secret),
  });
  if (!response.ok) throw new ApiError(response.status, path);
  return { recovery_key: await recoveryKeyOf(response) };
}

/** Grants a stored secret to one more agent. */
export function grantSecret(name: string, agent: string): Promise<void> {
  return send(`/secrets/${encodeURIComponent(name)}/grants`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ agent }),
  });
}

/** Takes an agent's grant of a secret away. */
export function revokeSecret(name: string, agent: string): Promise<void> {
  return send(
    `/secrets/${encodeURIComponent(name)}/grants/${encodeURIComponent(agent)}`,
    { method: "DELETE" },
  );
}

/** The usage log, oldest first, narrowed to an agent and/or a secret. */
export function listSecretUses(
  filter: { agent?: string; secret?: string },
  signal?: AbortSignal,
): Promise<UseOut[]> {
  const query = new URLSearchParams();
  if (filter.agent) query.set("agent", filter.agent);
  if (filter.secret) query.set("secret", filter.secret);
  const text = query.toString();
  return request<UseOut[]>(
    `/secrets/uses${text ? `?${text}` : ""}`,
    signal ? { signal } : undefined,
  );
}

export type FeatureOut = components["schemas"]["FeatureOut"];

/** Every feature with where it stands: off, pending (with `missing`) or on. */
export function listFeatures(signal?: AbortSignal): Promise<FeatureOut[]> {
  return request<FeatureOut[]>("/features", signal ? { signal } : undefined);
}

/** Turns a feature on (or, if its connection isn't verified, leaves it pending), or off. */
export function setFeature(name: string, on: boolean): Promise<FeatureOut> {
  return post<FeatureOut>(
    `/features/${encodeURIComponent(name)}/${on ? "on" : "off"}`,
    {},
  );
}

export type ConnectionsOut = components["schemas"]["ConnectionsOut"];
export type AccountOut = components["schemas"]["AccountOut"];

/** Whether the OAuth client is set, how to make one, and each connected Google account. */
export function getConnections(signal?: AbortSignal): Promise<ConnectionsOut> {
  return request<ConnectionsOut>(
    "/connect/google",
    signal ? { signal } : undefined,
  );
}

/**
 * Keeps the principal's OAuth client in the vault. If that made the vault, the daemon
 * answers with its recovery key, to be shown once; otherwise it answers with nothing.
 */
export async function saveGoogleClient(
  clientId: string,
  clientSecret: string,
): Promise<{ recovery_key: string | null }> {
  const path = "/connect/google/client";
  const response = await fetch(apiUrl(path), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ client_id: clientId, client_secret: clientSecret }),
  });
  if (!response.ok) throw new ApiError(response.status, path);
  return { recovery_key: await recoveryKeyOf(response) };
}

/** Starts one consent; Google's address to open, and the state that comes back. */
export function beginGoogle(request_: {
  account: string;
  access: "read" | "act";
  redirect_uri: string;
  agents: string[];
}): Promise<{ url: string; state: string }> {
  return post<{ url: string; state: string }>(
    "/connect/google/begin",
    request_,
  );
}

/** Trades the code Google sent back for tokens, kept in the vault. */
export function finishGoogle(state: string, code: string): Promise<AccountOut> {
  return post<AccountOut>("/connect/google/finish", { state, code });
}
