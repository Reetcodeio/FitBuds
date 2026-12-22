// Voice log walkthrough against an Expo web export and a local development API.
// A browser has no microphone module, so the words are typed. Listening itself, the Stop button
// and the stop phrase need an iPhone.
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
    const call = (path) =>
      page.evaluate(async (path) => {
        const { access_token } = JSON.parse(sessionStorage.getItem("tracker.dev"));
        return (await fetch("/v1" + path, { headers: { Authorization: "Bearer " + access_token } })).json();
      }, path);
    const today = await page.evaluate(() => {
      const d = new Date();
      return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");
    });
    const saved = async () => (await call("/diary?date=" + today)).entries;
    const open = async () => {
      await page.getByRole("tab", { name: "More", exact: true }).click();
      await page.getByRole("button", { name: /^Voice log/ }).click();
      await page.getByLabel("Foods or spoken meal").waitFor();
    };
    await button("Skip guide").click();
    await open();
    // No microphone here, so no listening is offered and nothing claims to have heard anything.
    if (await button("Start listening").count()) throw Error("Listening is offered without a microphone module");

    // The meal and the weight are read from the words. A count is passed on, not turned into grams.
    await page.getByLabel("Foods or spoken meal").fill("add 150 grams of banana to dinner and two eggs");
    await button("Find matches").click();
    await page.getByText("Read by plain rules, not AI.", { exact: false }).waitFor();
    if (await page.getByText(/Heard by/).count()) throw Error("Typed words are said to have been heard");
    if ((await radio("Dinner").getAttribute("aria-checked")) !== "true") throw Error("The meal that was said is not chosen");
    if (await page.getByText("No meal was heard. Choose one.").count()) throw Error("A meal that was said is reported missing");
    // Proposing is not saving.
    if ((await saved()).length) throw Error("The entry was saved before anyone confirmed it");
    await button("Add to dinner").click();
    await page.getByText("Choose a match for at least one food.").waitFor();
    if ((await saved()).length) throw Error("An entry with no food chosen was saved");

    await page.getByRole("radio", { name: /^Banana/i }).first().click();
    if ((await page.getByLabel("Grams of banana").inputValue()) !== "150") throw Error("The weight that was said is not shown");
    await page.getByRole("radio", { name: /egg/i }).first().click();
    await page.getByText("You said 2, which isn’t a weight.", { exact: false }).waitFor();
    // The person corrects what the rules could not know, then confirms.
    await page.getByLabel("Grams of eggs").fill("100");
    if ((await saved()).length) throw Error("Choosing a match saved the entry");
    await button("Add to dinner").click();
    await page.getByText("Foods added").first().waitFor();
    const entries = await saved();
    const banana = entries.find((e) => /banana/i.test(e.name));
    if (entries.length !== 2 || entries.some((e) => e.meal !== "dinner")) throw Error("Two dinner entries were expected");
    if (!banana || banana.grams !== 150 || !(banana.nutrients.kcal > 0)) throw Error("The banana entry is wrong");
    if (!entries.some((e) => e.grams === 100)) throw Error("The corrected grams were not saved");

    // Editing the words drops the foods read from the old ones, and the meal with them.
    await open();
    const words = page.getByLabel("Foods or spoken meal");
    const gone = async (why) => {
      await page.getByText("The words changed. Tap Find matches again.").waitFor();
      if (await page.getByRole("button", { name: /^Add to (breakfast|lunch|dinner|snacks)$/ }).count()) throw Error("Can still save after " + why);
      if (await page.getByLabel(/^Grams of /).count()) throw Error("Old foods stayed after " + why);
      if ((await saved()).length !== 2) throw Error("The diary changed after " + why);
    };
    await words.fill("150 g banana to breakfast");
    await button("Find matches").click();
    await page.getByRole("radio", { name: /^Banana/i }).first().click();
    await button("Add to breakfast").waitFor();
    await words.fill("15 g banana to breakfast");
    await gone("an edit");
    // Putting the old words back is not enough: they have to be read again.
    await words.fill("150 g banana to breakfast");
    await gone("undoing the edit");
    await button("Find matches").click();
    await button("Add to breakfast").waitFor();
    // An answer that arrives after another edit is for words no longer shown.
    let release;
    const held = new Promise((done) => (release = done));
    await page.route("**/v1/capture/voice", async (route) => {
      await held;
      await route.continue();
    });
    await button("Find matches").click();
    await words.fill("80 g apple");
    const answered = page.waitForResponse("**/v1/capture/voice");
    release();
    await answered;
    await page.waitForTimeout(300);
    await gone("an edit while matches were loading");
    await page.unroute("**/v1/capture/voice");
    await button("Find matches").click();
    await page.getByRole("radio", { name: /^Apple/i }).first().click();
    if ((await page.getByLabel("Grams of apple").inputValue()) !== "80") throw Error("The new words were not read");

    // With no meal and no weight said, the person is told, and still has to choose.
    await open();
    await page.getByLabel("Foods or spoken meal").fill("rice");
    await button("Find matches").click();
    await page.getByText("No meal was heard. Choose one.").waitFor();
    await page.getByRole("radio", { name: /rice/i }).first().click();
    await page.getByText("No weight was found.", { exact: false }).waitFor();
    if ((await saved()).length !== 2) throw Error("Looking for matches changed the diary");
    if (faults.length) throw Error("Page errors: " + faults.join("; "));
    console.log("Voice log passed: read by rules, checked by a person, saved only on Add");
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
