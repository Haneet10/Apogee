// Landing map unit tests (no browser): node --test tests/viewer
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";

import {
  bearingOf,
  compass16,
  distanceText,
  ellipseOutline,
  fitView,
  insidePolygon,
  LandingFileError,
  landingFacts,
  mapBounds,
  nearestRun,
  parseLandingMap,
  windRose,
  withAlpha,
} from "../../viewer/js/landing.js";

const square = [[-100, -100], [1000, -100], [1000, 900], [-100, 900]];

function mapDoc(overrides = {}) {
  const runs = [
    [500, 0, 270, 4], [600, 100, 265, 6], [400, -50, 280, 2.5], [1200, 300, 90, 8],
  ].map(([east, north, wind_direction, wind_speed], k) => ({
    run: k + 1, east, north, apogee: 3000 + k, apogee_east: -50, apogee_north: 0,
    landing_speed: 5, flight_time: 200, wind_speed, wind_direction, tilt: 0, heading: 0,
    thrust: 1, dry_mass: 1, drag: 1, parachute_cd: 1,
    track: [[0, 0, 0], [-50, 0, 3000], [east, north, 0]],
    replay: `landing/run-00${k + 1}.json`,
  }));
  const stat = { mean: 1, sd: 1, min: 400, p5: 400, p50: 600, p95: 1200, max: 1250 };
  return {
    format: "apogee-dispersion",
    version: 2,
    rocket: "Test",
    site: { wind: { speed: 4, direction: 270, layered: false, profile: [] } },
    nominal: { east: 550, north: 20, apogee: 3000, apogee_east: -50, apogee_north: 0, track: [] },
    stats: { apogee: stat, landing_distance: stat, apogee_drift: stat, landing_speed: stat },
    ellipses: [1, 2, 3].map((sigma) => ({
      sigma, probability: [0.3935, 0.8647, 0.9889][sigma - 1], east: 600, north: 80,
      semi_major: 300 * sigma, semi_minor: 100 * sigma, bearing: 90, held: 0.5,
    })),
    grid: { east0: 0, north0: -200, cell: 100, rows: 2, cols: 2, p: [[0.1, 0.2], [0.3, 0.4]] },
    runs,
    not_landed: 0,
    field: { name: "Field", boundary: square, area: 1.1e6, inside_fraction: 0.75, distance_95: -80, closest: -150, fits_3_sigma: false, pad_inside: true },
    ...overrides,
  };
}

test("compass and distance words", () => {
  assert.equal(compass16(0), "N");
  assert.equal(compass16(112.5), "ESE");
  assert.equal(compass16(-90), "W");
  assert.equal(compass16(359), "N");
  assert.equal(Math.round(bearingOf(1, 0)), 90);
  assert.equal(Math.round(bearingOf(0, -1)), 180);
  assert.equal(distanceText(640), "640 m");
  assert.equal(distanceText(2860), "2.9 km");
});

test("point in polygon, convex and concave", () => {
  assert.equal(insidePolygon(0, 0, square), true);
  assert.equal(insidePolygon(1200, 0, square), false);
  const ell = [[0, 0], [10, 0], [10, 2], [2, 2], [2, 10], [0, 10]];
  assert.equal(insidePolygon(1, 8, ell), true);
  assert.equal(insidePolygon(6, 6, ell), false);
});

test("ellipse outline lies on the ellipse, long axis along its bearing", () => {
  const e = { east: 100, north: -50, semi_major: 300, semi_minor: 80, bearing: 30 };
  const th = (30 * Math.PI) / 180, major = [Math.sin(th), Math.cos(th)], minor = [-major[1], major[0]];
  for (const [x, y] of ellipseOutline(e, 40)) {
    const dx = x - e.east, dy = y - e.north;
    const u = dx * major[0] + dy * major[1], v = dx * minor[0] + dy * minor[1];
    assert.ok(Math.abs((u / 300) ** 2 + (v / 80) ** 2 - 1) < 1e-9);
  }
});

test("parse adds distance, bearing and the field check to every run", () => {
  const m = parseLandingMap(mapDoc());
  assert.equal(m.runs.length, 4);
  assert.equal(m.runs[0].distance, 500);
  assert.equal(Math.round(m.runs[0].bearing), 90);
  assert.deepEqual(m.runs.map((r) => r.inside), [true, true, true, false]);
  assert.equal(m.byDistance[0].run, 4);
  assert.equal(m.replayable, true);
  assert.equal(m.nominal.run, 0);
});

test("parse reads version 1 maps without tracks or a field", () => {
  const doc = mapDoc({ version: 1, field: null });
  for (const r of doc.runs) { delete r.track; delete r.replay; }
  const m = parseLandingMap(doc);
  assert.deepEqual(m.runs[0].track, []);
  assert.equal(m.runs[0].inside, null);
  assert.equal(m.replayable, false);
  assert.equal(landingFacts(m).verdict, null);
});

test("parse explains what is wrong with a file", () => {
  assert.throws(() => parseLandingMap({ format: "apogee-flight" }), LandingFileError);
  assert.throws(() => parseLandingMap(mapDoc({ version: 9 })), /version 9/);
  assert.throws(() => parseLandingMap(mapDoc({ runs: mapDoc().runs.slice(0, 2) })), /fewer than 3/);
  assert.throws(() => parseLandingMap(mapDoc({ grid: undefined })), /"grid"/);
});

test("wind rose bins each run by where the wind blows from and how hard", () => {
  const m = parseLandingMap(mapDoc());
  const rose = windRose(m.runs);
  const total = rose.sectors.reduce((a, s) => a + s.total, 0);
  assert.equal(total, 4);
  const west = rose.sectors[12]; // 270°
  assert.equal(west.total, 3); // 270, 265 and 280 all round to W
  assert.deepEqual(west.counts, [1, 1, 1, 0]); // 2.5, 4 and 6 m/s
  assert.deepEqual(rose.sectors[4].counts, [0, 0, 0, 1]); // 8 m/s from E
  assert.equal(rose.max, 3);
});

test("the view fits every landing, path, ellipse and the field, at equal scale", () => {
  const m = parseLandingMap(mapDoc());
  const b = mapBounds(m);
  assert.ok(b.minE <= -100 && b.maxE >= 1200 && b.minN <= -100 && b.maxN >= 900);
  const pad = { left: 196, right: 60, top: 40, bottom: 44 };
  const v = fitView(b, 1000, 700, pad);
  const x = (e) => v.cx + e * v.scale, y = (n) => v.cy - n * v.scale;
  assert.ok(x(b.minE) >= pad.left - 1e-9 && x(b.maxE) <= 1000 - pad.right + 1e-9);
  assert.ok(y(b.maxN) >= pad.top - 1e-9 && y(b.minN) <= 700 - pad.bottom + 1e-9);
  // one side touches its margin: the plot is as large as it can be
  const touches = Math.abs(x(b.minE) - pad.left) < 1e-6 || Math.abs(y(b.maxN) - pad.top) < 1e-6;
  assert.ok(touches);
});

test("the pointer picks the nearest landing within reach", () => {
  const m = parseLandingMap(mapDoc());
  const v = { scale: 0.1, cx: 0, cy: 0 };
  assert.equal(nearestRun(m.runs, v, 50 + 3, 0, 16).run, 1);
  assert.equal(nearestRun(m.runs, v, 300, 300, 16), null);
});

test("facts and verdict say whether the field holds the landings", () => {
  const { facts, verdict } = landingFacts(parseLandingMap(mapDoc()));
  assert.equal(verdict.word, "spills");
  assert.match(verdict.text, /75 % of landings/);
  assert.match(verdict.text, /80 m beyond the boundary/);
  assert.equal(facts[0][1], "1.2 km");
  assert.match(facts[1][0], /2σ/);
});

test("colours take a new alpha", () => {
  assert.equal(withAlpha("#ff6b3d", 0.5), "rgba(255, 107, 61, 0.5)");
  assert.equal(withAlpha("#fff", 1), "rgba(255, 255, 255, 1)");
  assert.equal(withAlpha("rgb(1, 2, 3)", 0.2), "rgba(1, 2, 3, 0.2)");
});

const MAP = new URL("../../viewer/flights/landing.json", import.meta.url);

test("the map written by apogee dispersion parses and links its replays", { skip: !existsSync(MAP) }, () => {
  const m = parseLandingMap(JSON.parse(readFileSync(MAP, "utf8")));
  assert.ok(m.runs.length >= 3);
  for (const r of m.runs) {
    assert.ok(r.track.length >= 2);
    const [e, n, u] = r.track.at(-1);
    assert.ok(Math.abs(e - r.east) <= 1 && Math.abs(n - r.north) <= 1 && u === 0);
    if (r.replay) assert.ok(existsSync(new URL(r.replay, MAP)), r.replay);
  }
  assert.equal(m.ellipses.length, 3);
});
