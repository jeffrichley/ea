import { expect, test } from "@playwright/test";

// An approval request, end to end on the fake launcher: a session files it with
// `ea ask approval`, the principal approves it in the thread, and a worker session
// carries on and finishes the follow-up task.

test("approve an approval request: it shows answered and the work carries on", async ({
  page,
  request,
}, info) => {
  const text = `ask approval ${info.project.name} ${String(Date.now())}`;
  await page.goto("/#/threads");
  await page.getByRole("textbox", { name: "Start a new thread" }).fill(text);
  await page.keyboard.press("Enter");

  const log = page.getByRole("log", { name: "Messages" });
  await expect(
    log.getByText("Email Dr. Okafor to move the meeting"),
  ).toBeVisible();
  await expect(
    log.getByText("Hello, can we move our meeting to Friday?"),
  ).toBeVisible();

  await log.getByRole("button", { name: "Approve", exact: true }).click();

  await expect(log.getByText(/You approved/)).toBeVisible();
  await expect(
    log.getByRole("button", { name: "Approve", exact: true }),
  ).toHaveCount(0);

  await expect
    .poll(async () => {
      const tasks = (await (await request.get("/tasks")).json()) as {
        name: string;
        status: string;
      }[];
      return tasks.filter(
        (t) =>
          t.name === "Carry on: Email Dr. Okafor to move the meeting" &&
          t.status === "done",
      ).length;
    })
    .toBeGreaterThan(0);
});

test("edit and approve, and answer a choice", async ({ page }, info) => {
  await page.goto("/#/threads");
  await page
    .getByRole("textbox", { name: "Start a new thread" })
    .fill(`ask approval edit ${info.project.name} ${String(Date.now())}`);
  await page.keyboard.press("Enter");
  const log = page.getByRole("log", { name: "Messages" });
  await log.getByRole("button", { name: "Edit" }).click();
  const box = log.getByRole("textbox", { name: "What it sends" });
  await box.fill("Friday works better.");
  await log.getByRole("button", { name: "Approve edited" }).click();
  await expect(log.getByText(/edited and approved/)).toBeVisible();

  await page.goto("/#/threads");
  await page
    .getByRole("textbox", { name: "Start a new thread" })
    .fill(`ask choice ${info.project.name} ${String(Date.now())}`);
  await page.keyboard.press("Enter");
  await log.getByRole("radio", { name: /Evening/ }).check();
  await log.getByRole("button", { name: "Choose" }).click();
  await expect(log.getByText(/You chose/)).toBeVisible();
});
