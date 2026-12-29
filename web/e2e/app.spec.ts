import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";

const PAGES = ["/", "/start", "/runs", "/outbox", "/display"];
const LOOKS = [
  { name: "light", display: { theme: "light" } },
  { name: "dark", display: { theme: "dark" } },
  { name: "light, high contrast", display: { theme: "light", contrast: "high" } },
  { name: "dark, high contrast", display: { theme: "dark", contrast: "high" } },
  { name: "light, color-blind safe", display: { theme: "light", colors: "safe" } },
  { name: "dark, color-blind safe", display: { theme: "dark", colors: "safe" } },
  { name: "largest text, legible typeface", display: { text: "150", font: "legible" } },
];

let problems: string[] = [];
test.beforeEach(({ page }) => {
  problems = [];
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => message.type() === "error" && problems.push(message.text()));
});
test.afterEach(() => expect(problems).toEqual([]));

async function open(page: Page, path: string) {
  await page.goto(path);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.waitForLoadState("networkidle");
}

for (const look of LOOKS) {
  test(`every page is accessible and fits: ${look.name} @every-size`, async ({ page }) => {
    await page.addInitScript((value) => localStorage.setItem("holdpoint-display", value), JSON.stringify(look.display));
    for (const path of PAGES) {
      await open(page, path);
      const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
      expect(result.violations.map((v) => `${path} ${v.id}: ${v.nodes[0]?.target}`)).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), `${path} scrolls sideways`).toBeLessThanOrEqual(0);
    }
  });
}

test("display settings are kept after a reload", async ({ page }) => {
  await open(page, "/display");
  await page.getByRole("radio", { name: "Dark" }).check();
  await page.getByRole("radio", { name: "Largest" }).check();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("data-text", "150");
  await page.getByRole("button", { name: "Reset all" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-text", "100");
});


async function begin(page: Page, name: string) {
  await open(page, "/start");
  await page.getByRole("button", { name, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
  await expect(page.getByText("Nothing below this line has happened")).toBeVisible();
}
const main = (page: Page) => page.getByRole("main");

test("nothing is done until a person approves it with the keyboard", async ({ page }) => {
  await begin(page, "Gwen Abbott");
  await expect(main(page).getByText("Ticket created in the practice system")).toHaveCount(0);
  await page.getByRole("button", { name: "Approve and create a ticket" }).press("Enter");
  await expect(page.getByText("Ticket created in the practice system")).toBeVisible();
  await expect(page.locator(".barrier")).toContainText("You approved this");
  await expect(page.locator(".barrier")).toBeFocused();
  await page.getByRole("link", { name: "Done", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Ticket created: Gwen Abbott" }).first()).toBeVisible();
});

test("a changed action gets a new fingerprint and says who changed it", async ({ page }) => {
  await begin(page, "Lantern Lane Cleaning Agreement");
  const print = await page.locator(".permit .mono").last().textContent();
  await page.getByRole("button", { name: "Change it" }).click();
  await page.getByLabel("Your note").fill("Ask for a trial month.");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Changed by you")).toBeVisible();
  await expect(page.locator(".permit .mono").last()).not.toHaveText(print ?? "");
  await page.getByRole("button", { name: "Approve and save the review" }).click();
  await expect(page.getByText("Review saved in the practice system")).toBeVisible();
});

test("an unclear request can't be approved until a person fills it in", async ({ page }) => {
  await begin(page, "Marcus Yoon");
  await expect(page.getByRole("button", { name: /^Approve/ })).toHaveCount(0);
  await page.getByLabel("Topic").selectOption("account");
  await page.getByLabel("Reply").fill("Which order do you mean?");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("button", { name: "Approve and create a ticket" })).toBeEnabled();
  await page.getByRole("button", { name: "Refuse" }).click();
  await expect(page.locator(".barrier")).toContainText("Nothing was done");
});

test("the home page shows the queue and keeps the chosen run", async ({ page }) => {
  await open(page, "/");
  const queue = page.getByRole("navigation", { name: /waiting action/ });
  await queue.getByRole("link", { name: /Bramble/ }).first().click();
  await expect(queue.getByRole("link", { name: /Bramble/ }).first()).toHaveAttribute("aria-current", "true");
  await expect(page.getByText("Cancelling needs more than 60 days of notice")).toBeVisible();
  await expect(page.locator("q").first()).toContainText("ninety (90) days");
});

test("add and remove a schedule", async ({ page }) => {
  await open(page, "/start");
  await page.getByLabel("Day").selectOption("Friday");
  await page.getByLabel("Time", { exact: true }).fill("16:30");
  await page.getByLabel("Time zone").selectOption("Europe/London");
  await page.getByRole("button", { name: "Add" }).click();
  await expect(page.getByText("Friday at 16:30, Europe/London")).toBeVisible();
  await page.getByRole("button", { name: "Remove Friday at 16:30" }).click();
  await expect(page.getByText("Friday at 16:30, Europe/London")).toHaveCount(0);
});

test("your own text needs a model, and the window says how to get one", async ({ page }) => {
  await open(page, "/start");
  await page.getByRole("button", { name: "Use your own" }).first().click();
  await expect(page.getByRole("dialog")).toContainText("LM Studio");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Use your own" }).first()).toBeFocused();
});
