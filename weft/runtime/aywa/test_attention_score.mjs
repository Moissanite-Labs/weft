import assert from "node:assert/strict";
import test from "node:test";
import {
  attentionOptions,
  calmTarget,
  clamp01,
  countWords,
  pinnedRestless,
  readingNeed,
  smooth,
} from "../../../site/assets/js/attention-score.js";

test("pinnedRestless pins a well-formed number and ignores a malformed one", () => {
  assert.equal(pinnedRestless("?restless=0.7"), 0.7);
  assert.equal(pinnedRestless("?attn&restless=0"), 0);
  assert.equal(pinnedRestless("?restless=1"), 1);
  assert.equal(pinnedRestless("?restless=2"), 1);
  assert.equal(pinnedRestless("?restless=-1"), 0);
  assert.equal(pinnedRestless("?restless=.5"), 0.5);
  assert.equal(pinnedRestless("?restless=1e-1"), 0.1);
  // Malformed values do not pin the score at calm.
  for (const search of ["", "?attn", "?restless=", "?restless=junk", "?restless=0.7junk", "?restless=0x1", "?restless=Infinity", "?restless=NaN"]) {
    assert.equal(pinnedRestless(search), null, search);
  }
  for (const bad of [123, null, undefined, true, {}]) {
    assert.throws(() => pinnedRestless(bad), TypeError);
  }
});

test("attentionOptions defaults, reads booleans, and refuses the rest", () => {
  assert.deepEqual(attentionOptions(), { motion: true, panel: true });
  assert.deepEqual(attentionOptions({}), { motion: true, panel: true });
  assert.deepEqual(attentionOptions({ motion: false, panel: false }), { motion: false, panel: false });
  assert.deepEqual(attentionOptions({ panel: false }), { motion: true, panel: false });
  assert.throws(() => attentionOptions({ motion: "false" }), TypeError);
  assert.throws(() => attentionOptions({ panel: 0 }), TypeError);
  assert.throws(() => attentionOptions({ motions: false }), TypeError);
  for (const bad of [null, true, "motion", []]) {
    assert.throws(() => attentionOptions(bad), TypeError);
  }
});

test("calmTarget lowers the score and refuses a poisoned target", () => {
  assert.equal(calmTarget(0.8, 0), 0);
  assert.equal(calmTarget(0.8, 0.5), 0.5);
  assert.equal(calmTarget(0.3, 0.9), 0.3);
  assert.equal(calmTarget(0.8, 2), 0.8);
  assert.equal(calmTarget(0.8, -1), 0);
  for (const bad of [NaN, Infinity, -Infinity, "0.5", null, true, undefined]) {
    assert.throws(() => calmTarget(0.8, bad), TypeError);
  }
  assert.throws(() => calmTarget(NaN, 0), TypeError);
});

test("clamp01 and smooth keep their shape and refuse NaN", () => {
  assert.equal(clamp01(-0.5), 0);
  assert.equal(clamp01(0.25), 0.25);
  assert.equal(clamp01(1.5), 1);
  assert.equal(clamp01(Infinity), 1);
  assert.equal(clamp01(-Infinity), 0);
  for (const bad of [NaN, "0.5", null, true, undefined]) {
    assert.throws(() => clamp01(bad), TypeError);
  }
  assert.equal(smooth(0, 1, 0), 0);
  assert.equal(smooth(0, 1, 0.5), 0.5);
  assert.equal(smooth(0, 1, 1), 1);
  assert.equal(smooth(500, 2600, 500), 0);
  assert.equal(smooth(500, 2600, 2600), 1);
  assert.throws(() => smooth(0.5, 0.5, 0.5), RangeError);
  assert.throws(() => smooth(1, 0, 0.5), RangeError);
  assert.throws(() => smooth(0, 1, NaN), TypeError);
  assert.throws(() => smooth("0", 1, 0.5), TypeError);
});

test("countWords and readingNeed count a passage and set its time", () => {
  assert.equal(countWords("one two  three"), 3);
  assert.equal(countWords(""), 0);
  assert.equal(countWords("  \n\t "), 0);
  assert.throws(() => countWords(null), TypeError);
  assert.throws(() => countWords(42), TypeError);
  assert.equal(readingNeed(0), 1.2);
  assert.equal(readingNeed(4), 1.2);
  assert.equal(readingNeed(12), 1.2);
  assert.equal(readingNeed(100), 10);
  assert.throws(() => readingNeed(-1), RangeError);
  assert.throws(() => readingNeed(2.5), RangeError);
  assert.throws(() => readingNeed("100"), TypeError);
});
