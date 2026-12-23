// Design panel: re-fly the rocket from a grid of precomputed flights (apogee explore).
//
// The pure helpers (parseDesigns, describeRun, reachOf, curvePath, selection*)
// are tested in tests/viewer/design.test.mjs; DesignPanel wires them to the page.

import { fmt } from "./format.js";

export const DESIGNS_FORMAT = "apogee-designs";
export const DESIGNS_VERSION = 1;
/** Within this many metres of the target the flight computer "made it". */
export const ON_TARGET = 15;

export class DesignFileError extends Error {}

const keyOf = (motor, wind, target) => `${motor}|${Number(wind)}|${target == null ? "off" : Number(target)}`;

/** Validate a designs.json document and index its runs. */
export function parseDesigns(doc) {
  if (!doc || doc.format !== DESIGNS_FORMAT) {
    throw new DesignFileError("This is not an Apogee design-space file. Make one with:  apogee explore --out designs");
  }
  if (doc.version > DESIGNS_VERSION) {
    throw new DesignFileError(
      `This design-space file is version ${doc.version}; this viewer reads up to ${DESIGNS_VERSION}. Reload the page or update Apogee.`
    );
  }
  for (const field of ["motors", "winds", "targets", "runs"]) {
    if (!Array.isArray(doc[field]) || !doc[field].length) {
      throw new DesignFileError(`The design-space file has no ${field}.`);
    }
  }
  const runs = new Map();
  for (const r of doc.runs) runs.set(keyOf(r.motor, r.wind, r.target), r);
  const motors = new Map(doc.motors.map((m) => [m.key, m]));
  const d = doc.default || {};
  const fallback = { motor: doc.motors[0].key, wind: doc.winds[0], target: null };
  const start = runs.has(keyOf(d.motor, d.wind, d.target)) ? { motor: d.motor, wind: d.wind, target: d.target ?? null } : fallback;
  return {
    rocket: doc.rocket,
    airbrakes: !!doc.airbrakes,
    site: doc.site || {},
    winds: doc.winds.map(Number),
    targets: doc.targets.map((t) => (t == null ? null : Number(t))),
    motors: doc.motors,
    motorsByKey: motors,
    start,
    run(sel) {
      return runs.get(keyOf(sel.motor, sel.wind, sel.target)) || null;
    },
    /** Every run of one motor in one wind, passive first. */
    cell(motor, wind) {
      return this.targets.map((t) => runs.get(keyOf(motor, wind, t))).filter(Boolean);
    },
  };
}

/**
 * The apogee window the airbrakes can reach for a motor in a wind: from the
 * lowest apogee any target in the grid produced (panels held open longest)
 * up to the passive apogee.
 */
export function reachOf(space, motor, wind) {
  const cell = space.cell(motor, wind);
  const passive = cell.find((r) => r.target == null);
  if (!passive) return null;
  const braked = cell.filter((r) => r.target != null);
  const floor = braked.length ? Math.min(...braked.map((r) => r.apogee)) : passive.apogee;
  return { passive: passive.apogee, floor, runs: cell };
}

/**
 * One plain sentence on how the selected flight went, and a one-word verdict
 * ("on-target", "short", "over", "passive") for styling.
 */
export function describeRun(run, motor, space) {
  const name = motor ? motor.name : run.motor;
  const wind = run.wind > 0 ? `in a ${fmt(run.wind, 0)} m/s wind` : "in calm air";
  const apogee = `${fmt(run.apogee, 0)} m`;
  if (run.target == null) {
    const brakes = space && space.airbrakes ? " The airbrakes stay stowed." : "";
    return {
      word: "passive",
      text: `${name} ${wind} climbs to ${apogee} at Mach ${fmt(run.max_mach, 2)}.${brakes}`,
    };
  }
  const target = `${fmt(run.target, 0)} m`;
  const miss = run.miss ?? run.apogee - run.target;
  if (Math.abs(miss) <= ON_TARGET) {
    const over = run.passive_apogee - run.target;
    return {
      word: "on-target",
      text:
        `The flight computer stops ${name} ${fmt(Math.abs(miss), 1)} m ${miss >= 0 ? "above" : "below"} the ${target} target ${wind}; ` +
        `flown passively it would overshoot by ${fmt(over, 0)} m.`,
    };
  }
  if (run.passive_apogee < run.target) {
    return {
      word: "short",
      text:
        `${name} only reaches ${fmt(run.passive_apogee, 0)} m ${wind}, ${fmt(run.target - run.passive_apogee, 0)} m short of ${target}. ` +
        "Airbrakes can only take height away; pick a bigger motor.",
    };
  }
  return {
    word: "over",
    text:
      `Out of reach: even with the panels open as long as they can be, ${name} tops out at ${apogee}, ` +
      `${fmt(miss, 0)} m over ${target}. Pick a smaller motor or a higher target.`,
  };
}

/** SVG path for a thrust curve scaled into a w×h box, sharing `peak` and `span` across motors. */
export function curvePath(curve, w, h, { peak, span } = {}) {
  if (!curve || curve.length < 2) return "";
  const tMax = span || curve[curve.length - 1][0];
  const fMax = peak || Math.max(...curve.map((p) => p[1]));
  const pts = curve.map(([t, f]) => `${((t / tMax) * w).toFixed(1)},${(h - (f / fMax) * h).toFixed(1)}`);
  return `M0,${h} L${pts.join(" L")} L${((curve[curve.length - 1][0] / tMax) * w).toFixed(1)},${h}`;
}

/** Read ?motor=&wind=&target= from a query string into a selection, if it names a run. */
export function selectionFromQuery(search, space) {
  const q = new URLSearchParams(search);
  if (!q.has("motor")) return null;
  const t = q.get("target");
  const sel = {
    motor: q.get("motor"),
    wind: Number(q.get("wind") ?? space.start.wind),
    target: t == null || t === "off" ? null : Number(t),
  };
  return space.run(sel) ? sel : null;
}

/** The query string for a selection (keeps other parameters). */
export function selectionToQuery(sel, search = "") {
  const q = new URLSearchParams(search);
  q.set("motor", sel.motor);
  q.set("wind", String(sel.wind));
  q.set("target", sel.target == null ? "off" : String(sel.target));
  return `?${q}`;
}

// --- Panel ---------------------------------------------------------------------

const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

/**
 * The design strip under the masthead plus the "every motor in this wind"
 * reach chart. Calls `onFly(run, url)` whenever the selection changes.
 */
export class DesignPanel {
  constructor(root, chart, { onFly, base }) {
    this.root = root;
    this.chart = chart;
    this.onFly = onFly;
    this.base = base;
    this.space = null;
    this.sel = null;
    this.cache = new Map();
  }

  setSpace(space, sel) {
    this.space = space;
    this.sel = sel || { ...space.start };
    this.render();
    this.root.hidden = false;
    this.chart.hidden = false;
    const toggle = this.root.querySelector(".d-toggle");
    toggle.addEventListener("click", () => this.expand(!this.root.classList.contains("open")));
    this.revealChosen();
  }

  /** Open or close the strip (it folds to one line on phones). */
  expand(open) {
    this.root.classList.toggle("open", open);
    this.root.querySelector(".d-toggle").setAttribute("aria-expanded", String(open));
    if (open) this.revealChosen();
  }

  /** Scroll the chosen motor into view inside its row (phones scroll the row sideways). */
  revealChosen() {
    const list = this.root.querySelector("[data-part=motors]");
    const b = list.querySelector('[aria-checked="true"]');
    if (b && list.scrollWidth > list.clientWidth) {
      list.scrollLeft = Math.max(0, b.offsetLeft - list.offsetLeft - 16);
    }
  }

  url(run) {
    return new URL(run.file, this.base).href;
  }

  /** Fetch a run's playback file (cached, so flicking between settings is instant). */
  async fetchRun(run) {
    const url = this.url(run);
    if (!this.cache.has(url)) {
      const p = fetch(url).then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      });
      p.catch(() => this.cache.delete(url));
      this.cache.set(url, p);
      if (this.cache.size > 24) this.cache.delete(this.cache.keys().next().value);
    }
    return this.cache.get(url);
  }

  prefetch(sel) {
    const run = this.space && this.space.run(sel);
    if (run) this.fetchRun(run).catch(() => {});
  }

  select(change) {
    const next = { ...this.sel, ...change };
    if (!this.space.run(next)) return;
    this.sel = next;
    this.render();
    this.onFly(this.space.run(next));
  }

  current() {
    return this.space ? this.space.run(this.sel) : null;
  }

  render() {
    const s = this.space, sel = this.sel;
    const run = s.run(sel);
    const motor = s.motorsByKey.get(sel.motor);
    const peak = Math.max(...s.motors.map((m) => m.peak_thrust));
    const span = Math.max(...s.motors.map((m) => m.curve[m.curve.length - 1][0]));

    const motors = this.root.querySelector("[data-part=motors]");
    motors.innerHTML = s.motors
      .map((m) => {
        const r = s.run({ ...sel, motor: m.key });
        const apogee = r ? `${fmt(r.apogee, 0)} m` : "";
        return `<button type="button" role="radio" data-motor="${esc(m.key)}" title="${esc(m.name)}: ${fmt(m.impulse, 0)} N·s over ${fmt(m.burn_time, 1)} s" aria-checked="${m.key === sel.motor}"
          tabindex="${m.key === sel.motor ? 0 : -1}"
          aria-label="${esc(m.name)}, ${fmt(m.impulse, 0)} newton-seconds, ${fmt(m.burn_time, 1)} second burn${apogee ? `, reaches ${apogee} with this setting` : ""}">
          <svg class="curve" viewBox="0 0 64 22" preserveAspectRatio="none" aria-hidden="true"><path d="${curvePath(m.curve, 64, 22, { peak, span })}"/></svg>
          <span class="m-name">${esc(m.name.replace(/^\S+\s/, ""))}</span>
          <span class="m-maker">${esc(m.maker)}</span>
        </button>`;
      })
      .join("");

    const winds = this.root.querySelector("[data-part=winds]");
    winds.innerHTML = s.winds
      .map(
        (w) => `<button type="button" role="radio" data-wind="${w}" aria-checked="${w === sel.wind}" tabindex="${w === sel.wind ? 0 : -1}"
          aria-label="${w > 0 ? `${fmt(w, 0)} metres per second` : "calm"}">${w > 0 ? fmt(w, 0) : "Calm"}</button>`
      )
      .join("");
    const from = s.site.wind_from ?? 270;
    this.root.querySelector("[data-part=wind-from]").textContent = sel.wind > 0 ? `m/s from ${compassName(from)}` : "";

    const targets = this.root.querySelector("[data-part=targets]");
    targets.innerHTML = s.targets
      .map((t) => {
        const r = s.run({ ...sel, target: t });
        const word = r ? describeRun(r, motor, s).word : "";
        const mark = word === "over" || word === "short" ? `<span class="t-mark" aria-hidden="true"></span>` : "";
        const label = t == null ? "Off" : fmt(t, 0);
        const aria = t == null ? "airbrakes off" : `target ${fmt(t, 0)} metres${word === "on-target" ? "" : word ? ", out of reach" : ""}`;
        return `<button type="button" role="radio" data-target="${t ?? "off"}" aria-checked="${t === sel.target}" tabindex="${t === sel.target ? 0 : -1}" aria-label="${aria}">${label}${mark}</button>`;
      })
      .join("");
    this.root.querySelector("[data-part=target-group]").hidden = !s.airbrakes;

    const choice = [motor.name.replace(/^\S+\s/, ""), sel.wind > 0 ? `${fmt(sel.wind, 0)} m/s` : "calm"];
    if (s.airbrakes) choice.push(sel.target == null ? "brakes off" : `→ ${fmt(sel.target, 0)} m`);
    this.root.querySelector("[data-part=choice]").textContent = choice.join(" · ");

    const { word, text } = describeRun(run, motor, s);
    const v = this.root.querySelector("[data-part=verdict]");
    v.dataset.word = word;
    v.textContent = text;
    const warn = (run.checks || []).filter((c) => c[1] !== "ok");
    const w = this.root.querySelector("[data-part=checks]");
    w.hidden = !warn.length;
    w.innerHTML = warn.map((c) => `<li data-level="${c[1]}"><strong>${esc(c[0])}</strong> ${esc(c[2])}</li>`).join("");

    this.wire(motors, "motor", (b) => b.dataset.motor);
    this.wire(winds, "wind", (b) => Number(b.dataset.wind));
    this.wire(targets, "target", (b) => (b.dataset.target === "off" ? null : Number(b.dataset.target)));
    this.renderChart();
  }

  /** Radio-group behaviour: click, arrow keys move and select, hover prefetches. */
  wire(group, field, value) {
    const buttons = [...group.querySelectorAll("button")];
    buttons.forEach((b, i) => {
      b.addEventListener("click", () => this.select({ [field]: value(b) }));
      b.addEventListener("pointerenter", () => this.prefetch({ ...this.sel, [field]: value(b) }));
      b.addEventListener("keydown", (e) => {
        const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
        if (!step) return;
        e.preventDefault();
        e.stopPropagation();
        const next = buttons[(i + step + buttons.length) % buttons.length];
        this.select({ [field]: value(next) });
        group.querySelector(`[aria-checked="true"]`)?.focus();
      });
    });
  }

  /** Lay out the reach chart once per grid: one row per motor on a fixed axis. */
  buildChart() {
    const s = this.space;
    const top = Math.max(...s.motors.flatMap((m) => s.winds.map((w) => reachOf(s, m.key, w).passive)), ...s.targets.filter((t) => t != null));
    const step = top > 4000 ? 1000 : 500;
    this.chartMax = Math.ceil((top * 1.04) / step) * step;
    const pct = (x) => `${((x / this.chartMax) * 100).toFixed(2)}%`;
    const ticks = [];
    for (let v = 0; v <= this.chartMax + 1e-6; v += step) ticks.push(v);
    const body = this.chart.querySelector("[data-part=rows]");
    body.innerHTML =
      `<div class="r-axis" aria-hidden="true"><span class="r-name"></span><span class="r-track">${ticks
        .map((v) => `<span style="left:${pct(v)}">${v ? fmt(v / 1000, v % 1000 ? 1 : 0) : "0"}</span>`)
        .join("")}</span><span class="r-val">km</span></div>` +
      s.motors
        .map(
          (m) => `<button type="button" class="r-row" data-motor="${esc(m.key)}" aria-pressed="false">
            <span class="r-name"><span class="m-class">${esc(m.class)}</span><span class="r-maker">${esc(m.maker)} </span>${esc(m.name.replace(/^\S+\s/, ""))}</span>
            <span class="r-track">
              ${ticks.map((v) => `<i style="left:${pct(v)}"></i>`).join("")}
              <span class="r-bar"></span>${s.airbrakes ? `<span class="r-reach"></span>` : ""}
              <span class="r-target"></span>
              <span class="r-dot"></span>
            </span>
            <span class="r-val"></span>
          </button>`
        )
        .join("");
    for (const b of body.querySelectorAll(".r-row")) {
      b.addEventListener("click", () => this.select({ motor: b.dataset.motor }));
      b.addEventListener("pointerenter", () => this.prefetch({ ...this.sel, motor: b.dataset.motor }));
    }
    this.chartBuiltFor = s;
  }

  /** Every motor in the selected wind: passive apogee, the airbrake reach and the target (moved in place, so it eases). */
  renderChart() {
    const s = this.space, sel = this.sel;
    if (this.chartBuiltFor !== s) this.buildChart();
    const frac = (x) => Math.max(0, Math.min(1, x / this.chartMax));
    const body = this.chart.querySelector("[data-part=rows]");
    body.dataset.target = sel.target == null ? "off" : "on";
    for (const row of body.querySelectorAll(".r-row")) {
      const m = s.motorsByKey.get(row.dataset.motor);
      const reach = reachOf(s, m.key, sel.wind);
      const run = s.run({ ...sel, motor: m.key });
      const d = describeRun(run, m, s);
      row.setAttribute("aria-pressed", String(m.key === sel.motor));
      row.setAttribute(
        "aria-label",
        `${m.name}: ${fmt(reach.passive, 0)} metres passive` +
          (s.airbrakes ? `, airbrakes reach down to ${fmt(reach.floor, 0)} metres` : "") +
          `. ${d.text}`
      );
      row.querySelector(".r-bar").style.transform = `scaleX(${frac(reach.passive).toFixed(4)})`;
      const win = row.querySelector(".r-reach");
      if (win) {
        win.style.left = `${(frac(reach.floor) * 100).toFixed(2)}%`;
        win.style.width = `${((frac(reach.passive) - frac(reach.floor)) * 100).toFixed(2)}%`;
      }
      row.querySelector(".r-target").style.left = `${(frac(sel.target ?? 0) * 100).toFixed(2)}%`;
      const dot = row.querySelector(".r-dot");
      dot.style.left = `${(frac(run.apogee) * 100).toFixed(2)}%`;
      dot.dataset.word = d.word;
      row.querySelector(".r-val").innerHTML = `${fmt(run.apogee, 0)}<span class="unit">m</span>`;
    }
    const wind = sel.wind > 0 ? `a ${fmt(sel.wind, 0)} m/s wind` : "calm air";
    this.chart.querySelector("[data-part=caption]").textContent =
      `Every motor that fits ${s.rocket}, flown in ${wind}. The bar is the passive apogee` +
      (s.airbrakes
        ? "; the hatched end is the height the airbrakes can take away (down to the lowest apogee any target in the grid produced); the dot is where each motor tops out" +
          (sel.target == null ? " with the airbrakes off." : ` aiming for ${fmt(sel.target, 0)} m, the dashed line.`)
        : ".") +
      " Select a motor to fly it.";
  }
}

const COMPASS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"];
function compassName(deg) {
  return COMPASS[Math.round((((deg % 360) + 360) % 360) / 45) % 8];
}
