// Loaded before the page is drawn, so that the right theme shows from the start.
try {
  document.documentElement.dataset.theme = localStorage.getItem("tt_theme")
    || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
} catch (e) {}
