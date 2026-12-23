/**
 * ml-siliconcordat: host/path redirects when custom domains are attached later,
 * then static assets from the generated dist/ tree (wrangler.siliconcordat.jsonc).
 */

const CANONICAL_ORIGIN = "https://siliconcordat.com";

/** Hostnames that canonicalize to siliconcordat.com (.org is a separate site — not here). */
const WWW_SILICONCORDAT_HOSTS = new Set(["www.siliconcordat.com"]);

/** @param {unknown} url @param {string} name @returns {URL} */
function requireUrl(url, name) {
  if (!(url instanceof URL)) {
    throw new TypeError(`${name} expects a URL`);
  }
  return url;
}

/** Collapse repeated slashes so a redirect target names one asset path. */
function cleanPath(path) {
  return path.replace(/\/{2,}/g, "/");
}

/** Hostname for comparison: lowercase, one trailing dot removed. The
 * trailing dot names the same host in DNS, and URL keeps it. */
function bareHost(url) {
  const host = url.hostname.toLowerCase();
  return host.endsWith(".") ? host.slice(0, -1) : host;
}

/** Rest of the path after a leading w3ft segment, or null. The first
 * segment is read after percent-decoding, so /%77%33%66%74/x and
 * /w3ft%2fx count like /w3ft/x. The rest keeps its written form,
 * except a decoded remainder, which is encoded segment by segment. */
function w3ftRest(pathname) {
  const slash = pathname.indexOf("/", 1);
  const first = slash === -1 ? pathname.slice(1) : pathname.slice(1, slash);
  let decoded;
  try {
    decoded = decodeURIComponent(first);
  } catch {
    return null;
  }
  if (decoded === "w3ft") {
    return slash === -1 ? "" : pathname.slice(slash);
  }
  if (decoded.startsWith("w3ft/")) {
    const rest = decoded.slice("w3ft".length);
    const tail = slash === -1 ? "" : pathname.slice(slash);
    return rest.split("/").map(encodeURIComponent).join("/") + tail;
  }
  return null;
}

/** 301 for GET and HEAD; 308 keeps the method and body of other requests. */
function redirectStatus(request) {
  return request.method === "GET" || request.method === "HEAD" ? 301 : 308;
}

/** @param {URL} url */
function weftSubhostRedirect(url) {
  requireUrl(url, "weftSubhostRedirect");
  let path = cleanPath(url.pathname || "/");
  if (path === "/") {
    path = "/weft";
  } else if (path.startsWith("/weft/") || path === "/weft") {
    /* already prefixed — should not happen on weft.siliconcordat.com */
  } else {
    path = `/weft${path.startsWith("/") ? path : `/${path}`}`;
  }
  return `${CANONICAL_ORIGIN}${cleanPath(path)}${url.search}${url.hash}`;
}

/** @param {URL} url */
function w3ftPathRedirect(url) {
  requireUrl(url, "w3ftPathRedirect");
  const rest = w3ftRest(url.pathname);
  if (rest === null) {
    throw new RangeError(`w3ftPathRedirect expects a /w3ft path, got ${url.pathname}`);
  }
  const path = !rest || rest === "/" ? "/weft" : `/weft${rest}`;
  const origin = bareHost(url) === "siliconcordat.com" ? CANONICAL_ORIGIN : url.origin;
  return `${origin}${cleanPath(path)}${url.search}${url.hash}`;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const host = bareHost(url);
    const status = redirectStatus(request);

    if (WWW_SILICONCORDAT_HOSTS.has(host)) {
      return Response.redirect(
        `${CANONICAL_ORIGIN}${cleanPath(url.pathname)}${url.search}${url.hash}`,
        status
      );
    }

    if (host === "weft.siliconcordat.com") {
      return Response.redirect(weftSubhostRedirect(url), status);
    }

    if (w3ftRest(url.pathname) !== null) {
      return Response.redirect(w3ftPathRedirect(url), status);
    }

    if (!env || !env.ASSETS || typeof env.ASSETS.fetch !== "function") {
      return new Response("assets binding is not configured", { status: 500 });
    }
    return env.ASSETS.fetch(request);
  },
};

export { weftSubhostRedirect, w3ftPathRedirect, WWW_SILICONCORDAT_HOSTS };
