// Voice log with AI, against `python -m scripts.voice_stand_in`: stand-ins for both companies and for
// the phone's microphone module. No AI runs. What an iPhone does itself has to be checked on one.
const { chromium } = require("playwright");

/* The smallest thing that records like the phone: a second of sound at 16 kHz. */
function wav(level) {
  const data = Buffer.alloc(32000);
  for (let i = 0; i < data.length; i += 2) data.writeInt16LE(i % 64 < 32 ? level : -level, i);
  const head = Buffer.alloc(44);
  head.write("RIFF", 0), head.writeUInt32LE(36 + data.length, 4), head.write("WAVEfmt ", 8), head.writeUInt32LE(16, 16);
  head.writeUInt16LE(1, 20), head.writeUInt16LE(1, 22), head.writeUInt32LE(16000, 24), head.writeUInt32LE(32000, 28);
  head.writeUInt16LE(2, 32), head.writeUInt16LE(16, 34), head.write("data", 36), head.writeUInt32LE(data.length, 40);
  return "data:audio/wav;base64," + Buffer.concat([head, data]).toString("base64");
}

(async () => {
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {}),
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage({ viewport: { width: 412, height: 1100 } });
  page.setDefaultTimeout(8000);
  const faults = [], sent = [];
  page.on("pageerror", (e) => faults.push(e.message));
  page.on("request", (r) => /\/v1\/(voice|capture)\//.test(r.url()) && r.method() !== "GET" && sent.push(r.url().replace(/.*\/v1/, "")));
  const count = (part) => sent.filter((u) => u.startsWith(part)).length;
  const url = process.env.SMOKE_URL || "http://127.0.0.1:8000";
  // Hand the app a stand-in for its native module, which a browser doesn't have.
  await page.route("**/*.js", async (route) => {
    const r = await route.fetch();
    const body = (await r.text()).replace(/\(0,[\w$.]+\)\(['"]FitBudsDevice['"]\)/, "window.phone");
    await route.fulfill({ response: r, body });
  });
  await page.addInitScript((uri) => {
    const p = (window.phone = {
      on: false, deleted: 0, end: null, heard: null,
      addListener: (name, fn) => (name === "onRecording" && (p.heard = fn), { remove: () => (p.heard = null) }),
      recordClip: () => new Promise((done, no) => {
        p.on = true;
        p.end = (ok) => ((p.on = false), (p.end = null), ok ? done({ uri }) : no(Error("Recording cancelled.")));
        setTimeout(() => p.heard?.({}), 50);
      }),
      stopClip: async () => p.end?.(true),
      cancelClip: async () => p.end?.(false),
      deleteClips: async () => void p.deleted++,
    });
  }, wav(4000));
  try {
    await page.goto(url);
    const button = (name) => page.getByRole("button", { name, exact: true });
    const words = page.getByLabel("Foods or spoken meal");
    const adds = () => page.getByRole("button", { name: /^Add to (breakfast|lunch|dinner|snacks)$/ }).count();
    const call = (path, method = "GET", body) =>
      page.evaluate(async ([path, method, body]) => {
        const { access_token } = JSON.parse(sessionStorage.getItem("tracker.dev"));
        const headers = { Authorization: "Bearer " + access_token, "Content-Type": "application/json" };
        return (await fetch("/v1" + path, { method, headers, body: body && JSON.stringify(body) })).json();
      }, [path, method, body]);
    const today = await page.evaluate(() => {
      const d = new Date();
      return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");
    });
    const saved = async () => (await call("/diary?date=" + today)).entries;
    const expect = (ok, why) => {
      if (!ok) throw Error(why);
    };
    const open = async () => {
      await page.getByRole("tab", { name: "More", exact: true }).click();
      await page.getByRole("button", { name: /^Voice log/ }).click();
      await words.waitFor();
    };
    await button("Skip guide").click();
    await open();

    // No age: AI is explained, not offered. Plain rules are there, by choice and by name.
    await button("Add my age").waitFor();
    expect(!(await button("Record an entry").count()), "Recording is offered before the age is known");
    await button("Use plain rules instead").click();
    await words.fill("80 g apple");
    await button("Find matches").click();
    await page.getByText("Read by plain rules, not AI.", { exact: false }).waitFor();
    expect(count("/voice") === 0 && count("/capture/voice") === 1, "Plain rules asked the AI");
    await call("/profile", "PUT", { body: { age: 30, sex: "male", height: 175, weight: 80, activity: "moderate", goal: "maintain" } });

    // Both companies are named before anything can be recorded.
    await open();
    for (const text of ["ElevenLabs receives", "Anthropic (Claude) receives"]) await page.getByText(text).waitFor();
    expect(!(await button("Record an entry").count()), "Recording is offered before consent");
    await button("Allow").click();
    await button("Record an entry").waitFor();

    // Discarding sends nothing.
    await button("Record an entry").click();
    await button("Stop and send").waitFor();
    await button("Discard recording").click();
    await page.getByText("Recording cancelled.").waitFor();
    expect(count("/voice/transcribe") === 0 && !(await page.evaluate(() => phone.on)), "A discarded recording was sent or is still on");

    // Record, check, confirm. What the stand-in made up is left out.
    await button("Record an entry").click();
    await button("Stop and send").click();
    await button("Add to dinner").waitFor();
    expect((await words.inputValue()) === "150 grams of banana to dinner", "The words are not shown");
    expect((await page.getByLabel("Grams of banana").inputValue()) === "150", "The grams are not shown");
    expect(!(await page.getByLabel("Grams of butter").count()), "A food nobody said is shown");
    await page.getByText("Part of the answer didn’t match your words", { exact: false }).waitFor();
    await page.getByText("Read by Test stand-in (no AI)", { exact: false }).waitFor();
    expect((await page.evaluate(() => phone.deleted)) > 0, "The clip stayed on the phone");
    expect(!(await saved()).length, "Something was saved before it was confirmed");

    // An edit drops the proposal; a late answer doesn't bring it back; cancel frees the screen.
    await words.fill("150 grams of banana to dinner slow");
    await page.getByText("The words changed. Tap Find matches again.").waitFor();
    expect(!(await adds()), "Can still save after an edit");
    await button("Find matches").click();
    await page.getByText("Finding the foods…").waitFor();
    await words.fill("90 grams of banana to lunch");
    await page.getByText("The words changed. Tap Find matches again.").waitFor();
    expect(!(await adds()), "A late answer brought the proposal back");
    await words.fill("70 grams of banana slow");
    await button("Find matches").click();
    await button("Cancel").click();
    await page.getByText("Cancelled.", { exact: false }).waitFor();
    await page.waitForTimeout(2000);
    expect(!(await adds()), "A cancelled answer came back");

    // A company that is down: the clip waits, and nothing switches to plain rules by itself.
    const before = count("/capture/voice");
    await button("Record an entry").click();
    await button("Stop and send").click();
    await page.getByText("The AI service didn’t give a usable answer.", { exact: false }).waitFor();
    await button("Send the recording again").waitFor();
    expect(count("/capture/voice") === before, "The app fell back to rules without being asked");

    await words.fill("90 grams of banana to lunch");
    await button("Find matches").click();
    await button("Add to lunch").waitFor();
    expect(!(await saved()).length, "Something was saved before it was confirmed");
    await button("Add to lunch").click();
    await page.getByText("Foods added").first().waitFor();
    const [entry, ...more] = await saved();
    expect(!more.length && entry.meal === "lunch" && entry.grams === 90 && entry.nutrients.kcal > 0, "The saved entry is wrong");

    // Leaving while recording switches the microphone off and sends nothing.
    await open();
    const clips = count("/voice/transcribe");
    await button("Record an entry").click();
    await button("Stop and send").waitFor();
    await button("Back to Diary").click();
    await page.waitForTimeout(300);
    expect(!(await page.evaluate(() => phone.on)), "The microphone stayed on after leaving");
    expect(count("/voice/transcribe") === clips, "A recording was sent after leaving");

    // Withdrawing asks again.
    await page.getByRole("tab", { name: "More", exact: true }).click();
    await page.getByRole("switch", { name: /Voice entries with AI/ }).click();
    await page.getByRole("switch", { name: /Voice entries with AI/ }).waitFor({ state: "detached" });
    await open();
    await button("Allow").waitFor();
    if (faults.length) throw Error("Page errors: " + faults.join("; "));
    console.log("Voice with AI passed: consent, recording, proposals tied to words, outage, confirm, leaving, withdrawing");
  } catch (e) {
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT, fullPage: true });
    throw e;
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
