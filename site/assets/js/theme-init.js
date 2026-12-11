// Applies the theme before first paint (kept external for a strict CSP).
// Crisp light is the default; a saved choice wins.
(function () {
  var t = "light";
  try {
    var s = localStorage.getItem("oab-theme");
    if (s === "light" || s === "dark") t = s;
  } catch (e) { /* storage unavailable */ }
  document.documentElement.setAttribute("data-theme", t);
  var m = document.querySelector('meta[name="theme-color"]');
  if (m) m.setAttribute("content", t === "dark" ? "#0D1015" : "#FFFFFF");
})();
