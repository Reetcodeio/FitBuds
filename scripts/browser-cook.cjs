// Cook mode walkthrough against the bundled preview and local API.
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
      page.on("pageerror", (e) => faults.push(e.message));
      await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:8000");
      const button = (name) => page.getByRole("button", { name, exact: true });
      await button("Skip guide").click();
      await page.getByRole("tab", { name: "More", exact: true }).waitFor();
      const tabs = page.getByRole("tab");
      const n = await tabs.count();
      if (n !== 4) throw Error(`Expected 4 tabs, found ${n}`);
      const targets = [...Array(n).keys()].map((i) => tabs.nth(i)).concat(button("Add"));
      for (const [i, t] of targets.entries()) {
        const b = await t.boundingBox();
        if (b.width < 44 || b.height < 44) throw Error(`Tab bar item ${i} too small at ${w}px`);
      }
      // Cook mode is an add-on under More.
      await page.getByRole("tab", { name: "More", exact: true }).click();
      await page.getByRole("button", { name: /^Record my cooking, / }).click();
      await page.getByText("Record the pot, get every serving", { exact: true }).waitFor();
      await button("Try the sample timeline").click();
      await page.getByText("Check ingredients", { exact: true }).waitFor();
      await page.getByText("Sample timeline. It wasn’t made from a video.").waitFor();
      await page.getByLabel("Grams of Ghee").fill("20");
      // Totals refresh on their own after an edit.
      await page.getByText(/Per serving, about 275 g/).waitFor();
      await button("Save this cook").click();
      await page.getByLabel("You’re eating").fill("300");
      await page.getByText(/About \d+ kcal/).waitFor();
      await page.getByRole("radio", { name: "Lunch", exact: true }).click();
      await button("Add to lunch").click();
      await page.getByText("Added to lunch").first().waitFor();
      // v8 fix: a cook logged to the diary can be reopened and edited.
      await page.getByRole("button", { name: /Dal tadka \(sample\), 300 g/ }).first().click();
      await page.getByText("Your cook · 300 g").waitFor();
      await button("Save changes").waitFor();
      console.log(`Cook flow passed at ${w}x${h} with ${n} tabs and the Add button, including reopening the cook entry`);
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
