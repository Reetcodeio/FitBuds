// Run against a local test database. This creates a separate diary for the test browser.
const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {}),
    args: ["--no-sandbox"],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const errors = [];
    page.on("pageerror", (err) => errors.push(err.message));
    const button = (name) => page.getByRole("button", { name, exact: typeof name === "string" });
    await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:8001");
    await button("Next").click();
    await page.getByText("Log a meal", { exact: true }).waitFor();
    await page.reload();
    await page.getByRole("heading", { name: "Your daily diary" }).waitFor();
    await button("Add").waitFor();
    if (await page.getByRole("tablist").count() !== 1 || await button("Back to tracker").count())
      throw Error("Unexpected second navigation shell");
    if (await page.title() !== "fitbuds") throw Error("Unexpected title");
    await button("Log steps").click();
    await page.getByLabel("Steps today", { exact: true }).fill("4321");
    await button("Save steps").click();
    await page.reload();
    await button("Edit steps, 4,321 logged").waitFor();
    await page.getByRole("tab", { name: "Diary", exact: true }).click();
    await button("Add food to Breakfast").click();
    await page.getByLabel("Search for a food").fill("broccoli raw");
    await button(/^Broccoli, raw, 1 /).first().click();
    await button("Add to Breakfast").click();
    await page.getByRole("tab", { name: "Diary", exact: true }).waitFor();
    await page.getByRole("button", { name: /^Broccoli, raw/ }).waitFor();
    await page.getByRole("tab", { name: "Today", exact: true }).click();
    await page.getByText("34", { exact: true }).waitFor();
    if ((await page.locator("body").innerText()).includes("over budget"))
      throw Error("Unconfigured daily goal treated as a deficit");
    await page.getByRole("tab", { name: "More", exact: true }).click();
    if (await button(/^Full dashboard and tools/).count()) throw Error("Duplicate dashboard link");
    await button(/^User guide/).click();
    await button("Skip guide").click();
    await button(/^Food library/).click();
    await page.getByText("USDA food groups", { exact: true }).waitFor();
    await page.getByRole("tab", { name: "Today", exact: true }).click();
    await button("Barcode").click();
    await button("Type the barcode").click();
    await page.getByLabel("Barcode digits").fill("3017620422003");
    await button("Look up barcode").click();
    await page.getByText("Nutella", { exact: true }).waitFor();
    if (errors.length) throw Error(errors.join("\n"));
    console.log("PASS fitbuds home, saved steps, serving energy, and barcode lookup");
  } finally {
    await browser.close();
  }
})().catch((err) => { console.error(err); process.exitCode = 1; });
