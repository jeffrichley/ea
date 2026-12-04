import { expect, test } from "@playwright/test";
import { startThread } from "./start";

// The daemon is shared by every test, so each one names its thread by its own text.

test("chat over SSE: a new thread gets the Assistant's streamed-in reply", async ({
  page,
}, info) => {
  const text = `hello from ${info.project.name}`;
  await startThread(page, text);

  const log = page.getByRole("log", { name: "Messages" });
  await expect(log.getByText(text, { exact: true })).toBeVisible();
  await expect(log.getByText(`You said: ${text}`)).toBeVisible();
  await expect(page).toHaveURL(/#\/threads\/\w+/);

  await page.getByRole("textbox", { name: "Message" }).fill("and again");
  await page.keyboard.press("Enter");
  await expect(
    log.getByText("You said: and again", { exact: true }),
  ).toBeVisible();
});

test("the thread list shows the latest gist and reopens the thread", async ({
  page,
}, info) => {
  const text = `list me ${info.project.name}`;
  await startThread(page, text);
  await expect(
    page.getByRole("log", { name: "Messages" }).getByText(`You said: ${text}`),
  ).toBeVisible();

  await page.goto("/#/threads");

  const row = page.getByRole("button", { name: new RegExp(text) });
  await expect(row).toContainText(`You said: ${text}`);
  await row.click();
  await expect(
    page.getByRole("log", { name: "Messages" }).getByText(text).first(),
  ).toBeVisible();
});

test("the shell lays out for the screen: sidebar on a desktop, tab bar on a phone", async ({
  page,
}, info) => {
  await page.goto("/");
  const navs = page.getByRole("navigation", { name: "Main" });

  // Only the one laid out for this screen is visible.
  await expect(navs.locator("visible=true")).toHaveCount(1);
  const box = await navs.locator("visible=true").boundingBox();
  const viewport = page.viewportSize();
  if (box === null || viewport === null) throw new Error("not laid out");
  if (info.project.name === "phone") {
    expect(box.y).toBeGreaterThan(viewport.height / 2);
    expect(box.width).toBeGreaterThan(viewport.width * 0.9);
  } else {
    expect(box.x).toBeLessThan(40);
    expect(box.width).toBeLessThan(300);
  }
});

test("on a phone an open thread replaces the list, and Back returns to it", async ({
  page,
}, info) => {
  test.skip(info.project.name !== "phone", "a desktop shows both side by side");
  await startThread(page, "phone chat");
  const log = page.getByRole("log", { name: "Messages" });
  await expect(log).toBeVisible();
  await expect(page.getByRole("button", { name: /New thread/ })).toBeHidden();

  await page
    .getByRole("button", { name: /Threads/ })
    .first()
    .click();

  await expect(page.getByRole("button", { name: /New thread/ })).toBeVisible();
});

test("on a desktop an open thread sits beside the list and fills the rest of the screen", async ({
  page,
}, info) => {
  test.skip(info.project.name === "phone", "a phone shows one at a time");
  await startThread(page, "desktop chat");
  const log = page.getByRole("log", { name: "Messages" });
  await expect(log).toBeVisible();

  await expect(page.getByRole("button", { name: /New thread/ })).toBeVisible();
  const box = await log.boundingBox();
  const viewport = page.viewportSize();
  if (box === null || viewport === null) throw new Error("not laid out");
  expect(box.width).toBeGreaterThan(viewport.width / 2);
});

test("the daemon serves an installable PWA: manifest and service worker", async ({
  page,
  request,
}) => {
  await page.goto("/");

  const manifest = await request.get("/manifest.webmanifest");
  expect(manifest.ok()).toBe(true);
  expect(await manifest.json()).toMatchObject({ display: "standalone" });
  const worker = await request.get("/sw.js");
  expect(worker.headers()["content-type"]).toMatch(/javascript/);
  await expect
    .poll(() =>
      page.evaluate(
        async () => (await navigator.serviceWorker.ready).active !== null,
      ),
    )
    .toBe(true);
});

test("a file attached in a thread is saved by the daemon and listed on the message", async ({
  page,
}, info) => {
  await startThread(page, `attach ${info.project.name}`);
  const log = page.getByRole("log", { name: "Messages" });
  await expect(
    log.getByText("You said: attach", { exact: false }),
  ).toBeVisible();

  await page
    .getByRole("region", { name: "Thread" })
    .getByLabel("Files to attach")
    .setInputFiles({
      name: "notes.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("remember the milk"),
    });
  await expect(page.getByRole("list", { name: "Attached" })).toContainText(
    "notes.txt",
  );
  await page.getByRole("textbox", { name: "Message" }).fill("see file");
  await page.keyboard.press("Enter");

  const link = log.getByRole("link", { name: "notes.txt" });
  await expect(link).toBeVisible();
  const saved = await page.request.get((await link.getAttribute("href")) ?? "");
  expect(await saved.text()).toBe("remember the milk");
});

test("on a desktop, a new or opened thread puts the cursor in its message box", async ({
  page,
}, info) => {
  test.skip(info.project.name === "phone", "a phone keeps the keyboard down");
  await page.goto("/#/threads");
  await page.getByRole("button", { name: /New thread/ }).click();
  await expect(page.getByRole("textbox", { name: "Message" })).toBeFocused();

  await page.keyboard.type("focus me");
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(/#\/threads\/(?!new)\w+/);
  await expect(page.getByRole("textbox", { name: "Message" })).toBeFocused();
});

test("on a phone, opening a thread leaves the keyboard down", async ({
  page,
}, info) => {
  test.skip(info.project.name !== "phone", "a desktop focuses the box");
  await startThread(page, "no keyboard");

  await expect(page).toHaveURL(/#\/threads\/(?!new)\w+/);
  await expect(page.getByRole("textbox", { name: "Message" })).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "Message" }),
  ).not.toBeFocused();
});

test("a new thread can start with a file attached before its first message", async ({
  page,
}, info) => {
  await page.goto("/#/threads");
  await page.getByRole("button", { name: /New thread/ }).click();
  const pane = page.getByRole("region", { name: "New thread" });
  await pane.getByLabel("Files to attach").setInputFiles({
    name: "first.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("from the start"),
  });
  await expect(pane.getByRole("list", { name: "Attached" })).toContainText(
    "first.txt",
  );
  await pane
    .getByRole("textbox", { name: "Message" })
    .fill(`with a file ${info.project.name}`);
  await page.keyboard.press("Enter");

  const link = page
    .getByRole("log", { name: "Messages" })
    .getByRole("link", { name: "first.txt" });
  await expect(link).toBeVisible();
  const saved = await page.request.get((await link.getAttribute("href")) ?? "");
  expect(await saved.text()).toBe("from the start");
});

test("on a phone, a long unbroken path doesn't make the thread scroll sideways", async ({
  page,
}, info) => {
  test.skip(
    info.project.name !== "phone",
    "a phone's narrow screen is the case",
  );
  const path = `/Users/someone/ea/attachments/${"a1b2c3d4e5f6".repeat(12)}/IMG.jpeg`;
  await startThread(page, `see \`${path}\` ${info.project.name}`);
  const log = page.getByRole("log", { name: "Messages" });
  await expect(log.getByText(/You said/)).toBeVisible();

  const overflow = await log.evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("on a phone, the message box is big enough that tapping it doesn't zoom", async ({
  page,
}, info) => {
  test.skip(info.project.name !== "phone", "only a phone zooms a small box");
  await page.goto("/#/threads");
  await page.getByRole("button", { name: /New thread/ }).click();

  const size = await page
    .getByRole("textbox", { name: "Message" })
    .evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
  expect(size).toBeGreaterThanOrEqual(16);
});
