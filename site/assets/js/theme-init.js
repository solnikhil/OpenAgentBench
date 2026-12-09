// Applies the saved theme before first paint (kept external for a strict CSP).
(function () {
  try {
    var t = localStorage.getItem("oab-theme");
    if (t === "light" || t === "dark") document.documentElement.setAttribute("data-theme", t);
  } catch (e) { /* storage unavailable */ }
})();
