import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { server } from "../test/server";
import { SettingsView } from "./SettingsView";

interface Device {
  permission: NotificationPermission;
  subscribed: boolean;
  worker: boolean;
}

/** A browser with push, as the test describes it; the subscription lives in `device`. */
function browser(device: Device) {
  const subscription = {
    endpoint: "https://push.example/device",
    toJSON: () => ({
      endpoint: "https://push.example/device",
      keys: { p256dh: "pk", auth: "ak" },
    }),
    unsubscribe: vi.fn(() => {
      device.subscribed = false;
      return Promise.resolve(true);
    }),
  };
  const subscribe = vi.fn(() => {
    device.subscribed = true;
    return Promise.resolve(subscription);
  });
  const registration = {
    pushManager: {
      getSubscription: () =>
        Promise.resolve(device.subscribed ? subscription : null),
      subscribe,
    },
  };
  vi.stubGlobal("PushManager", vi.fn());
  vi.stubGlobal("Notification", {
    get permission() {
      return device.permission;
    },
    requestPermission: vi.fn(() => {
      device.permission = "granted";
      return Promise.resolve("granted");
    }),
  });
  Object.defineProperty(navigator, "serviceWorker", {
    configurable: true,
    value: {
      getRegistration: () =>
        Promise.resolve(device.worker ? registration : undefined),
    },
  });
  return { subscribe, subscription };
}

let saved: unknown[] = [];
let removed: unknown[] = [];

beforeEach(() => {
  saved = [];
  removed = [];
  server.use(
    http.get("*/secrets", () => HttpResponse.json([])),
    http.get("*/secrets/agents", () => HttpResponse.json([])),
    http.get("*/secrets/uses", () => HttpResponse.json([])),
    http.get("*/features", () => HttpResponse.json([])),
    http.get("*/connect/google", () =>
      HttpResponse.json({ client: true, client_steps: [], accounts: [] }),
    ),
    http.get("*/push/key", () => HttpResponse.json({ public_key: "BAUD" })),
    http.post("*/push/subscriptions", async ({ request }) => {
      saved.push(await request.json());
      return HttpResponse.json({ subscribed: true }, { status: 201 });
    }),
    http.post("*/push/subscriptions/remove", async ({ request }) => {
      removed.push(await request.json());
      return HttpResponse.json({ subscribed: false });
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "serviceWorker");
});

const toggle = () =>
  screen.findByRole("switch", { name: "Push notifications" });

test("a device that is not subscribed offers to opt in", async () => {
  browser({ permission: "default", subscribed: false, worker: true });

  render(<SettingsView />);

  expect(await toggle()).toHaveAttribute("aria-checked", "false");
  await waitFor(() => {
    expect(screen.getByRole("switch")).toBeEnabled();
  });
});

test("a subscribed device shows push on", async () => {
  browser({ permission: "granted", subscribed: true, worker: true });

  render(<SettingsView />);

  await waitFor(async () => {
    expect(await toggle()).toHaveAttribute("aria-checked", "true");
  });
});

test("opting in asks permission, subscribes with the daemon's key and saves it", async () => {
  const { subscribe } = browser({
    permission: "default",
    subscribed: false,
    worker: true,
  });
  render(<SettingsView />);
  await waitFor(() => {
    expect(screen.getByRole("switch")).toBeEnabled();
  });

  await userEvent.click(await toggle());

  await waitFor(() => {
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "true");
  });
  expect(subscribe).toHaveBeenCalledWith(
    expect.objectContaining({ userVisibleOnly: true }),
  );
  expect(saved).toEqual([
    {
      endpoint: "https://push.example/device",
      keys: { p256dh: "pk", auth: "ak" },
    },
  ]);
});

test("opting out unsubscribes the device and tells the daemon", async () => {
  const { subscription } = browser({
    permission: "granted",
    subscribed: true,
    worker: true,
  });
  render(<SettingsView />);
  await waitFor(() => {
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "true");
  });

  await userEvent.click(await toggle());

  await waitFor(() => {
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
  });
  expect(removed).toEqual([{ endpoint: "https://push.example/device" }]);
  expect(subscription.unsubscribe).toHaveBeenCalled();
});

test("a device that refuses notifications says where to allow them", async () => {
  browser({ permission: "denied", subscribed: false, worker: true });

  render(<SettingsView />);

  expect(await screen.findByText(/blocked/i)).toBeVisible();
  expect(screen.getByRole("switch")).toBeDisabled();
});

test("a browser with no push says so instead of offering a dead switch", async () => {
  render(<SettingsView />);

  expect(await screen.findByText(/can't receive push/i)).toBeVisible();
  expect(screen.getByRole("switch")).toBeDisabled();
});

test("without the service worker push is off, with the reason", async () => {
  browser({ permission: "default", subscribed: false, worker: false });

  render(<SettingsView />);

  expect(await screen.findByText(/installed app build/i)).toBeVisible();
  expect(screen.getByRole("switch")).toBeDisabled();
});

test("a failed opt-in is reported and leaves push off", async () => {
  browser({ permission: "default", subscribed: false, worker: true });
  server.use(
    http.get("*/push/key", () => new HttpResponse(null, { status: 500 })),
  );
  render(<SettingsView />);
  await waitFor(() => {
    expect(screen.getByRole("switch")).toBeEnabled();
  });

  await userEvent.click(await toggle());

  expect(await screen.findByRole("status")).toHaveTextContent(
    /couldn't change/i,
  );
  expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
});
