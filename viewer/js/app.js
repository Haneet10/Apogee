// Apogee flight viewer: loads a playback file and keeps every view on the same clock.

import { Attitude } from "./attitude.js";
import { Charts } from "./charts.js";
import {
  DesignFileError,
  DesignPanel,
  describeRun as describeDesign,
  parseDesigns,
  selectionFromQuery,
  selectionToQuery,
} from "./design.js";
import { FlightFileError, parseFlight, phaseKind, phaseLabel, shortEventName } from "./flight.js";
import { fmt, missionTime } from "./format.js";
import {
  compass16,
  describeRun,
  distanceText,
  LandingFileError,
  landingFacts,
  MAP_FORMAT,
  parseLandingMap,
  RangeMap,
  windRose,
} from "./landing.js";
import { compass, Scene } from "./scene.js";
import { Stability, stabilityFacts, VERDICTS } from "./stability.js";

const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const $ = (sel) => document.querySelector(sel);
const SPEEDS = [1, 4, 16, 64];
const TEXT_INTERVAL = 0.1; // seconds between text refreshes (no per-frame churn)

// --- Theme ------------------------------------------------------------------

const palette = {
  mono: "'IBM Plex Mono', ui-monospace, SFMono-Regular, Menlo, monospace",
  colors: {},
  refresh() {
    const css = getComputedStyle(document.documentElement);
    const get = (name) => css.getPropertyValue(name).trim();
    this.colors = {
      bg: get("--bg"),
      ink: get("--ink"),
      ink2: get("--ink-2"),
      ink3: get("--ink-3"),
      rule: get("--rule"),
      grid: get("--grid"),
      shadow: get("--shadow"),
      boost: get("--boost"),
      coast: get("--coast"),
      drogue: get("--drogue"),
      main: get("--main"),
    };
  },
};

function storedTheme() {
  try { return localStorage.getItem("apogee-theme"); } catch { return null; }
}

function applyTheme(theme) {
  if (theme) document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
  palette.refresh();
  for (const view of [scene, attitude, stability]) view.dirty = true;
  stability.baseDirty = stability.overDirty = true;
  rangeMap.baseDirty = rangeMap.overDirty = rangeMap.roseDirty = true;
  charts.baseDirty = charts.overDirty = true;
  wake();
}

function currentTheme() {
  const set = document.documentElement.dataset.theme;
  if (set) return set;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

// --- State ------------------------------------------------------------------

const app = {
  flight: null,
  time: 0,
  playing: false,
  scrubbing: false,
  wasPlaying: false,
  speed: 1,
  textClock: Infinity,
  map: null, // the landing map shown below the flight
  mapBase: null, // URL its replay paths are relative to (null for a local file)
};

if (storedTheme()) document.documentElement.dataset.theme = storedTheme();
palette.refresh();

const scene = await makeScene();

/** The cinematic WebGL view where the browser can draw it, the line drawing otherwise. */
async function makeScene() {
  let canvas = $("#scene");
  try {
    const { Cinema, webglAvailable } = await import("./cinema.js");
    if (!webglAvailable()) throw new Error("WebGL is not available");
    const view = new Cinema(canvas, palette, {
      reducedMotion,
      labels: $("#scene-labels"),
      onModeChange: (mode) => {
        for (const b of document.querySelectorAll("#camera button")) {
          b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
        }
        wake();
      },
    });
    $("#camera").hidden = false;
    document.body.classList.add("cinema");
    window.apogeeView = view; // handy from the console
    return view;
  } catch (err) {
    console.warn("3D view unavailable, using the line drawing:", err);
    // a canvas that already holds a WebGL context cannot give a 2D one
    const fresh = canvas.cloneNode(false);
    canvas.replaceWith(fresh);
    canvas = fresh;
    $("#camera").hidden = true;
    document.body.classList.remove("cinema");
    return new Scene(canvas, palette, { reducedMotion });
  }
}
const attitude = new Attitude($("#attitude"), palette, { reducedMotion });
const charts = new Charts($("#charts"), palette, {
  reducedMotion,
  onSeek: (t) => seek(t),
  onScrub: (on) => setScrubbing(on),
});

const stability = new Stability($("#stability"), palette, {
  reducedMotion,
  onSeek: (t) => seek(t),
  onScrub: (on) => setScrubbing(on),
});

const rangeMap = new RangeMap($("#landing"), palette, {
  reducedMotion,
  onReplay: (run) => replayRun(run),
  onSelect: (run) => renderRun(run),
});
rangeMap.onWake = () => wake();

// --- Design panel and intro ----------------------------------------------------

const DESIGNS_FILE = "flights/designs/designs.json";
const design = new DesignPanel($("#design"), $("#reach"), {
  base: new URL(DESIGNS_FILE, location.href).href,
  onFly: (run) => flyDesign(run),
});
let flyToken = 0;

/** Load one precomputed run from the design grid and play it from the rail. */
async function flyDesign(run) {
  const token = ++flyToken;
  const panel = $("#design");
  panel.classList.remove("detached");
  const slow = setTimeout(() => panel.setAttribute("aria-busy", "true"), 150);
  try {
    const doc = await design.fetchRun(run);
    if (token !== flyToken) return;
    loadFlight(doc, { autoplay: true });
  } catch (err) {
    if (token !== flyToken) return;
    console.error(err);
    showError(`That flight did not load (${err.message}). Check your connection and pick the setting again.`);
    return;
  } finally {
    clearTimeout(slow);
    if (token === flyToken) panel.removeAttribute("aria-busy");
  }
  $("#replay-note").hidden = true;
  const motor = design.space.motorsByKey.get(run.motor);
  $("#source-note").textContent = `The flight above: ${describeDesign(run, motor, design.space).text}`;
  $("#intro-flight").textContent = introLine(run, motor);
  try {
    history.replaceState(null, "", selectionToQuery(design.sel, location.search) + location.hash);
  } catch { /* file:// pages cannot rewrite the URL */ }
}

function introLine(run, motor) {
  const wind = run.wind > 0 ? `a ${fmt(run.wind, 0)} m/s wind` : "calm air";
  const rocket = design.space.rocket;
  return run.target == null
    ? `Playing now: ${rocket} on a ${motor.name} in ${wind}, airbrakes stowed.`
    : `Playing now: ${rocket} on a ${motor.name}, flying itself to ${fmt(run.target, 0)} m with airbrakes in ${wind}.`;
}

/** Point the design panel away from the grid while another flight plays. */
function detachDesign(text) {
  if (!design.space) return;
  flyToken++;
  $("#design").classList.add("detached");
  const v = $("#design [data-part=verdict]");
  v.dataset.word = "detached";
  v.textContent = `${text} Pick any setting to fly the design grid again.`;
}

async function loadDesigns() {
  try {
    const res = await fetch(DESIGNS_FILE, { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const space = parseDesigns(await res.json());
    const sel = selectionFromQuery(location.search, space);
    design.setSpace(space, sel);
    return { space, linked: !!sel };
  } catch (err) {
    if (!(err instanceof DesignFileError)) console.warn("No design grid, playing the example:", err);
    else console.warn(err.message);
    return null;
  }
}

const intro = $("#intro");
function seenIntro() {
  try { return sessionStorage.getItem("apogee-intro") === "seen"; } catch { return false; }
}
function closeIntro({ focus } = {}) {
  if (intro.hidden || intro.classList.contains("leaving")) return;
  try { sessionStorage.setItem("apogee-intro", "seen"); } catch { /* private mode */ }
  const done = () => { intro.hidden = true; intro.classList.remove("leaving"); };
  if (reducedMotion) done();
  else {
    intro.classList.add("leaving");
    setTimeout(done, 260);
  }
  if (focus) focus.focus({ preventScroll: true });
}
function openDesign() {
  closeIntro();
  design.expand(true);
  const target = $("#design").hidden ? null : $("#design [aria-checked=true]");
  if (!target) return;
  $("#design").scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "nearest" });
  target.focus({ preventScroll: true });
}
$("#intro-close").addEventListener("click", () => closeIntro({ focus: $("#play") }));
$("#intro-design").addEventListener("click", openDesign);
$("#scene").addEventListener("pointerdown", () => closeIntro());
$("#play").addEventListener("click", () => closeIntro());
$("#scrub").addEventListener("pointerdown", () => closeIntro());

// --- Loading ----------------------------------------------------------------

function loadFlight(doc, { autoplay }) {
  const flight = parseFlight(doc);
  app.flight = flight;
  scene.setFlight(flight);
  attitude.setFlight(flight);
  charts.setFlight(flight);
  stability.setFlight(flight);
  renderStatic(flight);
  hideError();
  const start = reducedMotion || !autoplay ? flight.apogeeTime : 0;
  seek(start, { force: true });
  setPlaying(autoplay && !reducedMotion);
  wake();
}

const EXAMPLE_NOTES = {
  "flights/kestrel-ab.json":
    "The flight above is Kestrel AB, the example rocket with airbrakes, flying itself to a 4,400 m target in a 4 m/s west wind.",
  "flights/kestrel.json": "The flight above is Kestrel, the example rocket, flying passively in a 4 m/s west wind.",
};

async function loadExample(file) {
  $("#replay-note").hidden = true;
  try {
    let res = await fetch(file, { cache: "no-cache" });
    if (!res.ok && file !== "flights/kestrel.json") {
      file = "flights/kestrel.json";
      res = await fetch(file, { cache: "no-cache" });
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    loadFlight(await res.json(), { autoplay: true });
    $("#source-note").textContent = EXAMPLE_NOTES[file] || "";
  } catch (err) {
    console.error(err);
    showError(
      "The example flight did not load. Check your connection and reload, or open a flight file " +
        "made with  apogee simulate --json flight.json."
    );
  }
}

async function loadFile(file) {
  if (!file) return;
  try {
    const text = await file.text();
    let doc;
    try {
      doc = JSON.parse(text);
    } catch {
      throw new FlightFileError(
        `${file.name} is not JSON. Make a flight file with:  apogee simulate my_rocket.yaml --json flight.json`
      );
    }
    if (doc && doc.format === MAP_FORMAT) {
      showMap(parseLandingMap(doc), null, file.name);
      hideError();
      $("#landing").scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
      return;
    }
    loadFlight(doc, { autoplay: true });
    $("#replay-note").hidden = true;
    detachDesign(`Showing ${file.name}, opened from your computer.`);
    $("#source-note").textContent = `Showing ${file.name}, read in your browser. Nothing was uploaded.`;
  } catch (err) {
    const known = err instanceof FlightFileError || err instanceof LandingFileError;
    showError(known ? err.message : `Could not read ${file.name}: ${err.message}`);
  }
}

function showError(message) {
  const el = $("#error");
  el.querySelector("p").textContent = message;
  el.hidden = false;
}

function hideError() {
  $("#error").hidden = true;
}

// --- Static content for a flight ---------------------------------------------

function renderStatic(f) {
  const r = f.rocket, s = f.summary, site = f.site;
  document.title = `${r.name} · Apogee flight viewer`;
  $("#rocket-name").textContent = r.name;
  const motor = r.motor ? `${r.motor.manufacturer} ${r.motor.designation}` : "no motor";
  const tilted = site.tilt >= 0.05 ? `, ${fmt(site.tilt, site.tilt < 1 ? 1 : 0)}° toward ${compass(site.heading)}` : "";
  const rail = `${fmt(site.rail_length, 1)} m rail${tilted}`;
  const wind = site.wind.speed > 0 ? `wind ${fmt(site.wind.speed, 1)} m/s from ${compass(site.wind.direction)}` : "calm";
  $("#flight-meta").textContent = `${motor}  ·  ${rail}  ·  ${wind}`;

  const ab = f.airbrakes;
  const signed = (x, d) => `${x >= 0 ? "+" : "−"}${fmt(Math.abs(x), d)}`;
  const stats = [
    ["Apogee", fmt(s.apogee, 0), "m", `at ${fmt(s.time_to_apogee, 1)} s`],
    ["Max speed", fmt(s.max_speed, 0), "m/s", `Mach ${fmt(s.max_mach, 2)}`],
    ab
      ? [
          "Target miss",
          signed(ab.error, 1),
          "m",
          ab.passive_apogee != null
            ? `${signed(ab.passive_apogee - ab.target, 0)} m if flown passively`
            : `target ${fmt(ab.target, 0)} m`,
        ]
      : ["Max acceleration", fmt(s.max_acceleration_g, 1), "g", `at ${fmt(s.max_acceleration_time, 2)} s`],
    ["Off the rail", fmt(s.rail_exit_speed, 1), "m/s", `${fmt(r.outline.margin_liftoff, 2)} cal margin`],
    [
      "Landing",
      fmt(s.landing_distance, 0),
      "m",
      s.landing_distance >= 1 ? `${compass(s.landing_bearing)} of the pad` : "on the pad",
    ],
    ["Flight time", fmt(s.flight_time, 0), "s", s.landing_speed != null ? `lands at ${fmt(s.landing_speed, 1)} m/s` : ""],
  ];
  $("#summary").innerHTML = stats
    .map(
      ([label, value, unit, note]) =>
        `<div class="stat"><dt>${label}</dt><dd><span class="num">${value}</span><span class="unit">${unit}</span></dd><dd class="note">${note}</dd></div>`
    )
    .join("");

  // events
  $("#events").innerHTML = f.events
    .map(
      (e, k) => `<li><button type="button" data-k="${k}" data-time="${e.time}">
        <span class="ev-time">${fmt(e.time, e.time < 100 ? 2 : 1)} s</span>
        <span class="ev-name">${e.name}</span>
        <span class="ev-alt">${fmt(e.altitude, e.altitude < 100 ? 1 : 0)} m</span>
      </button></li>`
    )
    .join("");
  for (const b of $("#events").querySelectorAll("button")) {
    b.addEventListener("click", () => seek(Number(b.dataset.time), { force: true }));
  }

  // timeline phases and event ticks
  const track = $("#track-phases");
  track.innerHTML = f.phases
    .map((p) => {
      const left = (p.start / f.duration) * 100, width = ((p.end - p.start) / f.duration) * 100;
      return `<span class="seg ${phaseKind(p.name)}" style="left:${left}%;width:${width}%" title="${phaseLabel(p.name)}"></span>`;
    })
    .join("");
  const seen = new Set();
  $("#track-events").innerHTML = f.events
    .filter((e) => {
      const key = e.time.toFixed(2);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .map((e) => `<span class="tick" style="left:${(e.time / f.duration) * 100}%" title="${e.name} · ${fmt(e.time, 1)} s"></span>`)
    .join("");
  $("#scrub").setAttribute("aria-valuemax", f.duration.toFixed(1));
  $("#duration").textContent = missionTime(f.duration).replace("T+", "");

  // legend: only the phases this flight has
  const kinds = [...new Set(f.phases.map((p) => phaseKind(p.name)))];
  const names = { boost: "Powered", coast: "Coast", drogue: "Drogue", main: "Main" };
  $("#legend").innerHTML = kinds.map((k) => `<li><span class="swatch ${k}"></span>${names[k]}</li>`).join("");

  $("#computer").hidden = !ab;
  $("#hud-brakes").hidden = !ab;
  if (ab) {
    $("#r-target").textContent = fmt(ab.target, 0);
    $("#hud-target").textContent = `${fmt(ab.target, 0)} m`;
  }
  renderStability(f);
  $("#warnings").innerHTML = f.warnings.map((w) => `<li>${w}</li>`).join("");
  $("#warnings").hidden = !f.warnings.length;
  $("#scene").setAttribute(
    "aria-label",
    `3D trajectory of ${r.name}: up to ${fmt(s.apogee, 0)} m, landing ${fmt(s.landing_distance, 0)} m ${compass(s.landing_bearing)} of the pad. Drag to orbit, scroll or pinch to zoom, double-click to reset.`
  );
}

function renderStability(f) {
  const st = f.stability;
  $("#hud-stab").hidden = !st;
  if (!st) return;
  const verdict = $("#stab-verdict");
  verdict.textContent = VERDICTS[st.verdict] || st.verdict;
  verdict.dataset.word = st.verdict;
  const { facts, crosswind } = stabilityFacts(st, f.site);
  $("#stab-facts").innerHTML = facts
    .map(([label, value, note]) => `<div><dt>${label}</dt><dd>${value}</dd><dd class="note">${note}</dd></div>`)
    .join("");
  const cw = $("#stab-crosswind");
  cw.hidden = !crosswind;
  if (crosswind) {
    cw.innerHTML = `<strong>Crosswind off the rail.</strong> ${crosswind.text}`;
  }
  const notes = st.notes.length ? ` ${st.notes.map((n) => n.charAt(0).toUpperCase() + n.slice(1)).join(". ")}.` : "";
  const [w0, w1] = st.window;
  $("#stab-plot-caption").textContent =
    `Static margin from ignition to apogee, ${fmt(st.minimum.margin, 2)} to ${fmt(Math.max(...st.margin), 2)} calibres ` +
    `in the window that counts (${fmt(w0, 2)} s to ${fmt(w1, 1)} s, shaded outside). ${VERDICTS[st.verdict] || st.verdict}.${notes} ` +
    "Select the plot to jump to a time.";
}


// --- Landing map --------------------------------------------------------------

const MAP_FILE = "flights/landing.json";

async function loadMapUrl(url) {
  const empty = $("#range-empty");
  try {
    const res = await fetch(url, { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    showMap(parseLandingMap(await res.json()), new URL(url, location.href).href, null);
  } catch (err) {
    console.warn("No landing map:", err);
    if (app.map) return; // a file the visitor opened meanwhile stays
    empty.hidden = false;
    $("#landing").dataset.state = "empty";
    empty.querySelector(".range-empty-title").textContent = "No landing map here yet";
    empty.querySelector(".range-empty-body").innerHTML =
      "Fly a Monte Carlo batch and map it with <code>apogee dispersion --map landing.json --replays landing</code>, " +
      "then choose <strong>Open flight</strong> and pick <code>landing.json</code>.";
  }
}

function showMap(map, base, fileName) {
  app.map = map;
  app.mapBase = base;
  app.mapFile = fileName;
  $("#range-empty").hidden = true;
  $("#landing").dataset.state = "ready";
  rangeMap.setMap(map);
  renderMap(map);
  renderRun(null);
  wake();
}

function renderMap(map) {
  const { facts, verdict } = landingFacts(map);
  $("#range-facts").innerHTML = facts
    .map(([label, value, note]) => `<div><dt>${label}</dt><dd>${value}</dd><dd class="note">${note}</dd></div>`)
    .join("");
  const v = $("#range-verdict"), note = $("#range-field");
  v.hidden = note.hidden = !verdict;
  if (verdict) {
    v.textContent = verdict.label;
    v.dataset.word = verdict.word;
    note.textContent = verdict.text;
  }

  $("#range-list").innerHTML = map.byDistance
    .map((r) => {
      const out = r.inside === false ? ` <span class="out">outside</span>` : "";
      return `<li><button type="button" data-run="${r.run}" aria-current="false" aria-label="${describeRun(r)}">
        <span>R${String(r.run).padStart(3, "0")}</span>
        <span>${distanceText(r.distance)} <span class="l-dir">${compass16(r.bearing)}</span>${out}</span>
        <span class="l-dir">${fmt(r.apogee, 0)} m</span>
      </button></li>`;
    })
    .join("");
  const byRun = new Map(map.runs.map((r) => [r.run, r]));
  for (const b of $("#range-list").querySelectorAll("button")) {
    const run = byRun.get(Number(b.dataset.run));
    b.addEventListener("pointerenter", () => { rangeMap.setHover(run); wake(); });
    b.addEventListener("pointerleave", () => { rangeMap.setHover(null); wake(); });
    b.addEventListener("focus", () => { rangeMap.setHover(run); wake(); });
    b.addEventListener("blur", () => { rangeMap.setHover(null); wake(); });
    b.addEventListener("click", () => { rangeMap.select(run); wake(); });
    b.addEventListener("dblclick", () => run.replay && replayRun(run));
  }

  const rose = windRose(map.runs);
  const w = map.site && map.site.wind;
  const top = rose.sectors.reduce((a, s) => (s.total > a.total ? s : a));
  let aloft = "";
  if (w && w.layered && w.profile && w.profile.length) {
    const hi = w.profile.filter((p) => p[0] <= 2000).at(-1);
    aloft = ` Aloft the profile ${hi[2] !== w.direction ? "veers" : "holds"} to ${fmt(hi[1], 1)} m/s from ${fmt(hi[2], 0)}° at ${distanceText(hi[0])}.`;
  }
  $("#rose-caption").textContent =
    `Surface wind drawn for each of the ${map.runs.length} flights, by the direction it blows from; ` +
    `darker is stronger (under 3, 3–5, 5–7 and over 7 m/s). Most came from ${compass16(top.from)}.${aloft}`;

  const s = map.stats.landing_distance;
  const centre = map.ellipses[0];
  $("#range-caption").textContent =
    `${map.runs.length} flights of ${map.rocket}, each with its wind, rail angle, mass, impulse and drag drawn ` +
    `at random. They land ${distanceText(s.min)} to ${distanceText(s.max)} from the pad, centred ` +
    `${distanceText(Math.hypot(centre.east, centre.north))} ${compass16(Math.atan2(centre.east, centre.north) * 180 / Math.PI)}. ` +
    "Select a landing to draw its path over the ground and the walk from the pad; double-click it or press Enter to replay it in 3D.";
}

function renderRun(focus) {
  const map = app.map;
  if (!map) return;
  const run = focus || map.nominal;
  const sel = rangeMap.selected;
  for (const b of $("#range-list").querySelectorAll("button")) {
    b.setAttribute("aria-current", String(!!sel && Number(b.dataset.run) === sel.run));
  }
  $("#run-title").textContent = run.run ? `Run ${run.run}` : "Nominal flight";
  $("#run-hint").textContent = focus ? (sel === focus ? "selected" : "") : "hover or select a dot";
  const where = `${distanceText(run.distance)} ${compass16(run.bearing)} of the pad, bearing ${fmt(run.bearing, 0)}°`;
  const inside = run.inside == null ? "" : run.inside ? " · inside the field" : ` · <span class="out">outside the field</span>`;
  const drift = Math.hypot(run.apogee_east, run.apogee_north);
  const items = [["Apogee", fmt(run.apogee, 0), "m"], ["Drift at apogee", fmt(drift, 0), "m"]];
  if (run.run) {
    const impulse = 100 * (run.thrust - 1);
    items.push(
      ["Wind at the pad", `${fmt(run.wind_speed, 1)}`, `m/s ${compass16(run.wind_direction)}`],
      ["Rail", `${fmt(run.tilt, 1)}°`, run.tilt >= 0.05 ? `to ${compass16(run.heading)}` : ""],
      ["Impulse", `${impulse >= 0 ? "+" : "−"}${fmt(Math.abs(impulse), 1)}`, "%"],
      ["Flight time", fmt(run.flight_time, 0), "s"]
    );
  } else {
    items.push(["Recovery walk", distanceText(run.distance), ""], ["Inputs", "nominal", ""]);
  }
  let action;
  if (run.replay && app.mapBase) {
    action = `<button type="button" class="btn replay" id="replay-run">
      <svg aria-hidden="true" viewBox="0 0 16 16" width="12" height="12"><path d="M4 2.5v11l9-5.5z" fill="currentColor"/></svg>
      <span>Replay this flight in 3D</span></button>`;
  } else {
    const why = !run.replay
      ? "Make the map with --replays DIR to replay any landing in 3D."
      : `This map was opened from your computer; open ${run.replay} with Open flight to replay it.`;
    action = `<button type="button" class="btn replay" disabled><span>Replay this flight in 3D</span></button><p class="replay-why">${why}</p>`;
  }
  $("#range-run").innerHTML = `
    <p class="run-where">${where}${inside}</p>
    <dl>${items.map(([l, v, u]) => `<div><dt>${l}</dt><dd>${v}<span class="unit">${u}</span></dd></div>`).join("")}</dl>
    ${action}`;
  const btn = $("#replay-run");
  if (btn) btn.addEventListener("click", () => replayRun(run));
}

async function replayRun(run) {
  if (!run.replay || !app.mapBase) return;
  try {
    const res = await fetch(new URL(run.replay, app.mapBase), { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    loadFlight(await res.json(), { autoplay: true });
  } catch (err) {
    console.error(err);
    showError(`Run ${run.run}'s flight did not load (${err.message}). The map may be newer than its replays; reload the page.`);
    return;
  }
  const label = run.run ? `Run ${run.run} of ${app.map.runs.length}` : "The nominal flight";
  detachDesign(`Showing ${label.charAt(0).toLowerCase()}${label.slice(1)} from the landing map.`);
  const note = $("#replay-note");
  note.querySelector("span").textContent = `${label} from the landing map, ${distanceText(run.distance)} ${compass16(run.bearing)}.`;
  note.hidden = false;
  $("#source-note").textContent =
    `The flight above is ${label.toLowerCase().replace(/^the /, "the ")} of the landing map, flown with its own wind, rail angle, mass, impulse and drag.`;
  window.scrollTo({ top: 0, behavior: reducedMotion ? "auto" : "smooth" });
}

// fetch the map when the visitor scrolls near it (it is not needed for the flight above)
new IntersectionObserver((entries, io) => {
  if (!entries.some((e) => e.isIntersecting)) return;
  io.disconnect();
  if (!app.map) loadMapUrl(MAP_FILE);
}, { rootMargin: "900px 0px" }).observe($("#landing"));

// --- Clock ------------------------------------------------------------------

function seek(t, { force = false } = {}) {
  const f = app.flight;
  if (!f) return;
  app.time = Math.min(f.duration, Math.max(0, t));
  const st = f.sample(app.time);
  scene.setState(st);
  attitude.setState(st);
  stability.setTime(app.time);
  if (force) app.textClock = Infinity;
  wake();
}

function setPlaying(on) {
  const f = app.flight;
  if (on && f && app.time >= f.duration - 1e-6) seek(0, { force: true });
  app.playing = on;
  const btn = $("#play");
  btn.setAttribute("aria-pressed", String(on));
  btn.setAttribute("aria-label", on ? "Pause" : "Play");
  btn.querySelector(".play-label").textContent = on ? "Pause" : "Play";
  btn.classList.toggle("is-playing", on);
  wake();
}

function setScrubbing(on) {
  if (on) {
    app.wasPlaying = app.playing;
    app.playing = false;
  } else if (app.wasPlaying) {
    app.playing = true;
  }
  app.scrubbing = on;
  wake();
}

function setSpeed(speed) {
  app.speed = speed;
  for (const b of document.querySelectorAll("#speeds button")) {
    b.setAttribute("aria-pressed", String(Number(b.dataset.speed) === speed));
  }
}

function updateText() {
  const f = app.flight;
  const st = f.sample(app.time);
  $("#t-plus").textContent = missionTime(app.time);
  $("#r-alt").textContent = fmt(st.up, st.up < 100 ? 1 : 0);
  $("#r-speed").textContent = fmt(st.speed, st.speed < 100 ? 1 : 0);
  $("#r-mach").textContent = fmt(st.mach, 2);
  $("#r-accel").textContent = fmt(st.accel, 1);
  $("#r-range").textContent = fmt(Math.hypot(st.east, st.north), 0);
  $("#r-phase").textContent = phaseLabel(st.phase);
  $("#r-phase").dataset.kind = st.kind;
  $("#attitude-caption").textContent = attitude.caption(st);
  $("#hud-t").textContent = missionTime(app.time);
  $("#hud-phase").textContent = phaseLabel(st.phase);
  if (f.airbrakes) {
    const fc = f.computerAt(app.time);
    const pct = fmt(100 * st.brake, 0);
    const pred = fc && Number.isFinite(fc.predicted) && app.time <= f.apogeeTime ? fmt(fc.predicted, 0) : "–";
    $("#r-brake").textContent = pct;
    $("#r-pred").textContent = pred;
    $("#r-drag").textContent = fc ? fmt(fc.drag, 2) : "1.00";
    $("#hud-brake-pct").textContent = `${pct} %`;
    $("#hud-pred").textContent = pred === "–" ? pred : `${pred} m`;
  }
  charts.updateValues();
  const sn = f.stabilityAt(app.time);
  if (sn) {
    const margin = sn.tracked ? fmt(sn.margin, 2) : "–";
    $("#s-margin").textContent = margin;
    $("#s-margin").classList.toggle("low", sn.tracked && sn.margin < 1);
    $("#s-cg").textContent = fmt(sn.cg * 1000, 0);
    $("#s-cp").textContent = fmt(sn.cp * 1000, 0);
    $("#hud-margin").textContent = sn.tracked ? `${margin} cal` : "–";
    $("#stab-station-caption").textContent = sn.tracked
      ? `CG ${fmt(sn.cg * 1000, 0)} mm and CP ${fmt(sn.cp * 1000, 0)} mm aft of the nose tip, a margin of ${margin} calibres.`
      : "After apogee the margin is not tracked.";
  }

  const scrub = $("#scrub");
  scrub.setAttribute("aria-valuenow", app.time.toFixed(1));
  scrub.setAttribute("aria-valuetext", `${missionTime(app.time)}, ${phaseLabel(st.phase)}, altitude ${fmt(st.up, 0)} metres`);
  // next event gets the marker; past ones are inked, future ones muted
  let next = -1;
  f.events.forEach((e, k) => {
    if (next < 0 && e.time > app.time + 1e-3) next = k;
  });
  for (const b of $("#events").querySelectorAll("button")) {
    const k = Number(b.dataset.k);
    b.classList.toggle("past", f.events[k].time <= app.time + 1e-3);
    b.classList.toggle("next", k === next);
  }
}

function updateGauge() {
  const f = app.flight;
  if (!f.airbrakes) return;
  // per frame, eased by the panel motion itself: a transform, so it never re-lays out
  $("#hud-brake-bar").style.transform = `scaleX(${f.sample(app.time).brake.toFixed(4)})`;
}

function updateThumb() {
  const f = app.flight;
  const pct = (app.time / f.duration) * 100;
  $("#track-fill").style.transform = `scaleX(${app.time / f.duration})`;
  $("#thumb").style.left = `${pct}%`;
}

let last = null;
let frame = 0;
function loop(now) {
  frame = 0;
  const dt = last == null ? 0 : Math.min(0.1, (now - last) / 1000);
  last = now;
  const f = app.flight;
  if (f && app.playing && !app.scrubbing) {
    let t = app.time + dt * app.speed;
    if (t >= f.duration) {
      t = f.duration;
      seek(t, { force: true });
      setPlaying(false);
    } else seek(t);
  }
  let busy = app.playing;
  busy = scene.tick(dt) || busy;
  busy = attitude.tick(dt) || busy;
  busy = stability.tick(dt) || busy;
  busy = rangeMap.tick(dt) || busy;
  if (f) busy = charts.tick(dt, app.time) || busy;
  scene.draw();
  attitude.draw();
  charts.draw();
  stability.draw();
  rangeMap.draw();
  if (f) {
    updateThumb();
    updateGauge();
    app.textClock += dt;
    if (app.textClock >= TEXT_INTERVAL) {
      app.textClock = 0;
      updateText();
    }
  }
  if (busy) wake();
  else last = null;
}

function wake() {
  if (!frame) frame = requestAnimationFrame(loop);
}

// --- Controls ---------------------------------------------------------------

$("#play").addEventListener("click", () => setPlaying(!app.playing));
for (const b of document.querySelectorAll("#speeds button")) {
  b.addEventListener("click", () => setSpeed(Number(b.dataset.speed)));
}
for (const b of document.querySelectorAll("#range button")) {
  b.addEventListener("click", () => {
    charts.setMode(b.dataset.mode);
    for (const o of document.querySelectorAll("#range button")) o.setAttribute("aria-pressed", String(o === b));
    wake();
  });
}
$("#reset-view").addEventListener("click", () => { scene.resetView(); wake(); });
for (const b of document.querySelectorAll("#camera button")) {
  b.addEventListener("click", () => { scene.setMode?.(b.dataset.mode); wake(); });
}
function nextCamera() {
  if (!scene.setMode) return;
  const modes = ["auto", "chase", "ground", "orbit"];
  scene.setMode(modes[(modes.indexOf(scene.mode) + 1) % modes.length]);
  wake();
}
$("#theme").addEventListener("click", () => {
  const next = currentTheme() === "dark" ? "light" : "dark";
  try { localStorage.setItem("apogee-theme", next); } catch { /* private mode: still switch */ }
  applyTheme(next);
});
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => applyTheme(storedTheme()));

const fileInput = $("#file");
$("#open").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => { loadFile(fileInput.files[0]); fileInput.value = ""; });
$("#error-close").addEventListener("click", hideError);

// drag and drop a flight file anywhere
let dragDepth = 0;
window.addEventListener("dragenter", (e) => {
  if (![...(e.dataTransfer?.types || [])].includes("Files")) return;
  dragDepth++;
  document.body.classList.add("drop-ready");
});
window.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (!dragDepth) document.body.classList.remove("drop-ready");
});
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => {
  e.preventDefault();
  dragDepth = 0;
  document.body.classList.remove("drop-ready");
  loadFile(e.dataTransfer.files[0]);
});

// timeline: pointer and keyboard
const scrub = $("#scrub");
function scrubTo(e) {
  const r = scrub.getBoundingClientRect();
  seek(((e.clientX - r.left) / r.width) * app.flight.duration, { force: true });
}
scrub.addEventListener("pointerdown", (e) => {
  if (!app.flight) return;
  scrub.setPointerCapture(e.pointerId);
  setScrubbing(true);
  scrubTo(e);
});
scrub.addEventListener("pointermove", (e) => app.scrubbing && scrub.hasPointerCapture(e.pointerId) && scrubTo(e));
for (const type of ["pointerup", "pointercancel"]) {
  scrub.addEventListener(type, () => app.scrubbing && setScrubbing(false));
}

function jumpEvent(direction) {
  const f = app.flight;
  const times = [...new Set(f.events.map((e) => e.time))];
  const target = direction > 0
    ? times.find((t) => t > app.time + 0.01)
    : [...times].reverse().find((t) => t < app.time - 0.01);
  seek(target ?? (direction > 0 ? f.duration : 0), { force: true });
}

document.addEventListener("keydown", (e) => {
  if (!app.flight || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.target.closest && e.target.closest("#landing")) return; // the map has its own keys
  const tag = e.target.tagName;
  const onButton = tag === "BUTTON" || tag === "INPUT";
  const step = e.shiftKey ? 10 : 1;
  const actions = {
    " ": () => !onButton && setPlaying(!app.playing),
    k: () => setPlaying(!app.playing),
    ArrowLeft: () => seek(app.time - step, { force: true }),
    ArrowRight: () => seek(app.time + step, { force: true }),
    Home: () => seek(0, { force: true }),
    End: () => seek(app.flight.duration, { force: true }),
    ",": () => jumpEvent(-1),
    ".": () => jumpEvent(1),
    1: () => setSpeed(SPEEDS[0]),
    2: () => setSpeed(SPEEDS[1]),
    3: () => setSpeed(SPEEDS[2]),
    4: () => setSpeed(SPEEDS[3]),
    r: () => { scene.resetView(); wake(); },
    c: () => nextCamera(),
    d: () => openDesign(),
    Escape: () => closeIntro(),
  };
  const action = actions[e.key];
  if (!action) return;
  if (e.key === " " && onButton) return; // let the focused button handle it
  action();
  e.preventDefault();
});

setSpeed(1);
const designs = await loadDesigns();
if (designs) {
  intro.hidden = designs.linked || seenIntro();
  flyDesign(design.current());
} else {
  intro.hidden = seenIntro();
  loadExample("flights/kestrel-ab.json");
}
