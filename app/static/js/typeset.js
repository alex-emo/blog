/* 中文排印：按《中文排版需求》的基本规则重排正文。
 *
 * 只处理文章页的 .prose：用 canvas 量字宽，自己决定断行，
 * 再按行输出文本块，由浏览器做行内两端对齐（text-align-last: justify）。
 * 默认开启；任何异常都静默回退原始 HTML。
 */
(function () {
  "use strict";

  var proses = Array.prototype.slice.call(document.querySelectorAll(".prose"));
  if (!proses.length || !window.Intl || !Intl.Segmenter) return;

  var canvas = document.createElement("canvas");
  var ctx = canvas.getContext("2d");
  if (!ctx) return;

  var segmenter = new Intl.Segmenter("zh", { granularity: "grapheme" });

  var OPEN_PUNCT = "（《「『【〔〈“‘([{<";
  var CLOSE_PUNCT = "，。、；：！？）》」』】〕〉”’…—～·%‰℃,.;:!?%)]}>";
  var CJK_PUNCT = /[\u2018-\u201F\u2026\u2014\u00B7\u3000-\u303F\uFF00-\uFFEF]/;
  var ASCII_PUNCT = /[!-/:-@\[-`{-~]/;
  var SKIP_TAGS = new Set([
    "PRE", "TABLE", "THEAD", "TBODY", "TR", "TD", "TH",
    "IMG", "SVG", "FIGURE", "MJX-CONTAINER", "KATEX", "SCRIPT", "STYLE", "TEXTAREA", "BUTTON",
  ]);
  var TARGETS = new Set(["P", "H2", "H3", "H4", "LI", "DD", "DT"]);
  var SKIP_ANCESTORS = ".toc-box, .post-meta, .post-kicker, .post-neighbors, .comment-form, #comments, .card-meta";

  var originals = new WeakMap();
  var style = { font: "", boldFont: "", size: 16, gap: 4 };

  function isCJK(ch) {
    return /[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]/.test(ch);
  }

  function isLatin(ch) {
    return /[A-Za-z0-9]/.test(ch);
  }

  function isSpaceToken(token) {
    return token.type === "space";
  }

  function canEndLine(token) {
    if (isSpaceToken(token)) return false;
    return OPEN_PUNCT.indexOf(token.text[token.text.length - 1]) === -1;
  }

  function isClosePunct(token) {
    if (!token || isSpaceToken(token)) return false;
    return CLOSE_PUNCT.indexOf(token.text[0]) !== -1;
  }

  function canStartLine(token) {
    if (isSpaceToken(token)) return true;
    return !isClosePunct(token);
  }

  function readStyle(block) {
    var cs = getComputedStyle(block);
    style.font = cs.fontStyle + " " + cs.fontWeight + " " + cs.fontSize + " " + cs.fontFamily;
    style.boldFont = cs.fontStyle + " bold " + cs.fontSize + " " + cs.fontFamily;
    style.size = parseFloat(cs.fontSize) || 16;
    style.gap = style.size * 0.25;
    style.letterSpacing = cs.letterSpacing || "normal";
  }

  function setCtxFont(font, letterSpacing) {
    ctx.font = font;
    // 让 canvas 的度量带上 letter-spacing，否则行宽会算少一点
    if ("letterSpacing" in ctx) ctx.letterSpacing = letterSpacing || "normal";
  }

  function tokenizeText(text) {
    var chars = Array.from(segmenter.segment(text), function (s) { return s.segment; });
    var tokens = [];
    var word = "";

    function flush() {
      if (!word) return;
      tokens.push({ text: word, type: "word" });
      word = "";
    }

    function latinAt(i) {
      return i >= 0 && i < chars.length && /[A-Za-z0-9]/.test(chars[i]);
    }

    for (var i = 0; i < chars.length; i += 1) {
      var ch = chars[i];
      if (ch === " " || ch === "\u00A0") {
        flush();
        tokens.push({ text: ch, type: "space" });
      } else if (isCJK(ch)) {
        flush();
        tokens.push({ text: ch, type: "cjk" });
      } else if (CJK_PUNCT.test(ch)) {
        flush();
        tokens.push({ text: ch, type: "punct" });
      } else if (ASCII_PUNCT.test(ch)) {
        // 撇号、连字符、点号夹在拉丁字母之间时属于单词（don't、e-mail、3.14）
        if ("'\u2019-.".indexOf(ch) !== -1 && latinAt(i - 1) && latinAt(i + 1)) {
          word += ch;
        } else {
          flush();
          tokens.push({ text: ch, type: "punct" });
        }
      } else {
        word += ch;
      }
    }
    flush();
    return tokens;
  }

  function isBold(node) {
    var cur = node.parentNode;
    while (cur && cur.nodeType === 1) {
      if (cur.tagName === "STRONG" || cur.tagName === "B") return true;
      cur = cur.parentNode;
    }
    return false;
  }

  function inlinePath(node, block) {
    var path = [];
    var cur = node.parentNode;
    while (cur && cur !== block) {
      if (cur.nodeType === 1 && !SKIP_TAGS.has(cur.tagName)) path.unshift(cur);
      cur = cur.parentNode;
    }
    return path;
  }

  function collectTokens(block) {
    var tokens = [];
    var walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT, {
      acceptNode: function (node) {
        if (!node.parentElement) return NodeFilter.FILTER_REJECT;
        if (node.parentElement.closest("pre, table, img, svg, mjx-container, .katex, figure")) {
          return NodeFilter.FILTER_REJECT;
        }
        return node.textContent.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      },
    });

    var node;
    while ((node = walker.nextNode())) {
      var codeEl = node.parentElement && node.parentElement.closest("code");
      var pathNodes = inlinePath(node, block);
      var path = pathNodes
        .filter(function (el) { return !el.hasAttribute("data-ts-key"); })
        .map(function (el) {
          return {
            tag: el.tagName,
            attrs: Array.prototype.map.call(el.attributes, function (a) { return [a.name, a.value]; }),
            key: el.tagName + "|" + Array.prototype.map.call(el.attributes, function (a) { return a.name + "=" + a.value; }).join("|"),
          };
        });
      var bold = isBold(node);
      if (codeEl) {
        // 行内代码整体作为一个不可断的 token，按它自己的字体宽度计算
        var codeFont = getComputedStyle(codeEl).font;
        var previousFont = ctx.font;
        setCtxFont(codeFont, getComputedStyle(codeEl).letterSpacing);
        tokens.push({
          text: node.textContent,
          type: "code",
          path: path,
          bold: false,
          width: ctx.measureText(node.textContent).width,
        });
        setCtxFont(previousFont, style.letterSpacing);
      } else {
        tokenizeText(node.textContent).forEach(function (token) {
          token.path = path;
          token.bold = bold;
          tokens.push(token);
        });
      }
    }

    tokens.forEach(function (token) {
      if (token.type === "code") return;
      setCtxFont(token.bold ? style.boldFont : style.font, style.letterSpacing);
      token.width = ctx.measureText(token.text).width;
    });
    return tokens;
  }

  function needsGap(prev, next) {
    if (!prev || !next || isSpaceToken(prev) || isSpaceToken(next)) return false;
    var a = prev.text[prev.text.length - 1];
    var b = next.text[0];
    return (isCJK(a) && isLatin(b)) || (isLatin(a) && isCJK(b));
  }

  function makeLine(tokens, isLast) {
    var line = document.createElement("span");
    line.className = "ts-line" + (isLast ? " ts-line--last" : "");
    var stack = [];
    var prev = null;

    tokens.forEach(function (token) {
      if (needsGap(prev, token)) {
        var gap = document.createElement("span");
        gap.className = "ts-gap";
        line.appendChild(gap);
      }
      var common = 0;
      while (common < stack.length && common < token.path.length && stack[common].key === token.path[common].key) {
        common += 1;
      }
      while (stack.length > common) stack.pop();
      var parent = stack.length ? stack[stack.length - 1].el : line;
      for (var i = common; i < token.path.length; i += 1) {
        var spec = token.path[i];
        var el = document.createElement(spec.tag.toLowerCase());
        spec.attrs.forEach(function (pair) { el.setAttribute(pair[0], pair[1]); });
        el.setAttribute("data-ts-key", spec.key);
        parent.appendChild(el);
        stack.push({ el: el, key: spec.key });
        parent = el;
      }
      parent.appendChild(document.createTextNode(token.text));
      prev = token;
    });
    return line;
  }

  function availableWidth(block) {
    var cs = getComputedStyle(block);
    var width = block.clientWidth - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
    return width > 60 ? width : 0;
  }

  function lineWidth(tokens) {
    var total = 0;
    for (var i = 0; i < tokens.length; i += 1) {
      total += tokens[i].width;
      if (i > 0 && needsGap(tokens[i - 1], tokens[i])) total += style.gap;
    }
    return total;
  }

  function breakLines(tokens, width) {
    var lines = [];
    var current = [];
    var currentWidth = 0;

    for (var i = 0; i < tokens.length; i += 1) {
      var token = tokens[i];
      if (isSpaceToken(token) && current.length === 0) continue;
      var extra = token.width + (current.length && needsGap(current[current.length - 1], token) ? style.gap : 0);

      if (current.length && currentWidth + extra > width + 0.5) {
        // 行首禁则：收尾标点强行留在上一行
        if (isClosePunct(token)) {
          current.push(token);
          currentWidth += extra;
          continue;
        }
        while (current.length && !canEndLine(current[current.length - 1])) current.pop();
        if (!current.length) {
          current.push(token);
          currentWidth = token.width;
          continue;
        }
        lines.push(current);
        current = [];
        currentWidth = 0;
        if (isSpaceToken(token)) continue;
        if (isClosePunct(token)) {
          // 标点不能做行首，放到上一行末尾（允许轻微超宽）
          var lastLine = lines[lines.length - 1];
          lastLine.push(token);
          continue;
        }
        current.push(token);
        currentWidth = token.width;
        continue;
      }

      current.push(token);
      currentWidth += extra;
    }
    if (current.length) lines.push(current);
    return lines;
  }

  function typesetBlock(block) {
    if (!originals.has(block)) {
      originals.set(block, Array.prototype.map.call(block.childNodes, function (n) { return n.cloneNode(true); }));
    } else {
      var saved = originals.get(block);
      block.replaceChildren.apply(block, saved.map(function (n) { return n.cloneNode(true); }));
    }

    if (block.querySelector("pre, table, img, svg, mjx-container, .katex, figure")) return;

    readStyle(block);
    setCtxFont(style.font, style.letterSpacing);
    var baseWidth = availableWidth(block);
    if (!baseWidth) return;
    var tokens = collectTokens(block);
    if (!tokens.length) return;

    // canvas 度量与真实排版总有零点几像素的差。先按可用宽度断行，
    // 再用 DOM 复查每行是否溢出；溢出就把宽度收一点重排，最多两轮。
    var width = baseWidth;
    for (var attempt = 0; attempt < 4; attempt += 1) {
      var lines = breakLines(tokens, width);
      if (!lines.length) return;
      var fragment = document.createDocumentFragment();
      lines.forEach(function (lineTokens, index) {
        fragment.appendChild(makeLine(lineTokens, index === lines.length - 1));
      });
      block.replaceChildren(fragment);

      var overflow = 0;
      Array.prototype.forEach.call(block.children, function (lineEl) {
        var delta = lineEl.scrollWidth - lineEl.clientWidth;
        if (delta > overflow) overflow = delta;
      });
      if (overflow <= 1) return;
      width = Math.max(80, width - overflow - 2);
    }
  }

  function eligible(block) {
    if (!TARGETS.has(block.tagName)) return false;
    if (block.closest(SKIP_ANCESTORS)) return false;
    // 列表项里有子列表 / 代码块时交给内层块自己排
    if (block.tagName === "LI" && block.querySelector("ul, ol, pre, table, blockquote")) return false;
    return true;
  }

  function run() {
    proses.forEach(function (prose) {
      var blocks = prose.querySelectorAll("p, h2, h3, h4, li, blockquote, dd, dt");
      Array.prototype.forEach.call(blocks, function (block) {
        if (!eligible(block)) return;
        try {
          typesetBlock(block);
        } catch (error) {
          if (window.console) console.warn("[typeset]", error);
        }
      });
    });
    document.documentElement.classList.add("typeset");
  }

  var timer = 0;
  // 尺寸变化时先把段落还原成浏览器自然折行（不会出现半截行），
  // 等拖拽停下来再用新宽度重新排，这样拖动过程中看到的始终是完整文本。
  var revertPending = false;

  function restoreAll() {
    originals.forEach(function (saved, block) {
      if (!block.isConnected) {
        originals.delete(block);
        return;
      }
      block.replaceChildren.apply(block, saved.map(function (n) { return n.cloneNode(true); }));
    });
  }

  function onResize() {
    if (!revertPending) {
      revertPending = true;
      requestAnimationFrame(function () {
        revertPending = false;
        restoreAll();
      });
    }
    schedule();
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(run, 80);
  }

  function begin() {
    var family = getComputedStyle(proses[0]).fontFamily;
    var ready = Promise.resolve();
    if (document.fonts && document.fonts.load) {
      ready = Promise.all([
        document.fonts.load('400 16px ' + family).catch(function () {}),
        document.fonts.load('700 16px ' + family).catch(function () {}),
      ]);
    }
    ready.then(function () {
      run();
      // 网页字体若晚一步加载完，用真实字形度量重排一次
      if (document.fonts && document.fonts.ready) document.fonts.ready.then(run);
    });
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", begin);
  } else {
    // defer 脚本执行时 DOMContentLoaded 尚未触发：让排在后面的数学渲染先跑
    setTimeout(begin, 0);
  }
  window.addEventListener("resize", onResize);
  window.addEventListener("load", schedule);
  if (window.ResizeObserver) {
    proses.forEach(function (prose) { new ResizeObserver(schedule).observe(prose); });
  }
})();
