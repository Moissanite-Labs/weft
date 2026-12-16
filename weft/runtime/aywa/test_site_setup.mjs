import assert from "node:assert/strict";
import test from "node:test";
import {
  clamp01,
  closestFrom,
  frameStepSeconds,
  hexToRgb,
  isFinitePair,
  radiusValue,
  runSetups,
} from "../../../site/assets/js/site-setup.js";

test("runSetups runs every setup and records failures by name", () => {
  const ran = [];
  const result = runSetups([
    ["theme", () => ran.push("theme")],
    ["loom", () => { throw new Error("hero missing"); }],
    ["gate", () => ran.push("gate")],
    ["copy", () => { throw "plain string failure"; }],
  ]);
  assert.deepEqual(ran, ["theme", "gate"]);
  assert.deepEqual(result.started, ["theme", "gate"]);
  assert.deepEqual(result.failures, [
    { name: "loom", message: "hero missing" },
    { name: "copy", message: "plain string failure" },
  ]);
  assert.deepEqual(runSetups([]), { started: [], failures: [] });
});

test("runSetups checks the whole list before running anything", () => {
  let ran = 0;
  const good = ["theme", () => { ran += 1; }];
  for (const bad of [null, "theme", [good, ["loom"]], [good, ["", () => {}]],
    [good, ["loom", "not a function"]], [good, [42, () => {}]]]) {
    assert.throws(() => runSetups(bad), TypeError);
  }
  assert.throws(() => runSetups([good, ["theme", () => {}]]), RangeError);
  assert.equal(ran, 0);
});

test("runSetups records an async setup as a failure", async () => {
  const result = runSetups([["packets", async () => {}], ["copy", () => {}]]);
  assert.deepEqual(result.started, ["copy"]);
  assert.equal(result.failures.length, 1);
  assert.equal(result.failures[0].name, "packets");
});

test("hexToRgb reads hex colours and refuses the rest", () => {
  assert.deepEqual(hexToRgb("#d9c7a0"), [217, 199, 160]);
  assert.deepEqual(hexToRgb("#5fbfd3"), [95, 191, 211]);
  assert.deepEqual(hexToRgb("#abc"), [170, 187, 204]);
  assert.deepEqual(hexToRgb(" #ABC "), [170, 187, 204]);
  for (const bad of ["", "gold", "#gggggg", "rgb(217,199,160)", "#abcd",
    "#aabbccdd", "#12", "d9c7a0", null, undefined, 123, {}]) {
    assert.equal(hexToRgb(bad), null, String(bad));
  }
});

test("clamp01, frameStepSeconds, and isFinitePair guard the loom inputs", () => {
  assert.equal(clamp01(-0.5), 0);
  assert.equal(clamp01(0.25), 0.25);
  assert.equal(clamp01(1.5), 1);
  assert.equal(clamp01(Infinity), 1);
  assert.equal(clamp01(-Infinity), 0);
  for (const bad of [NaN, "0.5", null, true, undefined]) assert.equal(clamp01(bad), 0);
  assert.equal(frameStepSeconds(0, 1000), 0);
  assert.equal(frameStepSeconds(1000, 1016), 0.016);
  assert.equal(frameStepSeconds(1000, 2000), 0.05);
  assert.equal(frameStepSeconds(1000, 900), 0);
  assert.equal(frameStepSeconds(1000, NaN), 0);
  assert.equal(frameStepSeconds(NaN, 1000), 0);
  assert.equal(isFinitePair(1, 2), true);
  assert.equal(isFinitePair(NaN, 2), false);
  assert.equal(isFinitePair(1, Infinity), false);
  assert.equal(isFinitePair("1", 2), false);
});

test("closestFrom and radiusValue read their inputs safely", () => {
  const link = { tag: "a" };
  assert.equal(closestFrom({ closest: () => link }, "a"), link);
  assert.equal(closestFrom({ closest: () => null }, "a"), null);
  assert.equal(closestFrom({}, "a"), null);
  assert.equal(closestFrom(null, "a"), null);
  assert.equal(radiusValue("3", 3), 3);
  assert.equal(radiusValue("0.5", 3), 0.5);
  assert.equal(radiusValue("6", 3), 6);
  for (const bad of ["", "junk", "0", "-1", "Infinity", null, 3]) {
    assert.equal(radiusValue(bad, 3), 3, String(bad));
  }
  assert.throws(() => radiusValue("3", 0), TypeError);
  assert.throws(() => radiusValue("3", NaN), TypeError);
});
