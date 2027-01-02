// Apply a saved theme choice before first paint. Without one, CSS follows the OS.
// The browser bar takes the same ground colour as the page, so a saved light
// choice does not sit under the dark bar the markup states. The two values are
// the --bg tokens in site/assets/css/site.css.
(function () {
  try {
    var t = localStorage.getItem("weft-theme");
    if (t === "light" || t === "dark") {
      document.documentElement.setAttribute("data-theme", t);
      var bar = document.querySelector('meta[name="theme-color"]');
      if (bar) bar.setAttribute("content", t === "light" ? "#f6f3ec" : "#08090a");
    }
  } catch (e) { /* storage unavailable: follow the OS */ }
})();
