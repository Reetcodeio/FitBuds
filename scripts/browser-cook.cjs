// Cook mode walkthrough against the bundled preview and local API.
const { chromium } = require("playwright");

/* The smallest MP4 with a length: an index and no pictures. */
function mp4(seconds) {
  const box = (kind, ...parts) => {
    const data = Buffer.concat(parts);
    const head = Buffer.alloc(8);
    head.writeUInt32BE(data.length + 8);
    head.write(kind, 4);
    return Buffer.concat([head, data]);
  };
  const words = (...n) => {
    const b = Buffer.alloc(4 * n.length);
    n.forEach((v, i) => b.writeUInt32BE(v, 4 * i));
    return b;
  };
  const clock = (kind) => box(kind, words(0, 0, 0, 1000, seconds * 1000), Buffer.alloc(80));
  const track = box(
    "trak",
    box(
      "mdia",
      clock("mdhd"),
      box("hdlr", Buffer.alloc(8), Buffer.from("vide"), Buffer.alloc(13)),
      box("minf", box("stbl", box("stts", words(0, 1, seconds * 10, 100)))),
    ),
  );
  return { name: "cook.mp4", mimeType: "video/mp4", buffer: Buffer.concat([box("ftyp", Buffer.from("isom")), box("moov", clock("mvhd"), track)]) };
}

/* Age, consent, the day's limits, a lost connection and withdrawing, with the sample AI. */
async function video(browser, faults) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  page.on("pageerror", (e) => faults.push(e.message));
  await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:8000");
  const button = (name) => page.getByRole("button", { name, exact: true });
  const call = (path, method = "GET", body) =>
    page.evaluate(
      async ([path, method, body]) => {
        const { access_token } = JSON.parse(sessionStorage.getItem("tracker.dev"));
        const headers = { Authorization: "Bearer " + access_token, "Content-Type": "application/json" };
        const r = await fetch("/v1" + path, { method, headers, body: body && JSON.stringify(body) });
        return r.json();
      },
      [path, method, body],
    );
  const pick = async (press, ...files) => {
    const chooser = page.waitForEvent("filechooser");
    await button(press).click();
    await (await chooser).setFiles(files);
  };
  const uploads = [];
  page.on("request", (r) => r.url().includes("/cook/analyze") && uploads.push(r.url()));
  await button("Skip guide").click();
  await button("Record my cooking (demo)").click();
  // No age yet: nothing to record, and a way to add it.
  await button("Add my age").waitFor();
  if (await button("Record my cooking (demo)").count()) throw Error("Recording is offered before the age is known");
  const body = { sex: "male", height: 175, weight: 80, activity: "moderate", goal: "maintain" };
  await call("/profile", "PUT", { body: { ...body, age: 17 } });
  await page.reload();
  await page.getByRole("tab", { name: "More", exact: true }).waitFor();
  await page.getByRole("button", { name: /^Meal ideas\. / }).waitFor();
  if (await button("Record my cooking (demo)").count()) throw Error("Recording is offered to someone under 18");
  await call("/profile", "PUT", { body: { ...body, age: 30 } });
  await page.reload();
  await button("Record my cooking (demo)").click();
  await button("Choose cooking videos").click();
  await page.getByText("Send your cooking videos to the test server?").waitFor();
  await page.getByText("Who receives it").waitFor();
  await button("Not now").click();
  await button("Choose cooking videos").waitFor();
  if ((await call("/profile")).cook_consent) throw Error("“Not now” was saved as a yes");
  await button("Choose cooking videos").click();
  await pick("Allow", mp4(90), mp4(30));
  await page.getByText("Clip 2", { exact: true }).waitFor();
  await page.getByText("3 cooking videos and 10 min left today", { exact: false }).waitFor();
  // The connection drops after the server has the video: the answer is fetched, not bought again.
  let dropped = 0;
  await page.route("**/v1/cook/analyze*", async (route) => {
    if (dropped++) return route.continue();
    await route.fetch();
    await route.abort();
  });
  await button("Show the demo list").click();
  await page.getByText("Demo list", { exact: true }).waitFor();
  if (uploads.length !== 1) throw Error(`The video was sent ${uploads.length} times`);
  await button("Back to Cook").click();
  await page.getByText("2 cooking videos and 8 min left today", { exact: false }).waitFor();
  await button("Show the demo list").click();
  await page.getByText("Demo list", { exact: true }).waitFor();
  if (uploads.length !== 1) throw Error("Going back and forth analyzed the same clips again");
  await button("Back to Cook").click();
  // More than is left is refused by the server, which measures the file, and costs nothing.
  await button("Remove clip 1").click();
  await pick("Choose cooking videos", mp4(500));
  await button("Show the demo list").click();
  await page.getByText("You have 8 min of cooking video left today.", { exact: false }).waitFor();
  await page.getByText("2 cooking videos and 8 min left today", { exact: false }).waitFor();
  // Withdrawing deletes the waiting clips and asks again next time.
  await page.getByRole("tab", { name: "More", exact: true }).click();
  await page.getByRole("switch", { name: /Analyze my cooking videos/ }).click();
  await page.getByRole("switch", { name: /Analyze my cooking videos/ }).waitFor({ state: "detached" });
  await page.getByRole("button", { name: /^Record my cooking \(demo\), / }).click();
  await button("Choose cooking videos").waitFor();
  if (await page.getByText("Clip 1", { exact: true }).count()) throw Error("Clips stayed after consent was withdrawn");
  await button("Choose cooking videos").click();
  await page.getByText("Send your cooking videos to the test server?").waitFor();
  console.log("Age, consent, limits, a dropped connection and withdrawing all work");
  await page.close();
}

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
      await page.getByRole("button", { name: /^Record my cooking \(demo\), / }).click();
      await page.getByText("Record the pot, get every serving", { exact: true }).waitFor();
      // The made-up answer says so on every screen it reaches, and in the diary.
      const demo = () => page.getByText(/^DEMO · (No AI is watching|Not your cooking)$/).waitFor();
      await demo();
      await button("See the demo list without filming").click();
      await page.getByText("Demo list", { exact: true }).waitFor();
      await demo();
      const lines = await page.getByLabel(/^Grams of /).count();
      if (lines !== (await page.getByLabel(/^Grams of Demo /).count())) throw Error("A made-up ingredient isn’t marked");
      if (await page.getByText(/% sure|Found by/).count()) throw Error("The demo claims to have recognized something");
      // The one amount that could change the calories a lot is asked about; a tap answers it.
      await page.getByText("How much demo ghee went in?").waitFor();
      await button("2 tbsp of Demo ghee").click();
      if ((await page.getByLabel("Grams of Demo ghee").inputValue()) !== "25.6") throw Error("The answer did not set the grams");
      await page.getByLabel("Grams of Demo ghee").fill("20");
      // Totals refresh on their own after an edit.
      await page.getByText(/Per serving, about 275 g/).waitFor();
      // Renaming it doesn't make it real.
      await page.getByLabel("Dish name").fill("My own dal");
      await page.waitForTimeout(500);
      await button("Save as a demo").click();
      await demo();
      await page.getByText("DEMO · My own dal", { exact: true }).waitFor();
      await button("Half").click();
      if ((await page.getByLabel("You’re eating").inputValue()) !== "550") throw Error("Half the pot is not 550 g");
      await page.getByLabel("You’re eating").fill("300");
      await page.getByText(/About \d+ kcal/).waitFor();
      await page.getByRole("radio", { name: "Lunch", exact: true }).click();
      await button("Add demo to lunch").click();
      await page.getByText("Added to lunch").first().waitFor();
      // v8 fix: a cook logged to the diary can be reopened and edited.
      await page.getByRole("button", { name: /^DEMO · My own dal, 300 g/ }).first().click();
      await page.getByText("Demo, not your cooking · 300 g").waitFor();
      await button("Save changes").waitFor();
      console.log(`Cook flow passed at ${w}x${h} with ${n} tabs and the Add button, including reopening the cook entry`);
      await page.close();
    }
    await video(browser, faults);
    // Without a video AI there is no recording, and a cook can still be listed by hand.
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    page.on("pageerror", (e) => faults.push(e.message));
    await page.route("**/v1/today?*", async (route) => {
      const r = await route.fetch();
      const today = await r.json();
      today.profile.cook_video = false;
      await route.fulfill({ response: r, json: today });
    });
    await page.goto(process.env.SMOKE_URL || "http://127.0.0.1:8000");
    const button = (name) => page.getByRole("button", { name, exact: true });
    await button("Skip guide").click();
    await page.getByRole("tab", { name: "More", exact: true }).click();
    await page.getByRole("button", { name: /^Home cooking, / }).click();
    await button("Add ingredients myself").waitFor();
    if (await button("Record my cooking").count()) throw Error("Recording is offered without a video AI");
    await button("Add ingredients myself").click();
    if (await page.getByText(/demo/i).count()) throw Error("A cook listed by hand is called a demo");
    await page.getByLabel("Search ingredients").fill("ghee");
    await page.getByRole("button", { name: /^Add ghee/i }).first().click();
    await page.getByLabel(/^Grams of ghee/i).fill("10");
    await page.getByText(/^\d+ kcal$/).waitFor();
    await button("Save this cook").click();
    await page.getByText("How much did you eat?").waitFor();
    console.log("A cook listed by hand saves without a video AI");
    if (faults.length) throw Error(faults.join("\n"));
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
