"use strict";
const $ = s => document.querySelector(s);
const el = (tag, props = {}, ...kids) => {
  const n = Object.assign(document.createElement(tag), props);
  for (const k of kids.flat()) if (k != null && k !== false) n.append(k);
  return n;
};
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem("fr." + k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem("fr." + k, JSON.stringify(v)); } catch { /* private window: works, just isn't remembered */ } }
};
const KIND = { internship: "Internship", "full-time": "Full-time", apprenticeship: "Apprenticeship" };
const FIELD = { ai: "AI, ML and data science", software: "Software", data: "Data and analytics", quant: "Quant and trading", research: "Research", hardware: "Chips and hardware", other: "Other fields" };
const TAG = { big: "Big tech", pay: "High-paying", ai: "AI companies", quant: "Quant and HFT", product: "Product companies", startup: "Startups", research: "Research", chips: "Semiconductors", finance: "Banks and fintech", india: "Founded in India" };
const CITY = { Bengaluru: /bengaluru|bangalore/i, Hyderabad: /hyderabad|secunderabad/i, Pune: /pune/i, Chennai: /chennai/i, "Delhi NCR": /gurugram|gurgaon|noida|delhi|ncr|haryana/i, Mumbai: /mumbai|thane/i, Remote: /remote/i };
const RANK = { yes: 0, maybe: 1, unlikely: 2 };
const STAGES = ["Saved", "Applied", "Test or interview", "Offer", "Rejected"];
const BASE = { verdict: ["yes", "maybe"], days: "7", kind: [], field: ["ai", "software", "data", "quant", "research", "hardware"], tag: [], city: "", pay: true, q: "" };
const MIN = { month: 40000, year: 1800000 };
let data, shown = 60, mine = store.get("mine", {}), hidden = store.get("hidden", []);
let f = { ...BASE, ...store.get("filters", {}), q: "" };
const lastVisit = store.get("visit", null);

const DAY = 864e5;
const midnight = d => { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; };
// A date without a time is a calendar day; don't let time zones shift it.
const toDate = s => s ? (s.length === 10 ? new Date(+s.slice(0, 4), s.slice(5, 7) - 1, +s.slice(8)) : new Date(s)) : null;
const fmt = d => d.toLocaleDateString("en-IN", { day: "numeric", month: "short", ...(d.getFullYear() !== new Date().getFullYear() && { year: "numeric" }) });
const ago = d => { const m = Math.max(0, Math.round((Date.now() - d) / 6e4)); return m < 2 ? "just now" : m < 90 ? `${m} minutes ago` : m < 2880 ? `${Math.round(m / 60)} hours ago` : `${Math.round(m / 1440)} days ago`; };
const rupees = n => n >= 1e5 ? `₹${+(n / 1e5).toFixed(2)} lakh` : `₹${n.toLocaleString("en-IN")}`;
const payText = p => `${p.min === p.max ? rupees(p.max) : `${rupees(p.min)} to ${rupees(p.max)}`} per ${p.per}`;
// When was it posted? Falls back to when we first saw it, but never for jobs already there on the first check.
const dated = j => toDate(j.posted) || (j.baseline ? null : toDate(j.first_seen));
const isNew = j => lastVisit && !j.baseline && new Date(j.first_seen) > new Date(lastVisit);

function match(j, skip) {
  if (hidden.includes(j.id)) return false;
  if (skip !== "verdict" && !f.verdict.includes(j.verdict)) return false;
  if (skip !== "kind" && f.kind.length && !f.kind.includes(j.kind)) return false;
  if (skip !== "field" && !f.field.includes(j.field)) return false;
  if (skip !== "tag" && f.tag.length && !f.tag.some(t => (j.tags || []).includes(t))) return false;
  if (f.city && !CITY[f.city].test(j.location || "")) return false;
  if (f.pay && j.pay && j.pay.max < MIN[j.pay.per]) return false;
  if (f.days !== "all") { const d = dated(j); if (!d || midnight(Date.now()) - midnight(d) > (f.days - 1) * DAY) return false; }
  if (f.q) {
    const hay = `${j.title} ${j.company} ${j.location} ${(j.skills || []).join(" ")} ${FIELD[j.field]} ${KIND[j.kind]}`.toLowerCase();
    if (!f.q.toLowerCase().split(/\s+/).every(w => hay.includes(w))) return false;
  }
  return true;
}

function stageSelect(j) {
  const s = el("select", { ariaLabel: `Track ${j.title} at ${j.company}` }, el("option", { value: "", textContent: mine[j.id] ? "Stop tracking" : "Track…" }), STAGES.map(x => el("option", { value: x, textContent: x })));
  s.value = mine[j.id]?.stage || "";
  s.onchange = () => {
    if (s.value) mine[j.id] = { stage: s.value, at: mine[j.id]?.at || new Date().toISOString(), job: { id: j.id, title: j.title, company: j.company, location: j.location, url: j.url, deadline: j.deadline } };
    else delete mine[j.id];
    store.set("mine", mine); drawMine(); counts();
    if (s.options[0].textContent !== (mine[j.id] ? "Stop tracking" : "Track…")) s.options[0].textContent = mine[j.id] ? "Stop tracking" : "Track…";
  };
  return s;
}

function card(j, same = []) {
  const posted = toDate(j.posted), due = toDate(j.deadline), left = due && Math.round((midnight(due) - midnight(Date.now())) / DAY);
  const quote = j.evidence && j.evidence !== j.title;
  const stale = Date.now() - new Date(j.last_seen) > 12 * 36e5;
  return el("article", { className: "job" },
    el("p", { className: "co", textContent: j.company }),
    el("h3", {}, el("a", { href: j.url, target: "_blank", rel: "noopener", textContent: j.title })),
    el("p", { className: "meta", textContent: [KIND[j.kind], j.location, posted ? (j.posted_approx ? "Posted over 30 days ago" : `Posted ${fmt(posted)}`) : j.baseline ? "Posting date not given" : `First seen ${fmt(new Date(j.first_seen))}`, j.pay && payText(j.pay)].filter(Boolean).join(" · ") }),
    due && el("p", { className: "meta due", textContent: left === 0 ? "Closes today" : left === 1 ? "Closes tomorrow" : `Closes ${fmt(due)}` }),
    el("p", { className: "why" }, el("span", { className: `chip ${j.verdict}`, textContent: { yes: "Looks eligible", maybe: "Check first", unlikely: "Probably needs experience" }[j.verdict] }), j.reason, (j.flags || []).map(x => ` · ${x}`)),
    quote && el("p", { className: "ev", textContent: `From the posting: “${j.evidence}”` }),
    stale && el("p", { className: "ev", textContent: `Not re-checked since ${fmt(new Date(j.last_seen))}, because the employer's site could not be read.` }),
    el("div", { className: "act" }, el("a", { href: j.url, target: "_blank", rel: "noopener", textContent: "Open application" }), stageSelect(j),
      el("button", { className: "text", textContent: "Hide", ariaLabel: `Hide ${j.title} at ${j.company}`, onclick: () => { hidden.push(j.id, ...same.map(x => x.id)); store.set("hidden", hidden); draw(); } })),
    same.length > 0 && el("details", {}, el("summary", { textContent: `${same.length} more posting${same.length === 1 ? "" : "s"} with this title` }),
      el("ul", {}, same.map(x => el("li", {}, el("a", { href: x.url, target: "_blank", rel: "noopener", textContent: x.location || "Open application" }), [toDate(x.posted) && `, posted ${fmt(toDate(x.posted))}`, x.deadline && `, closes ${fmt(toDate(x.deadline))}`].filter(Boolean).join(""))))));
}

function dayName(j) {
  const d = dated(j);
  if (!d) return "Posting date not given";
  const n = Math.round((midnight(Date.now()) - midnight(d)) / DAY);
  return n <= 0 ? "Today" : n === 1 ? "Yesterday" : n < 7 ? "Earlier this week" : n < 31 ? "Earlier this month" : "Older";
}

function draw() {
  const hits = data.jobs.filter(j => match(j)).sort((a, b) => (midnight(dated(b) || 0) - midnight(dated(a) || 0)) || RANK[a.verdict] - RANK[b.verdict] || a.tier - b.tier || (dated(b) || 0) - (dated(a) || 0));
  const out = []; let day;
  // The same role is often posted many times; show the newest and tuck the rest behind a button.
  const groups = new Map();
  for (const j of hits) { const k = `${j.company}|${j.title}|${j.verdict}`; groups.has(k) ? groups.get(k).push(j) : groups.set(k, [j]); }
  const rows = [...groups.values()];
  for (const [j, ...same] of rows.slice(0, shown)) { const d = dayName(j); if (d !== day) out.push(el("h2", { className: "day", textContent: day = d })); out.push(card(j, same)); }
  if (!hits.length) out.push(empty());
  if (f.days !== "all") {
    // Some employers (Google, for one) never give a posting date. Say so instead of hiding them silently.
    const undated = data.jobs.filter(j => !dated(j)), days = f.days; f.days = "all";
    const n = undated.filter(j => match(j)).length; f.days = days;
    if (n) out.push(el("p", { className: "undated" }, `${n} more match${n === 1 ? "es" : ""} but the employer gives no posting date. `, el("button", { className: "text", textContent: "Show any posting date", onclick: () => { f.days = "all"; buildFilters(); save(); } })));
  }
  $("#list").replaceChildren(...out);
  const fresh = hits.filter(isNew).length;
  $("#count").textContent = `${hits.length.toLocaleString("en-IN")} opening${hits.length === 1 ? "" : "s"}${fresh ? `, ${fresh} new since your last visit` : ""}`;
  $("#more").hidden = rows.length <= shown;
  const changed = Object.keys(BASE).filter(k => JSON.stringify(f[k]) !== JSON.stringify(BASE[k]));
  $("#reset").hidden = !changed.length && !hidden.length;
  $("#filterCount").textContent = changed.filter(k => k !== "q").length ? `(${changed.filter(k => k !== "q").length})` : "";
  for (const s of document.querySelectorAll("[data-count]")) { const [g, v] = s.dataset.count.split(":"); s.textContent = data.jobs.filter(j => match(j, g) && (g === "tag" ? (j.tags || []).includes(v) : j[g] === v)).length; }
}

function empty() {
  if (!data.jobs.length) return el("div", { className: "empty" }, el("h2", { textContent: "No results yet" }), el("p", { textContent: "The first check takes up to 45 minutes. Reload this page after it finishes." }));
  return el("div", { className: "empty" }, el("h2", { textContent: "Nothing matches these filters" }), el("p", { textContent: "Try a longer time range or fewer filters." }));
}

function buildFilters() {
  const group = (title, key, opts, type = "checkbox") => el("fieldset", {}, el("legend", { textContent: title }), Object.entries(opts).map(([v, label]) => {
    const i = el("input", { type, name: key, value: v, checked: type === "radio" ? f[key] === v : f[key].includes(v) });
    i.onchange = () => { f[key] = type === "radio" ? v : i.checked ? [...f[key], v] : f[key].filter(x => x !== v); save(); };
    const c = type === "checkbox" && el("span"); if (c) c.dataset.count = `${key}:${v}`;
    return el("label", {}, i, label, c);
  }));
  const city = el("select", { id: "city", onchange: e => { f.city = e.target.value; save(); } }, el("option", { value: "", textContent: "Anywhere in India" }), Object.keys(CITY).map(c => el("option", { value: c, textContent: c })));
  city.value = f.city;
  const pay = el("input", { type: "checkbox", checked: f.pay, onchange: e => { f.pay = e.target.checked; save(); } });
  $("#filters").replaceChildren(
    group("Can you apply?", "verdict", { yes: "Looks eligible", maybe: "Check first", unlikely: "Probably needs experience" }),
    group("Posted", "days", { 1: "Today", 3: "Last 3 days", 7: "Last 7 days", 30: "Last 30 days", all: "Any time" }, "radio"),
    group("Type", "kind", KIND), group("Field", "field", FIELD), group("Company", "tag", TAG),
    el("fieldset", {}, el("legend", {}, el("label", { htmlFor: "city", textContent: "City" })), city),
    el("fieldset", {}, el("legend", { textContent: "Pay" }), el("label", {}, pay, "Hide if the stated pay is under ₹40,000 a month or ₹18 lakh a year")));
}
const save = () => { shown = 60; store.set("filters", f); draw(); };

function drawMine() {
  const rows = Object.entries(mine), open = new Set(data.jobs.map(j => j.id)), out = [];
  for (const s of STAGES) {
    const r = rows.filter(([, v]) => v.stage === s); if (!r.length) continue;
    out.push(el("h2", { className: "sec", textContent: `${s} (${r.length})` }));
    for (const [id, v] of r) out.push(el("article", { className: "job" }, el("p", { className: "co", textContent: v.job.company }), el("h3", {}, el("a", { href: v.job.url, target: "_blank", rel: "noopener", textContent: v.job.title })),
      el("p", { className: "meta", textContent: [v.job.location, v.job.deadline && `Closes ${fmt(toDate(v.job.deadline))}`, !open.has(id) && "No longer listed by the employer"].filter(Boolean).join(" · ") }), el("div", { className: "act" }, stageSelect({ ...v.job, id }))));
  }
  $("#mineList").replaceChildren(...(out.length ? [el("p", { className: "note", textContent: "Saved in this browser only." }), ...out] : [el("div", { className: "empty" }, el("h2", { textContent: "Nothing tracked yet" }), el("p", { textContent: "Use “Track…” on any opening to follow it from saved to offer." }))]));
}
const counts = () => { const n = Object.keys(mine).length; $("#mineCount").textContent = n ? `(${n})` : ""; };

function drawCompanies() {
  const table = (head, rows) => el("div", { className: "tbl" }, el("table", {}, el("thead", {}, el("tr", {}, head.map(h => el("th", { textContent: h, className: h.startsWith("India") ? "n" : "" })))), el("tbody", {}, rows)));
  const link = c => c.link || c.url ? el("a", { href: c.link || c.url, target: "_blank", rel: "noopener", textContent: c.name }) : c.name;
  const tags = c => (c.tags || []).map(t => TAG[t]).join(", ");
  const top = data.companies.filter(c => c.tier === 1), bad = top.filter(c => c.status === "error" || c.status === "name" || c.status === "waiting"), ok = top.filter(c => !bad.includes(c)).sort((a, b) => b.india - a.india || a.name.localeCompare(b.name));
  const why = c => c.status === "waiting" ? "Not checked yet" : c.status === "name" ? "The board belongs to a different employer" : `Could not be read (${c.error})`;
  const rest = data.companies.filter(c => c.tier === 2).sort((a, b) => b.india - a.india), t = data.totals;
  $("#coList").replaceChildren(
    el("h2", { className: "sec", textContent: "Check these yourself" }), el("p", { className: "note", textContent: "These careers sites have no feed this site can read, so their openings never appear here." }),
    table(["Company", "Group"], data.manual.map(c => el("tr", {}, el("td", {}, link(c)), el("td", { textContent: tags(c) })))),
    ...(bad.length ? [el("h2", { className: "sec", textContent: `Not read in the latest check (${bad.length})` }), el("p", { className: "note", textContent: "Openings here may be missing or out of date. Open the careers site directly." }),
      table(["Company", "Problem", "Last read"], bad.map(c => el("tr", {}, el("td", {}, link(c)), el("td", { textContent: why(c) }), el("td", { textContent: c.ok ? ago(new Date(c.ok)) : "Never" }))))] : []),
    el("h2", { className: "sec", textContent: `Priority companies read (${ok.length})` }),
    table(["Company", "Group", "India openings", "Last read"], ok.map(c => el("tr", {}, el("td", {}, link(c)), el("td", { textContent: tags(c) }), el("td", { className: "n", textContent: c.india }), el("td", { textContent: c.ok ? ago(new Date(c.ok)) : "" })))),
    el("h2", { className: "sec", textContent: `Other employers hiring in India (${rest.length})` }), el("p", { className: "note", textContent: `From a wider pool of ${t.listed.toLocaleString("en-IN")} careers boards, ${t.readable.toLocaleString("en-IN")} of which have been read so far. These are checked every 3 to 24 hours.` }),
    rest.length ? table(["Company", "India openings", "Last read"], rest.map(c => el("tr", {}, el("td", {}, link(c)), el("td", { className: "n", textContent: c.india }), el("td", { textContent: c.ok ? ago(new Date(c.ok)) : "" })))) : "");
}

function tab(name) {
  for (const b of document.querySelectorAll("nav button")) b.dataset.tab === name ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
  for (const s of document.querySelectorAll("main > section")) s.hidden = s.id !== name;
}

// Where the data lives. The data branch is updated the moment a check finishes, before the website itself
// is republished, so it is read too and whichever copy is newer wins.
const REPO = (() => {
  const owner = location.hostname.endsWith(".github.io") ? location.hostname.split(".")[0] : "nadipalli-sandeep";
  const name = location.hostname.endsWith(".github.io") ? (location.pathname.split("/")[1] || "fresher-radar") : "fresher-radar";
  return { owner, name };
})();

async function getJSON(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new Error(r.status);
  return r.json();
}

async function load() {
  const tries = await Promise.allSettled([
    getJSON(`data/jobs.json?t=${Date.now()}`),
    getJSON(`https://raw.githubusercontent.com/${REPO.owner}/${REPO.name}/data/jobs.json?t=${Date.now()}`)
  ]);
  const got = tries.filter(t => t.status === "fulfilled" && t.value && t.value.jobs).map(t => t.value);
  if (!got.length) throw new Error("no data");
  return got.sort((a, b) => new Date(b.generated) - new Date(a.generated))[0];
}

function status() {
  const top = data.companies.filter(c => c.tier === 1), read = top.filter(c => c.status === "ok" || c.status === "empty").length, at = new Date(data.generated);
  const extra = data.totals.discovered ? ` · ${data.totals.discovered.toLocaleString("en-IN")} companies found automatically` : "";
  $("#status").textContent = `Checked ${ago(at)} · ${read} of ${top.length} priority companies read${extra}`;
}

function render() { status(); buildFilters(); draw(); drawMine(); drawCompanies(); counts(); }

async function refresh(manual) {
  const b = $("#refresh");
  if (manual) { b.disabled = true; b.textContent = "Refreshing…"; }
  try {
    const next = await load();
    const newer = !data || new Date(next.generated) > new Date(data.generated);
    if (newer) { data = next; render(); }
    else status();
    if (manual) b.textContent = newer ? "Updated" : "Already up to date";
  } catch {
    if (manual) b.textContent = "Couldn't refresh, try again";
  }
  if (manual) setTimeout(() => { b.disabled = false; b.textContent = "Refresh"; }, 2500);
}

async function start() {
  document.querySelector("nav").onclick = e => { const b = e.target.closest("button"); if (b) tab(b.dataset.tab); };
  const ask = $("#checkNow");
  ask.href = `https://github.com/${REPO.owner}/${REPO.name}/issues/new?title=${encodeURIComponent("Refresh")}&body=${encodeURIComponent("Please run a new check. (Just press Create / Submit. This request closes itself.)")}`;
  ask.title = "Starts a new check of every careers site (needs a free GitHub account). Takes about 40 minutes.";
  $("#refresh").onclick = () => refresh(true);
  try {
    data = await load();
  } catch {
    $("#status").textContent = "No results to show";
    $("#count").textContent = "";
    $("#list").replaceChildren(el("div", { className: "empty" }, el("h2", { textContent: "The results could not be loaded" }), el("p", { textContent: "If you just set this up, the first check takes up to 45 minutes. Otherwise press Refresh." })));
    return;
  }
  render();
  let wait; $("#q").oninput = e => { clearTimeout(wait); wait = setTimeout(() => { f.q = e.target.value.trim(); shown = 60; draw(); }, 120); };
  $("#more").onclick = () => { shown += 60; draw(); };
  $("#reset").onclick = () => { f = structuredClone(BASE); hidden = []; store.set("hidden", hidden); $("#q").value = ""; buildFilters(); save(); };
  $("#filterBtn").onclick = e => { const o = $("#filters").classList.toggle("open"); e.currentTarget.setAttribute("aria-expanded", o); };
  store.set("visit", new Date().toISOString());
  // Keep an open page current: look for new results every 5 minutes, and when the tab comes back into view.
  setInterval(() => { if (!document.hidden) refresh(false); }, 5 * 6e4);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(false); });
}
start();
