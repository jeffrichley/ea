import { expect, test } from "@playwright/test";

// Home, end to end on the fake launcher: an approval request filed in a thread shows
// as a Needs-you card, is approved there, and the card goes without a reload.

test("approve from Home: the card appears live and leaves once answered", async ({
  page,
}, info) => {
  await page.goto("/#/home");
  const needs = page.getByRole("region", { name: "Needs you" });
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  // Start the thread from another tab of the same app, so Home sees it by the stream.
  const other = await page.context().newPage();
  await other.goto("/#/threads");
  await other
    .getByRole("textbox", { name: "Start a new thread" })
    .fill(`ask approval home ${info.project.name} ${String(Date.now())}`);
  await other.keyboard.press("Enter");
  await expect(other.getByRole("log", { name: "Messages" })).toContainText(
    "Email Dr. Okafor to move the meeting",
  );
  await other.close();

  const approve = needs.getByRole("button", { name: /^Approve$/ }).first();
  await expect(approve).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    /needs? you/,
  );

  await approve.click();

  await expect(needs.getByRole("button", { name: /^Approve$/ })).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(
    "All clear",
  );
});
