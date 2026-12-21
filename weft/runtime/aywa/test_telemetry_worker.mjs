import assert from "node:assert/strict";
import crypto from "node:crypto";
import test from "node:test";

// The worker reads `self`, `fetch` and the timers from its global scope, so
// stub them before importing it. State carries across tests in file order;
// every test starts from its own init message.
const posted = [];
const timers = [];
let fetchImpl = async () => ({ ok: true, status: 200, text: async () => "" });
const fetched = [];

globalThis.self = { postMessage: (msg) => posted.push(msg) };
globalThis.fetch = (url) => {
  fetched.push(String(url));
  return fetchImpl(url);
};
globalThis.setInterval = (fn, ms) => {
  timers.push({ fn, ms });
  return timers.length;
};
globalThis.clearInterval = () => {};

await import("./web/assets/workers/telemetry-worker.js");

function line(payload, sequence = "0042") {
  const hash = crypto.createHash("sha256").update(payload).digest("hex");
  return `:0a:ff:${sequence}${payload}${hash}`;
}

const GOOD = line("[s-exp (active_nodes 19) (tension 0.2) (gini 0.3)]");

async function settle() {
  await new Promise((resolve) => setTimeout(resolve, 50));
}

async function send(msg) {
  posted.length = 0;
  timers.length = 0;
  fetched.length = 0;
  self.onmessage({ data: msg });
  await settle();
  return { posted: [...posted], timers: [...timers], fetched: [...fetched] };
}

function serve(body) {
  fetchImpl = async () => ({ ok: true, status: 200, text: async () => body });
}

test("a valid init polls once, sets the timer, and writes the shared floats", async () => {
  serve(GOOD);
  const sab = new SharedArrayBuffer(64);
  const r = await send({ type: "init", dataUrl: "https://example.test/t.txt", pollMs: 60000, sab });
  assert.equal(r.fetched.length, 1);
  assert.match(r.fetched[0], /^https:\/\/example\.test\/t\.txt\?t=\d+$/);
  assert.deepEqual(r.timers.map((t) => t.ms), [60000]);
  assert.deepEqual(r.posted, [
    { type: "telemetry", hashValid: true, sequence: 42, metrics: { active_nodes: 19, tension: 0.2, gini: 0.3 } },
  ]);
  const floats = new Float32Array(sab);
  assert.equal(floats[0], 19);
  assert.ok(Math.abs(floats[1] - 0.2) < 1e-6);
  assert.ok(floats[2] > 0);
  assert.ok(Math.abs(floats[3] - 0.3) < 1e-6);
});

test("a bad pollMs is refused with one error, no fetch and no timer", async () => {
  serve(GOOD);
  for (const pollMs of [-5, 0, "60000", NaN, Infinity, 3000000000, null, true]) {
    const r = await send({ type: "init", dataUrl: "https://example.test/t.txt", pollMs });
    assert.equal(r.posted.length, 1, String(pollMs));
    assert.equal(r.posted[0].type, "error", String(pollMs));
    assert.equal(r.fetched.length, 0, String(pollMs));
    assert.equal(r.timers.length, 0, String(pollMs));
  }
});

test("a bad dataUrl is refused and does not leave a repeating error timer", async () => {
  serve(GOOD);
  for (const dataUrl of [123, null, undefined, "", "not a url", "javascript:alert(1)", "file:///etc/passwd"]) {
    const r = await send({ type: "init", dataUrl, pollMs: 60000 });
    assert.equal(r.posted.length, 1, String(dataUrl));
    assert.equal(r.posted[0].type, "error", String(dataUrl));
    assert.equal(r.fetched.length, 0, String(dataUrl));
    assert.equal(r.timers.length, 0, String(dataUrl));
  }
});

test("a bad sab is refused instead of dropping or silently skipping the write", async () => {
  serve(GOOD);
  for (const sab of [{ byteLength: 64 }, new ArrayBuffer(18), new ArrayBuffer(8), "buffer", 64]) {
    const r = await send({ type: "init", dataUrl: "https://example.test/t.txt", pollMs: 60000, sab });
    assert.equal(r.posted.length, 1);
    assert.equal(r.posted[0].type, "error");
    assert.equal(r.fetched.length, 0);
    assert.equal(r.timers.length, 0);
  }
  // Null and absent sab still poll and post, with no shared write.
  for (const sab of [null, undefined]) {
    const r = await send({ type: "init", dataUrl: "https://example.test/t.txt", pollMs: 60000, sab });
    assert.equal(r.posted[0].type, "telemetry");
    assert.equal(r.timers.length, 1);
  }
});

test("a packet with unusable values is rejected, not applied", async () => {
  const sab = new SharedArrayBuffer(64);
  // The sequence is a valid four digits. The parser on main refuses a
  // non-finite metric before the worker guard runs, so the rejection
  // arrives as one error post and nothing is written.
  serve(line("[s-exp (active_nodes 1e999) (tension -1e999) (gini 0.3)]"));
  let r = await send({ type: "init", dataUrl: "https://example.test/t.txt", pollMs: 60000, sab });
  assert.deepEqual(r.posted, [
    { type: "error", message: "SYM-2P metric active_nodes must be finite" },
  ]);
  assert.deepEqual([...new Float32Array(sab).slice(0, 4)], [0, 0, 0, 0]);

  serve(line("[s-exp (tension 1e999)]"));
  r = await send({ type: "init", dataUrl: "https://example.test/t.txt", pollMs: 60000, sab });
  assert.deepEqual(r.posted, [
    { type: "error", message: "SYM-2P metric tension must be finite" },
  ]);
  assert.deepEqual([...new Float32Array(sab).slice(0, 4)], [0, 0, 0, 0]);

  // Negative tension is a real reading in the golden line and stays accepted.
  serve(line("[s-exp (tension -0.14)]", "0007"));
  r = await send({ type: "init", dataUrl: "https://example.test/t.txt", pollMs: 60000, sab });
  assert.equal(r.posted[0].type, "telemetry");
  assert.equal(r.posted[0].sequence, 7);
});

test("a hash mismatch still reports telemetry_rejected", async () => {
  serve(`:0a:ff:0042[s-exp (tension 0.2)]${"0".repeat(64)}`);
  const r = await send({ type: "init", dataUrl: "https://example.test/t.txt", pollMs: 60000 });
  assert.deepEqual(r.posted, [{ type: "telemetry_rejected", reason: "hash_mismatch" }]);
});

test("a poll finishing after a newer init does not post its stale result", async () => {
  let release;
  fetchImpl = () =>
    new Promise((resolve) => {
      release = () => resolve({ ok: true, status: 200, text: async () => GOOD });
    });
  posted.length = 0;
  self.onmessage({ data: { type: "init", dataUrl: "https://example.test/old.txt", pollMs: 60000 } });
  const releaseOld = release;
  serve(line("[s-exp (active_nodes 3)]", "0009"));
  const r = await send({ type: "init", dataUrl: "https://example.test/new.txt", pollMs: 60000 });
  assert.equal(r.posted[0].sequence, 9);
  posted.length = 0;
  releaseOld();
  await settle();
  assert.deepEqual(posted, []);
});

test("null and unknown messages are ignored", async () => {
  serve(GOOD);
  posted.length = 0;
  timers.length = 0;
  fetched.length = 0;
  self.onmessage(null);
  self.onmessage({});
  self.onmessage({ data: null });
  self.onmessage({ data: { type: "stop" } });
  await settle();
  assert.deepEqual(posted, []);
  assert.equal(timers.length, 0);
  assert.equal(fetched.length, 0);
});
