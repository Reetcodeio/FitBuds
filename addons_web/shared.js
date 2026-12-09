(async () => {
  const el = document.getElementById("entries");
  const token = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
  try {
    const r = await fetch("/v1/addons/shared", {
      method: "POST",
      credentials: "omit",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    });
    if (!r.ok) throw Error("This shared diary has expired or was revoked.");
    const day = await r.json();
    const title = document.createElement("h2");
    title.textContent = day.day;
    el.append(title);
    for (const entry of day.entries) {
      const p = document.createElement("p");
      p.textContent =
        entry.meal + " · " + entry.name + " · " + entry.grams + " g";
      el.append(p);
    }
  } catch (e) {
    el.textContent = e.message;
  }
})();
