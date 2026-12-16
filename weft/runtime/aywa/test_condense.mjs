// Condense guard (issue #96): the level clamp and the passage-key hash.
// Run: node --test weft/runtime/aywa/test_condense.mjs
// The clamp is the guard the PR 93 review caught missing on the
// ?condense= path: a negative level left passages at -1 while the panel
// showed 0. These tests pin the helper every call site uses, including
// its NaN case. The fnv vectors pin the hash the key check in
// scripts/check_condensed.py recomputes in Python.
// condense.js imports attention.js, which starts itself on the next
// microtask unless held, so this test holds it first, like papers.js does.
import { test } from "node:test";
import assert from "node:assert/strict";
import { holdAttention } from "../../../site/assets/js/attention.js";
import { blockVersions, clamp, fnv, loadCondensed, savedLevel, sectionTexts, setupCondense } from "../../../site/assets/js/condense.js";

holdAttention();

test("clamp keeps levels inside their range", () => {
  assert.equal(clamp(-1, 0, 3), 0);
  assert.equal(clamp(4, 0, 3), 3);
  assert.equal(clamp(2, 0, 3), 2);
  assert.equal(clamp(0, 0, 5), 0);
  assert.equal(clamp(5, 0, 5), 5);
  assert.equal(clamp(6, 0, 5), 5);
});

test("clamp sends a bad level to the floor, never NaN", () => {
  assert.equal(clamp(NaN, 0, 3), 0);
  assert.equal(clamp(NaN, 0, 5), 0);
  assert.ok(!Number.isNaN(clamp(NaN, 0, 3)));
});

test("fnv matches the known vectors", () => {
  assert.equal(fnv(""), "811c9dc5");
  assert.equal(fnv("hello world"), "d58b3fa7");
  assert.equal(
    fnv("C7 · The browser field. A WebGPU renderer, with a Canvas2D fallback, draws live state as a field of cells."),
    "da024371",
  );
  assert.equal(fnv("a — b"), "5c819336");
});

test("fnv is stable and separates texts", () => {
  assert.equal(fnv("one line per section"), fnv("one line per section"));
  assert.notEqual(fnv("one line per section"), fnv("one line per sectoin"));
});

test("clamp refuses wrong types and reversed bounds", () => {
  for (const v of ["2", null, true, {}, [2], undefined]) {
    assert.throws(() => clamp(v, 0, 3), TypeError, String(v));
  }
  assert.throws(() => clamp(2, "0", 3), TypeError);
  assert.throws(() => clamp(2, 0, "3"), TypeError);
  assert.throws(() => clamp(2, NaN, 3), TypeError);
  assert.throws(() => clamp(2, 0, Infinity), TypeError);
  assert.throws(() => clamp(2, 3, 0), RangeError);
  assert.equal(clamp(Infinity, 0, 3), 3);
  assert.equal(clamp(-Infinity, 0, 3), 0);
});

test("fnv refuses non-strings instead of hashing them as empty", () => {
  for (const v of [123, true, null, undefined, ["a"], { length: 2 }]) {
    assert.throws(() => fnv(v), TypeError, String(v));
  }
});

test("a saved level restores as an integer in range, or the floor", () => {
  assert.equal(savedLevel(2, 5), 2);
  assert.equal(savedLevel(2.5, 5), 2);
  assert.equal(savedLevel(2.9, 3), 2);
  assert.equal(savedLevel(-1, 5), 0);
  assert.equal(savedLevel(99, 5), 5);
  assert.equal(savedLevel(2 ** 32 + 2, 3), 3);
  for (const v of ["2", true, null, undefined, NaN, Infinity, {}]) {
    assert.equal(savedLevel(v, 5), 0, String(v));
  }
});

test("block entries must be three non-blank strings", () => {
  const data = { blocks: { aa: ["a", "b", "c"] } };
  assert.deepEqual(blockVersions(data, "aa"), ["a", "b", "c"]);
  assert.equal(blockVersions(data, "bb"), null);
  assert.equal(blockVersions({ blocks: { aa: [1, null, true] } }, "aa"), null);
  assert.equal(blockVersions({ blocks: { aa: ["", "", "  "] } }, "aa"), null);
  assert.equal(blockVersions({ blocks: { aa: ["a", "b"] } }, "aa"), null);
  assert.equal(blockVersions({ blocks: {} }, "toString"), null);
  assert.equal(blockVersions(null, "aa"), null);
  assert.equal(blockVersions({ blocks: [] }, "aa"), null);
});

test("section entries need own headings, tldr and eli5 strings", () => {
  const heads = ["a", "b", "c", "d", "e"];
  const data = { headings: { intro: heads }, tldr: { intro: "short" }, eli5: { intro: "simple" } };
  assert.deepEqual(sectionTexts(data, "intro"), { heads, tldr: "short", eli5: "simple" });
  // A section id that names an inherited property borrows nothing.
  const borrowed = { headings: { toString: heads }, tldr: {}, eli5: {} };
  assert.equal(sectionTexts(borrowed, "toString"), null);
  assert.equal(sectionTexts(data, "__proto__"), null);
  assert.equal(sectionTexts({ ...data, tldr: { intro: 42 } }, "intro"), null);
  assert.equal(sectionTexts({ ...data, eli5: { intro: "  " } }, "intro"), null);
  assert.equal(sectionTexts({ ...data, headings: { intro: [1, 2, 3, 4, 5] } }, "intro"), null);
  assert.equal(sectionTexts(null, "intro"), null);
});

test("loadCondensed refuses malformed shapes and keeps valid data", async () => {
  const url = new URL("https://example.test/condensed.json");
  const realFetch = globalThis.fetch;
  try {
    for (const payload of [{ blocks: "abc" }, { blocks: [] }, { blocks: 123 }, { blocks: null },
      { blocks: {}, headings: [] }, { blocks: {}, tldr: "x" }, ["x"], "x", 42, null]) {
      globalThis.fetch = async () => ({ ok: true, json: async () => payload });
      assert.equal(await loadCondensed(url), null, JSON.stringify(payload));
    }
    const good = { version: 1, blocks: { aa: ["a", "b", "c"] }, headings: {}, tldr: {}, eli5: {} };
    globalThis.fetch = async () => ({ ok: true, json: async () => good });
    assert.equal(await loadCondensed(url), good);
    globalThis.fetch = async () => ({ ok: false, json: async () => good });
    assert.equal(await loadCondensed(url), null);
    globalThis.fetch = async () => { throw new Error("offline"); };
    assert.equal(await loadCondensed(url), null);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("setupCondense refuses malformed arguments at the door", () => {
  assert.throws(() => setupCondense(null, { blocks: [] }), TypeError);
  assert.throws(() => setupCondense({ blocks: [] }, { blocks: [] }), TypeError);
  assert.throws(() => setupCondense({ blocks: {} }, null), TypeError);
  assert.throws(() => setupCondense({ blocks: {} }, { blocks: "x" }), TypeError);
  assert.equal(setupCondense({ blocks: {} }, { blocks: [] }), false);
});
