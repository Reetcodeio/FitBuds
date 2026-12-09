// Run against an Expo web export and a local development API.
const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {}),
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage({ viewport: { width: 412, height: 840 } });
  page.setDefaultTimeout(8000);
  const faults = [];
  page.on("pageerror", (e) => faults.push(e.message));
  try {
    await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:8000");
    const button = (name) => page.getByRole("button", { name, exact: true });
    const radio = (name) => page.getByRole("radio", { name, exact: true });
    const tab = (name) => page.getByRole("tab", { name, exact: true });
    await button("Skip guide").click();
    await tab("Diary").click();
    await button("Add food to Lunch").click();
    await button("Scan meal").click();
    await button("Try sample photo").click();
    await page.getByRole("radio", { name: /^Dal tadka, 78%/ }).click();
    await page.getByRole("button", { name: /^Log Dal tadka/ }).click();
    await radio("Less").click();
    await radio("Grams").click();
    await page.getByLabel("Weight", { exact: true }).fill("200");
    await page.getByText("Weighed portion · 200 g").waitFor();
    await button("Add to Lunch").click();
    await page.getByText("Added Dal tadka to Lunch").waitFor();
    await page.getByRole("button", { name: /^Dal tadka, 200 g/ }).click();
    await page.getByLabel("Weight", { exact: true }).fill("175");
    await page.getByText("Weighed portion · 175 g").waitFor();
    await button("Save changes").click();
    await page.getByText("Saved Dal tadka").waitFor();
    await page.reload();
    await tab("Diary").click();
    await page.getByRole("button", { name: /^Dal tadka, 175 g/ }).waitFor();
    await tab("More").click();
    await page.getByRole("switch", { name: "Hide calorie and macro numbers" }).click();
    await tab("Diary").click();
    await button("Dal tadka, 175 g").waitFor();
    if ((await page.locator("body").innerText()).includes("kcal"))
      throw Error("Hidden energy leaked");
    await button("Add food to Breakfast").click();
    await page.getByLabel("Search for a food").fill("लौकी");
    await page.getByRole("button", { name: /^Lauki, 1 katori/ }).waitFor();
    if ((await page.locator("body").innerText()).includes("kcal"))
      throw Error("Hidden energy leaked in search");
    if (faults.length) throw Error(faults.join("\n"));
    console.log(
      "PASS Expo web UI: sample diary → Diary → scanner → sample analysis → confirmation → weighed/less oil → lunch → edit → reload → hide numbers → Hindi search.",
    );
  } catch (e) {
    console.error((await page.locator("body").innerText()).slice(0, 2200));
    throw e;
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
