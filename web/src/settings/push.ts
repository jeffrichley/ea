import {
  getPushKey,
  removePushSubscription,
  savePushSubscription,
} from "../api/client";

/** Where this device stands on push. */
export type PushState =
  /** Checking. */
  | "checking"
  /** No push here: an old browser, or the app is not installed (iPhone). */
  | "unsupported"
  /** The browser has push but the app's service worker is not running. */
  | "no-worker"
  /** The principal said no in the browser; only the browser can undo that. */
  | "blocked"
  | "off"
  | "on";

function supported(): boolean {
  return (
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  );
}

async function registration(): Promise<ServiceWorkerRegistration | undefined> {
  return navigator.serviceWorker.getRegistration();
}

/** Where this device stands now. */
export async function pushState(): Promise<PushState> {
  if (!supported()) return "unsupported";
  const worker = await registration();
  if (worker === undefined) return "no-worker";
  if (Notification.permission === "denied") return "blocked";
  const existing = await worker.pushManager.getSubscription();
  return existing !== null && Notification.permission === "granted"
    ? "on"
    : "off";
}

function keyBytes(key: string): Uint8Array<ArrayBuffer> {
  const padded = key.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(padded.padEnd(Math.ceil(padded.length / 4) * 4, "="));
  return Uint8Array.from(binary, (c) => c.charCodeAt(0));
}

/** Asks permission, subscribes this device and tells the daemon; the new state. */
export async function enablePush(): Promise<PushState> {
  const worker = await registration();
  if (worker === undefined) return "no-worker";
  if ((await Notification.requestPermission()) !== "granted") return "blocked";
  const subscription = await worker.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: keyBytes(await getPushKey()),
  });
  const { endpoint, keys } = subscription.toJSON() as {
    endpoint: string;
    keys: { p256dh: string; auth: string };
  };
  await savePushSubscription({ endpoint, keys });
  return "on";
}

/** Unsubscribes this device and tells the daemon; the new state. */
export async function disablePush(): Promise<PushState> {
  const worker = await registration();
  const existing = await worker?.pushManager.getSubscription();
  if (existing) {
    await removePushSubscription(existing.endpoint);
    await existing.unsubscribe();
  }
  return "off";
}
