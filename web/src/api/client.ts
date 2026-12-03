import type { components } from "./schema";
import { apiUrl } from "./url";

/** The daemon's shapes, as generated from its OpenAPI schema (`npm run api`). */
export type ThreadOut = components["schemas"]["ThreadOut"];
export type ItemOut = components["schemas"]["ItemOut"];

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
export function createThread(text: string): Promise<ThreadOut> {
  return post<ThreadOut>("/threads", { text });
}

export function postMessage(threadId: string, text: string): Promise<ItemOut> {
  return post<ItemOut>(`/threads/${threadId}/messages`, { text });
}

export type TaskOut = components["schemas"]["TaskOut"];
export type RunOut = components["schemas"]["RunOut"];
export type TaskDetail = components["schemas"]["TaskDetail"];

/** Every task on the ledger, any assignee, any status. */
export function listTasks(signal?: AbortSignal): Promise<TaskOut[]> {
  return request<TaskOut[]>("/tasks", signal ? { signal } : undefined);
}

/** One task with its runs. */
export function getTask(
  taskId: string,
  signal?: AbortSignal,
): Promise<TaskDetail> {
  return request<TaskDetail>(
    `/tasks/${taskId}`,
    signal ? { signal } : undefined,
  );
}
