// Stability strip: where the CG and CP sit on the airframe right now, and the
// static margin from ignition to apogee with the window that counts.
//
// Two canvases per plot (a static base and a light cursor overlay) so playback
// only repaints a line and two markers. Marker motion is eased; text is set by
// the app's 10 Hz text clock, never per frame.

import { fmt, ticks } from "./format.js";

const MARGINAL = 1.0; // cal, apogee.stability.MARGINAL
const OVERSTABLE = 3.0; // cal at rail exit, apogee.stability.OVERSTABLE
const PAD = { left: 40, right: 16, top: 14, bottom: 24 };

/** Words for the verdict the file carries. */
export const VERDICTS = {
  stable: "Stable",
  marginal: "Marginal",
  unstable: "Unstable",
  overstable: "Overstable",
};

/**
 * One-line callouts for the panel, built from the file's stability block.
 * Pure, so it is tested without a browser.
 */
export function stabilityFacts(st, site) {
  const facts = [
    ["Off the rail", `${fmt(st.rail_exit, 2)} cal`, "held straight until here"],
    ["Lowest in flight", `${fmt(st.minimum.margin, 2)} cal`, `at ${fmt(st.minimum.time, 2)} s`],
    ["Burnout", `${fmt(st.burnout, 2)} cal`, "CG has moved forward"],
    ["Max q", `${fmt(st.max_q.margin, 2)} cal`, `${fmt(st.max_q.pressure / 1000, 0)} kPa at ${fmt(st.max_q.time, 2)} s`],
  ];
  const gust = st.minimum_with_aoa;
  let crosswind = null;
  if (gust && gust.alpha >= 1) {
    const wind = site && site.wind && site.wind.speed > 0 ? `the ${fmt(site.wind.speed, 0)} m/s crosswind` : "the airflow";
    crosswind = {
      margin: gust.margin,
      time: gust.time,
      alpha: gust.alpha,
      text:
        `Leaving the rail at ${fmt(gust.time, 2)} s the rocket meets ${wind} at ${fmt(gust.alpha, 1)}° ` +
        `angle of attack. Body lift pulls the CP forward and the margin dips to ${fmt(gust.margin, 2)} cal ` +
        `until it weathercocks into the relative wind.`,
      low: gust.margin < MARGINAL,
    };
  }
  return { facts, crosswind };
}

export class Stability {
  constructor(root, palette, { reducedMotion, onSeek, onScrub }) {
    this.root = root;
    this.palette = palette;
    this.reducedMotion = reducedMotion;
    this.onSeek = onSeek;
    this.onScrub = onScrub;
    this.station = root.querySelector(".stab-station");
    this.plot = root.querySelector(".stab-plot");
    this.canvas = {
      station: this.station.querySelector("canvas"),
      base: this.plot.querySelector("canvas.base"),
      over: this.plot.querySelector("canvas.over"),
    };
    this.cg = 0; this.cp = 0; this.cpAoa = 0; // shown stations [m], eased
    this.goal = { cg: 0, cp: 0, cpAoa: 0 };
    this.time = 0;
    this.dirty = this.baseDirty = this.overDirty = true;
    const ro = new ResizeObserver(() => this.resize());
    ro.observe(this.station);
    ro.observe(this.plot);
    this._bindSeek();
  }

  setFlight(flight) {
    this.flight = flight;
    this.st = flight.stability;
    this.root.hidden = !this.st;
    if (!this.st) return;
    const s = this.st;
    let lo = 0, hi = OVERSTABLE + 0.5;
    for (let i = 0; i < s.t.length; i++) {
      lo = Math.min(lo, s.margin[i], s.margin_aoa[i]);
      hi = Math.max(hi, s.margin[i], s.margin_aoa[i]);
    }
    const y = ticks(Math.floor(lo), hi, 4);
    this.yRange = [Math.min(lo, y.values[0]) - 0.15, Math.max(hi, y.values.at(-1)) + 0.25];
    this.yTicks = y.values;
    this.tEnd = s.t[s.t.length - 1];
    const now = flight.stabilityAt(0);
    this.cg = this.goal.cg = now.cg;
    this.cp = this.goal.cp = now.cp;
    this.cpAoa = this.goal.cpAoa = now.cp;
    this.resize();
  }

  setTime(time) {
    if (!this.st) return;
    this.time = time;
    const now = this.flight.stabilityAt(time);
    const d = this.st.diameter;
    this.now = now;
    this.goal = { cg: now.cg, cp: now.cp, cpAoa: now.cg + now.marginAoa * d };
    this.dirty = this.overDirty = true;
  }

  resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const size = (c, box) => {
      const r = box.getBoundingClientRect();
      c.width = Math.round(r.width * dpr);
      c.height = Math.round(r.height * dpr);
      c.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0);
      return r;
    };
    const rs = size(this.canvas.station, this.station);
    this.sw = rs.width; this.sh = rs.height;
    const rp = size(this.canvas.base, this.plot);
    size(this.canvas.over, this.plot);
    this.pw = rp.width; this.ph = rp.height;
    this.dirty = this.baseDirty = this.overDirty = true;
  }

  /** Ease the markers toward the current stations; true while still moving. */
  tick(dt) {
    if (!this.st) return false;
    const k = this.reducedMotion ? 1 : 1 - Math.exp(-dt * 12);
    let moving = false;
    for (const key of ["cg", "cp", "cpAoa"]) {
      const d = this.goal[key] - this[key];
      if (Math.abs(d) > 2e-5) { this[key] += d * k; moving = true; } else this[key] = this.goal[key];
    }
    if (moving) this.dirty = true;
    return moving;
  }

  draw() {
    if (!this.st || this.root.hidden) return;
    if (this.dirty && this.sw) { this.dirty = false; this._drawStation(); }
    if (this.baseDirty && this.pw) { this.baseDirty = false; this.overDirty = true; this._drawBase(); }
    if (this.overDirty && this.pw) { this.overDirty = false; this._drawOver(); }
  }

  // --- Station diagram: the airframe on its side, nose left ------------------

  _drawStation() {
    const ctx = this.canvas.station.getContext("2d");
    const P = this.palette.colors, o = this.flight.rocket.outline, mono = this.palette.mono;
    const w = this.sw, h = this.sh;
    ctx.clearRect(0, 0, w, h);
    const span = o.fins.length ? Math.max(...o.fins.map((f) => f.span)) : 0;
    const left = 18, right = 18;
    const scale = Math.min((w - left - right) / o.length, (h * 0.46) / (o.diameter + 2 * span));
    const x0 = left + (w - left - right - o.length * scale) / 2;
    const cy = Math.round(h * 0.44);
    const X = (x) => x0 + x * scale;
    const R = (o.diameter / 2) * scale;

    // station ruler above the airframe, metres from the nose tip
    const top = Math.max(18, cy - R - span * scale - 22);
    const tk = ticks(0, o.length, Math.max(3, Math.floor((o.length * scale) / 90)));
    ctx.strokeStyle = P.rule; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(X(0), top + 0.5); ctx.lineTo(X(o.length), top + 0.5); ctx.stroke();
    ctx.font = `400 10px ${mono}`; ctx.fillStyle = P.ink3; ctx.textAlign = "center"; ctx.textBaseline = "bottom";
    ctx.strokeStyle = P.ink3;
    for (const v of tk.values) {
      const x = Math.round(X(v)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, top + 5); ctx.stroke();
      ctx.fillText(v === 0 ? "0 m" : fmt(v, tk.step < 1 ? 1 : 0), x, top - 3);
    }

    // airframe: nose and body, fins above and below (side elevation)
    ctx.lineWidth = 1.25; ctx.lineJoin = "round";
    ctx.strokeStyle = P.ink; ctx.fillStyle = P.bg;
    for (const f of o.fins) {
      for (const side of [-1, 1]) {
        ctx.beginPath();
        ctx.moveTo(X(f.start), cy + side * R);
        ctx.lineTo(X(f.start + f.sweep), cy + side * (R + f.span * scale));
        ctx.lineTo(X(f.start + f.sweep + f.tip_chord), cy + side * (R + f.span * scale));
        ctx.lineTo(X(f.start + f.root_chord), cy + side * R);
        ctx.closePath(); ctx.fill(); ctx.stroke();
      }
    }
    ctx.beginPath();
    const profile = o.nose ? o.nose.profile : [[0, o.diameter / 2]];
    profile.forEach(([x, r], k) => (k ? ctx.lineTo(X(x), cy - r * scale) : ctx.moveTo(X(x), cy - r * scale)));
    ctx.lineTo(X(o.length), cy - R);
    ctx.lineTo(X(o.length), cy + R);
    for (let k = profile.length - 1; k >= 0; k--) ctx.lineTo(X(profile[k][0]), cy + profile[k][1] * scale);
    ctx.closePath(); ctx.fill(); ctx.stroke();
    ctx.strokeStyle = P.ink3;
    ctx.beginPath();
    for (const b of o.bodies) { ctx.moveTo(X(b.start), cy - R); ctx.lineTo(X(b.start), cy + R); }
    ctx.stroke();
    // centre line
    ctx.strokeStyle = P.grid; ctx.setLineDash([6, 3, 1, 3]);
    ctx.beginPath(); ctx.moveTo(X(0) - 8, cy + 0.5); ctx.lineTo(X(o.length) + 8, cy + 0.5); ctx.stroke();
    ctx.setLineDash([]);

    // CG travel since liftoff: a hairline from the loaded CG to where it is now
    const cg0 = this.st.cg[0];
    if (Math.abs(cg0 - this.cg) * scale > 2) {
      ctx.strokeStyle = P.ink3; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(X(cg0), cy); ctx.lineTo(X(this.cg), cy); ctx.stroke();
      ctx.beginPath(); ctx.arc(X(cg0), cy, 2, 0, 2 * Math.PI); ctx.fillStyle = P.ink3; ctx.fill();
    }

    // CP pulled forward by angle of attack: a ghost ring while it matters
    const shift = (this.cp - this.cpAoa) * scale;
    if (shift > 3) {
      ctx.globalAlpha = Math.min(1, shift / 10);
      ctx.strokeStyle = P.boost; ctx.lineWidth = 1; ctx.setLineDash([2, 2]);
      ctx.beginPath(); ctx.arc(X(this.cpAoa), cy, 5, 0, 2 * Math.PI); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(X(this.cpAoa) + 5, cy); ctx.lineTo(X(this.cp) - 5, cy); ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
    }

    const gx = X(this.cg), px = X(this.cp);
    cgMark(ctx, P, gx, cy);
    cpMark(ctx, P, px, cy);

    // dimension line below the fins: CG to CP in calibres
    const dimY = Math.min(h - 14, cy + R + span * scale + 22);
    const d = this.st.diameter;
    const cal = (this.cp - this.cg) / d;
    ctx.strokeStyle = P.ink2; ctx.fillStyle = P.ink2; ctx.lineWidth = 1;
    ctx.beginPath();
    for (const x of [gx, px]) { ctx.moveTo(Math.round(x) + 0.5, cy + 8); ctx.lineTo(Math.round(x) + 0.5, dimY + 4); }
    ctx.moveTo(gx, dimY + 0.5); ctx.lineTo(px, dimY + 0.5);
    ctx.stroke();
    for (const [x, dir] of [[gx, 1], [px, -1]]) {
      if (Math.abs(px - gx) < 12) break;
      ctx.beginPath(); ctx.moveTo(x, dimY + 0.5); ctx.lineTo(x + dir * 6, dimY - 2.5); ctx.lineTo(x + dir * 6, dimY + 3.5); ctx.closePath(); ctx.fill();
    }
    ctx.font = `500 11px ${mono}`; ctx.textBaseline = "middle";
    const label = `${fmt(cal, 2)} cal`;
    const lw = ctx.measureText(label).width;
    const mid = (gx + px) / 2;
    const room = Math.abs(px - gx) > lw + 24;
    const lx = room ? mid : Math.max(gx, px) + 10 + lw / 2;
    ctx.fillStyle = P.bg; ctx.fillRect(lx - lw / 2 - 5, dimY - 8, lw + 10, 16);
    ctx.fillStyle = cal < MARGINAL ? P.boost : P.ink; ctx.textAlign = "center";
    ctx.fillText(label, lx, dimY + 0.5);

    // marker labels above the body, nudged apart when they crowd
    ctx.font = `500 10px ${mono}`; ctx.textBaseline = "bottom";
    const ly = cy - R - 7;
    let gl = gx, pl = px;
    if (Math.abs(pl - gl) < 30) { const m = (gl + pl) / 2; gl = m - 15; pl = m + 15; }
    ctx.fillStyle = P.ink; ctx.fillText("CG", gl, ly);
    ctx.fillStyle = P.boost; ctx.fillText("CP", pl, ly);
  }

  // --- Margin against time ---------------------------------------------------

  _x(t) { return PAD.left + (t / this.tEnd) * (this.pw - PAD.left - PAD.right); }
  _y(m) {
    const [lo, hi] = this.yRange;
    return PAD.top + (1 - (m - lo) / (hi - lo)) * (this.ph - PAD.top - PAD.bottom);
  }

  _drawBase() {
    const ctx = this.canvas.base.getContext("2d");
    const P = this.palette.colors, s = this.st, mono = this.palette.mono;
    const w = this.pw, h = this.ph;
    ctx.clearRect(0, 0, w, h);
    const xL = PAD.left, xR = w - PAD.right, yT = PAD.top, yB = h - PAD.bottom;

    // bands: marginal (0-1 cal) and unstable (< 0) tinted, overstable line dashed
    const band = (a, b, color, alpha) => {
      const ya = Math.max(yT, Math.min(yB, this._y(a))), yb = Math.max(yT, Math.min(yB, this._y(b)));
      ctx.globalAlpha = alpha; ctx.fillStyle = color;
      ctx.fillRect(xL, Math.min(ya, yb), xR - xL, Math.abs(yb - ya));
      ctx.globalAlpha = 1;
    };
    band(0, MARGINAL, P.boost, 0.08);
    band(this.yRange[0], 0, P.boost, 0.16);

    // the window that counts; outside it the trace is drawn muted
    const [w0, w1] = s.window;
    ctx.fillStyle = P.grid;
    ctx.fillRect(xL, yT, this._x(w0) - xL, yB - yT);
    ctx.fillRect(this._x(w1), yT, xR - this._x(w1), yB - yT);

    // grid and y labels
    ctx.font = `400 10px ${mono}`; ctx.textBaseline = "middle"; ctx.textAlign = "right";
    ctx.lineWidth = 1;
    for (const v of this.yTicks) {
      const y = Math.round(this._y(v)) + 0.5;
      if (y < yT - 1 || y > yB + 1) continue;
      ctx.strokeStyle = v === 0 ? P.ink3 : P.grid;
      ctx.beginPath(); ctx.moveTo(xL, y); ctx.lineTo(xR, y); ctx.stroke();
      ctx.fillStyle = P.ink3; ctx.fillText(fmt(v, 0), xL - 8, y);
    }
    ctx.strokeStyle = P.ink3; ctx.setLineDash([4, 3]);
    for (const v of [MARGINAL, OVERSTABLE]) {
      const y = Math.round(this._y(v)) + 0.5;
      ctx.beginPath(); ctx.moveTo(xL, y); ctx.lineTo(xR, y); ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.textAlign = "right"; ctx.textBaseline = "bottom"; ctx.fillStyle = P.ink3;
    ctx.fillText("marginal below 1 cal", xR - 4, this._y(MARGINAL) - 3);
    ctx.fillText("overstable off the rail above 3", xR - 4, this._y(OVERSTABLE) - 3);

    // x axis
    const tk = ticks(0, this.tEnd, Math.max(3, Math.floor((xR - xL) / 80)));
    ctx.textAlign = "center"; ctx.textBaseline = "top";
    for (const v of tk.values) {
      const x = Math.round(this._x(v)) + 0.5;
      ctx.strokeStyle = P.grid; ctx.beginPath(); ctx.moveTo(x, yT); ctx.lineTo(x, yB); ctx.stroke();
      ctx.fillStyle = P.ink3; ctx.fillText(`${fmt(v, tk.step < 1 ? 1 : 0)} s`, x, yB + 7);
    }

    // event rules: rail exit, burnout, max q
    const marks = [
      ["rail exit", this.flight.events.find((e) => e.name === "Rail exit")?.time],
      ["burnout", this.flight.events.find((e) => e.name === "Burnout")?.time],
      ["max q", s.max_q.time],
    ].filter(([, t]) => t != null && t <= this.tEnd).sort((a, b) => a[1] - b[1]);
    ctx.textAlign = "left"; ctx.textBaseline = "top";
    ctx.strokeStyle = P.ink3; ctx.setLineDash([2, 3]);
    for (const [, t] of marks) {
      const x = Math.round(this._x(t)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, yT); ctx.lineTo(x, yB); ctx.stroke();
    }
    ctx.setLineDash([]);
    // margin with the angle of attack: thin, signal colour, only where it differs
    ctx.strokeStyle = P.boost; ctx.lineWidth = 1.25; ctx.globalAlpha = 0.9;
    ctx.beginPath();
    let pen = false;
    const inside = (i) => s.t[i] >= w0 - 1e-9 && s.t[i] <= w1 + 1e-9;
    for (let i = 0; i < s.t.length; i++) {
      if (!inside(i)) { pen = false; continue; }
      const off = Math.abs(s.margin_aoa[i] - s.margin[i]) > 0.005;
      const near = off || (i > 0 && Math.abs(s.margin_aoa[i - 1] - s.margin[i - 1]) > 0.005) ||
        (i + 1 < s.t.length && Math.abs(s.margin_aoa[i + 1] - s.margin[i + 1]) > 0.005);
      if (!near) { pen = false; continue; }
      const x = this._x(s.t[i]), y = this._y(s.margin_aoa[i]);
      if (pen) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      pen = true;
    }
    ctx.stroke();
    ctx.globalAlpha = 1;

    // static margin: muted outside the window, ink inside
    const trace = (from, to, color, width) => {
      ctx.strokeStyle = color; ctx.lineWidth = width;
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < s.t.length; i++) {
        if (s.t[i] < from - 1e-9 || s.t[i] > to + 1e-9) continue;
        const x = this._x(s.t[i]), y = this._y(s.margin[i]);
        if (started) ctx.lineTo(x, y); else { ctx.moveTo(x, y); started = true; }
      }
      ctx.stroke();
    };
    trace(0, w0, P.ink3, 1.25);
    trace(w1, this.tEnd, P.ink3, 1.25);
    trace(w0, w1, P.ink, 1.75);

    // lowest margin in the window
    const lo = s.minimum;
    const mx = this._x(lo.time), my = this._y(lo.margin);
    ctx.fillStyle = P.bg; ctx.strokeStyle = P.ink; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.arc(mx, my, 3.5, 0, 2 * Math.PI); ctx.fill(); ctx.stroke();
    ctx.font = `500 10px ${mono}`; ctx.fillStyle = P.ink; ctx.textAlign = "left"; ctx.textBaseline = "top";
    ctx.fillText(`min ${fmt(lo.margin, 2)}`, Math.min(mx + 7, xR - 60), my + 5);

    ctx.font = `400 10px ${mono}`; ctx.textAlign = "left"; ctx.textBaseline = "top";
    // event labels last, along the foot of the plot where the trace rarely goes
    let lastX = -Infinity;
    for (const [name, t] of marks) {
      const x = Math.round(this._x(t)) + 0.5;
      const lw = ctx.measureText(name).width;
      if (x > lastX && x + lw + 8 < xR) {
        ctx.fillStyle = P.bg; ctx.fillRect(x + 1, yB - 15, lw + 6, 13);
        ctx.fillStyle = P.ink2; ctx.fillText(name, x + 4, yB - 14);
        lastX = x + lw + 6;
      }
    }
  }

  _drawOver() {
    const ctx = this.canvas.over.getContext("2d");
    const P = this.palette.colors;
    const w = this.pw, h = this.ph;
    ctx.clearRect(0, 0, w, h);
    if (!this.now) return;
    const t = Math.min(this.time, this.tEnd);
    const x = Math.round(this._x(t)) + 0.5;
    ctx.globalAlpha = this.now.tracked ? 1 : 0.4;
    ctx.strokeStyle = P.boost; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x, PAD.top); ctx.lineTo(x, h - PAD.bottom); ctx.stroke();
    const y = this._y(this.now.margin);
    ctx.fillStyle = P.bg; ctx.strokeStyle = P.boost; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(x, y, 4, 0, 2 * Math.PI); ctx.fill(); ctx.stroke();
    ctx.globalAlpha = 1;
  }

  // --- Seeking from the plot -------------------------------------------------

  _bindSeek() {
    const plot = this.plot;
    let active = false;
    const to = (e) => {
      const r = plot.getBoundingClientRect();
      const frac = (e.clientX - r.left - PAD.left) / (r.width - PAD.left - PAD.right);
      this.onSeek(Math.max(0, Math.min(1, frac)) * this.tEnd);
    };
    plot.addEventListener("pointerdown", (e) => {
      if (!this.st) return;
      active = true;
      plot.setPointerCapture(e.pointerId);
      this.onScrub(true);
      to(e);
    });
    plot.addEventListener("pointermove", (e) => active && to(e));
    for (const type of ["pointerup", "pointercancel"]) {
      plot.addEventListener(type, () => { if (active) { active = false; this.onScrub(false); } });
    }
  }
}

function cgMark(ctx, P, x, y) {
  const r = 5.5;
  ctx.fillStyle = P.bg; ctx.strokeStyle = P.ink; ctx.lineWidth = 1.25;
  ctx.beginPath(); ctx.arc(x, y, r, 0, 2 * Math.PI); ctx.fill(); ctx.stroke();
  ctx.fillStyle = P.ink;
  for (const a of [0, Math.PI]) {
    ctx.beginPath(); ctx.moveTo(x, y); ctx.arc(x, y, r, a - Math.PI / 2, a); ctx.closePath(); ctx.fill();
  }
}

function cpMark(ctx, P, x, y) {
  ctx.fillStyle = P.bg; ctx.strokeStyle = P.boost; ctx.lineWidth = 1.5;
  ctx.beginPath(); ctx.arc(x, y, 5.5, 0, 2 * Math.PI); ctx.fill(); ctx.stroke();
  ctx.fillStyle = P.boost;
  ctx.beginPath(); ctx.arc(x, y, 1.8, 0, 2 * Math.PI); ctx.fill();
}
