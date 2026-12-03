import { expect, test } from "@playwright/test";

// The Ledger tab, end to end on the fake launcher: an approval request files a task
// for the principal ("Waiting on you"); once it is approved the Assistant's carry-on
// task runs and the tab shows it done in the Assistant's lane.

interface Item {
  id: string;
  type: string;
}

test("the Ledger shows the approval waiting on you, then the work it started done", async ({
  page,
  request,
}, info) => {
  await page.goto("/#/threads");
  await page
    .getByRole("textbox", { name: "Start a new thread" })
    .fill(`ask approval ledger ${info.project.name} ${String(Date.now())}`);
  await page.keyboard.press("Enter");
  const log = page.getByRole("log", { name: "Messages" });
  await expect(
    log.getByText("Email Dr. Okafor to move the meeting"),
  ).toBeVisible();
  const threadId = page.url().split("/").pop() ?? "";

  await page.goto("/#/ledger");

  await expect(page.getByRole("heading", { name: "Ledger" })).toBeVisible();
  await expect(page.getByText("Waiting on you").first()).toBeVisible();

  const items = (await (
    await request.get(`/threads/${threadId}/items`)
  ).json()) as Item[];
  const ask = items.find((i) => i.type === "approval_request");
  expect(ask).toBeDefined();
  const answered = await request.post(
    `/threads/${threadId}/items/${ask?.id ?? ""}/answer`,
    { data: { decision: "approved" } },
  );
  expect(answered.ok()).toBe(true);

  const carried = page
    .getByRole("listitem")
    .filter({ hasText: "Carry on: Email Dr. Okafor to move the meeting" })
    .filter({ hasText: "done" });
  await expect(carried.first()).toBeVisible({ timeout: 15_000 });
});
