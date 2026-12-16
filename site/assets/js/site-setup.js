// Small pure helpers for site.js. The page script wires the theme, the
// hero loom, and the demos. One broken piece must not stop the rest,
// and malformed colour or pointer input must not poison the loom.

// Run each [name, setup] pair in order. A setup that throws is recorded
// by name and the later setups still run. The whole list is checked
// before anything runs, so a malformed list starts nothing. Setups are
// synchronous: a setup that returns a promise is recorded as a failure.
export function runSetups(entries) {
  if (!Array.isArray(entries)) throw new TypeError("setups must be an array");
  const names = new Set();
  for (const entry of entries) {
    if (!Array.isArray(entry) || entry.length !== 2) {
      throw new TypeError("each setup must be a [name, function] pair");
    }
    const [name, setup] = entry;
    if (typeof name !== "string" || name.trim() === "") {
      throw new TypeError("setup name must be a non-empty string");
    }
    if (typeof setup !== "function") throw new TypeError(`setup ${name} must be a function`);
    if (names.has(name)) throw new RangeError(`duplicate setup name: ${name}`);
    names.add(name);
  }
  const started = [];
  const failures = [];
  for (const [name, setup] of entries) {
    try {
      const result = setup();
      if (result && typeof result.then === "function") {
        result.catch(() => {});
        failures.push({ name, message: "setup returned a promise; setups must be synchronous" });
      } else {
        started.push(name);
      }
    } catch (err) {
      failures.push({ name, message: err instanceof Error ? err.message : String(err) });
    }
  }
  return { started, failures };
}

// Read a #rgb or #rrggbb colour. Anything else returns null, so the
// caller can skip a paint instead of writing NaN channels as black.
export function hexToRgb(value) {
  if (typeof value !== "string") return null;
  const m = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.exec(value.trim());
  if (!m) return null;
  const v = m[1].length === 3 ? m[1].split("").map((c) => c + c).join("") : m[1];
  return [parseInt(v.slice(0, 2), 16), parseInt(v.slice(2, 4), 16), parseInt(v.slice(4, 6), 16)];
}

// Clamp to 0..1. NaN and non-numbers read as 0, and the infinities
// clamp to the ends, so one bad reading cannot turn the loom mood
// into NaN for good.
export function clamp01(value) {
  if (typeof value !== "number" || Number.isNaN(value)) return 0;
  return value < 0 ? 0 : value > 1 ? 1 : value;
}

// Seconds since the last frame, clamped to 0..0.05. The first frame
// and a timestamp that goes backwards both give 0.
export function frameStepSeconds(lastT, t) {
  if (!Number.isFinite(lastT) || !Number.isFinite(t) || lastT <= 0) return 0;
  const dt = (t - lastT) / 1000;
  return dt < 0 ? 0 : dt > 0.05 ? 0.05 : dt;
}

export function isFinitePair(x, y) {
  return Number.isFinite(x) && Number.isFinite(y);
}

// ev.target.closest(selector), or null when the target has no closest.
export function closestFrom(target, selector) {
  if (!target || typeof target.closest !== "function") return null;
  return target.closest(selector);
}

// Read the gate radius input. A blank or malformed value falls back
// instead of reading as 0 or NaN.
export function radiusValue(value, fallback) {
  if (!Number.isFinite(fallback) || fallback <= 0) {
    throw new TypeError("radius fallback must be a finite number above 0");
  }
  const v = typeof value === "string" && value.trim() !== "" ? Number(value) : NaN;
  return Number.isFinite(v) && v > 0 ? v : fallback;
}
