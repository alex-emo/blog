/* 复制按钮：优先 Clipboard API，失败时退回选区复制。 */
(function () {
  "use strict";

  document.querySelectorAll(".copy-btn").forEach(function (button) {
    button.addEventListener("click", function () {
      var target = document.getElementById(button.dataset.copy);
      if (!target) return;
      var text = (target.textContent || "").trim();
      var done = function () {
        var original = button.textContent;
        button.textContent = "已复制";
        button.classList.add("is-copied");
        setTimeout(function () {
          button.textContent = original;
          button.classList.remove("is-copied");
        }, 1500);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done, fallback);
      } else {
        fallback();
      }
      function fallback() {
        var range = document.createRange();
        range.selectNodeContents(target);
        var selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        try {
          document.execCommand("copy");
          done();
        } catch (error) {
          /* 复制失败就保持选中，让用户自己按 Ctrl+C */
        }
      }
    });
  });
})();
