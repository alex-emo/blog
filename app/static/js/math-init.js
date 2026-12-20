/* KaTeX auto-render 初始化。
 * 仅在 base.html 的 has_math 条件成立时加载，需排在 katex.min.js、
 * auto-render.min.js 之后执行。
 */
(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    if (typeof renderMathInElement !== "function") return;
    var nodes = document.querySelectorAll(".prose, .post-title, .card-title, .page-heading, .single-title, .about-title");
    for (var i = 0; i < nodes.length; i += 1) {
      renderMathInElement(nodes[i], {
        delimiters: [
          { left: "\\[", right: "\\]", display: true },
          { left: "\\(", right: "\\)", display: false }
        ],
        ignoredTags: ["script", "noscript", "style", "textarea", "pre", "code", "option"],
        throwOnError: false
      });
    }
  });
})();
