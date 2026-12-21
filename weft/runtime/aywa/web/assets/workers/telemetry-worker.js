/* SharedArrayBuffer-capable telemetry ingest worker (Codebase C7 / Interface I2).
   Enforces SHA-256 verification on every SYM-2P line before updating uniforms (#24 / P22). */

import { parseSym2pLine, verifySym2pLine } from "../../../../../../site/assets/js/sym2p-parse.js";

let sharedView = null;
let pollMs = 45000;
let pollTimer = null;
// Bumped on every accepted init and every poll start. A poll that finishes
// after a newer init or a newer poll does not post its stale result.
let generation = 0;

const MAX_TIMER_MS = 2147483647; // past this, setInterval clamps to about 1 ms

function isBuffer(value) {
  return (
    value instanceof ArrayBuffer ||
    (typeof SharedArrayBuffer !== "undefined" && value instanceof SharedArrayBuffer)
  );
}

// Returns an error message, or null when the init message is usable. The
// whole message is checked before any state changes, so a bad init leaves
// the previous polling untouched.
function checkInit(msg) {
  if (typeof msg.dataUrl !== "string") return "dataUrl must be an http(s) URL string";
  let url;
  try {
    url = new URL(msg.dataUrl);
  } catch {
    return "dataUrl must be an http(s) URL string";
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    return "dataUrl must be an http(s) URL string";
  }
  if (msg.pollMs !== undefined) {
    if (typeof msg.pollMs !== "number" || !Number.isFinite(msg.pollMs)) {
      return "pollMs must be a finite number of milliseconds";
    }
    if (msg.pollMs <= 0 || msg.pollMs > MAX_TIMER_MS) {
      return `pollMs must be above 0 and at most ${MAX_TIMER_MS}`;
    }
  }
  if (msg.sab !== undefined && msg.sab !== null) {
    if (!isBuffer(msg.sab)) return "sab must be an ArrayBuffer or SharedArrayBuffer";
    if (msg.sab.byteLength < 16 || msg.sab.byteLength % 4 !== 0) {
      return "sab must hold at least 16 bytes, a multiple of 4";
    }
  }
  return null;
}

function applyVerifiedMetrics(metrics, sequence) {
  if (sharedView) {
    const floats = new Float32Array(sharedView);
    if (metrics.active_nodes != null) floats[0] = metrics.active_nodes;
    if (metrics.tension != null) floats[1] = metrics.tension;
    if (metrics.gini != null) floats[3] = metrics.gini;
    floats[2] = performance.now() / 1000;
  }
  self.postMessage({
    type: "telemetry",
    hashValid: true,
    sequence,
    metrics,
  });
}

async function poll(dataUrl, gen) {
  try {
    const url = new URL(dataUrl);
    url.searchParams.set("t", String(Date.now()));
    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const text = await res.text();
    const line = text.split("\n").find((l) => l.trim().startsWith(":")) || "";
    if (!line) throw new Error("No telemetry packet in response");
    const parsed = parseSym2pLine(line);
    const verified = await verifySym2pLine(line);
    if (gen !== generation) return; // a newer init or poll superseded this one
    if (!verified) {
      const trimmed = line.trim();
      const payloadEnd = trimmed.lastIndexOf("]");
      const claimed = trimmed.slice(payloadEnd + 1, payloadEnd + 65);
      self.postMessage({
        type: "telemetry_rejected",
        reason: claimed.length !== 64 ? "missing_hash" : "hash_mismatch",
      });
      return;
    }
    // The hash proves the payload was not altered, not that its numbers are
    // usable. A sequence outside the four-digit field, or a used metric that
    // is not finite, is rejected instead of applied.
    const used = ["active_nodes", "tension", "gini"]
      .map((name) => parsed.metrics[name])
      .filter((value) => value != null);
    if (
      !Number.isInteger(parsed.sequence) ||
      parsed.sequence < 0 ||
      parsed.sequence > 9999 ||
      used.some((value) => !Number.isFinite(value))
    ) {
      self.postMessage({ type: "telemetry_rejected", reason: "invalid_values" });
      return;
    }
    applyVerifiedMetrics(parsed.metrics, parsed.sequence);
  } catch (err) {
    if (gen !== generation) return;
    self.postMessage({ type: "error", message: (err && err.message) || String(err) });
  }
}

self.onmessage = (event) => {
  const msg = (event && event.data) || {};
  if (msg.type !== "init") return;
  const problem = checkInit(msg);
  if (problem) {
    self.postMessage({ type: "error", message: problem });
    return;
  }
  if (msg.pollMs !== undefined) pollMs = msg.pollMs;
  sharedView = msg.sab ?? null;
  generation += 1;
  const gen = generation;
  poll(msg.dataUrl, gen);
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(() => {
    generation += 1;
    poll(msg.dataUrl, generation);
  }, pollMs);
};
