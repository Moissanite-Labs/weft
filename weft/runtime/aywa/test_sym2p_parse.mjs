// Round-trip tests for the browser SYM-2P parser (issue #13).
// Run: node --test weft/runtime/aywa/test_sym2p_parse.mjs
// Lives beside the Python codec (not under site/) so tests are not published by Pages.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import { digestSha256Hex, parseSym2pLine, verifySym2pLine } from "../../../site/assets/js/sym2p-parse.js";

const here = dirname(fileURLToPath(import.meta.url));

// Produced by sym2p_codec.encode_sym2p_line; also asserted in test_sym2p_codec.py.
const GOLDEN_LINE =
  ":0a:ff:0042[s-exp (state 0.92) (tension -0.14) (drift 1e-05)]" +
  "234aa42e75091af1892873ef83caebb0720ed6dbdee6bdc1538fd1c6efdb5757";

test("sequence is a decimal packet number, role/action are hex bytes", () => {
  const parsed = parseSym2pLine(GOLDEN_LINE);
  assert.equal(parsed.sequence, 42);
  assert.equal(parsed.role, 10);
  assert.equal(parsed.actionState, 255);
});

test("signed and exponent metrics survive", () => {
  assert.deepEqual(parseSym2pLine(GOLDEN_LINE).metrics, { state: 0.92, tension: -0.14, drift: 1e-5 });
});

test("hash verification matches the Python encoder", async () => {
  assert.equal(await verifySym2pLine(GOLDEN_LINE), true);
});

test("missing hash is not valid", async () => {
  assert.equal(await verifySym2pLine(":01:03:0001[s-exp (tension 0.14)]"), false);
});

test("tampered payload fails hash", async () => {
  assert.equal(await verifySym2pLine(GOLDEN_LINE.replace("0.92", "0.93")), false);
});

test("published seed line parses and verifies", async () => {
  const text = readFileSync(join(here, "web", "data", "telemetry.jsonl"), "utf8");
  const line = text.split("\n").find((l) => l.startsWith(":"));
  const parsed = parseSym2pLine(line);
  assert.deepEqual([parsed.role, parsed.actionState, parsed.sequence], [1, 3, 1]);
  assert.equal(await verifySym2pLine(line), true);
});

/** Mirrors weft-loom.js / telemetry-worker.js rejection gate (boolean, not { ok }). */
async function consumerAcceptsSym2pLine(line) {
  return await verifySym2pLine(line);
}

test("verifySym2pLine returns a boolean (not { ok })", async () => {
  const verified = await verifySym2pLine(GOLDEN_LINE);
  assert.equal(typeof verified, "boolean");
  assert.equal(verified, true);
  assert.equal(verified.ok, undefined);
});

test("consumer gate accepts correctly signed fixture and golden lines", async () => {
  assert.equal(await consumerAcceptsSym2pLine(GOLDEN_LINE), true);
  const seed = readFileSync(join(here, "web", "data", "telemetry.jsonl"), "utf8");
  const line = seed.split("\n").find((l) => l.trim().startsWith(":"));
  assert.equal(await consumerAcceptsSym2pLine(line), true);
});

test("consumer gate rejects missing or mismatched hash", async () => {
  assert.equal(await consumerAcceptsSym2pLine(":01:03:0001[s-exp (tension 0.14)]"), false);
  assert.equal(await consumerAcceptsSym2pLine(GOLDEN_LINE.replace("0.92", "0.93")), false);
});

test("treating verify result as verified.ok wrongly rejects valid packets", async () => {
  const verified = await verifySym2pLine(GOLDEN_LINE);
  assert.equal(!verified.ok, true);
  assert.equal(!verified, false);
});

test("parser rejects malformed lines the hash does not cover", async () => {
  const bad = [
    GOLDEN_LINE + "JUNK",
    ":0aXffY0042" + GOLDEN_LINE.slice(11),
    ":-a:ff:0042" + GOLDEN_LINE.slice(11),
    ":0a:ff:  42" + GOLDEN_LINE.slice(11),
    ":0a:ff:+042" + GOLDEN_LINE.slice(11),
  ];
  for (const line of bad) {
    assert.throws(() => parseSym2pLine(line), /malformed/);
    assert.equal(await verifySym2pLine(line), false);
  }
});

test("parser rejects duplicate and non-finite metrics", async () => {
  for (const payload of ["[s-exp (m 1) (m 2)]", "[s-exp (m 1e400)]", "[hello (m 1)]"]) {
    const digest = await digestSha256Hex(payload);
    const line = ":01:03:0001" + payload + digest;
    assert.throws(() => parseSym2pLine(line));
    assert.equal(await verifySym2pLine(line), false);
  }
});

test("a __proto__ metric is kept as a normal key", async () => {
  // The Python encoder emits this name; its pattern is [A-Za-z0-9_]+.
  const payload = "[s-exp (__proto__ 1.0) (tension 0.5)]";
  const line = ":01:03:0001" + payload + (await digestSha256Hex(payload));
  const parsed = parseSym2pLine(line);
  assert.deepEqual(Object.keys(parsed.metrics), ["__proto__", "tension"]);
  assert.equal(parsed.metrics["__proto__"], 1.0);
  assert.equal(Object.getPrototypeOf(parsed.metrics), Object.prototype);
  assert.equal(JSON.stringify(parsed.metrics), '{"__proto__":1,"tension":0.5}');
  assert.equal(await verifySym2pLine(line), true);
});

test("a duplicate __proto__ metric is rejected", async () => {
  const payload = "[s-exp (__proto__ 1) (__proto__ 2)]";
  const line = ":01:03:0001" + payload + (await digestSha256Hex(payload));
  assert.throws(() => parseSym2pLine(line), /appears more than once/);
  assert.equal(await verifySym2pLine(line), false);
});

test("digestSha256Hex requires a string", async () => {
  for (const bad of [123, null, ["a", "b"], { toString: () => "x" }]) {
    await assert.rejects(() => digestSha256Hex(bad), /expects a string/);
  }
});

test("metric values take ASCII digits only", async () => {
  for (const digits of ["\u0661\u0662\u0663", "\uff11\uff12", "\u0967"]) {
    const payload = `[s-exp (m ${digits})]`;
    const line = ":01:03:0001" + payload + (await digestSha256Hex(payload));
    assert.throws(() => parseSym2pLine(line), /malformed/);
    assert.equal(await verifySym2pLine(line), false);
  }
});

test("only ASCII whitespace wraps a line", async () => {
  for (const wrap of ["\u0085", "\u001c", "\ufeff", "\u00a0"]) {
    assert.throws(() => parseSym2pLine(wrap + GOLDEN_LINE + wrap), /malformed/);
    assert.equal(await verifySym2pLine(wrap + GOLDEN_LINE + wrap), false);
  }
  assert.equal(parseSym2pLine(" \t\r\n" + GOLDEN_LINE + "\n").sequence, 42);
  assert.equal(await verifySym2pLine(" \t\r\n" + GOLDEN_LINE + "\n"), true);
});
