/**
 * Baseline-relative safety gate (Codebase C2, browser port).
 *
 * A line-for-line port of `verify_weight_update_safety_ex` in
 * `weft/runtime/invariants/invariants.py`. It is checked against the same
 * cross-language conformance vectors (`weft/runtime/invariants/vectors.json`)
 * as the Python and C11 implementations, by
 * `weft/runtime/aywa/test_invariant_gate.mjs`.
 *
 * The gate accepts a candidate weight update only when
 *   budget >= cost > 0   and   ||W_cand - W_base||_F <= r_invariant.
 *
 * Returns { accepted, distance, remainingBudget, reason } with the same
 * semantics as the Python tuple.
 *
 * Numbers must be numbers. A string, bool, BigInt, or array-wrapped value
 * is refused, not converted, matching the Python gate. Weights must be an
 * array or a typed array of numbers. The distance is summed with scaling
 * by the largest difference, so finite weights neither underflow to a
 * zero distance nor overflow to Infinity.
 */

function isWeightArray(values) {
  return (
    Array.isArray(values) ||
    (ArrayBuffer.isView(values) && !(values instanceof DataView))
  );
}

/** Euclidean norm of finite differences, scaled so squares stay in range. */
function scaledNorm(diffs) {
  let largest = 0;
  for (const d of diffs) {
    const a = Math.abs(d);
    if (a > largest) largest = a;
  }
  if (largest === 0) return 0;
  let sq = 0;
  for (const d of diffs) {
    const q = d / largest;
    sq += q * q;
  }
  return largest * Math.sqrt(sq);
}

export function verifyWeightUpdateSafety(baseline, candidate, rInvariant, budget, cost) {
  const reject = (distance, remainingBudget, reason) => ({ accepted: false, distance, remainingBudget, reason });
  const remaining = typeof budget === "number" ? budget : NaN;

  if (
    typeof budget !== "number" ||
    typeof cost !== "number" ||
    typeof rInvariant !== "number" ||
    !(Number.isFinite(budget) && Number.isFinite(cost) && Number.isFinite(rInvariant))
  ) {
    return reject(Infinity, remaining, "non_finite_parameters");
  }
  if (budget <= 0 || cost <= 0 || rInvariant < 0) {
    return reject(Infinity, budget, "non_positive_budget_or_cost");
  }
  if (budget < cost) return reject(Infinity, budget, "insufficient_metabolic_budget");

  if (
    !isWeightArray(baseline) ||
    !isWeightArray(candidate) ||
    baseline.length !== candidate.length ||
    baseline.length === 0
  ) {
    return reject(Infinity, budget, "shape_mismatch");
  }

  const diffs = new Array(baseline.length);
  for (let i = 0; i < baseline.length; i++) {
    const base = baseline[i];
    const cand = candidate[i];
    if (
      typeof base !== "number" ||
      typeof cand !== "number" ||
      !(Number.isFinite(base) && Number.isFinite(cand))
    ) {
      return reject(Infinity, budget, "non_finite_weights");
    }
    diffs[i] = cand - base;
  }
  // Finite weights can still subtract past the largest finite number.
  // That move is wider than any finite radius, so it is a distance
  // rejection, not a weights rejection.
  if (diffs.some((d) => !Number.isFinite(d))) {
    return reject(Infinity, budget, "baseline_distance_exceeded");
  }
  const distance = scaledNorm(diffs);
  if (distance > rInvariant) return reject(distance, budget, "baseline_distance_exceeded");
  return { accepted: true, distance, remainingBudget: budget - cost, reason: "ok" };
}

/** Frobenius norm of a flat array: the "size" the weak, pre-repair check compared. */
export function frobeniusNorm(values) {
  if (!isWeightArray(values)) {
    throw new TypeError("frobeniusNorm expects an array or typed array of numbers");
  }
  const numbers = new Array(values.length);
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (typeof v !== "number") {
      throw new TypeError("frobeniusNorm expects an array or typed array of numbers");
    }
    if (Number.isNaN(v)) return NaN;
    numbers[i] = v;
  }
  if (numbers.some((v) => !Number.isFinite(v))) return Infinity;
  return scaledNorm(numbers);
}
