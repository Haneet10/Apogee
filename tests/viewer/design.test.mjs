// Design panel helpers (no browser): node --test tests/viewer
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { parseFlight } from "../../viewer/js/flight.js";
import {
  curvePath,
  DesignFileError,
  describeRun,
  parseDesigns,
  reachOf,
  selectionFromQuery,
  selectionToQuery,
} from "../../viewer/js/design.js";

const GRID = new URL("../../viewer/flights/designs/designs.json", import.meta.url);

function run(motor, wind, target, apogee, passive) {
  return {
    motor, wind, target, apogee, passive_apogee: passive, max_mach: 1.2,
    miss: target == null ? null : apogee - target,
    file: `${motor}-w${wind}-${target ?? "passive"}.json`, status: "ok", checks: [],
  };
}

const doc = {
  format: "apogee-designs",
  version: 1,
  rocket: "Test AB",
  airbrakes: true,
  site: { wind_from: 270 },
  winds: [0, 5],
  targets: [null, 3000, 4000],
  default: { motor: "big", wind: 5, target: 4000 },
  motors: [
    { key: "small", name: "Maker L100", maker: "Maker", class: "L", impulse: 3000, peak_thrust: 900, burn_time: 3, curve: [[0, 0], [1, 900], [3, 0]] },
    { key: "big", name: "Maker M200", maker: "Maker", class: "M", impulse: 6000, peak_thrust: 1800, burn_time: 4, curve: [[0, 0], [0.5, 1800], [4, 0]] },
  ],
  runs: [
    run("small", 0, null, 3100, 3100), run("small", 0, 3000, 3004, 3100), run("small", 0, 4000, 3100, 3100),
    run("small", 5, null, 3050, 3050), run("small", 5, 3000, 2999, 3050), run("small", 5, 4000, 3050, 3050),
    run("big", 0, null, 4800, 4800), run("big", 0, 3000, 3800, 4800), run("big", 0, 4000, 4001, 4800),
    run("big", 5, null, 4750, 4750), run("big", 5, 3000, 3790, 4750), run("big", 5, 4000, 4002, 4750),
  ],
};

test("parseDesigns indexes runs and starts on the default", () => {
  const s = parseDesigns(doc);
  assert.deepEqual(s.start, { motor: "big", wind: 5, target: 4000 });
  assert.equal(s.run({ motor: "small", wind: 0, target: null }).apogee, 3100);
  assert.equal(s.run({ motor: "small", wind: 0, target: 3000 }).apogee, 3004);
  assert.equal(s.run({ motor: "small", wind: 2, target: null }), null);
  assert.deepEqual(s.cell("big", 5).map((r) => r.target), [null, 3000, 4000]);
});

test("parseDesigns falls back when the default is missing and rejects other files", () => {
  const s = parseDesigns({ ...doc, default: { motor: "nope", wind: 0, target: null } });
  assert.deepEqual(s.start, { motor: "small", wind: 0, target: null });
  assert.throws(() => parseDesigns({ format: "apogee-flight" }), DesignFileError);
  assert.throws(() => parseDesigns({ ...doc, version: 9 }), /version 9/);
  assert.throws(() => parseDesigns({ ...doc, runs: [] }), /no runs/);
});

test("reachOf spans the lowest braked apogee to the passive one", () => {
  const s = parseDesigns(doc);
  assert.deepEqual(
    (({ passive, floor }) => ({ passive, floor }))(reachOf(s, "big", 0)),
    { passive: 4800, floor: 3800 }
  );
  assert.equal(reachOf(s, "small", 5).floor, 2999);
});

test("describeRun says on target, out of reach, short or passive", () => {
  const s = parseDesigns(doc);
  const m = (k) => s.motorsByKey.get(k);
  const on = describeRun(s.run({ motor: "big", wind: 5, target: 4000 }), m("big"), s);
  assert.equal(on.word, "on-target");
  assert.match(on.text, /2\.0 m above the 4,000 m target in a 5 m\/s wind; flown passively it would overshoot by 750 m/);
  const over = describeRun(s.run({ motor: "big", wind: 0, target: 3000 }), m("big"), s);
  assert.equal(over.word, "over");
  assert.match(over.text, /tops out at 3,800 m, 800 m over 3,000 m/);
  const short = describeRun(s.run({ motor: "small", wind: 0, target: 4000 }), m("small"), s);
  assert.equal(short.word, "short");
  assert.match(short.text, /900 m short of 4,000 m/);
  const passive = describeRun(s.run({ motor: "small", wind: 0, target: null }), m("small"), s);
  assert.equal(passive.word, "passive");
  assert.match(passive.text, /in calm air climbs to 3,100 m/);
});

test("curvePath scales the thrust curve into the box", () => {
  const d = curvePath([[0, 0], [1, 50], [2, 0]], 40, 20, { peak: 100, span: 4 });
  assert.equal(d, "M0,20 L0.0,20.0 L10.0,10.0 L20.0,20.0 L20.0,20");
  assert.equal(curvePath([], 10, 10), "");
});

test("a selection round-trips through the query string", () => {
  const s = parseDesigns(doc);
  const q = selectionToQuery({ motor: "small", wind: 5, target: null }, "?x=1");
  assert.equal(q, "?x=1&motor=small&wind=5&target=off");
  assert.deepEqual(selectionFromQuery(q, s), { motor: "small", wind: 5, target: null });
  assert.deepEqual(selectionFromQuery("?motor=big&wind=0&target=3000", s), { motor: "big", wind: 0, target: 3000 });
  assert.equal(selectionFromQuery("?motor=big&wind=3&target=3000", s), null);
  assert.equal(selectionFromQuery("", s), null);
});

test("the grid written by apogee explore parses and every run's file plays", { skip: !existsSync(GRID) }, () => {
  const s = parseDesigns(JSON.parse(readFileSync(GRID, "utf8")));
  assert.ok(s.run(s.start));
  for (const m of s.motors) {
    for (const w of s.winds) {
      const cell = s.cell(m.key, w);
      assert.equal(cell.length, s.targets.length);
      const r = reachOf(s, m.key, w);
      assert.ok(r.floor <= r.passive + 1);
      for (const run of cell) {
        const f = parseFlight(JSON.parse(readFileSync(new URL(run.file, GRID), "utf8")));
        assert.ok(Math.abs(f.summary.apogee - run.apogee) < 0.1, run.file);
        assert.equal(!!f.airbrakes, run.target != null);
      }
    }
  }
});
