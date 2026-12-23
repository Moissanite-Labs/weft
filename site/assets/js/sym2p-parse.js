/**
 * Client-side SYM-2P positional parser (craft.md / build.md).
 *
 * Field widths follow weft/design/craft.md:136-145: role and action/state are
 * single bytes as two hex digits; the sequence ID is a four-digit decimal
 * packet number. Must stay in step with weft/runtime/telemetry/sym2p_codec.py.
 */

// Signed decimal with optional fraction and exponent (Python float repr can emit 1e-05).
const METRIC_VALUE = "-?\\d+(?:\\.\\d+)?(?:[eE][-+]?\\d+)?";
const METRIC_RE = new RegExp(`\\(([A-Za-z0-9_]+) (${METRIC_VALUE})\\)`, "g");
// The whole line, in the only form the encoder produces: two hex digits, colon,
// two hex digits, colon, four decimal digits, the payload, then either nothing
// or the 64-character hash. The hash covers the payload only, so the header and
// anything after the hash need this check to mean anything.
const LINE_RE = new RegExp(
  `:([0-9a-fA-F]{2}):([0-9a-fA-F]{2}):([0-9]{4})` +
    `(\\[s-exp(?: |(?: \\([A-Za-z0-9_]+ ${METRIC_VALUE}\\))+|)\\])` +
    `([0-9a-fA-F]{64})?`
);

function matchLine(line) {
  if (typeof line !== "string") return null;
  // ASCII whitespace only, matching the Python parser: trim() also removes
  // U+FEFF and U+00A0, which Python strip() keeps or reads differently.
  const trimmed = line.replace(/^[\t\n\v\f\r ]+|[\t\n\v\f\r ]+$/g, "");
  const match = LINE_RE.exec(trimmed);
  if (!match || match[0] !== trimmed) return null;
  return match;
}

export function parseSym2pLine(line) {
  const match = matchLine(line);
  if (!match) {
    throw new Error("SYM-2P line is malformed");
  }
  const role = parseInt(match[1], 16);
  const actionState = parseInt(match[2], 16);
  const sequence = parseInt(match[3], 10);
  const metrics = {};
  for (const metric of match[4].matchAll(METRIC_RE)) {
    const name = metric[1];
    if (Object.hasOwn(metrics, name)) {
      throw new Error(`SYM-2P metric ${name} appears more than once`);
    }
    const value = parseFloat(metric[2]);
    if (!Number.isFinite(value)) {
      throw new Error(`SYM-2P metric ${name} must be finite`);
    }
    // defineProperty, not assignment: "__proto__" is a valid metric name in
    // the Python codec, and assignment would set the prototype and drop it.
    Object.defineProperty(metrics, name, {
      value,
      enumerable: true,
      writable: true,
      configurable: true,
    });
  }
  return { role, actionState, sequence, metrics };
}

export async function digestSha256Hex(text) {
  if (typeof text !== "string") {
    throw new TypeError(`digestSha256Hex expects a string, got ${typeof text}`);
  }
  const data = new TextEncoder().encode(text);
  const hash = await crypto.subtle.digest("SHA-256", data);
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function verifySym2pLine(line) {
  const match = matchLine(line);
  if (!match) return false;
  const claimed = match[5] || "";
  // A line without a hash is unverified, not valid.
  if (claimed.length !== 64) return false;
  try {
    parseSym2pLine(line);
  } catch {
    return false;
  }
  const computed = await digestSha256Hex(match[4]);
  return claimed === computed;
}
