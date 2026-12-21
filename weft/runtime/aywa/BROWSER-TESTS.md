# Telemetry browser regression

From the repository root:

```sh
python3 -m pip install -r scripts/requirements-browser.txt
python3 -m playwright install chromium
python3 scripts/test_telemetry_browser.py
```

CI runs this on Python 3.12 in the `telemetry-browser` job.
`requirements-browser.txt` pins `playwright==1.65.2`. On Linux CI, use
`python3 -m playwright install --with-deps chromium` to install the browser's
system dependencies as well. The test uses the Chromium version paired with
the pinned Playwright release, headless. For a preinstalled system browser:

```sh
WEFT_BROWSER_EXECUTABLE=/usr/bin/chromium python3 scripts/test_telemetry_browser.py
```

The value goes to Playwright's Chromium launcher, so the browser must be
Chromium or a Chromium build. An empty value behaves as unset.

The test starts its own loopback HTTP server on an available port and closes it
afterward, once per prefix. It loads the actual `WeftLoomEngine` and module
worker in Chromium; there are no mocked workers. A minimal page isolates the
telemetry path from GPU rendering and third-party widget dependencies:
`boot()` is never called, and no canvas or seed JSON loads. The harness still
imports `weft-loom.js`, which imports `aesthetic-mixer.js`, `cell-layout.js`,
`glyph-font.js`, and `sym2p-parse.js` from `site/assets/js/`. The worker
imports `sym2p-parse.js` again. At both prefixes those imports resolve to
`/site/assets/js/...`, which the test server serves from the repository
`site/` directory. No external request is made by construction. Nothing in
the test checks that: the recorded request list only holds requests the local
server received.

At both `/` and `/nested/site/`, it checks that a later valid packet arrives
through worker polling, invalid hashes preserve the previous values, HTTP and
empty-response failures appear in the HUD, and a later valid packet recovers.
The first verified packet arrives through one main-thread fetch. Only the
second packet proves worker polling. Each prefix also asserts the exact
metric values, a rejected-packet count above zero, no page errors, at least
six telemetry requests, the exact telemetry path, the worker script request,
and a real `Worker` object, which fails the interval fallback if worker
construction throws. Query preservation is enforced by the server, which
returns HTTP 400 when the existing `channel` parameter or the cache-busting
`t` parameter is missing. The recorded requests are asserted by path only.
Each HUD wait times out at 10 seconds. The 100 ms polling interval is test
configuration; the site keeps its 60-second interval.

The failure cases are a corrupted hash, HTTP 503, and an empty body. No
malformed packet, missing-hash packet, or worker script failure runs. The
server sends no cross-origin isolation headers, so the SharedArrayBuffer
branch does not run in this test.

This is an integration check for issue #41, closed 2026-11-08. It does not
establish renderer performance, production telemetry freshness, or end-to-end
publisher identity.
