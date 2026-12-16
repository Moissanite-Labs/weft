// Paper pages: highlight the current section in the contents list.
// Theme, menu and copy buttons come from site.js.
import "./site.js";
import { holdAttention, setupAttention } from "./attention.js";
import { loadCondensed, setupCondense } from "./condense.js";
import { hasCondensed } from "./condensed-papers.js";
import { groupTocLinks } from "./toc-links.js";

// A paper with condensed versions beside it swaps the reading weave's motion
// for condensing prose; the others keep the reading weave as it is. Only the
// papers listed in condensed-papers.js fetch condensed.json.
holdAttention();
(hasCondensed(location.pathname) ? loadCondensed() : Promise.resolve(null)).then((data) => {
  if (!data) return setupAttention();
  const reading = setupAttention({ motion: false, panel: false });
  if (reading) setupCondense(data, reading);
});

const links = groupTocLinks(
  [...document.querySelectorAll(".paper-toc a[href^='#']")].map((a) => [a.getAttribute("href"), a]),
  (id) => document.getElementById(id),
);

if (links.size && "IntersectionObserver" in window) {
  let current = null;
  const visible = new Set();
  const update = () => {
    const first = [...links.keys()].find((el) => visible.has(el));
    if (!first || first === current) return;
    links.get(current)?.forEach((a) => a.classList.remove("active"));
    links.get(first).forEach((a) => a.classList.add("active"));
    current = first;
  };
  const io = new IntersectionObserver(
    (entries) => {
      for (const e of entries) (e.isIntersecting ? visible.add(e.target) : visible.delete(e.target));
      update();
    },
    { rootMargin: "-80px 0px -65% 0px" },
  );
  links.forEach((_, el) => io.observe(el));
}

// On narrow screens, collapse the contents list after choosing a section.
const toc = document.querySelector(".paper-toc details");
if (toc) {
  const narrow = window.matchMedia("(max-width: 980px)");
  if (narrow.matches) toc.open = false;
  toc.addEventListener("click", (ev) => {
    if (narrow.matches && ev.target.closest("a")) toc.open = false;
  });
}
