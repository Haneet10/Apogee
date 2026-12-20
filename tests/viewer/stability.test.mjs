// Viewer unit tests (no browser): node --test tests/viewer
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { test } from "node:test";

import { parseFlight, parseStability } from "../../viewer/js/flight.js";
import { stabilityFacts } from "../../viewer/js/stability.js";

const block = {
  diameter: 0.1,
  verdict: "stable",
  notes: [],
  rail_exit: 2.0,
  burnout: 3.0,
  minimum: { margin: 2.0, time: 0.5 },
  minimum_with_aoa: { margin: 0.8, time: 0.5, alpha: 6.0 },
  max_q: { pressure: 120000, time: 2.0, margin: 2.9 },
  window: [0.5, 10],
  t: [0, 1, 2, 10],
  cg: [1.0, 0.98, 0.95, 0.95],
  cp: [1.2, 1.2, 1.25, 1.2],
  margin: [2.0, 2.2, 3.0, 2.5],
  margin_aoa: [2.0, 1.0, 3.0, 2.5],
  alpha: [0, 4, 0, 0],
};

function flightDoc(stability) {
  const n = 3;
  const col = (v) => Array(n).fill(v);
  return {
    format: "apogee-flight",
    version: 1,
    rocket: { name: "Test", outline: {} },
    site: { wind: { speed: 4, direction: 270 } },
    summary: { time_to_apogee: 10 },
    events: [],
    phases: [{ name: "boost", start: 0, end: 20 }],
    series: {
      t: [0, 10, 20],
      east: col(0), north: col(0), up: [0, 100, 0], speed: col(1), mach: col(0),
      acceleration_g: col(0), pitch: col(0), attitude: col([1, 0, 0, 0]),
    },
    ...(stability ? { stability } : {}),
  };
}

test("stabilityAt interpolates and holds the last sample after apogee", () => {
  const f = parseFlight(flightDoc(block));
  const mid = f.stabilityAt(0.5);
  assert.ok(Math.abs(mid.cg - 0.99) < 1e-12);
  assert.ok(Math.abs(mid.margin - 2.1) < 1e-12);
  assert.ok(Math.abs(mid.marginAoa - 1.5) < 1e-12);
  assert.equal(mid.inWindow, true);
  assert.equal(f.stabilityAt(0.2).inWindow, false);
  const late = f.stabilityAt(15);
  assert.equal(late.tracked, false);
  assert.equal(late.margin, 2.5);
  assert.equal(f.stabilityAt(-1).margin, 2.0);
});

test("files without a stability block still load", () => {
  const f = parseFlight(flightDoc(null));
  assert.equal(f.stability, null);
  assert.equal(f.stabilityAt(1), null);
});

test("a malformed block is dropped instead of breaking the page", () => {
  assert.equal(parseStability({ ...block, cg: [1, 2] }), null);
  assert.equal(parseStability({ ...block, margin: [1, null, 2, 3] }), null);
  assert.equal(parseStability("nope"), null);
});

test("crosswind callout appears only with a real angle of attack", () => {
  const { facts, crosswind } = stabilityFacts(block, { wind: { speed: 4 } });
  assert.equal(facts.length, 4);
  assert.equal(crosswind.low, true);
  assert.match(crosswind.text, /4 m\/s crosswind at 6\.0°/);
  const calm = stabilityFacts({ ...block, minimum_with_aoa: { margin: 2, time: 0.5, alpha: 0.2 } }, {});
  assert.equal(calm.crosswind, null);
});

test("the example flight from the playback writer carries a usable block", { skip: !existsSync("viewer/flights/kestrel.json") }, () => {
  const f = parseFlight(JSON.parse(readFileSync("viewer/flights/kestrel.json", "utf8")));
  assert.ok(f.stability, "stability block parsed");
  const s = f.stabilityAt(f.stability.window[0]);
  assert.ok(s.margin > 1 && s.margin < 6);
  assert.ok(s.cp > s.cg);
});
