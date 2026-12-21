import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import { layoutCells } from "../../../site/assets/js/cell-layout.js";
import { LAYERS, LOCUS_LAYERS, WeftLoomEngine, labelMetrics, layerHue, packCellRecords } from "./web/assets/js/weft-loom.js";

const wgsl = fs.readFileSync(new URL("./web/assets/shaders/dashboard_layout.wgsl", import.meta.url), "utf8");
const repos = JSON.parse(
  fs.readFileSync(new URL("./web/data/moissanite_telemetry.json", import.meta.url), "utf8"),
).repositories;

test("struct Cell in the shader is four 16-byte vectors (64 bytes), matching packCellRecords", () => {
  const body = wgsl.match(/struct Cell \{([\s\S]*?)\};/)[1];
  const fields = [...body.matchAll(/(\w+)\s*:\s*(vec4<f32>|vec4<u32>)/g)].map((m) => m[1]);
  assert.deepEqual(fields, ["rect", "style", "info", "chars"]);
});

test("packCellRecords writes centre, half side, value, layer and label where the shader reads them", () => {
  const { options } = labelMetrics(1200);
  const L = layoutCells(repos.map((r) => ({ weight: r.commits, labelLength: r.name.length })), { width: 1200, height: 700 }, options);
  const n = repos.length;
  const dyn = { hue: repos.map((_, i) => i / n), emphasis: new Array(n).fill(1), hover: new Array(n).fill(0) };
  const buf = packCellRecords(L, repos, dyn);
  assert.equal(buf.byteLength, 32 * 64);
  const f = new Float32Array(buf);
  const u = new Uint32Array(buf);
  L.cells.forEach((c, i) => {
    const o = i * 16;
    assert.ok(Math.abs(f[o] - c.x) < 1e-3 && Math.abs(f[o + 1] - c.y) < 1e-3);
    assert.ok(Math.abs(f[o + 2] - c.half) < 1e-3);
    assert.equal(f[o + 9], repos[c.index].commits);
    assert.equal(f[o + 11], LAYERS.indexOf(repos[c.index].layer));
    const name = repos[c.index].name.toUpperCase().slice(0, 16);
    assert.equal(f[o + 8], name.length);
    const chars = [];
    for (let k = 0; k < name.length; k++) chars.push((u[o + 12 + (k >> 2)] >>> (8 * (k & 3))) & 255);
    assert.equal(String.fromCharCode(...chars), name);
  });
});

test("every fixture layer has a hue and every locus maps to known layers", () => {
  for (const r of repos) assert.ok(LAYERS.includes(r.layer), r.layer);
  for (const set of LOCUS_LAYERS) for (const l of set) assert.ok(LAYERS.includes(l));
  const hues = LAYERS.map((_, k) => layerHue(0.95, k));
  assert.ok(hues.every((h) => h >= 0 && h < 1));
  assert.equal(new Set(hues.map((h) => h.toFixed(6))).size, LAYERS.length);
});

test("layerHue and labelMetrics refuse bad shapes and keep valid wrapping and the phone cut", () => {
  assert.throws(() => layerHue(NaN, 1), TypeError);
  assert.throws(() => layerHue("0.5", 1), TypeError);
  assert.throws(() => layerHue(0, 1.5), TypeError);
  assert.throws(() => layerHue(0, LAYERS.length), RangeError);
  assert.throws(() => layerHue(0, -1), RangeError);
  assert.ok(Math.abs(layerHue(1.95, 0) - 0.95) < 1e-12);
  assert.throws(() => labelMetrics(NaN), TypeError);
  assert.throws(() => labelMetrics("500"), TypeError);
  assert.throws(() => labelMetrics(-1), RangeError);
  assert.equal(labelMetrics(599).glyphPx, 1);
  assert.equal(labelMetrics(600).glyphPx, 1.4);
  assert.equal(labelMetrics(0).glyphPx, 1);
});

test("packCellRecords refuses records that would pack NaN or wrong values", () => {
  const cell = (over = {}) => ({ x: 10, y: 10, half: 5, labelW: 20, index: 0, ...over });
  const repo = (over = {}) => ({ name: "weft", tension: 0.2, prs: 2, commits: 10, layer: "ledger", ...over });
  const dyn = (over = {}) => ({ hue: [0.5], emphasis: [1], hover: [0], ...over });
  const pack = (l, r, d) => packCellRecords(l, r, d);
  assert.throws(() => pack(null, [repo()], dyn()), TypeError);
  assert.throws(() => pack({ cells: [cell({ x: NaN })] }, [repo()], dyn()), TypeError);
  assert.throws(() => pack({ cells: [cell({ half: 0 })] }, [repo()], dyn()), RangeError);
  assert.throws(() => pack({ cells: [cell({ labelW: -1 })] }, [repo()], dyn()), RangeError);
  assert.throws(() => pack({ cells: [cell({ index: 1 })] }, [repo()], dyn()), RangeError);
  assert.throws(() => pack({ cells: [cell(), cell()] }, [repo()], dyn()), RangeError);
  assert.throws(
    () => pack({ cells: Array.from({ length: 33 }, () => cell()) }, [repo()], dyn()),
    RangeError,
  );
  assert.throws(() => pack({ cells: [cell()] }, [repo({ name: 123 })], dyn()), TypeError);
  assert.throws(() => pack({ cells: [cell()] }, [repo({ layer: "bogus" })], dyn()), RangeError);
  assert.throws(() => pack({ cells: [cell()] }, [repo({ tension: "0.9" })], dyn()), TypeError);
  assert.throws(() => pack({ cells: [cell()] }, [repo({ commits: -10 })], dyn()), RangeError);
  assert.throws(() => pack({ cells: [cell()] }, [repo({ prs: 1.5 })], dyn()), TypeError);
  assert.throws(() => pack({ cells: [cell()] }, [repo()], dyn({ hue: [NaN] })), TypeError);
  assert.throws(
    () => pack({ cells: [cell()] }, [repo()], { hue: [], emphasis: [], hover: [] }),
    TypeError,
  );
  // Zero commits keeps the current prs value, and an empty layout packs zeros.
  const f = new Float32Array(pack({ cells: [cell()] }, [repo({ commits: 0, prs: 3 })], dyn()));
  assert.equal(f[6], 3);
  assert.equal(f[9], 0);
  const empty = new Float32Array(pack({ cells: [] }, [], { hue: [], emphasis: [], hover: [] }));
  assert.ok(empty.every((v) => v === 0));
});

test("setLocusMode refuses a fractional, string, or out-of-range mode", () => {
  const eng = Object.create(WeftLoomEngine.prototype);
  eng.repositories = [{ layer: "ledger" }, { layer: "substrate" }];
  eng.dyn = { hue: [], emphasis: [], hover: [], emphasisTarget: [] };
  eng.locusMode = 0;
  assert.throws(() => eng.setLocusMode(2.5), TypeError);
  assert.throws(() => eng.setLocusMode("3"), TypeError);
  assert.throws(() => eng.setLocusMode(NaN), TypeError);
  assert.throws(() => eng.setLocusMode(6), RangeError);
  assert.equal(eng.locusMode, 0);
  eng.setLocusMode(4);
  assert.equal(eng.locusMode, 4);
  assert.deepEqual(eng.dyn.emphasisTarget, [1, 0.28]);
});

function fakeEngine() {
  const eng = Object.create(WeftLoomEngine.prototype);
  eng.state = {
    source: "fixture",
    active_nodes: 19,
    org_tension: 0.2053,
    gini_index: 0.2167,
    rejected_packets: 0,
    velocities: [0.28],
  };
  eng.repositories = [];
  eng.dyn = { hue: [], emphasis: [], hover: [], emphasisTarget: [] };
  eng.locusMode = 0;
  eng.hudEl = { textContent: "" };
  return eng;
}

async function loadSeed(eng, data) {
  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: true, json: async () => data });
  try {
    await eng.loadSeedJson();
  } finally {
    globalThis.fetch = realFetch;
  }
}

test("a well formed seed applies, and zero commits keeps the current velocity", async () => {
  const eng = fakeEngine();
  await loadSeed(eng, {
    source: "live",
    active_nodes: 20,
    org_tension: 0.3,
    gini_index: 0.4,
    repositories: [
      { name: "a", layer: "ledger", tension: 0.2, prs: 1, commits: 0 },
      { name: "b", layer: "substrate", tension: 0.1, prs: 0, commits: 50 },
    ],
  });
  assert.equal(eng.state.source, "live");
  assert.equal(eng.state.active_nodes, 20);
  assert.equal(eng.state.org_tension, 0.3);
  assert.equal(eng.state.gini_index, 0.4);
  assert.deepEqual(eng.state.velocities, [0.2, 1]);
  assert.equal(eng.repositories.length, 2);
  assert.deepEqual(eng.dyn.hover, [0, 0]);
  assert.deepEqual(eng.dyn.emphasisTarget, [1, 1]);
});

test("a malformed seed applies none of its fields", async () => {
  const repo = { name: "a", layer: "ledger", tension: 0.2, prs: 1, commits: 10 };
  const badSeeds = [
    null,
    [1, 2],
    { source: { x: 1 }, active_nodes: 20 },
    { source: "", active_nodes: 20 },
    { active_nodes: "19" },
    { active_nodes: 19.5 },
    { active_nodes: -5 },
    { org_tension: "0.5" },
    { org_tension: Infinity },
    { gini_index: NaN },
    { gini_index: null },
    { repositories: "nope" },
    { repositories: [null, repo] },
    { repositories: [{ ...repo, name: 123 }] },
    { repositories: [{ ...repo, layer: "bogus" }] },
    { repositories: [{ ...repo, tension: "0.2" }] },
    { repositories: [{ ...repo, commits: "10" }] },
    { repositories: [{ ...repo, commits: -3 }] },
    { repositories: [{ ...repo, prs: 1.5 }] },
    // One good field does not rescue a bad one.
    { source: "live", active_nodes: 20, repositories: [null] },
  ];
  for (const seed of badSeeds) {
    const eng = fakeEngine();
    const before = structuredClone(eng.state);
    await loadSeed(eng, seed);
    assert.deepEqual(eng.state, before, JSON.stringify(seed));
    assert.deepEqual(eng.repositories, [], JSON.stringify(seed));
    assert.deepEqual(eng.dyn.hover, [], JSON.stringify(seed));
    // The failure message still works on the kept state.
    eng.reportTelemetryFailure("x");
    assert.match(eng.hudEl.textContent, /tension=0\.2053/);
  }
});

test("a verified packet applies and writes the same HUD line", () => {
  const eng = fakeEngine();
  eng.applyVerifiedSym2pPacket({ sequence: 2, metrics: { active_nodes: 20, tension: 0.3, gini: 0.4 } });
  assert.equal(eng.state.active_nodes, 20);
  assert.equal(eng.state.org_tension, 0.3);
  assert.equal(eng.state.gini_index, 0.4);
  assert.equal(
    eng.hudEl.textContent,
    "SYM-2P verified (#0002) | source=fixture | nodes=20 | tension=0.3000 | gini=0.4000",
  );
  // A packet with no metrics keeps the readings.
  eng.applyVerifiedSym2pPacket({ sequence: 9999, metrics: {} });
  assert.match(eng.hudEl.textContent, /#9999/);
  assert.equal(eng.state.org_tension, 0.3);
});

test("a malformed packet throws by name and leaves the state untouched", () => {
  const badPackets = [
    [null, TypeError],
    [{ sequence: 2, metrics: null }, TypeError],
    [{ metrics: { tension: 0.3 } }, TypeError],
    [{ sequence: "x", metrics: {} }, TypeError],
    [{ sequence: -1, metrics: {} }, RangeError],
    [{ sequence: 10000, metrics: {} }, RangeError],
    [{ sequence: 2, metrics: { tension: "0.9" } }, TypeError],
    [{ sequence: 2, metrics: { tension: Infinity } }, TypeError],
    [{ sequence: 2, metrics: { gini: NaN } }, TypeError],
    [{ sequence: 2, metrics: { active_nodes: 19.5 } }, TypeError],
    [{ sequence: 2, metrics: { active_nodes: -3 } }, RangeError],
  ];
  for (const [packet, errorType] of badPackets) {
    const eng = fakeEngine();
    const before = structuredClone(eng.state);
    assert.throws(() => eng.applyVerifiedSym2pPacket(packet), errorType, JSON.stringify(packet));
    assert.deepEqual(eng.state, before, JSON.stringify(packet));
    assert.equal(eng.hudEl.textContent, "");
  }
});
