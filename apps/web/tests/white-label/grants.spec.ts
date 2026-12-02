import { test, expect } from "@playwright/test";
import { cleanSignupFixtureQuota } from "./platform-operator";
test.afterAll(() => cleanSignupFixtureQuota());
const headers = { "X-Setu-Request": "1" };

test("grant register: record, budget, activate, receive a tranche, schedule a report", async ({ page, request, context }) => {
  cleanSignupFixtureQuota();
  const email = "grants-browser@example.test", password = "Grants-browser-QA-2026!";
  expect((await request.post("/api/v1/auth/signup", { headers, data: { name: "Grants tester", workspace_name: "Grants QA", email, password } })).status()).toBe(201);
  expect((await request.post("/api/v1/auth/login", { headers, data: { email, password } })).ok()).toBeTruthy();
  const created = await request.post("/api/v1/organizations", { headers, data: { name: "Sample Grants NGO", legal_type: "TRUST", registration_number: "GRANTS-QA", city: "Sample City", generate_compliance_plan: false } });
  expect(created.status()).toBe(201);
  const id = (await created.json()).organization.id;
  await context.addCookies((await request.storageState()).cookies);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`/organizations/${id}`);
  await page.getByRole("tab", { name: "Grants", exact: true }).click();
  await expect(page.getByText("No grants recorded for this organization.", { exact: true })).toBeVisible();

  await page.getByLabel("Grant name", { exact: true }).fill("Library corner");
  await page.getByLabel("Funder", { exact: true }).fill("Sample Foundation");
  await page.getByLabel("Sanctioned", { exact: true }).fill("100000");
  await page.getByRole("button", { name: "Add grant", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Library corner", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Mark sanctioned", exact: true }).click();
  await expect(page.getByRole("button", { name: "Activate grant", exact: true })).toBeVisible();
  await page.getByLabel("Budget head", { exact: true }).fill("Books");
  await page.getByLabel("Budgeted", { exact: true }).fill("80000");
  await page.getByRole("button", { name: "Add budget line", exact: true }).click();
  await expect(page.locator("tr").filter({ hasText: "Books" })).toBeVisible();
  await page.getByRole("button", { name: "Activate grant", exact: true }).click();
  await expect(page.getByRole("button", { name: "Close grant", exact: true })).toBeVisible();

  await page.getByLabel("Tranche", { exact: true }).fill("Advance");
  await page.getByLabel("Expected amount", { exact: true }).fill("50000");
  await page.getByRole("button", { name: "Add tranche", exact: true }).click();
  const tranche = page.locator("tr").filter({ hasText: "Advance" });
  await tranche.getByLabel("Received on", { exact: true }).fill(new Date().toISOString().slice(0, 10));
  await tranche.getByRole("button", { name: "Mark received", exact: true }).click();
  await expect(page.locator(".report-metric").filter({ hasText: "Received" })).toContainText("50,000");

  await page.getByLabel("Report", { exact: true }).fill("Quarterly narrative");
  await page.getByLabel("Due", { exact: true }).fill("2099-01-15");
  await page.getByRole("button", { name: "Schedule report", exact: true }).click();
  await expect(page.locator("tr").filter({ hasText: "Quarterly narrative" }).getByText("Pending", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "← All grants", exact: true }).click();
  await expect(page.locator("tr").filter({ hasText: "Library corner" }).getByText("Active", { exact: true })).toBeVisible();
  for (const width of [320, 390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${width}px`).toBeLessThanOrEqual(1);
  }
  expect(errors).toEqual([]);
});
