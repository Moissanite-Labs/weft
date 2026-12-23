import assert from "node:assert/strict";
import { describe, it } from "node:test";
import worker, {
  weftSubhostRedirect,
  w3ftPathRedirect,
} from "./siliconcordat.mjs";

describe("weftSubhostRedirect", () => {
  it("maps / to /weft", () => {
    const u = new URL("https://weft.siliconcordat.com/");
    assert.equal(weftSubhostRedirect(u), "https://siliconcordat.com/weft");
  });

  it("prefixes extra path without doubling", () => {
    const u = new URL("https://weft.siliconcordat.com/papers/overview/");
    assert.equal(
      weftSubhostRedirect(u),
      "https://siliconcordat.com/weft/papers/overview/"
    );
  });
});

describe("w3ftPathRedirect", () => {
  it("replaces /w3ft with /weft on same origin", () => {
    const u = new URL("https://siliconcordat.com/w3ft/papers/?q=1");
    assert.equal(
      w3ftPathRedirect(u),
      "https://siliconcordat.com/weft/papers/?q=1"
    );
  });

  it("maps bare /w3ft to /weft", () => {
    const u = new URL("https://siliconcordat.com/w3ft");
    assert.equal(w3ftPathRedirect(u), "https://siliconcordat.com/weft");
  });
});

function mockAssets() {
  return {
    fetch: async () => new Response("assets", { status: 200 }),
  };
}

describe("fetch handler", () => {
  it("301 www.siliconcordat.com to .com preserving path and query", async () => {
    const res = await worker.fetch(
      new Request("https://www.siliconcordat.com/ml?x=1"),
      { ASSETS: mockAssets() }
    );
    assert.equal(res.status, 301);
    assert.equal(res.headers.get("Location"), "https://siliconcordat.com/ml?x=1");
  });

  it("does not redirect siliconcordat.org to .com", async () => {
    let assetsCalled = false;
    const res = await worker.fetch(
      new Request("https://siliconcordat.org/ml"),
      {
        ASSETS: {
          fetch: async () => {
            assetsCalled = true;
            return new Response("ok");
          },
        },
      }
    );
    assert.equal(assetsCalled, true);
    assert.equal(res.status, 200);
    assert.equal(await res.text(), "ok");
  });

  it("does not redirect www.siliconcordat.org to .com", async () => {
    let assetsCalled = false;
    const res = await worker.fetch(
      new Request("https://www.siliconcordat.org/ml"),
      {
        ASSETS: {
          fetch: async () => {
            assetsCalled = true;
            return new Response("ok");
          },
        },
      }
    );
    assert.equal(assetsCalled, true);
    assert.equal(res.status, 200);
  });

  it("301 weft.siliconcordat.com via weftSubhostRedirect", async () => {
    const res = await worker.fetch(
      new Request("https://weft.siliconcordat.com/papers/"),
      { ASSETS: mockAssets() }
    );
    assert.equal(res.status, 301);
    assert.equal(
      res.headers.get("Location"),
      "https://siliconcordat.com/weft/papers/"
    );
  });

  it("301 /w3ft paths on same origin", async () => {
    const res = await worker.fetch(
      new Request("https://siliconcordat.com/w3ft/papers/?q=1"),
      { ASSETS: mockAssets() }
    );
    assert.equal(res.status, 301);
    assert.equal(
      res.headers.get("Location"),
      "https://siliconcordat.com/weft/papers/?q=1"
    );
  });
});

describe("redirect input boundary", () => {
  it("helpers refuse anything that is not a URL", () => {
    for (const bad of ["https://weft.siliconcordat.com/x", null, undefined, 42]) {
      assert.throws(() => weftSubhostRedirect(bad), TypeError);
      assert.throws(() => w3ftPathRedirect(bad), TypeError);
    }
    assert.throws(
      () => w3ftPathRedirect({ pathname: "/w3ft/x", search: "", origin: "https://evil.example" }),
      TypeError
    );
  });

  it("w3ftPathRedirect refuses paths outside /w3ft", () => {
    for (const path of ["/other", "/w3ftfoo", "/"]) {
      assert.throws(
        () => w3ftPathRedirect(new URL(`https://siliconcordat.com${path}`)),
        RangeError,
        path
      );
    }
  });

  it("redirect targets keep the fragment and collapse repeated slashes", () => {
    assert.equal(
      weftSubhostRedirect(new URL("https://weft.siliconcordat.com/x?y=1#frag")),
      "https://siliconcordat.com/weft/x?y=1#frag"
    );
    assert.equal(
      weftSubhostRedirect(new URL("https://weft.siliconcordat.com//evil.com/x")),
      "https://siliconcordat.com/weft/evil.com/x"
    );
    assert.equal(
      w3ftPathRedirect(new URL("https://siliconcordat.com/w3ft//papers/?q=1#s")),
      "https://siliconcordat.com/weft/papers/?q=1#s"
    );
  });

  it("non-GET redirects use 308 so method and body survive", async () => {
    const cases = [
      ["POST", "https://www.siliconcordat.com/submit", "https://siliconcordat.com/submit"],
      ["POST", "https://weft.siliconcordat.com/submit", "https://siliconcordat.com/weft/submit"],
      ["DELETE", "https://siliconcordat.com/w3ft/x", "https://siliconcordat.com/weft/x"],
    ];
    for (const [method, url, location] of cases) {
      const res = await worker.fetch(new Request(url, { method }), { ASSETS: mockAssets() });
      assert.equal(res.status, 308, `${method} ${url}`);
      assert.equal(res.headers.get("Location"), location);
    }
    const head = await worker.fetch(new Request("https://www.siliconcordat.com/x", { method: "HEAD" }), {
      ASSETS: mockAssets(),
    });
    assert.equal(head.status, 301);
  });

  it("a missing assets binding is a plain 500, not a bare TypeError", async () => {
    for (const env of [undefined, {}, { ASSETS: {} }]) {
      const res = await worker.fetch(new Request("https://siliconcordat.com/x"), env);
      assert.equal(res.status, 500);
      assert.match(await res.text(), /assets binding/);
    }
  });
});

describe("host and path forms that name the same site", () => {
  it("a trailing dot on www and weft hosts still redirects", async () => {
    const cases = [
      ["https://www.siliconcordat.com./ml?x=1", "https://siliconcordat.com/ml?x=1"],
      ["https://weft.siliconcordat.com./papers/", "https://siliconcordat.com/weft/papers/"],
      ["https://siliconcordat.com./w3ft/x", "https://siliconcordat.com/weft/x"],
    ];
    for (const [url, location] of cases) {
      const res = await worker.fetch(new Request(url), { ASSETS: mockAssets() });
      assert.equal(res.status, 301, url);
      assert.equal(res.headers.get("Location"), location, url);
    }
  });

  it("an encoded w3ft segment redirects like the plain form", async () => {
    const cases = [
      ["https://siliconcordat.com/%77%33%66%74/papers/", "https://siliconcordat.com/weft/papers/"],
      ["https://siliconcordat.com/w3ft%2fpapers/", "https://siliconcordat.com/weft/papers/"],
      ["https://siliconcordat.com/%77%33%66%74", "https://siliconcordat.com/weft"],
    ];
    for (const [url, location] of cases) {
      const res = await worker.fetch(new Request(url), { ASSETS: mockAssets() });
      assert.equal(res.status, 301, url);
      assert.equal(res.headers.get("Location"), location, url);
    }
    assert.throws(
      () => w3ftPathRedirect(new URL("https://siliconcordat.com/%77%33%66%74foo/x")),
      RangeError
    );
    assert.throws(
      () => w3ftPathRedirect(new URL("https://siliconcordat.com/%zz/x")),
      RangeError
    );
  });

  it("a doubled slash before weft on the subhost keeps one prefix", () => {
    assert.equal(
      weftSubhostRedirect(new URL("https://weft.siliconcordat.com//weft/papers/")),
      "https://siliconcordat.com/weft/papers/"
    );
  });
});
