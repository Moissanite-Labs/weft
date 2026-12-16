// Papers that have condensed versions written beside them, as
// site/papers/<slug>/condensed.json. papers.js fetches condensed.json only for
// these, so the other paper pages log no 404 for a file that was never meant
// to exist. weft/runtime/aywa/test_condensed_papers.mjs fails if this list and
// the files on disk disagree.
export const CONDENSED_PAPERS = Object.freeze(["overview", "models-as-cells", "checkable-computation"]);

/** The paper slug for a pathname ending in papers/<slug>/ or papers/<slug>/index.html, else null. */
export function paperSlug(pathname) {
  if (typeof pathname !== "string") {
    throw new TypeError(`pathname must be a string, got ${pathname === null ? "null" : typeof pathname}`);
  }
  const m = /\/papers\/([^/]+)\/(?:index\.html)?$/.exec(pathname);
  if (!m) return null;
  let slug;
  try {
    slug = decodeURIComponent(m[1]);
  } catch {
    return null; // A malformed escape names no paper.
  }
  // One segment only: an encoded slash or backslash, a dot segment, or a
  // control character is not a slug.
  if (!slug || slug === "." || slug === ".." || /[/\\\u0000-\u001f\u007f]/.test(slug)) return null;
  return slug;
}

export function hasCondensed(pathname) {
  return CONDENSED_PAPERS.includes(paperSlug(pathname));
}
