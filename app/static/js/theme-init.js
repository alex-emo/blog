/* 主题三态引导：首屏渲染前定好 data-theme，避免闪白/闪黑。
 * 只读 localStorage["theme-mode"]，不写回；auto 时按 prefers-color-scheme 解析。
 * 前台与后台共用，需在 CSS 之前同步加载。
 */
(function () {
  "use strict";

  var root = document.documentElement;
  try {
    var mode = localStorage.getItem("theme-mode") || "auto";
    var dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = mode === "auto" ? (dark ? "dark" : "light") : mode;
    root.dataset.themeMode = mode;
  } catch (e) {
    root.dataset.theme = "light";
    root.dataset.themeMode = "auto";
  }
  root.classList.add("has-js");
})();
