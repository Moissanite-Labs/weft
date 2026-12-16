import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import { fragmentId, groupTocLinks } from "../../../site/assets/js/toc-links.js";

test("fragmentId decodes a fragment and keeps a malformed one raw", () => {
  assert.equal(fragmentId("#introduction"), "introduction");
  assert.equal(fragmentId("#a%20b"), "a b");
  assert.equal(fragmentId("#caf%C3%A9"), "café");
  // A literal percent sign in an id: the raw text is the id, not an error.
  assert.equal(fragmentId("#%zz"), "%zz");
  assert.equal(fragmentId("#100%"), "100%");
  assert.equal(fragmentId("#a%2"), "a%2");
  assert.equal(fragmentId("#"), null);
  assert.equal(fragmentId("papers/overview/"), null);
  assert.equal(fragmentId(""), null);
  for (const bad of [123, null, undefined, true, {}, ["#intro"]]) {
    assert.throws(() => fragmentId(bad), TypeError);
  }
});

test("groupTocLinks groups duplicates and skips links with no section", () => {
  const sections = { intro: "EL-intro", "a b": "EL-ab", "%zz": "EL-pct" };
  const getById = (id) => sections[id] ?? null;
  const links = groupTocLinks(
    [
      ["#intro", "first"],
      ["#%zz", "percent"],
      ["#intro", "second"],
      ["#a%20b", "spaced"],
      ["#missing", "gone"],
      ["#", "empty"],
      ["https://example.com/#intro", "elsewhere"],
    ],
    getById,
  );
  assert.deepEqual([...links.entries()], [
    ["EL-intro", ["first", "second"]],
    ["EL-pct", ["percent"]],
    ["EL-ab", ["spaced"]],
  ]);
  assert.throws(() => groupTocLinks(null, getById), TypeError);
  assert.throws(() => groupTocLinks([], null), TypeError);
  assert.throws(() => groupTocLinks([["#intro"]], getById), TypeError);
  assert.throws(() => groupTocLinks([[123, "x"]], getById), TypeError);
});

test("every contents link on the paper pages resolves to a section", () => {
  const papers = new URL("../../../site/papers/", import.meta.url);
  const slugs = fs.readdirSync(papers, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name).sort();
  assert.ok(slugs.length >= 3, slugs.join(","));
  let total = 0;
  for (const slug of slugs) {
    const html = fs.readFileSync(new URL(`${slug}/index.html`, papers), "utf8");
    const toc = html.match(/class="paper-toc"[\s\S]*?<\/details>/)?.[0] ?? "";
    const hrefs = [...toc.matchAll(/href="(#[^"]*)"/g)].map((m) => m[1]);
    const ids = new Set([...html.matchAll(/ id="([^"]+)"/g)].map((m) => m[1]));
    assert.ok(hrefs.length > 0, slug);
    const links = groupTocLinks(hrefs.map((href) => [href, href]), (id) => (ids.has(id) ? id : null));
    const grouped = [...links.values()].reduce((n, group) => n + group.length, 0);
    assert.equal(grouped, hrefs.length, `${slug}: every contents link resolves`);
    total += hrefs.length;
  }
  assert.ok(total >= 42, `contents links checked: ${total}`);
});
