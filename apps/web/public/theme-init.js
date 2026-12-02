// Tema (D57): se aplica antes de React para que no haya parpadeo. Archivo propio porque la CSP no permite scripts en línea.
(function () {
  var theme = "light";
  try {
    if (localStorage.getItem("edumaster.theme") === "dark") theme = "dark";
  } catch (e) {}
  document.documentElement.setAttribute("data-theme", theme);
  var meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", theme === "dark" ? "#141318" : "#F6F3EC");
})();
