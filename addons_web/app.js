"use strict";
const byId = (id) => document.getElementById(id);
const tabs = {
  diary: "Diary",
  add: "Add food",
  plan: "Meal plan",
  insights: "Insights",
  activity: "Activity",
  tools: "More",
};
const mealNames = ["breakfast", "lunch", "dinner", "snacks"];
const titles = (v) => (v ? v.charAt(0).toUpperCase() + v.slice(1) : "");
const today = () => {
  const d = new Date();
  return dayString(d);
};
function dayString(d) {
  return [
    d.getFullYear(),
    String(d.getMonth() + 1).padStart(2, "0"),
    String(d.getDate()).padStart(2, "0"),
  ].join("-");
}
function shifted(s, days) {
  const d = new Date(s + "T12:00:00");
  d.setDate(d.getDate() + days);
  return dayString(d);
}
let tab = "diary",
  day = today(),
  session,
  access = {},
  chosenMeal = "lunch",
  epoch = 0;
const keyName = "fitbuds.addons.session";
function make(tag, text, cls) {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function append(n, ...parts) {
  for (const p of parts.flat()) if (p != null) n.append(p);
  return n;
}
function block(...parts) {
  return append(make("div"), ...parts);
}
function section(name, ...parts) {
  return append(make("section"), make("h2", name), ...parts);
}
function paragraph(s) {
  return make("p", s);
}
function actions(...items) {
  return append(make("div", null, "actions no-print"), ...items);
}
function row(...items) {
  return append(make("div", null, "row"), ...items);
}
function button(text, fn, primary = false) {
  const n = make("button", text, primary ? "primary" : "");
  n.type = "button";
  n.onclick = async () => {
    if (n.disabled) return;
    n.disabled = true;
    message("");
    try {
      await fn();
    } catch (e) {
      message(e.message);
    } finally {
      n.disabled = false;
    }
  };
  return n;
}
function field(name, type = "text", value = "", wide = false) {
  const tag = make("label", name, wide ? "wide" : "");
  const input = make("input");
  input.type = type;
  input.value = value;
  if (type === "number") {
    input.step = "any";
    tag.classList.add("small");
  }
  tag.append(input);
  return { tag, input };
}
function select(name, options, value) {
  const tag = make("label", name),
    input = make("select");
  for (const o of options) {
    const [v, t] = Array.isArray(o) ? o : [o, titles(o)];
    const opt = make("option", t);
    opt.value = v;
    input.append(opt);
  }
  input.value = value;
  tag.append(input);
  return { tag, input };
}
function tick(label, value = false) {
  const tag = make("label", null, "check");
  const input = make("input");
  input.type = "checkbox";
  input.checked = value;
  append(tag, input, make("span", label));
  return { tag, input };
}
function message(s) {
  byId("notice").textContent = s || "";
}
function uuid() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join(
    "",
  );
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join("-");
}
function entryId(action) {
  const k = "fitbuds.op." + session.user_id + "." + action;
  let v = sessionStorage.getItem(k);
  if (!v) {
    v = uuid();
    sessionStorage.setItem(k, v);
  }
  return { value: v, done: () => sessionStorage.removeItem(k) };
}
async function api(path, method = "GET", data, raw = false) {
  const form = data instanceof FormData;
  const r = await fetch("/v1" + path, {
    method,
    credentials: "omit",
    headers: {
      ...(session ? { Authorization: "Bearer " + session.access_token } : {}),
      ...(data !== undefined && !form
        ? { "Content-Type": "application/json" }
        : {}),
    },
    body: data === undefined ? undefined : form ? data : JSON.stringify(data),
  });
  if (!r.ok) {
    let reason;
    try {
      const j = await r.json();
      reason = typeof j.detail === "string" ? j.detail : undefined;
    } catch {}
    throw Error(reason || "Request could not be completed (" + r.status + ").");
  }
  return raw ? r.blob() : r.json();
}
function download(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = make("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}
async function navigate(k) {
  tab = k;
  message("");
  await render();
}
function stamp(n) {
  return n == null ? "—" : String(Math.round(n * 10) / 10);
}
function item(name, detail, control) {
  const t = make("strong", name),
    s = make("span", detail, "meta");
  return append(make("div", null, "item"), block(t, s), control);
}
function mealSelect() {
  const m = select("Meal", mealNames, chosenMeal);
  m.input.onchange = () => {
    chosenMeal = m.input.value;
  };
  return m;
}
async function boot() {
  const fragment = new URLSearchParams(location.hash.slice(1));
  const join = fragment.get("join");
  if (tabs[fragment.get("tab")]) tab = fragment.get("tab");
  if (/^\d{4}-\d{2}-\d{2}$/.test(fragment.get("day") || ""))
    day = fragment.get("day");
  if (join) {
    history.replaceState(null, "", location.pathname);
    session = await api("/addons/join", "POST", { code: join });
    sessionStorage.setItem(keyName, JSON.stringify(session));
  } else {
    const local =
      sessionStorage.getItem("tracker.dev") ||
      localStorage.getItem("tracker.remember.local");
    const saved = location.search.includes("from=diary")
      ? local || sessionStorage.getItem(keyName)
      : sessionStorage.getItem(keyName) || local;
    if (saved) session = JSON.parse(saved);
    if (!session) {
      const r = await fetch("/health");
      const v = await r.json();
      if (v.auth !== "local development")
        throw Error("Open Add-ons from a signed-in FitBuds diary.");
      session = await api("/dev/session", "POST");
      sessionStorage.setItem("tracker.dev", JSON.stringify(session));
    }
  }
  await api("/profile");
  access = await api("/addons/status");
  byId("day").value = day;
  byId("day").onchange = async (e) => {
    if (e.target.value) {
      day = e.target.value;
      await navigate(tab);
    }
  };
  await render();
}
async function render() {
  const seq = ++epoch;
  const nav = byId("tabs");
  nav.replaceChildren();
  for (const [k, name] of Object.entries(tabs)) {
    const n = button(name, () => navigate(k));
    if (tab === k) n.setAttribute("aria-current", "page");
    nav.append(n);
  }
  const host = byId("view");
  host.setAttribute("aria-busy", "true");
  try {
    const content = await {
      diary: diaryView,
      add: addView,
      plan: planView,
      insights: insightsView,
      activity: activityView,
      tools: toolsView,
    }[tab]();
    if (seq === epoch) host.replaceChildren(content);
  } catch (e) {
    if (seq === epoch) {
      host.replaceChildren(button("Try again", render));
      message(e.message);
    }
  } finally {
    if (seq === epoch) host.removeAttribute("aria-busy");
  }
}
async function diaryView() {
  const d = await api("/diary?date=" + day);
  const v = block(make("h1", "Food diary"));
  const kcal = d.totals.kcal,
    goal = d.day_goals?.kcal,
    hide = access.hide_numbers;
  const hero = make("section", null, "hero");
  append(hero, make("h2", hide ? "Meals logged" : "Daily balance"));
  const desc = hide
    ? String(d.entries.length)
    : goal && kcal != null
      ? stamp(goal - kcal + d.exercise_kcal) + " kcal remaining"
      : stamp(kcal) + " kcal logged";
  append(
    hero,
    make("strong", desc),
    actions(
      button("Add food", () => navigate("add"), true),
      button("Plan meals", () => navigate("plan")),
    ),
  );
  v.append(hero);
  const cols = make("div", null, "columns");
  for (const m of mealNames) {
    const rows = d.entries.filter((e) => e.meal === m),
      s = section(titles(m));
    rows.forEach((e) => {
      const clock = field("Time eaten", "time", e.eaten_time || "");
      clock.input.onchange = async () => {
        try {
          await api("/addons/entries/" + e.id + "/time", "PUT", {
            time: clock.input.value,
          });
          message("Time saved.");
        } catch (err) {
          message(err.message);
        }
      };
      s.append(
        item(
          e.name,
          stamp(e.grams) +
            " g" +
            (hide ? "" : " · " + stamp(e.nutrients.kcal) + " kcal"),
          clock.tag,
        ),
      );
    });
    s.append(
      button("Add to " + titles(m), () => {
        chosenMeal = m;
        return navigate("add");
      }),
    );
    cols.append(s);
  }
  v.append(cols);
  v.append(
    section(
      "Activity",
      item(
        "Steps",
        d.activity?.provider === "manual"
          ? "Manual steps are kept on your device"
          : stamp(d.activity?.steps) + " · " + d.activity?.provider,
      ),
      item("Water", stamp(d.water_ml) + " ml"),
    ),
  );
  return v;
}
function finder(onPick) {
  const f = field("Food name, brand or barcode", "search", "", true),
    box = make("div", null, "results"),
    hint = make("p", null, "meta");
  let version = 0;
  function show(foods, mode = "search") {
    box.replaceChildren();
    if (!foods.length) {
      hint.textContent = "No matches. Try a different name or online search.";
      return;
    }
    for (const food of foods.slice(0, 32)) {
      const n = button(food.name, () => onPick(food, mode));
      append(
        n,
        make(
          "span",
          [food.brand, food.source].filter(Boolean).join(" · "),
          "meta",
        ),
      );
      box.append(n);
    }
  }
  async function search(online) {
    const q = f.input.value.trim();
    if (q.length < 2) throw Error("Enter at least two characters.");
    const n = ++version;
    hint.textContent = "Searching…";
    if (!online && /^\d{8}$|^\d{12,14}$/.test(q)) {
      const food = await api("/foods/barcode/" + q);
      if (n === version) {
        hint.textContent = "Barcode match";
        show([food], "barcode");
      }
      return;
    }
    const result = await api(
      online
        ? "/catalog/online?q=" + encodeURIComponent(q)
        : "/foods/search?q=" + encodeURIComponent(q),
    );
    if (n !== version) return;
    hint.textContent = online
      ? result.unavailable.length
        ? "Some online sources are unavailable."
        : result.providers.length
          ? "Online sources"
          : "Online search is disabled."
      : "On this server";
    show(online ? result.foods : result);
  }
  f.input.onkeydown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      search(false).catch((err) => message(err.message));
    }
  };
  const next = button("Next 30 foods", () => browse(cursor));
  let cursor = "";
  async function browse(after) {
    const n = ++version;
    const page = await api(
      "/catalog/items?limit=30&after=" + encodeURIComponent(after),
    );
    if (n !== version) return;
    show(page.items);
    cursor = page.next || "";
    next.hidden = !cursor;
    box.append(next);
    hint.textContent = "Expanded catalog · 30 foods per page";
  }
  return block(
    row(
      f.tag,
      button("Search", () => search(false), true),
      button("Search online", () => search(true)),
      button("Browse catalog", () => browse("")),
    ),
    hint,
    box,
  );
}
function reviewPanel(groups, mode) {
  const v = section("Review foods"),
    meal = mealSelect();
  const items = [];
  for (const g of groups) {
    const container = make("div", null, "line");
    container.append(make("strong", g.label));
    if (!g.options?.length) {
      container.append(
        paragraph("No catalog match. Use food search to choose an entry."),
      );
      v.append(container);
      continue;
    }
    const choice = select(
      "Food",
      [
        ["", "Choose a match"],
        ...g.options.map((o) => [
          o.id,
          o.name + (o.brand ? " · " + o.brand : ""),
        ]),
      ],
      "",
    );
    const grams = field("Grams eaten", "number", g.grams ?? "");
    choice.input.onchange = () => {
      const f = g.options.find((o) => o.id === choice.input.value);
      if (f && !grams.input.value) grams.input.value = f.default_g ?? 100;
    };
    container.append(row(choice.tag, grams.tag));
    v.append(container);
    items.push({ choice, grams });
  }
  v.append(
    row(
      meal.tag,
      button(
        "Log selected foods",
        async () => {
          const picks = items
            .filter((i) => i.choice.input.value)
            .map((i) => [i.choice.input.value, Number(i.grams.input.value)]);
          if (!picks.length || picks.some((p) => !(p[1] > 0 && p[1] <= 5000)))
            throw Error("Select foods and enter a weight for each.");
          const ids = picks.map((p, i) =>
            entryId(JSON.stringify(["plate", day, meal.input.value, picks, i])),
          );
          await api("/capture/log", "POST", {
            entries: picks.map(([food_id, grams], i) => ({
              id: ids[i].value,
              date: day,
              meal: meal.input.value,
              food_id,
              grams,
              source: mode,
            })),
          });
          ids.forEach((x) => x.done());
          await navigate("diary");
          message("Foods added to " + titles(meal.input.value) + ".");
        },
        true,
      ),
    ),
  );
  return v;
}
async function addView() {
  const stats = await api("/catalog/status");
  const v = block(make("h1", "Add to diary")),
    chosen = make("div");
  const pick = (f, mode = "search") => {
    chosen.replaceChildren(
      reviewPanel([{ label: f.name, options: [f] }], mode),
    );
    chosen.querySelector("select").value = f.id;
    chosen.querySelector('input[type="number"]').value =
      f.default_g || f.portion || 100;
    chosen.scrollIntoView({ block: "nearest" });
  };
  v.append(
    section(
      "Find a food",
      paragraph(
        stats.reference_foods.toLocaleString() +
          " USDA references · " +
          stats.indexed.toLocaleString() +
          " expanded records",
      ),
      finder(pick),
    ),
  );
  const file = field("Take or choose a photo", "file");
  file.input.accept = "image/*";
  file.input.setAttribute("capture", "environment");
  const consent = tick(
    "Send this photo to Google Gemini for food suggestions.",
  );
  const photo = section("Premium meal scan", file.tag);
  if (access.local_model)
    photo.append(
      paragraph(
        "Included food model · 124 visual food names. Local recognition runs on your FitBuds server.",
      ),
    );
  if (access.cloud_photo) photo.append(consent.tag);
  photo.append(
    paragraph(
      access.cloud_photo
        ? "Review proposed foods and weigh or enter each portion."
        : "The FitBuds server suggests foods. Choose a match and enter the grams you ate.",
    ),
  );
  photo.append(
    button(
      "Suggest foods",
      async () => {
        if (!file.input.files.length) throw Error("Choose a photo first.");
        const f = new FormData();
        f.append("photo", file.input.files[0]);
        f.append("allow_cloud", String(consent.input.checked));
        const r = await api("/capture/photo", "POST", f);
        chosen.replaceChildren(
          r.items.length
            ? reviewPanel(r.items, "scan")
            : paragraph("No matches. Search for a food."),
        );
        chosen.scrollIntoView({ block: "nearest" });
      },
      true,
    ),
  );
  const voice = field("Describe the meal", "text", "", true);
  voice.input.placeholder = "150 g rice and 80 g beans";
  const spoken = section("Voice log", voice.tag);
  const recognizer = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (recognizer)
    spoken.append(
      button(
        "Dictate",
        () =>
          new Promise((resolve, reject) => {
            const r = new recognizer();
            r.onresult = (e) => {
              voice.input.value = e.results[0][0].transcript;
              resolve();
            };
            r.onerror = () =>
              reject(
                Error("Speech recognition unavailable. Type the meal instead."),
              );
            r.onend = resolve;
            r.start();
          }),
      ),
    );
  spoken.append(
    button("Match foods", async () => {
      const result = await api("/capture/voice", "POST", {
        text: voice.input.value,
      });
      chosen.replaceChildren(reviewPanel(result.items, "search"));
      chosen.scrollIntoView({ block: "nearest" });
    }),
  );
  return append(v, photo, spoken, chosen);
}
async function planView() {
  const [week] = await Promise.all([api("/addons/plan?start=" + day)]);
  const v = block(make("h1", "Meal plan")),
    days = field("Days to plan", "number", "3");
  const checks = mealNames.map((m) => [
    m,
    tick(titles(m), m === "lunch" || m === "dinner"),
  ]);
  v.append(
    section(
      "Build a plan",
      paragraph("Uses your diary diet and allergen settings."),
      row(days.tag, ...checks.map((c) => c[1].tag)),
      button(
        "Build plan",
        async () => {
          const meals = checks
            .filter((c) => c[1].input.checked)
            .map((c) => c[0]);
          const body = { start: day, days: Number(days.input.value), meals };
          const k = entryId("build" + JSON.stringify(body));
          const r = await api("/addons/plan/build", "POST", {
            ...body,
            id: k.value,
          });
          k.done();
          await render();
          message(r.planned_foods + " foods planned.");
        },
        true,
      ),
    ),
  );
  const planDetail = make("div");
  v.append(
    section(
      "Schedule a specific food",
      finder((f) => {
        const g = field("Grams", "number", f.default_g || f.portion || 100),
          m = mealSelect(),
          d = field("For date", "date", day);
        planDetail.replaceChildren(
          make("strong", f.name),
          row(
            d.tag,
            m.tag,
            g.tag,
            button("Schedule", async () => {
              const b = {
                food_id: f.id,
                grams: Number(g.input.value),
                day: d.input.value,
                meal: m.input.value,
              };
              const k = entryId("plan" + JSON.stringify(b));
              await api("/addons/plan", "PUT", { ...b, id: k.value });
              k.done();
              await render();
              message("Food scheduled.");
            }),
          ),
        );
      }),
      planDetail,
    ),
  );
  const s = section("Seven days from " + day);
  if (!week.items.length)
    s.append(paragraph("No foods scheduled for this week."));
  for (const p of week.items) {
    const controls = actions();
    if (!p.logged)
      controls.append(
        button("Log", async () => {
          await api("/addons/plan/" + p.id + "/log", "POST");
          await render();
        }),
      );
    controls.append(
      button("Remove", async () => {
        await api("/addons/plan/" + p.id, "DELETE");
        await render();
      }),
    );
    const prep = tick("Prepared", p.prepared || false);
    prep.input.onchange = async () => {
      prep.input.disabled = true;
      try {
        await api("/addons/plan/" + p.id + "/prep", "PUT", {
          prepared: prep.input.checked,
        });
      } catch (e) {
        prep.input.checked = !prep.input.checked;
        message(e.message);
      } finally {
        prep.input.disabled = false;
      }
    };
    controls.append(prep.tag);
    s.append(
      item(
        p.name,
        p.day +
          " · " +
          titles(p.meal) +
          " · " +
          p.grams +
          " g" +
          (p.logged ? " · Logged" : ""),
        controls,
      ),
    );
    if (p.method) {
      const details = make("details");
      append(details, make("summary", "Preparation"), paragraph(p.method));
      s.append(details);
    }
  }
  v.append(s);
  const cart = section("Grocery list");
  if (!week.groceries.length)
    cart.append(paragraph("Planning a food adds its ingredients here."));
  for (const g of week.groceries) {
    const v = tick(g.name + " · " + g.grams + " g", g.checked);
    v.input.onchange = async () => {
      v.input.disabled = true;
      try {
        await api("/addons/groceries", "PUT", {
          start: day,
          name: g.name,
          checked: v.input.checked,
        });
      } catch (e) {
        v.input.checked = !v.input.checked;
        message(e.message);
      } finally {
        v.input.disabled = false;
      }
    };
    cart.append(v.tag);
  }
  if (week.groceries.length)
    cart.append(
      button("Download shopping list", () =>
        download(
          new Blob(
            [
              week.groceries
                .filter((g) => !g.checked)
                .map((g) => g.name + " · " + g.grams + " g")
                .join("\n"),
            ],
            { type: "text/plain" },
          ),
          "fitbuds-shopping-list.txt",
        ),
      ),
    );
  if (access.grocery_partner && week.groceries.length)
    cart.append(
      button("Send unchecked items to Instacart", async () => {
        const r = await api("/addons/shop?start=" + day, "POST");
        location.assign(r.url);
      }),
    );
  return append(v, cart);
}
async function insightsView() {
  const d = await api("/addons/digest/" + day);
  const v = block(make("h1", "Daily insights"));
  if (access.hide_numbers) {
    v.append(
      section(
        "Numbers hidden",
        paragraph("Manage this preference in the full diary."),
      ),
    );
    return v;
  }
  const s = section(
    "Daily digest",
    paragraph(
      d.count +
        " food entries · " +
        stamp(d.totals.kcal) +
        " kcal · " +
        stamp(d.net_carbs) +
        " g net carbs",
    ),
  );
  const ch = make("div", null, "chips");
  for (const k of ["protein", "carbs", "fat", "fiber"])
    ch.append(make("span", titles(k) + " " + stamp(d.totals[k]) + " g"));
  s.append(ch);
  v.append(s);
  const m = section("Macros by meal");
  for (const [meal, n] of Object.entries(d.meals))
    m.append(
      item(
        titles(meal),
        stamp(n.kcal) +
          " kcal · Protein " +
          stamp(n.protein) +
          " g · Carbs " +
          stamp(n.carbs) +
          " g · Fat " +
          stamp(n.fat) +
          " g" +
          (d.day_goals.meals?.[meal]
            ? " · Goal " + d.day_goals.meals[meal] + " kcal"
            : ""),
      ),
    );
  v.append(m);
  const top = section("Largest energy contributions");
  d.top_energy.forEach((f) =>
    top.append(item(f.name, stamp(f.kcal) + " kcal")),
  );
  v.append(top);
  const goals = section("Goals for " + day);
  const fs = {};
  const gr = row();
  for (const k of ["kcal", "protein", "carbs", "fat"]) {
    fs[k] = field(
      k === "kcal" ? "Calories" : titles(k) + " (g)",
      "number",
      d.day_goals[k] ?? "",
    );
    gr.append(fs[k].tag);
  }
  goals.append(gr);
  const mr = row();
  const ms = {};
  for (const k of mealNames) {
    ms[k] = field(titles(k) + " kcal", "number", d.day_goals.meals?.[k] ?? "");
    mr.append(ms[k].tag);
  }
  goals.append(mr);
  const style = select(
    "Macro goals",
    ["grams", "percentages"],
    d.day_goals.percentages ? "percentages" : "grams",
  );
  const pr = row();
  const pct = {};
  for (const k of ["protein", "carbs", "fat"]) {
    pct[k] = field(
      titles(k) + " (%)",
      "number",
      d.day_goals.percentages?.[k] ?? "",
    );
    pr.append(pct[k].tag);
  }
  function mode() {
    const percentages = style.input.value === "percentages";
    pr.hidden = !percentages;
    for (const k of ["protein", "carbs", "fat"]) fs[k].tag.hidden = percentages;
  }
  style.input.onchange = mode;
  mode();
  goals.append(style.tag, pr);
  const adj = select(
    "Exercise calorie adjustment",
    [
      ["manual", "Logged exercise"],
      ["wearable", "Selected wearable only"],
      ["none", "None"],
    ],
    d.day_goals.adjustment || "manual",
  );
  goals.append(
    row(
      adj.tag,
      button(
        "Save daily goals",
        async () => {
          const b = { meals: {}, adjustment: adj.input.value };
          for (const k in fs)
            if (
              fs[k].input.value !== "" &&
              (k === "kcal" || style.input.value === "grams")
            )
              b[k] = Number(fs[k].input.value);
          if (style.input.value === "percentages") {
            b.percentages = {};
            for (const k in pct) {
              if (pct[k].input.value === "")
                throw Error("Enter all three percentages.");
              b.percentages[k] = Number(pct[k].input.value);
            }
          }
          for (const k in ms)
            if (ms[k].input.value !== "")
              b.meals[k] = Number(ms[k].input.value);
          await api("/addons/goals/" + day, "PUT", b);
          await render();
          message("Goals saved.");
        },
        true,
      ),
    ),
  );
  const coach = await api("/addons/coach/" + day);
  return append(
    v,
    goals,
    section("Diary coaching", ...coach.lines.map(paragraph)),
  );
}
async function activityView() {
  const [h, routines] = await Promise.all([
    api("/health-links?day=" + day),
    api("/addons/routines"),
  ]);
  const v = block(make("h1", "Activity and connections"));
  const s = section(
    "Daily activity",
    item("Active source", titles(h.provider)),
    item("Steps", stamp(h.steps)),
  );
  if (!access.hide_numbers)
    s.append(item("Active energy", stamp(h.active_kcal) + " kcal"));
  for (const p of h.sources)
    s.append(
      item(
        titles(p.provider),
        stamp(p.steps) + " steps",
        button("Use this source", async () => {
          await api("/health-links/primary/" + p.provider, "PUT");
          await render();
        }),
      ),
    );
  s.append(
    button("Use manual activity", async () => {
      await api("/health-links/primary/manual", "PUT");
      await render();
    }),
  );
  v.append(s);
  const fb = section(
    "Fitbit",
    paragraph(
      h.fitbit_connected
        ? "Google Health is connected."
        : h.fitbit_configured
          ? "Connect Fitbit through Google Health."
          : "The server needs Google Health OAuth credentials before it can connect.",
    ),
  );
  if (h.fitbit_configured)
    fb.append(
      button(h.fitbit_connected ? "Reconnect" : "Connect Fitbit", async () => {
        const { url } = await api("/health-links/fitbit/connect", "POST");
        location.assign(url);
      }),
    );
  if (h.fitbit_connected)
    fb.append(
      actions(
        button("Sync Fitbit", async () => {
          await api("/health-links/fitbit/sync?day=" + day, "POST");
          await api("/health-links/primary/fitbit", "PUT");
          await render();
        }),
        button("Disconnect and remove imports", async () => {
          await api("/health-links/fitbit", "DELETE");
          await render();
        }),
      ),
    );
  v.append(
    fb,
    section(
      "Apple Health and Android Health Connect",
      paragraph(
        "On your phone, open FitBuds → More → Health connections. Grant read permission and sync the diary date. Your chosen source appears here.",
      ),
    ),
  );
  const name = field("Routine name", "text", "", true),
    minutes = field("Minutes", "number", "30"),
    kcal = field("Activity kcal", "number", "0");
  if (h.fitbit_configured && !h.food_permission)
    fb.append(
      button("Allow sending selected food names", async () => {
        const { url } = await api(
          "/health-links/fitbit/connect?food=true",
          "POST",
        );
        location.assign(url);
      }),
    );
  if (h.food_permission) {
    const [diary, states] = await Promise.all([
      api("/diary?date=" + day),
      api("/health-links/fitbit/foods?day=" + day),
    ]);
    const send = section(
      "Send a food to Fitbit",
      paragraph(
        "Choose a logged food and its local time. This sends its name, meal and recorded nutrients to Google Health.",
      ),
    );
    if (diary.entries.length) {
      const e = select(
        "Diary entry",
        diary.entries.map((r) => [r.id, r.name + " · " + r.grams + " g"]),
        diary.entries[0].id,
      );
      const when = field(
        "Local time eaten",
        "time",
        diary.entries[0].eaten_time || "",
      );
      const controls = make("div");
      const current = () => diary.entries.find((r) => r.id === e.input.value);
      function update() {
        controls.replaceChildren();
        const id = e.input.value,
          status = states[id];
        when.input.value = current().eaten_time || "";
        if (status) controls.append(paragraph("Export status · " + status));
        if (!status)
          controls.append(
            button(
              "Send selected food",
              async () => {
                if (!when.input.value)
                  throw Error("Enter the local meal time.");
                const dt = new Date(day + "T" + when.input.value),
                  mins = -dt.getTimezoneOffset(),
                  magnitude = Math.abs(mins);
                const offset =
                  (mins >= 0 ? "+" : "-") +
                  String(Math.floor(magnitude / 60)).padStart(2, "0") +
                  ":" +
                  String(magnitude % 60).padStart(2, "0");
                await api("/health-links/fitbit/foods/" + id, "POST", {
                  eaten_at: day + "T" + when.input.value + offset,
                });
                await render();
              },
              true,
            ),
          );
        if (status && status !== "sent")
          controls.append(
            button("I checked Fitbit and this food is absent", async () => {
              await api(
                "/health-links/fitbit/foods/" + id + "/attempt",
                "DELETE",
              );
              await render();
            }),
          );
      }
      e.input.onchange = update;
      update();
      send.append(row(e.tag, when.tag), controls);
    } else send.append(paragraph("Log a food on this date first."));
    v.append(send);
  }
  const w = section(
    "Workout routines",
    row(name.tag, minutes.tag, kcal.tag),
    button("Save routine", async () => {
      const body = {
        name: name.input.value,
        minutes: Number(minutes.input.value),
        kcal: Number(kcal.input.value),
      };
      const k = entryId("routine" + JSON.stringify(body));
      await api("/addons/routines", "PUT", { ...body, id: k.value });
      k.done();
      await render();
    }),
  );
  for (const r of routines)
    w.append(
      item(
        r.name,
        r.minutes + " min",
        button("Log workout", async () => {
          const k = entryId("run" + r.id + day);
          await api("/addons/routines/" + r.id + "/log", "POST", {
            day,
            id: k.value,
          });
          k.done();
          message("Workout added to the diary.");
        }),
      ),
    );
  return append(v, w);
}
async function toolsView() {
  const [f, billing] = await Promise.all([
    api("/addons/fast"),
    api("/billing"),
  ]);
  const v = block(make("h1", "Diary add-ons")),
    adult = tick("I am 18 or older.");
  const active = f.start && f.end == null;
  const timer = section(
    "Fasting timer",
    paragraph(
      f.start
        ? "Started " +
            new Date(f.start * 1000).toLocaleString() +
            (active
              ? " · Recording"
              : " · " +
                Math.round((f.end - f.start) / 60) +
                " minutes recorded")
        : "No active timer.",
    ),
  );
  if (!active) timer.append(adult.tag);
  timer.append(
    button(active ? "Stop timer" : "Start timer", async () => {
      await api("/addons/fast", "POST", {
        action: active ? "stop" : "start",
        adult: adult.input.checked,
      });
      await render();
    }),
  );
  const origin = field("From date", "date", day),
    to = field("First destination", "date", shifted(day, 1)),
    num = field("Days", "number", "1"),
    m = mealSelect();
  const copy = section(
    "Copy a meal to multiple days",
    row(origin.tag, m.tag, to.tag, num.tag),
    button("Copy entries", async () => {
      const n = Number(num.input.value);
      if (!Number.isInteger(n) || n < 1 || n > 31)
        throw Error("Choose 1 to 31 days.");
      const b = {
        origin: origin.input.value,
        meal: m.input.value,
        destinations: Array.from({ length: n }, (_, i) =>
          shifted(to.input.value, i),
        ),
      };
      const k = entryId("copy" + JSON.stringify(b));
      const r = await api("/addons/copy", "POST", { ...b, id: k.value });
      k.done();
      message("Copied " + r.logged + " entries.");
    }),
  );
  const from = field("Start date", "date", day),
    until = field("End date", "date", day);
  const linkSpace = make("div");
  const share = section(
    "Share a day",
    paragraph(
      "Create a read-only link to the food names, meal slots and portions logged on this date. It expires in 24 hours.",
    ),
    actions(
      button("Create a share link", async () => {
        const result = await api("/addons/share/" + day, "POST");
        const box = field(
          "Copy this private link",
          "text",
          location.origin + result.path,
          true,
        );
        box.input.readOnly = true;
        linkSpace.replaceChildren(box.tag);
        box.input.select();
      }),
      button("Revoke link", async () => {
        await api("/addons/share/" + day, "DELETE");
        linkSpace.replaceChildren();
        message("Sharing revoked.");
      }),
    ),
    linkSpace,
  );
  const topic = select(
      "Topic",
      ["wellbeing", "medication note", "meal note"],
      "wellbeing",
    ),
    memo = field("Personal note", "text", "", true),
    notes = section(
      "Personal check-ins",
      row(topic.tag, memo.tag),
      button("Save note", async () => {
        const body = { day, topic: topic.input.value, note: memo.input.value };
        const k = entryId("note" + JSON.stringify(body));
        await api("/addons/checkins", "PUT", { ...body, id: k.value });
        k.done();
        await render();
      }),
    );
  for (const n of await api("/addons/checkins/" + day))
    notes.append(
      item(
        n.topic,
        n.note,
        button("Remove", async () => {
          await api("/addons/checkins/" + n.id, "DELETE");
          await render();
        }),
      ),
    );
  const account = section(
    "Premium access",
    paragraph("Current access · " + titles(billing.tier)),
  );
  if (billing.checkout)
    account.append(
      button("Open secure web checkout", () =>
        location.assign(billing.checkout),
      ),
    );
  if (billing.restore)
    account.append(
      button("Refresh subscription", async () => {
        await api("/billing/refresh", "POST");
        access = await api("/addons/status");
        await render();
      }),
    );
  return append(
    v,
    copy,
    timer,
    notes,
    share,
    account,
    section(
      "Export diary",
      row(from.tag, until.tag),
      actions(
        button("Download itemized CSV", async () =>
          download(
            await api(
              "/addons/diary.csv?start=" +
                from.input.value +
                "&end=" +
                until.input.value,
              "GET",
              undefined,
              true,
            ),
            "fitbuds-diary.csv",
          ),
        ),
        button("Print selected day", async () => {
          await navigate("diary");
          window.print();
        }),
      ),
    ),
  );
}
boot().catch((e) => {
  message(e.message);
  byId("view").replaceChildren(
    paragraph("Return to the full diary to sign in and reopen Add-ons."),
  );
});
