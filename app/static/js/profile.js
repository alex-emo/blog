/* 左栏个人卡：窄屏默认收起；宽窄切换时自动展开/收起。 */
(function () {
  "use strict";

  var card = document.getElementById("profile-card");
  if (!card) return;
  var mq = window.matchMedia("(max-width: 900px)");
  if (mq.matches) card.open = false;
  mq.addEventListener("change", function (event) {
    card.open = !event.matches;
  });
})();
