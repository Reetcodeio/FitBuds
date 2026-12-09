// The MyFitnessPal-style diary: one-tap add, servings, quick add, My foods, exercise,
// water, copy from yesterday, nutrition and removing an entry. 320 pt and 412 pt wide.
const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {}),
    args: ["--no-sandbox"],
  });
  const faults = [];
  try {
    for (const [w, h] of [[320, 568], [412, 840]]) {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      page.setDefaultTimeout(8000);
      page.on("pageerror", (e) => faults.push(e.message));
      const button = (name) => page.getByRole("button", { name, exact: true });
      const radio = (name) => page.getByRole("radio", { name, exact: true });
      const tab = (name) => page.getByRole("tab", { name, exact: true });
      const remaining = async () =>
        Number((await page.getByText(/^[\d,]+$/).nth(3).innerText()).replace(/,/g, ""));
      await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:8000");
      await button("Skip guide").click();
      await tab("Diary").click();
      await button("Add food to Breakfast").click();
      await page.getByLabel("Search for a food").fill("poha");
      await page.getByRole("button", { name: /^Add Poha to breakfast/ }).first().click();
      await page.getByText("Added Poha to Breakfast.").waitFor();
      await page.getByLabel("Search for a food").fill("banana");
      await page.getByRole("button", { name: /^Banana, 1 piece/ }).first().click();
      await button("1½ servings").click();
      await page.getByText("1½ × 1 piece (118 g) = 177 g").waitFor();
      await button("Add to Breakfast").click();
      await page.getByText("Added Banana to Breakfast").waitFor();
      await page.getByRole("button", { name: /^Banana, 177 g/ }).waitFor();
      // Quick add from a meal's menu.
      await button("More for Snacks").click();
      await button("Quick add").click();
      await page.getByLabel("Calories", { exact: true }).fill("250");
      await page.getByLabel("Description (optional)").fill("Office samosa");
      await button("Add to Snacks").click();
      await page.getByText("Quick-added 250 kcal to Snacks").waitFor();
      // A food of my own, logged right after creating it.
      await button("Add food to Dinner").click();
      await radio("My foods").click();
      await button("Create a food").click();
      await page.getByLabel("Food name").fill("Amma's besan ladoo");
      await page.getByLabel("Serving size").fill("1 ladoo");
      await page.getByLabel("Grams per serving").fill("35");
      await page.getByLabel("Calories", { exact: true }).fill("170");
      await button("Save food").click();
      await button("Add to Dinner").click();
      await page.getByText("Added Amma's besan ladoo to Dinner").waitFor();
      // Exercise raises the day's goal; water is counted in glasses.
      const before = await remaining();
      await button("Add exercise").click();
      await button("Walking").click();
      await page.getByLabel("Minutes").fill("30");
      await page.getByLabel("Calories burned").fill("150");
      await button("Add exercise").click();
      await page.getByText("Added Walking").waitFor();
      if ((await remaining()) !== before + 150) throw Error("Exercise did not raise the remaining calories");
      await button("Add a glass of water").click();
      await page.getByText("1 glass of 250 ml").waitFor();
      // Edit and remove an entry.
      await page.getByRole("button", { name: /^Office samosa, quick add/ }).click();
      await page.getByLabel("Calories", { exact: true }).fill("300");
      await button("Save changes").click();
      await page.getByText("Saved quick add, 300 kcal").waitFor();
      await page.getByRole("button", { name: /^Banana, 177 g/ }).click();
      await button("Remove from diary").click();
      await page.getByText("Removed Banana").waitFor();
      await page.getByRole("button", { name: /^Nutrition/ }).click();
      await page.getByText("Macros").waitFor();
      await button("Back to Diary").click();
      // Copy breakfast to the next day.
      await button("Next day").click();
      await button("More for Breakfast").click();
      await page.getByRole("button", { name: /^Copy from yesterday/ }).click();
      await page.getByText("Copied 1 item to Breakfast").waitFor();
      await button("Go to today").click();
      await tab("Today").click();
      await page.getByText("Daily calorie goal").waitFor();
      // The scanner opens full screen, without the tab bar, and closes back to search.
      await page.getByRole("button", { name: /^Scan a meal/ }).click();
      await page.getByText("Point at one dish").waitFor();
      if (await tab("Today").count()) throw Error("Tab bar shown over the scanner");
      await button("Close scanner").click();
      await page.getByLabel("Search for a food").waitFor();
      console.log(`Diary flow passed at ${w}x${h}`);
      await page.close();
    }
    if (faults.length) throw Error(faults.join("\n"));
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
