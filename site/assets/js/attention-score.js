// Checked inputs for the reading score in attention.js.
//
// The score is a number from 0 (calm) to 1 (restless). Everything that
// sets it passes through here first: the ?restless= tuning value, the
// setup options, and the calm() call paper pages make. A bad value
// throws or is ignored at this door instead of entering the score,
// where a NaN would stay for the rest of the page load.

function requireNumber(value, name) {
  if (typeof value !== "number" || Number.isNaN(value)) {
    throw new TypeError(`${name} must be a number, got ${typeof value === "number" ? "NaN" : typeof value}`);
  }
  return value;
}

function requireFinite(value, name) {
  requireNumber(value, name);
  if (!Number.isFinite(value)) throw new TypeError(`${name} must be finite, got ${value}`);
  return value;
}

// Clamp to 0..1. Infinity clamps to the nearer end, as before. NaN and
// non-numbers throw: a NaN score never recovers on its own.
export function clamp01(value) {
  requireNumber(value, "clamp01 value");
  return value < 0 ? 0 : value > 1 ? 1 : value;
}

// Smooth ramp from 0 at a to 1 at b. The lower edge must sit below the
// upper edge; equal or reversed edges throw instead of dividing by
// zero or inverting the ramp.
export function smooth(a, b, value) {
  requireFinite(a, "smooth lower edge");
  requireFinite(b, "smooth upper edge");
  requireNumber(value, "smooth value");
  if (!(a < b)) throw new RangeError(`smooth needs its lower edge below its upper edge, got ${a} and ${b}`);
  const t = clamp01((value - a) / (b - a));
  return t * t * (3 - 2 * t);
}

const NUMBER_TEXT = /^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/;

// The ?restless=0.7 tuning value from a query string. Returns the
// pinned score clamped to 0..1, or null when the value is absent or
// malformed. A malformed value does not pin the score: the page reads
// the visitor as usual instead of sitting at calm.
export function pinnedRestless(search) {
  if (typeof search !== "string") {
    throw new TypeError(`pinnedRestless needs a query string, got ${typeof search}`);
  }
  const raw = new URLSearchParams(search).get("restless");
  if (raw === null) return null;
  const text = raw.trim();
  if (!NUMBER_TEXT.test(text)) return null;
  return clamp01(Number(text));
}

// Setup options for setupAttention. motion and panel default to true
// and must be booleans when given, so the string "false" cannot turn
// them on. An unknown option name throws, so a misspelling cannot
// silently keep the default.
export function attentionOptions(options) {
  if (options === undefined) return { motion: true, panel: true };
  if (typeof options !== "object" || options === null || Array.isArray(options)) {
    throw new TypeError(`attention options must be an object, got ${options === null ? "null" : typeof options}`);
  }
  const read = { motion: true, panel: true };
  for (const key of Object.keys(options)) {
    if (key !== "motion" && key !== "panel") {
      throw new TypeError(`unknown attention option: ${key}`);
    }
    if (options[key] !== undefined) {
      if (typeof options[key] !== "boolean") {
        throw new TypeError(`attention option ${key} must be a boolean, got ${typeof options[key]}`);
      }
      read[key] = options[key];
    }
  }
  return read;
}

// The score after calm(to): the lower of the current score and the
// target, clamped to 0..1. Calm never raises the score, and a
// non-finite target throws instead of poisoning it.
export function calmTarget(current, to) {
  requireFinite(current, "current score");
  requireFinite(to, "calm target");
  return Math.min(clamp01(current), clamp01(to));
}

// Words in a passage, and the seconds on screen that count as having
// read it: a lenient ten words a second, with a floor so short
// passages still need a moment.
export function countWords(text) {
  if (typeof text !== "string") {
    throw new TypeError(`countWords needs a string, got ${typeof text}`);
  }
  return (text.match(/\S+/g) || []).length;
}

export function readingNeed(words) {
  requireFinite(words, "word count");
  if (!Number.isInteger(words) || words < 0) {
    throw new RangeError(`word count must be a whole number at or above 0, got ${words}`);
  }
  return Math.max(1.2, words / 10);
}
