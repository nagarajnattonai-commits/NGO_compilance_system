// Runs last (zz-): the seed adds organization grants to the shared demo workspace.
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test, expect } from "@playwright/test";

const python = process.env.API_PYTHON || path.resolve(process.platform === "win32" ? "../api/.venv/Scripts/python.exe" : "../api/.venv/bin/python");
const expected: Record<string, { label: string; show: string[]; hide: string[]; landing: string }> = {
  admin: { label: "Workspace administrator", show: ["Dashboard", "Administration", "NGO operations", "Integrations"], hide: [], landing: "Admin Dashboard" },
  manager: { label: "Organization manager", show: ["Dashboard", "Compliance", "Tasks", "Reports"], hide: ["Administration", "Integrations", "CSR partners"], landing: "Team Dashboard" },
  contributor: { label: "Contributor", show: ["Dashboard", "Compliance", "Tasks", "Documents", "Impact modules"], hide: ["Reports", "Administration", "Integrations"], landing: "Team Dashboard" },
  viewer: { label: "Read-only viewer", show: ["Dashboard", "Compliance", "Reports", "Impact modules"], hide: ["Tasks", "Administration", "Assistant"], landing: "Team Dashboard" },
  consultant: { label: "Consultant", show: ["Portfolio", "Dashboard", "Compliance"], hide: ["Administration", "CSR partners"], landing: "" },
  csr: { label: "CSR partner", show: ["CSR partners", "Documents"], hide: ["Dashboard", "Compliance", "Tasks", "Administration"], landing: "" },
};

test("each kind of user sees only the menus for their access", async ({ browser }) => {
  test.setTimeout(240000);
  const database = process.env.SETU_QA_DATABASE_URL!;
  expect(database).toContain("setu-white-label-qa-");
  const output = path.join(process.env.SETU_QA_DIRECTORY!, "role-accounts.txt");
  execFileSync(python, ["-m", "app.seed_test_accounts", "--output", output], {
    cwd: path.resolve("../api"), env: { ...process.env, DATABASE_URL: database, APP_ENV: "development" }, windowsHide: true,
  });
  const accounts = Object.fromEntries(fs.readFileSync(output, "utf8").split("\n").map((line) => line.split("|").map((part) => part.trim()))
    .filter((parts) => parts.length === 4 && parts[1].endsWith("@setu.test")).map((parts) => [parts[0], { email: parts[1], password: parts[2] }]));
  for (const [key, want] of Object.entries(expected)) {
    const context = await browser.newContext();
    const page = await context.newPage();
    await page.goto("/login");
    await page.getByLabel("Email address", { exact: true }).fill(accounts[key].email);
    await page.getByLabel("Password", { exact: true }).fill(accounts[key].password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    const sidebar = page.getByRole("navigation", { name: "Main navigation" }).first();
    await expect(page.getByText(want.label, { exact: true }).first(), key).toBeVisible({ timeout: 30000 });
    const named = (item: string) => sidebar.getByRole("button", { name: new RegExp(`^${item}( \\d+)?$`) });
    for (const item of want.show) await expect(named(item), `${key} sees ${item}`).toBeVisible();
    for (const item of want.hide) await expect(named(item), `${key} hides ${item}`).toHaveCount(0);
    if (want.landing) await expect(page.getByRole("heading", { name: want.landing, exact: true })).toBeVisible();
    await page.waitForTimeout(1500);
    await page.screenshot({ path: test.info().outputPath(`menu-${key}.png`) });
    await context.close();
  }
});
