// Boundary checks for the browser C2 gate (#314): numbers must be numbers,
// and the distance must not underflow or overflow on finite weights.
// The shared conformance vectors live in test_invariant_gate.mjs.
import assert from "node:assert/strict";
import test from "node:test";
import { frobeniusNorm, verifyWeightUpdateSafety } from "../../../site/assets/js/invariant-gate.js";

const gate = verifyWeightUpdateSafety;

test("string, bool, and wrapped parameters are refused, not converted", () => {
  const cases = [
    [[0], [0], 0, "10", 1],
    [[0], [0], 0, 10, "1"],
    [[0], [0], "0", 10, 1],
    [[0], [0], true, true, true],
    [[0], [0], 0, [10], [1]],
    [[0], [0], 0, 10n, 1],
    [[0], [0], 0, null, 1],
    [[0], [0], 0, undefined, 1],
  ];
  for (const args of cases) {
    const res = gate(...args);
    assert.equal(res.accepted, false);
    assert.equal(res.reason, "non_finite_parameters");
  }
  // A refused budget reports NaN remaining; a good budget is left untouched.
  assert.ok(Number.isNaN(gate([0], [0], 0, "10", 1).remainingBudget));
  assert.equal(gate([0], [0], 0, 10, "1").remainingBudget, 10);
});

test("a Symbol parameter is a rejection, not a throw", () => {
  const res = gate([0], [0], 0, Symbol("budget"), 1);
  assert.equal(res.accepted, false);
  assert.equal(res.reason, "non_finite_parameters");
});

test("weights must be an array or typed array of numbers", () => {
  const shapeCases = [
    ["12", [1, 2]],
    [[1, 2], "12"],
    [{ length: 1, 0: 0 }, [0]],
    [null, null],
    [5, 5],
    [new DataView(new ArrayBuffer(8)), [0]],
  ];
  for (const [base, cand] of shapeCases) {
    const res = gate(base, cand, 10, 10, 1);
    assert.equal(res.accepted, false);
    assert.equal(res.reason, "shape_mismatch");
  }
  const weightCases = [
    [[true, null, "1", []], [0, 0, 0, 0]],
    [[0], [[5]]],
    [[0n], [0n]],
    [new BigInt64Array([0n]), new BigInt64Array([0n])],
  ];
  for (const [base, cand] of weightCases) {
    const res = gate(base, cand, 10, 10, 1);
    assert.equal(res.accepted, false);
    assert.equal(res.reason, "non_finite_weights");
  }
});

test("typed array weights still work, as the site caller passes them", () => {
  const res = gate(new Float64Array([0, 0]), new Float64Array([0.3, 0.4]), 0.5, 10, 1);
  assert.equal(res.accepted, true);
  assert.equal(res.distance, 0.5);
  assert.equal(res.remainingBudget, 9);
});

test("a tiny move at radius 0 is rejected, not underflowed to zero", () => {
  const res = gate([0], [1e-200], 0, 10, 1);
  assert.equal(res.accepted, false);
  assert.equal(res.reason, "baseline_distance_exceeded");
  assert.equal(res.distance, 1e-200);
  assert.equal(res.remainingBudget, 10);
  const res2 = gate([0, 0], [1e-200, 1e-200], 0, 10, 1);
  assert.equal(res2.accepted, false);
  assert.ok(Math.abs(res2.distance / 1e-200 - Math.SQRT2) < 1e-12);
});

test("a huge move inside the radius is accepted, not overflowed", () => {
  const res = gate([0, 0], [1e308, 1e308], 1.7e308, 10, 1);
  assert.equal(res.accepted, true);
  assert.ok(Math.abs(res.distance / 1e308 - Math.SQRT2) < 1e-12);
  assert.equal(res.remainingBudget, 9);
});

test("a difference past the largest finite number is a distance rejection", () => {
  const res = gate([-1e308], [1e308], 1.7e308, 10, 1);
  assert.equal(res.accepted, false);
  assert.equal(res.reason, "baseline_distance_exceeded");
  assert.equal(res.distance, Infinity);
  assert.equal(res.remainingBudget, 10);
});

test("frobeniusNorm scales and refuses non-numbers", () => {
  assert.ok(Math.abs(frobeniusNorm([1e308, 1e308]) / 1e308 - Math.SQRT2) < 1e-12);
  assert.equal(frobeniusNorm([1e-200]), 1e-200);
  assert.equal(frobeniusNorm([3, 4]), 5);
  assert.equal(frobeniusNorm([]), 0);
  assert.equal(frobeniusNorm(new Float64Array([3, 4])), 5);
  assert.equal(frobeniusNorm([Infinity, 1]), Infinity);
  assert.ok(Number.isNaN(frobeniusNorm([NaN, Infinity])));
  for (const bad of ["12", [true, "3", null], null, 5, [[5]]]) {
    assert.throws(() => frobeniusNorm(bad), TypeError);
  }
});
