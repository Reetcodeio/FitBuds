const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {}),
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage({ viewport: { width: 412, height: 840 } });
  page.setDefaultTimeout(8000);
  try {
    await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:8000");
    const button = (name) => page.getByRole("button", { name, exact: true });
    const radio = (name) => page.getByRole("radio", { name, exact: true });
    const tab = (name) => page.getByRole("tab", { name, exact: true });
    await button("Skip guide").click();
    await tab("More").click();
    await page.getByRole("button", { name: /^Diet and calorie goal/ }).click();
    await page.getByLabel("Age", { exact: true }).fill("17");
    if (await radio("Lose").count()) throw Error("Underage loss offered");
    await page.getByLabel("Age", { exact: true }).fill("30");
    await radio("Male").click();
    await radio("Lose").click();
    await page.getByLabel("Height", { exact: true }).fill("175");
    await page.getByLabel("Weight", { exact: true }).fill("80");
    await radio("Moderately active").click();
    await button("Choose diet type").click();
    await radio("Jain").click();
    await button("Calculate my targets").click();
    await page.getByText("2,211", { exact: true }).waitFor();
    await button("Save targets").click();
    await page.getByRole("button", { name: /^Katori and roti sizes/i }).click();
    await page.getByLabel("One filled katori").fill("185");
    await button("Save kitchen sizes").click();
    await tab("Today").click();
    await button("Add a cup of chai, 0 today").click();
    await button("Add a cup of chai, 1 today").waitFor();
    // Save the snack as a meal from the Diary's meal menu, then add it again from My meals.
    await tab("Diary").click();
    await button("More for Snacks").click();
    await button("Save as a meal").click();
    await page.getByLabel("Name", { exact: true }).fill("Afternoon chai");
    await button("Save meal").click();
    await page.getByText(/Saved “Afternoon chai”/).waitFor();
    await button("Add food to Snacks").click();
    await radio("My meals").click();
    await button("Add Afternoon chai to snacks").click();
    await page.getByText("Added to Snacks").waitFor();
    await tab("Today").click();
    await button("Add a cup of chai, 2 today").waitFor();
    // A photo the model can only place in a group falls back to that group's list.
    await tab("Diary").click();
    await button("Add food to Lunch").click();
    await button("Scan meal").click();
    await page.route("**/v1/dev/sample?scenario=dish", (route) =>
      route.continue({ url: route.request().url().replace("scenario=dish", "scenario=group") }));
    await button("Try sample photo").click();
    await page.getByLabel("Search for a food").fill("tinda");
    await page.getByRole("button", { name: /^Tinda/ }).click();
    await page
      .getByText("Home-style recipe · 185 g")
      .or(page.getByText("Scan estimate · 185 g"))
      .first()
      .waitFor();
    await tab("More").click();
    await page.getByRole("button", { name: /^Meal ideas/ }).click();
    await page.getByText(/Check the label and your own ingredients/).waitFor();
    await tab("More").click();
    await button("Delete account").click();
    await button("Keep my account").click();
    await button("Delete account").click();
    await button("Delete account permanently").click();
    await button("Start a new local diary").waitFor();
    console.log(
      "PASS onboarding including age gate, target example, Jain selection, calibration, chai, save and re-add a meal, group fallback, Ideas, account deletion.",
    );
  } catch (e) {
    console.error((await page.locator("body").innerText()).slice(0, 1600));
    throw e;
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
