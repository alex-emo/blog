/* 移动端汉堡菜单：展开/收起、Esc 关闭、点击外部关闭、焦点管理。 */
(function () {
  "use strict";

  const toggle = document.getElementById("menu-toggle");
  const nav = document.getElementById("site-nav");
  if (!toggle || !nav) return;
  document.documentElement.classList.add("has-js");

  const links = Array.prototype.slice.call(nav.querySelectorAll("a"));

  function setOpen(open, focusFirst) {
    nav.classList.toggle("is-open", open);
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    toggle.setAttribute("aria-label", open ? "关闭菜单" : "打开菜单");
    if (open && focusFirst && links.length) links[0].focus({ preventScroll: true });
  }

  toggle.addEventListener("click", (event) => {
    event.stopPropagation();
    setOpen(!nav.classList.contains("is-open"), true);
  });

  nav.addEventListener("click", (event) => {
    if (event.target.closest("a")) setOpen(false, false);
  });

  document.addEventListener("click", (event) => {
    if (!nav.classList.contains("is-open")) return;
    if (!nav.contains(event.target) && !toggle.contains(event.target)) setOpen(false, false);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && nav.classList.contains("is-open")) {
      setOpen(false, false);
      toggle.focus({ preventScroll: true });
    }
  });
})();
