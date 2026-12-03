import type { Page } from "@playwright/test";

/** Opens a new thread from the Threads tab and sends its first message. */
export async function startThread(page: Page, text: string): Promise<void> {
  await page.goto("/#/threads");
  await page.getByRole("button", { name: /New thread/ }).click();
  await page
    .getByRole("region", { name: "New thread" })
    .getByRole("textbox", { name: "Message" })
    .fill(text);
  await page.keyboard.press("Enter");
}
