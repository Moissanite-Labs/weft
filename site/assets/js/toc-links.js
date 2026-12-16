// Contents links on a paper page: which section each link points at.
//
// A fragment is percent-decoded when it decodes. When it does not, the raw
// text is the id: a section can carry a literal percent sign in its id, and
// one malformed link must not stop the rest of the contents list.

export function fragmentId(href) {
  if (typeof href !== "string") throw new TypeError("fragmentId needs an href string");
  if (!href.startsWith("#")) return null;
  const raw = href.slice(1);
  if (!raw) return null;
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
}

// pairs: [href, link] entries in page order. getById(id) returns the section
// element or null. Returns a Map from section to every link that points at
// it, in page order. Links with no fragment or no matching section are left
// out.
export function groupTocLinks(pairs, getById) {
  if (typeof pairs?.[Symbol.iterator] !== "function") throw new TypeError("groupTocLinks needs iterable [href, link] pairs");
  if (typeof getById !== "function") throw new TypeError("groupTocLinks needs a getById function");
  const links = new Map();
  for (const pair of pairs) {
    if (!Array.isArray(pair) || pair.length !== 2) throw new TypeError("groupTocLinks pairs must be [href, link]");
    const [href, link] = pair;
    const id = fragmentId(href);
    if (id === null) continue;
    const target = getById(id);
    if (!target) continue;
    const group = links.get(target);
    if (group) group.push(link);
    else links.set(target, [link]);
  }
  return links;
}
