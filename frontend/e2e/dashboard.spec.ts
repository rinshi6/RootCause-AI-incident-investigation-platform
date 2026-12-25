import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { type Browser, expect, type Page, test } from "@playwright/test";

const PASSWORD = "correct horse battery"; // only exists in the test database

async function signIn(page: Page, role: string, password = PASSWORD) {
  await page.goto("/sign-in");
  await page.getByLabel("Email").fill(`${role}@example.com`);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** A new browser window in which this person has signed in. */
async function pageOf(browser: Browser, role: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await signIn(page, role);
  await expect(page.getByRole("heading", { name: "Incidents", exact: true })).toBeVisible();
  return page;
}

async function expectAccessible(page: Page) {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    await expect(page.locator("html")).toHaveClass(colorScheme);
    const { violations } = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
      .analyze();
    const found = violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)]);
    expect(found, colorScheme).toEqual([]);
  }
}

// The later tests use what the earlier ones created.
test.describe.configure({ mode: "serial" });

let engineer: Page;
let incident: string;

test("without a session, every page leads to the sign-in page", async ({ page }) => {
  await page.goto("/evaluations");
  await expect(page).toHaveURL("/sign-in");
  await expectAccessible(page);

  await signIn(page, "viewer", "wrong password");
  await expect(page.getByRole("main").getByRole("alert")).toBeVisible();
  await expect(page).toHaveURL("/sign-in");
});

test("an admin imports a dataset into an empty installation", async ({ browser }) => {
  const admin = await pageOf(browser, "admin");
  await admin.getByRole("button", { name: "Import demo" }).click();
  await expect(admin.getByRole("table", { name: "Incidents" }).getByRole("link")).toHaveCount(2);
  await expectAccessible(admin);
});

test("the access token stays out of reach of scripts and other websites", async ({ browser }) => {
  engineer = await pageOf(browser, "engineer");
  const cookies = await engineer.context().cookies();
  expect(cookies).toHaveLength(1);
  expect(cookies[0]).toMatchObject({ httpOnly: true, sameSite: "Lax" });

  const { request } = engineer;
  const form = { username: "engineer@example.com", password: PASSWORD };
  expect((await request.post("/api/v1/auth/token", { form })).status()).toBe(404);
  // Everything outside /api/v1 of the API stays closed, however the path is written.
  expect((await request.get("/api/v1/%2e%2e/%2e%2e/openapi.json")).status()).toBe(404);
  expect((await request.get("/api/v1/..%2f..%2fopenapi.json")).status()).toBe(404);

  const data = { project: "online-boutique", title: "x", started_at: "2026-01-01T00:00:00Z" };
  const foreign = { origin: "https://evil.example" };
  for (const headers of [foreign, {}]) {
    const answer = await request.post("/api/v1/incidents", { data, headers });
    expect(answer.status()).toBe(403);
  }
});

test("progress survives a reload, and the result appears by itself", async () => {
  await engineer.getByRole("table", { name: "Incidents" }).getByRole("link").first().click();
  await expect(engineer.getByText("This incident has not been investigated yet.")).toBeVisible();
  incident = new URL(engineer.url()).pathname;

  await engineer.getByRole("button", { name: "Start" }).click();
  const status = engineer.getByTestId("investigation-status");
  const progress = engineer.getByRole("region", { name: "Progress" });
  await expect(status).toHaveText("Running");
  await expect(progress.getByText("Analyse the metrics")).toBeVisible();

  await engineer.reload();
  await expect(status).toHaveText("Running");
  await expect(progress.getByText("Analyse the metrics")).toBeVisible();

  await expect(status).toHaveText("Completed", { timeout: 15_000 });
  const causes = engineer.getByRole("region", { name: "Suspected root causes" });
  await expect(causes.getByRole("heading", { name: "1. cartservice" })).toBeVisible();
  await expect(progress.getByRole("listitem")).toHaveCount(5);
});

test("charts, calls and timeline show the incident", async () => {
  const metrics = engineer.getByRole("region", { name: "Metrics", exact: true });
  const line = metrics.locator("path.recharts-line-curve");
  await expect(line).not.toHaveCount(0);
  const before = await line.count();
  await metrics.getByRole("button", { name: "frontend", exact: true }).click();
  await expect(line).not.toHaveCount(before);

  const calls = engineer.getByRole("region", { name: "Service calls" });
  await expect(calls.locator(".react-flow__edge")).toHaveCount(15);
  await expect(calls.getByText("Suspect 1")).toBeVisible();

  await expect(metrics.getByText(/selected/i)).toHaveCount(0);
  const timeline = engineer.getByRole("region", { name: "Timeline" });
  await timeline.getByRole("button").last().click();
  await expect(metrics.getByText(/selected/i).first()).toBeVisible();
  await expectAccessible(engineer);
});

test("an engineer approves an action, judges the result and downloads the report", async () => {
  const actions = engineer.getByRole("region", { name: "Recommended actions" });
  await actions
    .getByRole("button", { name: /^Approve/ })
    .first()
    .click();
  await expect(actions.getByText("Approved")).toBeVisible();

  const review = engineer.getByRole("region", { name: "Human review" });
  await review.getByLabel("Partly correct").check();
  await review.getByLabel("Real cause, if you know it").selectOption("redis");
  await review.getByLabel("Comment (optional)").fill("<img src=x onerror=alert(1)>");
  await review.getByRole("button", { name: "Send" }).click();
  await expect(review.getByText("Corrected by a person")).toBeVisible();
  await expect(review.getByText("Comment: <img src=x onerror=alert(1)>")).toBeVisible();
  await expect(review.getByRole("img")).toHaveCount(0);

  const [file] = await Promise.all([
    engineer.waitForEvent("download"),
    engineer.getByRole("button", { name: "Download report" }).click(),
  ]);
  const report = JSON.parse(await readFile(await file.path(), "utf8"));
  expect(report.corrected_service).toBe("redis");
  expect(report.recommendations[0].status).toBe("approved");
});

test("filters live in the address and the list can be extended", async () => {
  const origin = new URL(engineer.url()).origin;
  for (let number = 1; number <= 21; number++) {
    const data = {
      project: "online-boutique",
      title: `Checkout is slow ${number}`,
      severity: number === 1 ? "critical" : "low",
      started_at: "2026-02-03T10:00:00Z",
    };
    const answer = await engineer.request.post("/api/v1/incidents", { data, headers: { origin } });
    expect(answer.status()).toBe(201);
  }
  await engineer.goto("/");
  const links = engineer.getByRole("table", { name: "Incidents" }).getByRole("link");
  await expect(links).toHaveCount(20);
  await engineer.getByRole("button", { name: "Show more" }).click();
  await expect(links).toHaveCount(23);

  await engineer.getByLabel("Severity").selectOption("critical");
  await expect(links).toHaveCount(1);
  await engineer.getByLabel("Title").fill("CHECKOUT");
  await engineer.getByLabel("Title").press("Enter");
  await expect(engineer).toHaveURL("/?severity=critical&q=CHECKOUT");
  await engineer.reload();
  await expect(links).toHaveCount(1);
  await engineer.getByRole("button", { name: "Clear filters" }).click();
  await expect(links).toHaveCount(20);
  await expect(engineer.getByLabel("Title")).toHaveValue("");

  await engineer.getByLabel("Main suspect").selectOption("cartservice");
  await expect(links).toHaveCount(1);
  await engineer.getByRole("button", { name: "Clear filters" }).click();
  await engineer.getByLabel("Started until").fill("2026-02-02");
  await expect(engineer.getByText("Checkout is slow")).toHaveCount(0);
  await engineer.getByLabel("Started until").fill("2026-02-03");
  await expect(engineer.getByText("Checkout is slow").first()).toBeVisible();
});

test("a viewer sees results, but no buttons that change something", async ({ browser }) => {
  const viewer = await pageOf(browser, "viewer");
  await viewer.goto(incident);
  await expect(viewer.getByText("Engineers can judge this result.")).toBeVisible();
  await expect(viewer.getByRole("button", { name: /^(Start|Approve|Reject|Send)/ })).toHaveCount(0);
});

test("a model's answer, a missing answer and a missing API are shown for what they are", async () => {
  await engineer.goto(incident);
  const id = incident.split("/").at(-1);
  const report = await (await engineer.request.get(`/api/v1/incidents/${id}/report`)).json();
  const show = async (change: object, status = 200) => {
    await engineer.unrouteAll();
    const json = { ...report, ...change };
    await engineer.route("**/report", (route) => route.fulfill({ status, json }));
    await engineer.reload();
  };
  const causes = engineer.getByRole("region", { name: "Suspected root causes" });

  const [first] = report.result.root_causes;
  const cause = {
    ...first,
    support: "weak",
    reasoning: "It got slow first.",
    contradicting_evidence: ["E-01"],
  };
  await show({
    result: { ...report.result, answered_by: "model", root_causes: [cause] },
    symptoms: ["frontend"],
    gaps: [{ step: "history", code: "history_unavailable" }],
  });
  await expect(causes.getByText("Model calls its support weak")).toBeVisible();
  await expect(causes.getByText("It got slow first.")).toBeVisible();
  await expect(causes.getByText("Evidence against it")).toBeVisible();
  await expect(engineer.getByText("These steps failed: Search past incidents.")).toBeVisible();
  await causes.getByRole("link", { name: "E-01" }).click();
  await expect(engineer.locator("#evidence-E-01")).toBeInViewport();
  await expectAccessible(engineer);

  const nothing = { abstained: true, abstain_reason: "no_anomaly_found", root_causes: [] };
  await show({ result: { ...report.result, ...nothing }, recommendations: [], symptoms: [] });
  await expect(causes.getByText("because nothing unusual was found")).toBeVisible();

  await show({ code: "api_unreachable", detail: "The API does not answer." }, 502);
  await expect(engineer.getByText("The API does not answer.")).toBeVisible({ timeout: 10_000 });
  await engineer.unrouteAll();
  await engineer.getByRole("button", { name: "Try again" }).click();
  await expect(causes.getByRole("heading", { name: "1. cartservice" })).toBeVisible();
});

test("the evaluation page shows the stored results", async () => {
  await engineer.getByRole("link", { name: "Evaluation" }).click();
  const table = engineer.getByRole("table", {
    name: "Statistical results, Online Boutique, validation",
  });
  await expect(table.getByRole("row", { name: /Sustained shift/ })).toContainText("80%");
  await expectAccessible(engineer);
});

test("pages work on a phone, with the keyboard, and in the chosen theme", async () => {
  await engineer.setViewportSize({ width: 375, height: 700 });
  for (const path of ["/", incident, "/evaluations"]) {
    await engineer.goto(path);
    await expect(engineer.getByRole("heading", { level: 2 }).first()).toBeVisible();
    const page = engineer.locator("html");
    expect(await page.evaluate((html) => html.scrollWidth - html.clientWidth)).toBe(0);
    await expectAccessible(engineer);
  }
  await engineer.goto("/");
  await engineer.keyboard.press("Tab");
  await expect(engineer.getByRole("link", { name: "Skip to the content" })).toBeFocused();
  await engineer.keyboard.press("Enter");
  await expect(engineer.getByRole("main")).toBeFocused();

  await engineer.emulateMedia({ colorScheme: "light" });
  await engineer.getByRole("button", { name: "Switch between light and dark" }).click();
  await engineer.reload();
  await expect(engineer.locator("html")).toHaveClass("dark");
});

test("after signing out, the pages are closed again", async () => {
  await engineer.getByRole("button", { name: "Sign out" }).click();
  await expect(engineer).toHaveURL("/sign-in");
  await engineer.goto(incident);
  await expect(engineer).toHaveURL("/sign-in");
});
