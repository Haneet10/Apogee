// Range map: where a Monte Carlo batch of flights comes down (written by
// `apogee dispersion --map landing.json --replays landing/`).
//
// Drawn like a range officer's plot: a survey grid in metres from the pad, the
// recovery field, the 1/2/3σ ellipses over a shaded landing-probability field,
// every landing as a dot, a north arrow and a scale bar. Hover, focus or select
// a landing to see its path over the ground and the walk to it from the pad,
// then replay that flight in 3D.
//
// Two canvases (a static base and a light overlay) so hovering repaints one
// path, not the whole plot. The overlay fades in over 180 ms; nothing blinks.

import { fmt, niceStep } from "./format.js";

export const MAP_FORMAT = "apogee-dispersion";
export const MAP_VERSIONS = [1, 2];

export class LandingFileError extends Error {}

const HOW_TO = "Make one with:  apogee dispersion my_rocket.yaml --map landing.json --replays landing";
const POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];

/** Compass point (16-wind) for a bearing in degrees. */
export function compass16(bearing) {
  return POINTS[Math.round((((bearing % 360) + 360) % 360) / 22.5) % 16];
}

/** Bearing from the pad [degrees clockwise from north]. */
export function bearingOf(east, north) {
  return ((Math.atan2(east, north) * 180) / Math.PI + 360) % 360;
}

/** "2.9 km" or "640 m". */
export function distanceText(m) {
  return m >= 1000 ? `${fmt(m / 1000, m >= 10000 ? 0 : 1)} km` : `${fmt(m, 0)} m`;
}

/** Ray-casting point-in-polygon test on [[east, north], ...]. */
export function insidePolygon(east, north, polygon) {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const [xi, yi] = polygon[i], [xj, yj] = polygon[j];
    if (yi > north !== yj > north && east < ((xj - xi) * (north - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** Points around an ellipse from the file (bearing of the long axis, clockwise from north). */
export function ellipseOutline(e, points = 96) {
  const th = (e.bearing * Math.PI) / 180;
  const major = [Math.sin(th), Math.cos(th)], minor = [-major[1], major[0]];
  const out = [];
  for (let k = 0; k < points; k++) {
    const a = (2 * Math.PI * k) / points;
    const u = e.semi_major * Math.cos(a), v = e.semi_minor * Math.sin(a);
    out.push([e.east + u * major[0] + v * minor[0], e.north + u * major[1] + v * minor[1]]);
  }
  return out;
}

/**
 * Check and normalise a landing-map document. Pure, so it is tested without a browser.
 * Runs gain `distance`, `bearing`, `inside` (null without a field) and `track` ([] in version 1).
 */
export function parseLandingMap(doc) {
  if (!doc || typeof doc !== "object") throw new LandingFileError(`This is not a landing map. ${HOW_TO}`);
  if (doc.format !== MAP_FORMAT) {
    throw new LandingFileError(`This file is not an Apogee landing map (format "${doc.format}"). ${HOW_TO}`);
  }
  if (!MAP_VERSIONS.includes(doc.version)) {
    throw new LandingFileError(
      `This landing map is version ${doc.version}; this viewer reads versions ${MAP_VERSIONS.join(" and ")}. ` +
        "Update the viewer or make the map again with this version of Apogee."
    );
  }
  for (const key of ["runs", "ellipses", "grid", "nominal"]) {
    if (!doc[key]) throw new LandingFileError(`The landing map has no "${key}". ${HOW_TO}`);
  }
  if (doc.runs.length < 3) throw new LandingFileError("The landing map holds fewer than 3 landings; fly more runs.");
  const boundary = doc.field ? doc.field.boundary : null;
  const runs = doc.runs.map((r) => ({
    ...r,
    track: r.track || [],
    distance: Math.hypot(r.east, r.north),
    bearing: bearingOf(r.east, r.north),
    inside: boundary ? insidePolygon(r.east, r.north, boundary) : null,
  }));
  const nominal = {
    ...doc.nominal,
    run: 0,
    track: doc.nominal.track || [],
    distance: Math.hypot(doc.nominal.east, doc.nominal.north),
    bearing: bearingOf(doc.nominal.east, doc.nominal.north),
  };
  const byDistance = [...runs].sort((a, b) => b.distance - a.distance);
  return {
    doc,
    rocket: doc.rocket,
    site: doc.site,
    stats: doc.stats,
    ellipses: doc.ellipses,
    grid: doc.grid,
    field: doc.field,
    notLanded: doc.not_landed || 0,
    runs,
    nominal,
    byDistance,
    replayable: runs.some((r) => r.replay),
  };
}

/**
 * Surface winds the batch was flown in, binned like a wind rose: 16 sectors by
 * the direction the wind blows FROM, each split into speed bands.
 */
export function windRose(runs, bands = [3, 5, 7]) {
  const sectors = Array.from({ length: 16 }, (_, k) => ({ from: k * 22.5, counts: Array(bands.length + 1).fill(0), total: 0 }));
  for (const r of runs) {
    if (!Number.isFinite(r.wind_direction) || !Number.isFinite(r.wind_speed)) continue;
    const k = Math.round((((r.wind_direction % 360) + 360) % 360) / 22.5) % 16;
    let b = bands.findIndex((v) => r.wind_speed < v);
    if (b < 0) b = bands.length;
    sectors[k].counts[b]++;
    sectors[k].total++;
  }
  return { sectors, bands, n: runs.length, max: Math.max(...sectors.map((s) => s.total)) };
}

/** East/north box holding the pad, every landing and path, the 3σ ellipse and the field. */
export function mapBounds(map) {
  let minE = 0, maxE = 0, minN = 0, maxN = 0;
  const add = (e, n) => {
    if (!Number.isFinite(e) || !Number.isFinite(n)) return;
    minE = Math.min(minE, e); maxE = Math.max(maxE, e);
    minN = Math.min(minN, n); maxN = Math.max(maxN, n);
  };
  for (const r of [...map.runs, map.nominal]) {
    add(r.east, r.north);
    for (const p of r.track) add(p[0], p[1]);
  }
  const outer = map.ellipses[map.ellipses.length - 1];
  if (outer) for (const p of ellipseOutline(outer, 48)) add(p[0], p[1]);
  if (map.field) for (const p of map.field.boundary) add(p[0], p[1]);
  return { minE, maxE, minN, maxN };
}

/**
 * Equal-scale view of `b` in a `width` × `height` box, inside a margin `pad`
 * (pixels, or {left, right, top, bottom}): screen x = cx + east·scale, y = cy − north·scale.
 */
export function fitView(b, width, height, pad = 32) {
  const p = typeof pad === "number" ? { left: pad, right: pad, top: pad, bottom: pad } : pad;
  const w = Math.max(1, b.maxE - b.minE), h = Math.max(1, b.maxN - b.minN);
  const iw = Math.max(1, width - p.left - p.right), ih = Math.max(1, height - p.top - p.bottom);
  const scale = Math.min(iw / w, ih / h);
  return {
    scale,
    cx: p.left + iw / 2 - ((b.minE + b.maxE) / 2) * scale,
    cy: p.top + ih / 2 + ((b.minN + b.maxN) / 2) * scale,
  };
}

/** The landing nearest screen point (x, y) within `radius` px, or null. */
export function nearestRun(runs, view, x, y, radius = 16) {
  let best = null, bestD = radius * radius;
  for (const r of runs) {
    const dx = view.cx + r.east * view.scale - x, dy = view.cy - r.north * view.scale - y;
    const d = dx * dx + dy * dy;
    if (d <= bestD) { bestD = d; best = r; }
  }
  return best;
}

/** One line describing a landing, for captions and screen readers. */
export function describeRun(r) {
  const where = `${distanceText(r.distance)} ${compass16(r.bearing)} of the pad`;
  const field = r.inside == null ? "" : r.inside ? ", inside the field" : ", outside the field";
  return `Run ${r.run}: apogee ${fmt(r.apogee, 0)} m, lands ${where}${field}`;
}

/** Headline facts for the side panel: [label, value, note]. */
export function landingFacts(map) {
  const s = map.stats, two = map.ellipses.find((e) => e.sigma === 2) || map.ellipses[0];
  const facts = [
    ["95 % land within", distanceText(s.landing_distance.p95), "of the pad"],
    [
      `Ellipse, <span class="nocase">${two.sigma}σ</span>`,
      `${distanceText(2 * two.semi_major)} × ${distanceText(2 * two.semi_minor)}`,
      `holds ${fmt(100 * two.held, 0)} % of the landings (${fmt(100 * two.probability, 1)} % expected)`,
    ],
    ["Apogee", `${fmt(s.apogee.p5, 0)}–${fmt(s.apogee.p95, 0)} m`, "5th to 95th percentile"],
  ];
  if (map.notLanded) facts.push(["Not landed", fmt(map.notLanded, 0), "flights still airborne at the time limit"]);
  let verdict = null;
  const f = map.field;
  if (f) {
    const pct = fmt(100 * f.inside_fraction, f.inside_fraction > 0.995 && f.inside_fraction < 1 ? 1 : 0);
    const margin = f.distance_95 >= 0
      ? `95 % of landings stay ${distanceText(f.distance_95)} inside the boundary`
      : `the 95th percentile lands ${distanceText(-f.distance_95)} beyond the boundary`;
    verdict = {
      word: f.inside_fraction >= 0.95 && f.fits_3_sigma ? "fits" : f.inside_fraction >= 0.95 ? "tight" : "spills",
      label: `${pct} % in field`,
      text: `${f.name}: ${pct} % of landings come down inside; ${margin}. The 3σ ellipse ${f.fits_3_sigma ? "fits inside it" : "crosses the boundary"}.`,
    };
  }
  return { facts, verdict };
}

// --- Drawing ----------------------------------------------------------------------

export class RangeMap {
  constructor(root, palette, { reducedMotion, onReplay, onSelect }) {
    this.root = root;
    this.palette = palette;
    this.reducedMotion = reducedMotion;
    this.onReplay = onReplay;
    this.onSelect = onSelect;
    this.plot = root.querySelector(".range-plot");
    this.base = this.plot.querySelector("canvas.base");
    this.over = this.plot.querySelector("canvas.over");
    this.roseBox = root.querySelector(".rose");
    this.rose = this.roseBox.querySelector("canvas");
    this.map = null;
    this.hover = null; // run under the pointer or focused in the list
    this.selected = null; // run picked by click, Enter or the list
    this.shown = null; // run whose path the overlay draws
    this.alpha = 0; // overlay opacity, eased
    this.baseDirty = this.overDirty = this.roseDirty = true;
    const ro = new ResizeObserver(() => this.resize());
    ro.observe(this.plot);
    ro.observe(this.roseBox);
    this._bind();
  }

  setMap(map) {
    this.map = map;
    this.hover = null;
    this.selected = null;
    this.shown = null;
    this.alpha = 0;
    this.bounds = mapBounds(map);
    this.resize();
  }

  /** The run the panel describes: the one pointed at, else the selected one. */
  get focus() {
    return this.hover || this.selected;
  }

  setHover(run) {
    if (run === this.hover) return;
    this.hover = run;
    this._focusChanged();
  }

  select(run) {
    this.selected = run;
    this._focusChanged();
  }

  _focusChanged() {
    const f = this.focus;
    if (f !== this.shown) {
      this.shown = f;
      this.alpha = this.reducedMotion ? 1 : 0;
    }
    this.overDirty = true;
    this.onSelect?.(f);
  }

  resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const size = (c, box) => {
      const r = box.getBoundingClientRect();
      c.width = Math.max(1, Math.round(r.width * dpr));
      c.height = Math.max(1, Math.round(r.height * dpr));
      c.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0);
      return r;
    };
    const r = size(this.base, this.plot);
    size(this.over, this.plot);
    this.w = r.width; this.h = r.height;
    const rr = size(this.rose, this.roseBox);
    this.rw = rr.width; this.rh = rr.height;
    // on wide screens the wind rose sits in the top-left corner of the plot: keep the map clear of it
    const pad = this.w < 640
      ? { left: 18, right: 18, top: 132, bottom: 40 }
      : { left: 196, right: 60, top: 40, bottom: 44 };
    if (this.map) this.view = fitView(this.bounds, this.w, this.h, pad);
    this.baseDirty = this.overDirty = this.roseDirty = true;
  }

  /** Ease the overlay in; true while still fading. */
  tick(dt) {
    if (!this.shown || this.alpha >= 1) return false;
    this.alpha = Math.min(1, this.alpha + dt / 0.18);
    this.overDirty = true;
    return this.alpha < 1;
  }

  draw() {
    if (!this.map || !this.w) return;
    if (this.baseDirty) { this.baseDirty = false; this.overDirty = true; this._drawBase(); }
    if (this.overDirty) { this.overDirty = false; this._drawOver(); }
    if (this.roseDirty && this.rw) { this.roseDirty = false; this._drawRose(); }
  }

  _x(e) { return this.view.cx + e * this.view.scale; }
  _y(n) { return this.view.cy - n * this.view.scale; }

  _path(ctx, pts, close) {
    ctx.beginPath();
    pts.forEach(([e, n], i) => (i ? ctx.lineTo(this._x(e), this._y(n)) : ctx.moveTo(this._x(e), this._y(n))));
    if (close) ctx.closePath();
  }

  _drawBase() {
    const ctx = this.base.getContext("2d");
    const P = this.palette.colors, mono = this.palette.mono, m = this.map, W = this.w, H = this.h;
    ctx.clearRect(0, 0, W, H);

    // survey grid, labelled in km from the pad
    const step = niceStep(110 / this.view.scale);
    const e0 = Math.ceil((0 - this.view.cx) / this.view.scale / step) * step;
    const n0 = Math.ceil((this.view.cy - H) / this.view.scale / step) * step;
    ctx.lineWidth = 1;
    ctx.font = `400 10px ${mono}`;
    ctx.fillStyle = P.ink3;
    for (let e = e0; this._x(e) <= W; e += step) {
      const x = Math.round(this._x(e)) + 0.5;
      ctx.strokeStyle = Math.abs(e) < step / 2 ? P.rule : P.grid;
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
      if (Math.abs(e) > step / 2 && x > 40 && x < W - 200) {
        ctx.textAlign = "center"; ctx.textBaseline = "bottom";
        ctx.fillText(gridLabel(e, "E", "W"), x, H - 6);
      }
    }
    for (let n = n0; this._y(n) >= 0; n += step) {
      const y = Math.round(this._y(n)) + 0.5;
      ctx.strokeStyle = Math.abs(n) < step / 2 ? P.rule : P.grid;
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
      const underRose = y < (W < 640 ? 136 : 200);
      if (Math.abs(n) > step / 2 && y > 18 && y < H - 30 && !underRose) {
        ctx.textAlign = "left"; ctx.textBaseline = "bottom";
        ctx.fillText(gridLabel(n, "N", "S"), 6, y - 3);
      }
    }

    // landing-probability field, smoothed by drawing the grid small and scaling it up
    const g = m.grid;
    if (g && g.rows && g.cols) {
      if (!this._density || this._densityFor !== g || this._densityColor !== P.drogue) {
        this._density = densityImage(g, P.drogue);
        this._densityFor = g;
        this._densityColor = P.drogue;
      }
      ctx.save();
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = "high";
      const x = this._x(g.east0), y = this._y(g.north0 + g.rows * g.cell);
      ctx.drawImage(this._density, x, y, g.cols * g.cell * this.view.scale, g.rows * g.cell * this.view.scale);
      ctx.restore();
    }

    // recovery field
    if (m.field) {
      const pts = m.field.boundary;
      ctx.save();
      this._path(ctx, pts, true);
      ctx.fillStyle = withAlpha(P.main, 0.07);
      ctx.fill();
      ctx.clip();
      // light hatching inside the field, the drafting convention for an area
      ctx.strokeStyle = withAlpha(P.main, 0.16);
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (let k = -H; k < W; k += 14) { ctx.moveTo(k, H); ctx.lineTo(k + H, 0); }
      ctx.stroke();
      ctx.restore();
      ctx.strokeStyle = P.main; ctx.lineWidth = 1.5; ctx.lineJoin = "round";
      this._path(ctx, pts, true);
      ctx.stroke();
      // name it at the corner furthest up and to the left
      const top = pts.reduce((a, p) => (this._y(p[1]) - this._x(p[0]) * 0.3 < this._y(a[1]) - this._x(a[0]) * 0.3 ? p : a));
      ctx.font = `500 10.5px ${mono}`; ctx.fillStyle = P.main; ctx.textAlign = "left"; ctx.textBaseline = "bottom";
      const label = `${m.field.name.toUpperCase()}  ${fmt(m.field.area / 10000, 0)} ha`;
      const lx = Math.min(Math.max(8, this._x(top[0]) + 6), W - ctx.measureText(label).width - 8);
      ctx.fillText(label, lx, Math.max(16, this._y(top[1]) - 6));
    }

    // sigma ellipses
    ctx.lineWidth = 1;
    for (const e of m.ellipses) {
      ctx.strokeStyle = e.sigma === 1 ? P.ink2 : P.ink3;
      ctx.setLineDash(e.sigma === 3 ? [2, 3] : e.sigma === 2 ? [6, 4] : []);
      this._path(ctx, ellipseOutline(e), true);
      ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.font = `500 10px ${mono}`; ctx.textAlign = "left"; ctx.textBaseline = "middle";
    const placed = [];
    for (const e of m.ellipses) {
      // label where the ellipse crosses its own minor axis, on the side away from the pad
      const th = (e.bearing * Math.PI) / 180, minor = [-Math.cos(th), Math.sin(th)];
      const sign = minor[0] * e.east + minor[1] * e.north >= 0 ? 1 : -1;
      const px = this._x(e.east + sign * minor[0] * e.semi_minor), py = this._y(e.north + sign * minor[1] * e.semi_minor);
      const text = W < 640 ? `${e.sigma}σ` : `${e.sigma}σ ${fmt(100 * e.probability, 0)} %`;
      const tw = ctx.measureText(text).width;
      const x = Math.min(Math.max(4, px + (sign * minor[0] >= 0 ? 6 : -tw - 6)), W - tw - 4);
      const y = Math.min(Math.max(10, py), H - 24);
      // leave out a label that would sit on one already drawn
      if (placed.some((b) => x < b.x + b.w + 4 && b.x < x + tw + 4 && Math.abs(b.y - y) < 14)) continue;
      placed.push({ x, y, w: tw });
      ctx.fillStyle = P.bg; ctx.fillRect(x - 3, y - 7, tw + 6, 14);
      ctx.fillStyle = e.sigma === 1 ? P.ink2 : P.ink3; ctx.fillText(text, x, y);
    }

    // every landing
    for (const r of m.runs) {
      const x = this._x(r.east), y = this._y(r.north);
      ctx.beginPath(); ctx.arc(x, y, 2.6, 0, 2 * Math.PI);
      if (r.inside === false) {
        ctx.fillStyle = P.bg; ctx.fill();
        ctx.strokeStyle = P.boost; ctx.lineWidth = 1.4; ctx.stroke();
      } else {
        ctx.fillStyle = P.ink; ctx.fill();
      }
    }

    // nominal landing: a diamond
    const nx = this._x(m.nominal.east), ny = this._y(m.nominal.north);
    ctx.beginPath(); ctx.moveTo(nx, ny - 6); ctx.lineTo(nx + 6, ny); ctx.lineTo(nx, ny + 6); ctx.lineTo(nx - 6, ny); ctx.closePath();
    ctx.fillStyle = P.bg; ctx.fill(); ctx.strokeStyle = P.ink; ctx.lineWidth = 1.5; ctx.stroke();

    // the pad
    const px = this._x(0), py = this._y(0);
    ctx.strokeStyle = P.ink; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.arc(px, py, 6, 0, 2 * Math.PI); ctx.fillStyle = P.bg; ctx.fill(); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(px - 11, py); ctx.lineTo(px + 11, py); ctx.moveTo(px, py - 11); ctx.lineTo(px, py + 11);
    ctx.lineWidth = 1; ctx.stroke();
    ctx.font = `500 10.5px ${mono}`; ctx.fillStyle = P.ink; ctx.textAlign = "left"; ctx.textBaseline = "bottom";
    ctx.fillText("PAD", px + 8, py - 7);

    this._drawNorth(ctx, P, mono);
    this._drawScale(ctx, P, mono);
  }

  _drawNorth(ctx, P, mono) {
    const x = this.w - 30, y = 22;
    ctx.fillStyle = P.ink; ctx.strokeStyle = P.ink; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + 6, y + 18); ctx.lineTo(x, y + 14); ctx.closePath(); ctx.fill();
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - 6, y + 18); ctx.lineTo(x, y + 14); ctx.closePath(); ctx.stroke();
    ctx.font = `500 10.5px ${mono}`; ctx.textAlign = "center"; ctx.textBaseline = "top";
    ctx.fillText("N", x, y + 22);
  }

  _drawScale(ctx, P, mono) {
    const target = Math.min(140, this.w * 0.3);
    let len = niceStep(target / this.view.scale);
    if (len * this.view.scale > target * 1.4) len /= 2;
    const px = len * this.view.scale, x = this.w - 24 - px, y = this.h - 22;
    ctx.strokeStyle = P.ink; ctx.lineWidth = 1;
    ctx.fillStyle = P.bg; ctx.fillRect(x - 6, y - 18, px + 12, 28);
    ctx.beginPath();
    ctx.moveTo(x, y - 4); ctx.lineTo(x, y + 4); ctx.moveTo(x + px, y - 4); ctx.lineTo(x + px, y + 4);
    ctx.moveTo(x, y); ctx.lineTo(x + px, y);
    ctx.stroke();
    ctx.fillStyle = P.ink; ctx.fillRect(x, y - 2, px / 2, 4);
    ctx.font = `400 10px ${mono}`; ctx.textAlign = "center"; ctx.textBaseline = "bottom";
    ctx.fillText(distanceText(len), x + px / 2, y - 5);
  }

  _drawOver() {
    const ctx = this.over.getContext("2d");
    const P = this.palette.colors, mono = this.palette.mono;
    ctx.clearRect(0, 0, this.w, this.h);
    const r = this.shown;
    if (!r) return;
    ctx.save();
    ctx.globalAlpha = easeOut(this.alpha);

    // the walk from the pad
    const px = this._x(0), py = this._y(0), lx = this._x(r.east), ly = this._y(r.north);
    ctx.strokeStyle = P.ink2; ctx.lineWidth = 1; ctx.setLineDash([3, 4]);
    ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(lx, ly); ctx.stroke();
    ctx.setLineDash([]);

    // path over the ground: powered and coasting up in the accent, drifting down in ink
    const t = r.track;
    if (t.length > 1) {
      let top = 0;
      t.forEach((p, i) => { if (p[2] > t[top][2]) top = i; });
      ctx.lineJoin = "round"; ctx.lineCap = "round";
      ctx.strokeStyle = P.boost; ctx.lineWidth = 2;
      this._path(ctx, t.slice(0, top + 1), false); ctx.stroke();
      ctx.strokeStyle = P.ink; ctx.lineWidth = 1.5;
      this._path(ctx, t.slice(top), false); ctx.stroke();
      // apogee: a small open triangle
      const ax = this._x(t[top][0]), ay = this._y(t[top][1]);
      ctx.beginPath(); ctx.moveTo(ax, ay - 6); ctx.lineTo(ax + 5, ay + 3); ctx.lineTo(ax - 5, ay + 3); ctx.closePath();
      ctx.fillStyle = P.bg; ctx.fill(); ctx.strokeStyle = P.boost; ctx.lineWidth = 1.5; ctx.stroke();
    }

    // the landing, ringed
    ctx.beginPath(); ctx.arc(lx, ly, 7.5, 0, 2 * Math.PI);
    ctx.strokeStyle = P.boost; ctx.lineWidth = 1.5; ctx.stroke();
    ctx.beginPath(); ctx.arc(lx, ly, 3, 0, 2 * Math.PI); ctx.fillStyle = P.boost; ctx.fill();

    // tag the landing with its walk from the pad, on the side away from the pad, kept on the canvas
    const label = `${r.run ? `RUN ${r.run}` : "NOMINAL"}  ${distanceText(r.distance)} ${compass16(r.bearing)}`;
    ctx.font = `500 10.5px ${mono}`;
    const tw = ctx.measureText(label).width;
    const right = lx >= px ? lx + 14 + tw < this.w - 6 : lx - 14 - tw < 6;
    const mx = right ? lx + 14 : lx - 14 - tw;
    const my = Math.min(Math.max(18, ly - 16), this.h - 40);
    ctx.fillStyle = P.bg; ctx.fillRect(mx - 5, my - 9, tw + 10, 18);
    ctx.strokeStyle = P.rule; ctx.lineWidth = 1; ctx.strokeRect(mx - 4.5, my - 8.5, tw + 9, 17);
    ctx.fillStyle = P.ink; ctx.textAlign = "left"; ctx.textBaseline = "middle";
    ctx.fillText(label, mx, my + 0.5);
    ctx.restore();
  }

  _drawRose() {
    const ctx = this.rose.getContext("2d");
    const P = this.palette.colors, mono = this.palette.mono;
    const W = this.rw, H = this.rh;
    ctx.clearRect(0, 0, W, H);
    const rose = windRose(this.map.runs);
    const cx = W / 2, cy = H / 2, R = Math.min(W, H) / 2 - (W < 120 ? 12 : 18);
    ctx.strokeStyle = P.grid; ctx.lineWidth = 1;
    for (const f of [0.33, 0.66, 1]) { ctx.beginPath(); ctx.arc(cx, cy, R * f, 0, 2 * Math.PI); ctx.stroke(); }
    for (let k = 0; k < 8; k++) {
      const a = (k * Math.PI) / 4;
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx + R * Math.sin(a), cy - R * Math.cos(a)); ctx.stroke();
    }
    const shades = [0.28, 0.5, 0.75, 1];
    const half = (Math.PI / 16) * 0.82;
    for (const s of rose.sectors) {
      if (!s.total) continue;
      const a = (s.from * Math.PI) / 180;
      let inner = 4;
      s.counts.forEach((c, b) => {
        if (!c) return;
        const outer = inner + ((R - 4) * c) / rose.max;
        ctx.beginPath();
        ctx.arc(cx, cy, outer, a - half - Math.PI / 2, a + half - Math.PI / 2);
        ctx.arc(cx, cy, inner, a + half - Math.PI / 2, a - half - Math.PI / 2, true);
        ctx.closePath();
        ctx.fillStyle = withAlpha(P.ink, shades[b]);
        ctx.fill();
        inner = outer;
      });
    }
    ctx.font = `500 10px ${mono}`; ctx.fillStyle = P.ink3; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    for (const [t, a] of [["N", 0], ["E", 90], ["S", 180], ["W", 270]]) {
      const r = R + (W < 120 ? 7 : 10), th = (a * Math.PI) / 180;
      ctx.fillText(t, cx + r * Math.sin(th), cy - r * Math.cos(th));
    }
  }

  // --- Interaction --------------------------------------------------------------

  _bind() {
    const c = this.over;
    const at = (e) => {
      const r = c.getBoundingClientRect();
      return nearestRun(this.map.runs, this.view, e.clientX - r.left, e.clientY - r.top, e.pointerType === "touch" ? 24 : 14);
    };
    c.addEventListener("pointermove", (e) => {
      if (!this.map || e.pointerType === "touch") return;
      const run = at(e);
      c.style.cursor = run ? "pointer" : "default";
      this.setHover(run);
      this.onWake?.();
    });
    c.addEventListener("pointerleave", () => { this.setHover(null); this.onWake?.(); });
    c.addEventListener("click", (e) => {
      if (!this.map) return;
      this.select(at(e)); // a click on open ground clears the selection
      this.onWake?.();
    });
    c.addEventListener("dblclick", (e) => {
      const run = this.map && at(e);
      if (run && run.replay) this.onReplay?.(run);
    });
    this.plot.addEventListener("keydown", (e) => {
      if (!this.map) return;
      const list = this.map.byDistance;
      const k = this.selected ? list.indexOf(this.selected) : -1;
      const moves = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };
      if (e.key in moves) {
        this.select(list[(k + moves[e.key] + list.length) % list.length]);
      } else if (e.key === "Home") this.select(list[0]);
      else if (e.key === "End") this.select(list[list.length - 1]);
      else if (e.key === "Enter" && this.selected && this.selected.replay) this.onReplay?.(this.selected);
      else if (e.key === "Escape" && this.selected) this.select(null);
      else return;
      e.preventDefault();
      e.stopPropagation();
      this.onWake?.();
    });
  }
}

function gridLabel(v, pos, neg) {
  return `${fmt(Math.abs(v) / 1000, Math.abs(v) % 1000 ? 1 : 0)} km ${v > 0 ? pos : neg}`;
}

function easeOut(a) {
  return 1 - (1 - a) * (1 - a);
}

/** A CSS colour (#rgb, #rrggbb or rgb()) with its alpha replaced. */
export function withAlpha(color, alpha) {
  const c = color.trim();
  let r, g, b;
  if (c.startsWith("#")) {
    const h = c.length === 4 ? [...c.slice(1)].map((x) => x + x).join("") : c.slice(1, 7);
    [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
  } else {
    const m = c.match(/[\d.]+/g) || ["0", "0", "0"];
    [r, g, b] = m.slice(0, 3).map(Number);
  }
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

/** The probability grid as a tiny image (one pixel a cell), shaded by the square root of p. */
function densityImage(g, color) {
  const canvas = document.createElement("canvas");
  canvas.width = g.cols; canvas.height = g.rows;
  const ctx = canvas.getContext("2d");
  const img = ctx.createImageData(g.cols, g.rows);
  const [r, gg, b] = withAlpha(color, 1).match(/[\d.]+/g).map(Number);
  let max = 0;
  for (const row of g.p) for (const v of row) max = Math.max(max, v);
  for (let i = 0; i < g.rows; i++) {
    // row 0 is the southern edge; image rows run north to south
    const row = g.p[i], y = g.rows - 1 - i;
    for (let j = 0; j < g.cols; j++) {
      const k = 4 * (y * g.cols + j);
      img.data[k] = r; img.data[k + 1] = gg; img.data[k + 2] = b;
      img.data[k + 3] = max > 0 ? Math.round(255 * 0.42 * Math.sqrt(row[j] / max)) : 0;
    }
  }
  ctx.putImageData(img, 0, 0);
  return canvas;
}
