// The browser bar follows a saved theme choice (weft-eido issue #93).
// Run: node --test weft/runtime/aywa/test_theme_color.mjs
// Lives beside the other site module tests so tests are not published.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { runInNewContext } from "node:vm";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..", "..");
const script = readFileSync(join(root, "site/assets/js/theme.js"), "utf8");
const css = readFileSync(join(root, "site/assets/css/site.css"), "utf8");

// Run theme.js the way a page head runs it: a saved choice in storage, a
// documentElement, and a theme-color tag that starts at the dark ground.
function runTheme(saved, { withTag = true, storageThrows = false } = {}) {
  const attrs = {};
  const bar = withTag
    ? { content: "#08090a", setAttribute(name, value) { this[name] = value; } }
    : null;
  runInNewContext(script, {
    localStorage: {
      getItem() {
        if (storageThrows) throw new Error("storage unavailable");
        return saved;
      },
    },
    document: {
      documentElement: { setAttribute(name, value) { attrs[name] = value; } },
      querySelector: (sel) => (sel === 'meta[name="theme-color"]' ? bar : null),
    },
  });
  return { theme: attrs["data-theme"], bar: bar && bar.content };
}

test("a saved light choice paints the bar the light ground, dark the dark ground", () => {
  assert.deepEqual(runTheme("light"), { theme: "light", bar: "#f6f3ec" });
  assert.deepEqual(runTheme("dark"), { theme: "dark", bar: "#08090a" });
  // No saved choice and a value the toggle never writes both leave the
  // markup as it stands, and a page with no tag does not break the script.
  assert.deepEqual(runTheme(null), { theme: undefined, bar: "#08090a" });
  assert.deepEqual(runTheme("sepia"), { theme: undefined, bar: "#08090a" });
  assert.deepEqual(runTheme("light", { withTag: false }), { theme: "light", bar: null });
  assert.deepEqual(runTheme("light", { storageThrows: true }), { theme: undefined, bar: "#08090a" });
});

test("the bar colours are the --bg tokens, and every tag starts at the dark ground", () => {
  const darkBg = css.match(/:root,\n\.navy-scope,[^{]*\{[^}]*--bg: (#[0-9a-f]{6});/)[1];
  const lightBg = css.match(/:root\[data-theme="light"\] \{[^}]*--bg: (#[0-9a-f]{6});/)[1];
  assert.equal(runTheme("dark").bar, darkBg);
  assert.equal(runTheme("light").bar, lightBg);

  // Every page and template that states a bar colour states the dark
  // ground, and the script that can correct it loads after the tag.
  const files = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name);
      if (entry.isDirectory()) walk(path);
      else if (entry.name.endsWith(".html")) files.push(path);
    }
  };
  walk(join(root, "site"));
  walk(join(root, "papers/templates"));
  const tagged = files.filter((f) => readFileSync(f, "utf8").includes('name="theme-color"'));
  assert.equal(tagged.length, 7);
  for (const file of tagged) {
    const html = readFileSync(file, "utf8");
    assert.ok(html.includes(`<meta name="theme-color" content="${darkBg}">`), file);
    assert.ok(html.indexOf('name="theme-color"') < html.indexOf("/assets/js/theme.js"), file);
  }
});
