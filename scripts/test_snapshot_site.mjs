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

import vm from "node:vm";
import { HOOK, playwrightMissingMessage, runViewports } from "./snapshot_site.mjs";

// Fake GPU objects, enough to run the hook string the way a page would.
function hookWorld(failDevice = "") {
  const overlays = [];
  const buffers = [];
  class Ctx {
    constructor(width, height) {
      this.canvas = {
        width, height,
        getBoundingClientRect: () => ({ left: 0, top: 0, width, height }),
        after: (o) => overlays.push(o),
      };
    }
    configure(cfg) { if (cfg && cfg.bad) throw new Error("bad configure"); }
    getCurrentTexture() { return "original"; }
  }
  const device = (name) => ({
    name,
    created: [],
    createTexture(o) {
      if (this.failCreate) throw new Error("create failed");
      const tex = {
        format: o.format, width: o.size[0], height: o.size[1], device: name,
        destroyed: false, destroy() { this.destroyed = true; },
      };
      this.created.push(tex);
      return tex;
    },
    createBuffer(o) {
      const dev = this;
      const buf = {
        size: o.size, unmapped: false, destroyed: false,
        mapAsync: async () => { if (name === failDevice || dev.failMap) throw new Error("map failed"); },
        getMappedRange: () => new ArrayBuffer(o.size),
        unmap() { this.unmapped = true; },
        destroy() { this.destroyed = true; },
      };
      buffers.push(buf);
      return buf;
    },
    createCommandEncoder: () => ({ copyTextureToBuffer() {}, finish: () => ({}) }),
    queue: { submit() {} },
  });
  const sandbox = {
    window: { GPUCanvasContext: Ctx },
    GPUCanvasContext: Ctx,
    GPUTextureUsage: { RENDER_ATTACHMENT: 1, COPY_SRC: 2 },
    GPUBufferUsage: { COPY_DST: 1, MAP_READ: 2 },
    GPUMapMode: { READ: 1 },
    ImageData: class { constructor(w, h) { this.data = new Uint8ClampedArray(w * h * 4); } },
    document: {
      createElement: () => {
        const o = {
          style: {},
          getContext: () => ({ putImageData() {} }),
          remove() {
            const i = overlays.indexOf(o);
            if (i >= 0) overlays.splice(i, 1);
          },
        };
        return o;
      },
    },
    getComputedStyle: () => ({ zIndex: "auto" }),
  };
  vm.createContext(sandbox);
  vm.runInContext(HOOK, sandbox);
  return { Ctx, device, overlays, buffers, window: sandbox.window };
}

describe("hook", () => {
  it("a reconfigured canvas gets a texture in the new format on the new device", () => {
    const { Ctx, device } = hookWorld();
    const ctx = new Ctx(4, 4);
    const d1 = device("d1");
    const d2 = device("d2");
    ctx.configure({ device: d1, format: "bgra8unorm", usage: 1 });
    const first = ctx.getCurrentTexture();
    ctx.configure({ device: d2, format: "rgba8unorm", usage: 1 });
    const second = ctx.getCurrentTexture();
    assert.notEqual(second, first);
    assert.equal(second.format, "rgba8unorm");
    assert.equal(second.device, "d2");
    assert.equal(first.destroyed, true);
    assert.equal(ctx.getCurrentTexture(), second);
  });

  it("a resize destroys the replaced texture", () => {
    const { Ctx, device } = hookWorld();
    const ctx = new Ctx(4, 4);
    ctx.configure({ device: device("d"), format: "rgba8unorm", usage: 1 });
    const first = ctx.getCurrentTexture();
    ctx.canvas.width = 8;
    const second = ctx.getCurrentTexture();
    assert.equal(second.width, 8);
    assert.equal(first.destroyed, true);
  });

  it("before configure it falls through to the original method", () => {
    const { Ctx } = hookWorld();
    assert.equal(new Ctx(4, 4).getCurrentTexture(), "original");
  });

  it("one failing target still paints the rest and reports the failure", async () => {
    const { Ctx, device, overlays, buffers, window } = hookWorld("bad");
    for (const name of ["bad", "good"]) {
      const ctx = new Ctx(4, 4);
      ctx.configure({ device: device(name), format: "rgba8unorm", usage: 1 });
      ctx.getCurrentTexture();
    }
    const result = await window.__snap();
    assert.equal(result.painted, 1);
    assert.deepEqual([...result.failures], ["map failed"]);
    assert.equal(overlays.length, 1);
    assert.equal(buffers.length, 2);
    assert.ok(buffers.every((b) => b.unmapped && b.destroyed));
  });

  it("a second snap replaces the overlay instead of stacking one", async () => {
    const { Ctx, device, overlays, window } = hookWorld();
    const ctx = new Ctx(4, 4);
    ctx.configure({ device: device("d"), format: "rgba8unorm", usage: 1 });
    ctx.getCurrentTexture();
    await window.__snap();
    await window.__snap();
    assert.equal(overlays.length, 1);
  });
});

describe("runViewports", () => {
  // Fake browser: each page returns the given snap result, then metrics.
  function fakeBrowser({ snap, closeFailsOn = 0, gotoFailsOn = 0 }) {
    const shots = [];
    const closed = [];
    let pageNumber = 0;
    const browser = {
      newPage: async () => {
        pageNumber += 1;
        const mine = pageNumber;
        let evaluates = 0;
        return {
          on() {},
          addInitScript: async () => {},
          goto: async () => { if (mine === gotoFailsOn) throw new Error("goto timed out"); },
          waitForFunction: async () => {},
          waitForTimeout: async () => {},
          evaluate: async () => {
            evaluates += 1;
            return evaluates === 1
              ? snap
              : { scrollWidth: 390, clientWidth: 390, renderer: "webgpu" };
          },
          screenshot: async ({ path: file }) => shots.push(file),
          close: async () => {
            closed.push(mine);
            if (mine === closeFailsOn) throw new Error("close failed");
          },
        };
      },
    };
    return { browser, shots, closed };
  }
  const twoViewports = {
    url: "http://localhost:8765/", outDir: "out", noWebGPU: false,
    full: false, fieldOnly: false,
    viewports: [["desktop", 1440, 900, 1], ["phone", 390, 844, 3]],
  };

  it("a WebGPU readback failure keeps the shot, logs incomplete, and fails the viewport", async () => {
    const { browser, shots } = fakeBrowser({ snap: { painted: 0, failures: ["map failed"] } });
    const lines = [];
    const failures = await runViewports(browser, twoViewports, (line) => lines.push(JSON.parse(line)));
    assert.equal(failures, 2);
    assert.equal(shots.length, 2);
    assert.equal(lines[0].status, "incomplete");
    assert.equal(lines[0].snapped, 0);
    assert.deepEqual(lines[0].snapFailures, ["map failed"]);
    assert.equal(lines[1].status, "incomplete");
  });

  it("a partial paint with a failure is incomplete, and the 2D path is separate", async () => {
    const partial = fakeBrowser({ snap: { painted: 1, failures: ["map failed"] } });
    const lines = [];
    const failures = await runViewports(partial.browser, twoViewports, (line) => lines.push(JSON.parse(line)));
    assert.equal(failures, 2);
    assert.equal(lines[0].status, "incomplete");
    assert.equal(lines[0].snapped, 1);

    const twoD = fakeBrowser({ snap: { painted: 0, failures: [] } });
    const lines2d = [];
    const failures2d = await runViewports(
      twoD.browser, { ...twoViewports, noWebGPU: true }, (line) => lines2d.push(JSON.parse(line)));
    assert.equal(failures2d, 0);
    assert.equal(lines2d[0].status, "2d");
    assert.match(twoD.shots[0], /desktop-2d\.png$/);
  });

  it("a page close failure is reported and later viewports still run", async () => {
    const { browser, shots, closed } = fakeBrowser({
      snap: { painted: 1, failures: [] }, closeFailsOn: 1,
    });
    const lines = [];
    const failures = await runViewports(browser, twoViewports, (line) => lines.push(JSON.parse(line)));
    assert.equal(failures, 1);
    assert.equal(shots.length, 2);
    assert.deepEqual(closed, [1, 2]);
    assert.equal(lines[0].status, "complete");
    assert.deepEqual(lines[1], { name: "desktop", cleanupError: "close failed" });
    assert.equal(lines[2].name, "phone");
    assert.equal(lines[2].status, "complete");
  });

  it("a viewport that fails and then fails to close counts once", async () => {
    const { browser, shots } = fakeBrowser({
      snap: { painted: 1, failures: [] }, gotoFailsOn: 1, closeFailsOn: 1,
    });
    const lines = [];
    const failures = await runViewports(browser, twoViewports, (line) => lines.push(JSON.parse(line)));
    assert.equal(failures, 1);
    assert.equal(shots.length, 1);
    assert.deepEqual(lines[0], { name: "desktop", error: "goto timed out" });
    assert.deepEqual(lines[1], { name: "desktop", cleanupError: "close failed" });
    assert.equal(lines[2].name, "phone");
  });

  it("one failed viewport logs a line and the rest still run", async () => {
    const shots = [];
    const closed = [];
    let pageNumber = 0;
    const browser = {
      newPage: async () => {
        pageNumber += 1;
        const mine = pageNumber;
        let evaluates = 0;
        return {
          on() {},
          addInitScript: async () => {},
          goto: async () => { if (mine === 1) throw new Error("goto timed out"); },
          waitForFunction: async () => {},
          waitForTimeout: async () => {},
          evaluate: async () => {
            evaluates += 1;
            return evaluates === 1
              ? { painted: 1, failures: [] }
              : { scrollWidth: 390, clientWidth: 390, renderer: "webgpu" };
          },
          screenshot: async ({ path: file }) => shots.push(file),
          close: async () => closed.push(mine),
        };
      },
    };
    const lines = [];
    const failures = await runViewports(browser, {
      url: "http://localhost:8765/", outDir: "out", noWebGPU: false,
      full: false, fieldOnly: false,
      viewports: [["desktop", 1440, 900, 1], ["phone", 390, 844, 3]],
    }, (line) => lines.push(JSON.parse(line)));
    assert.equal(failures, 1);
    assert.deepEqual(lines[0], { name: "desktop", error: "goto timed out" });
    assert.equal(lines[1].name, "phone");
    assert.equal(lines[1].snapped, 1);
    assert.deepEqual(lines[1].snapFailures, []);
    assert.equal(shots.length, 1);
    assert.match(shots[0], /phone\.png$/);
    assert.deepEqual(closed, [1, 2]);
  });
});

describe("playwrightMissingMessage", () => {
  it("names the missing module in one line", () => {
    const err = new Error("Cannot find module 'playwright'");
    err.code = "MODULE_NOT_FOUND";
    assert.match(playwrightMissingMessage(err), /playwright is not installed/);
  });

  it("leaves other errors alone", () => {
    assert.equal(playwrightMissingMessage(new Error("boom")), null);
    const other = new Error("Cannot find module 'left-pad'");
    other.code = "MODULE_NOT_FOUND";
    assert.equal(playwrightMissingMessage(other), null);
  });
});

describe("hook state after failures", () => {
  it("a configure that throws leaves no cached config", () => {
    const { Ctx, device } = hookWorld();
    const ctx = new Ctx(4, 4);
    assert.throws(
      () => ctx.configure({ device: device("d"), format: "rgba8unorm", usage: 1, bad: true }),
      /bad configure/);
    assert.equal(ctx.getCurrentTexture(), "original");
  });

  it("a failed replacement keeps the old texture usable", () => {
    const { Ctx, device } = hookWorld();
    const ctx = new Ctx(4, 4);
    const d = device("d");
    ctx.configure({ device: d, format: "rgba8unorm", usage: 1 });
    const first = ctx.getCurrentTexture();
    ctx.canvas.width = 8;
    d.failCreate = true;
    assert.throws(() => ctx.getCurrentTexture(), /create failed/);
    assert.equal(first.destroyed, false);
    ctx.canvas.width = 4;
    d.failCreate = false;
    assert.equal(ctx.getCurrentTexture(), first);
  });

  it("a 16-bit float canvas fails by format instead of painting wrong colours", async () => {
    const { Ctx, device, overlays, window } = hookWorld();
    const ctx = new Ctx(4, 4);
    ctx.configure({ device: device("d"), format: "rgba16float", usage: 1 });
    ctx.getCurrentTexture();
    const result = await window.__snap();
    assert.equal(result.painted, 0);
    assert.deepEqual([...result.failures], ["unsupported canvas format for readback: rgba16float"]);
    assert.equal(overlays.length, 0);
  });

  it("an srgb 8-bit canvas still paints", async () => {
    const { Ctx, device, window } = hookWorld();
    const ctx = new Ctx(4, 4);
    ctx.configure({ device: device("d"), format: "bgra8unorm-srgb", usage: 1 });
    ctx.getCurrentTexture();
    const result = await window.__snap();
    assert.equal(result.painted, 1);
    assert.deepEqual([...result.failures], []);
  });

  it("a failed second snap removes the stale overlay", async () => {
    const { Ctx, device, overlays, window } = hookWorld();
    const ctx = new Ctx(4, 4);
    const d = device("d");
    ctx.configure({ device: d, format: "rgba8unorm", usage: 1 });
    ctx.getCurrentTexture();
    assert.equal((await window.__snap()).painted, 1);
    assert.equal(overlays.length, 1);
    d.failMap = true;
    const result = await window.__snap();
    assert.equal(result.painted, 0);
    assert.equal(overlays.length, 0);
  });
});

describe("runViewports completeness", () => {
  function fake({ snap, renderer, consoleLines = 0 }) {
    return {
      newPage: async () => {
        let evaluates = 0;
        const handlers = {};
        return {
          on(event, fn) { handlers[event] = fn; },
          addInitScript: async () => {},
          goto: async () => {
            for (let i = 0; i < consoleLines; i++) {
              handlers.console({ type: () => "log", text: () => `line ${i}` });
            }
          },
          waitForFunction: async () => {},
          waitForTimeout: async () => {},
          evaluate: async () => {
            evaluates += 1;
            return evaluates === 1
              ? snap
              : { scrollWidth: 390, clientWidth: 390, renderer };
          },
          screenshot: async () => {},
          close: async () => {},
        };
      },
    };
  }
  const options = {
    url: "http://localhost:8765/", outDir: "out", noWebGPU: false,
    full: false, fieldOnly: false, viewports: [["desktop", 1440, 900, 1]],
  };

  it("webgpu with nothing painted is incomplete and fails the viewport", async () => {
    const lines = [];
    const failures = await runViewports(
      fake({ snap: { painted: 0, failures: [] }, renderer: "webgpu" }),
      options, (line) => lines.push(JSON.parse(line)));
    assert.equal(failures, 1);
    assert.equal(lines[0].status, "incomplete");
    assert.deepEqual(lines[0].snapFailures, ["no WebGPU canvas painted"]);
    assert.equal(lines[0].logsDropped, 0);
  });

  it("canvas2d with nothing painted stays complete", async () => {
    const lines = [];
    const failures = await runViewports(
      fake({ snap: { painted: 0, failures: [] }, renderer: "canvas2d" }),
      options, (line) => lines.push(JSON.parse(line)));
    assert.equal(failures, 0);
    assert.equal(lines[0].status, "complete");
  });

  it("the log line counts dropped console lines", async () => {
    const lines = [];
    await runViewports(
      fake({ snap: { painted: 1, failures: [] }, renderer: "webgpu", consoleLines: 12 }),
      options, (line) => lines.push(JSON.parse(line)));
    assert.equal(lines[0].logs.length, 8);
    assert.equal(lines[0].logsDropped, 4);
  });
});
