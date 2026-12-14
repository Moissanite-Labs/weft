import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

import { parseArgs } from "./snapshot_site.mjs";

const SCRIPT = fileURLToPath(new URL("./snapshot_site.mjs", import.meta.url));

describe("parseArgs", () => {
  it("keeps the defaults and all three viewports", () => {
    const options = parseArgs([]);
    assert.equal(options.url, "http://localhost:8765/");
    assert.equal(options.outDir, "snapshots");
    assert.deepEqual(
      options.viewports.map((v) => v[0]),
      ["desktop", "phone", "wide"]
    );
  });

  it("reads the documented form", () => {
    const options = parseArgs([
      "https://example.com/",
      "out",
      "--no-webgpu",
      "--full",
      "--field-only",
      "--only=phone",
    ]);
    assert.equal(options.url, "https://example.com/");
    assert.equal(options.outDir, "out");
    assert.equal(options.noWebGPU, true);
    assert.equal(options.full, true);
    assert.equal(options.fieldOnly, true);
    assert.deepEqual(
      options.viewports.map((v) => v[0]),
      ["phone"]
    );
  });

  it("reads flags before the positional arguments", () => {
    const options = parseArgs(["--full", "http://localhost:8765/", "out"]);
    assert.equal(options.full, true);
    assert.equal(options.outDir, "out");
  });

  it("treats a lone --help as help", () => {
    assert.deepEqual(parseArgs(["--help"]), { help: true });
  });

  const bad = [
    [["http://x/", "out", "--only=bogus"], /--only must be one of/],
    [["http://x/", "out", "--only="], /--only must be one of/],
    [["http://x/", "out", "--ful"], /unknown flag: --ful/],
    [["http://x/", "out", "--only", "phone"], /unknown flag: --only/],
    [["http://x/", "out", "extra"], /extra argument "extra"/],
    [["http://x/", "out", "--only=desktop", "--only=phone"], /duplicate flag: --only/],
    [["http://x/", "out", "--full", "--full"], /duplicate flag: --full/],
    [["notaurl", "out"], /not a valid URL/],
    [["ftp://example.com/", "out"], /must use http or https/],
    [[" http://example.com/ ", "out"], /must not contain whitespace/],
    [["--help", "out"], /unknown flag: --help/],
  ];
  for (const [argv, pattern] of bad) {
    it(`rejects ${JSON.stringify(argv)}`, () => {
      assert.throws(() => parseArgs(argv), pattern);
    });
  }
});

describe("command line", () => {
  it("--help prints usage, exits 0, and creates nothing", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "snapshot-help-"));
    const result = spawnSync(process.execPath, [SCRIPT, "--help"], {
      cwd: dir,
      encoding: "utf8",
    });
    assert.equal(result.status, 0);
    assert.match(result.stdout, /usage: node scripts\/snapshot_site\.mjs/);
    assert.deepEqual(fs.readdirSync(dir), []);
  });

  it("a bad --only value exits 2 before creating the output directory", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "snapshot-bad-"));
    const result = spawnSync(
      process.execPath,
      [SCRIPT, "http://localhost:8765/", "out", "--only=bogus"],
      { cwd: dir, encoding: "utf8" }
    );
    assert.equal(result.status, 2);
    assert.match(result.stderr, /--only must be one of desktop, phone, wide/);
    assert.deepEqual(fs.readdirSync(dir), []);
  });
});
