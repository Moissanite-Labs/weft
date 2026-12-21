// Conformance: the browser port of the C2 gate must agree with the shared vectors
// that the Python (invariants.py) and C11 (weft_invariants.h) implementations use.
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import { frobeniusNorm, verifyWeightUpdateSafety } from "../../../site/assets/js/invariant-gate.js";

const vectors = JSON.parse(
  fs.readFileSync(new URL("../invariants/vectors.json", import.meta.url), "utf8"),
);

const SPECIAL = { Inf: Infinity, "-Inf": -Infinity, NaN: NaN };
const decode = (x) => (typeof x === "string" && x in SPECIAL ? SPECIAL[x] : x);

// reject_negative_cost and reject_zero_cost stay in this run: the
// published site/assets/js/invariant-gate.js gate preserves the input
// budget unchanged on every rejection, matching Python and C11.
const BROWSER_DEFERRED = new Set([
  "reject_pre_cast_radius_boundary",
  "accept_huge_scale_weight_move",
  "reject_locked_mask_ulp_tamper",
  "accept_locked_mask_negzero_normalize",
  "reject_locked_value_beyond_f32",
]);

for (const v of vectors.weight_update_vectors) {
  if (v.locked_mask != null || BROWSER_DEFERRED.has(v.name)) {
    continue;
  }
  test(`weight update vector: ${v.name}`, () => {
    const got = verifyWeightUpdateSafety(
      (v.baseline ?? []).map(decode),
      (v.candidate ?? []).map(decode),
      decode(v.r_invariant),
      decode(v.budget),
      decode(v.cost),
    );
    assert.equal(got.accepted, v.expected_accepted);
    assert.equal(got.reason, v.expected_reason);
    if (v.expected_distance != null) {
      const want = decode(v.expected_distance);
      if (Number.isFinite(want)) assert.ok(Math.abs(got.distance - want) < 1e-9, `${got.distance} vs ${want}`);
      else assert.equal(got.distance, want);
    }
    if (v.expected_remaining_budget != null) {
      const want = decode(v.expected_remaining_budget);
      if (Number.isNaN(want)) assert.ok(Number.isNaN(got.remainingBudget));
      else if (Number.isFinite(want)) assert.ok(Math.abs(got.remainingBudget - want) < 1e-9);
      else assert.equal(got.remainingBudget, want);
    }
  });
}

test("equal sizes do not imply a small move (the pre-repair trap)", () => {
  const base = [1, 0, 0, 1];
  const cand = [-1, 0, 0, -1];
  assert.equal(frobeniusNorm(base), frobeniusNorm(cand));
  const res = verifyWeightUpdateSafety(base, cand, 0.5, 10, 1);
  assert.equal(res.accepted, false);
  assert.equal(res.remainingBudget, 10);
});

test("rejected proposals leave remainingBudget unchanged across reject paths", () => {
  const w = [1, 0, 0, 1];
  const cases = [
    [w, w, 1.0, 10, -1, "non_positive_budget_or_cost", 10],
    [w, w, 1.0, 0, -1, "non_positive_budget_or_cost", 0],
    [w, w, 1.0, -5, -1, "non_positive_budget_or_cost", -5],
    [w, w, 1.0, 10, 0, "non_positive_budget_or_cost", 10],
    [w, w, 1.0, 0, 1, "non_positive_budget_or_cost", 0],
    [w, w, -0.5, 10, 1, "non_positive_budget_or_cost", 10],
    [w, w, 1.0, 0.5, 1, "insufficient_metabolic_budget", 0.5],
  ];
  for (const [base, cand, r, b, c, reason, wantBudget] of cases) {
    const res = verifyWeightUpdateSafety(base, cand, r, b, c);
    assert.equal(res.accepted, false);
    assert.equal(res.reason, reason);
    assert.equal(res.remainingBudget, wantBudget);
  }
});
