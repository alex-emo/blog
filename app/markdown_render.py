"""Markdown 渲染。文章发布时渲染一次存库，读接口直接用 HTML，省 CPU。

解析改用 markdown-it-py（CommonMark 语法）+ 若干插件，渲染阶段再接入
Pygments 代码高亮、公式与目录，避免旧实现用正则预处理全文带来的破坏：
公式整理只作用于数学 token 本身，代码块内容不再被 ``_``、``$`` 误伤。
"""
from __future__ import annotations

import html as _html
import re
import threading
import unicodedata

from markdown_it import MarkdownIt
from mdit_py_plugins.attrs.parse import ParseError, parse as _parse_attrs
from mdit_py_plugins.dollarmath.index import math_inline_dollar
from mdit_py_plugins.subscript import sub_plugin
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import TextLexer, get_lexer_by_name
from pygments.util import ClassNotFound


# ---------------------------------------------------------------------------
# 数学公式整理（保留旧实现的行为）
# ---------------------------------------------------------------------------
_MATH_FUNCS = {
    "max": r"\max", "min": r"\min", "log": r"\log", "ln": r"\ln",
    "exp": r"\exp", "sin": r"\sin", "cos": r"\cos", "tan": r"\tan",
    "gcd": r"\gcd", "lim": r"\lim",
}
_IDENT = re.compile(r"(?<![\\A-Za-z])([A-Za-z]{2,})(?![A-Za-z])")
_FUNC = re.compile(r"(?<![\\A-Za-z])(max|min|log|ln|exp|sin|cos|tan|gcd|lim)(?![A-Za-z])")


def _tidy_plain_math(seg: str) -> str:
    """只处理普通数学片段：log2、函数名、多字母标识符。"""
    seg = re.sub(r"(?<![\\A-Za-z])log2(?![A-Za-z0-9])", r"\\log_2", seg)
    seg = _FUNC.sub(lambda m: _MATH_FUNCS[m.group(1)], seg)
    seg = _IDENT.sub(lambda m: "\\mathrm{" + m.group(1) + "}", seg)
    return seg


# 这些命令的花括号参数是"名字/文本"，不能被 \mathrm{} 包起来
_PROTECTED_GROUP = re.compile(
    r"\\(?:begin|end|text|textrm|textbf|textit|mathrm|mathbf|mathit|"
    r"mathbb|mathcal|mathsf|mathtt|operatorname|label|tag|href|url|color|"
    r"hspace|vspace)"
    r"\s*\{[^{}]*\}"
    r"|\\\[[^\]\n]*\]"
)


def _tidy_math_segment(seg: str) -> str:
    """把 log2 变成 \\log_2，把 st 这类多字母变量变成正体。

    TeX 默认把连续字母当成多个变量相乘（st 会排成 s·t），
    这里对常见函数名与多字母标识符做一次轻量修正。

    但命令参数里的词必须原样保留：\\begin{cases}、\\text{...}、
    \\mathrm{...} 一旦被改成 \\mathrm{cases} 就会报
    "Invalid environment name"。
    """
    out: list[str] = []
    last = 0
    for m in _PROTECTED_GROUP.finditer(seg):
        out.append(_tidy_plain_math(seg[last : m.start()]))
        out.append(m.group(0))
        last = m.end()
    out.append(_tidy_plain_math(seg[last:]))
    return "".join(out)


# ---------------------------------------------------------------------------
# 数学规则：$...$ / $$...$$ / \(...\) / \[...\]
# ---------------------------------------------------------------------------
def _is_escaped(src: str, pos: int) -> bool:
    """pos 处的反斜杠是否被前面的反斜杠转义。"""
    backslashes = 0
    pos -= 1
    while pos >= 0 and src[pos] == "\\":
        backslashes += 1
        pos -= 1
    return backslashes % 2 == 1


def _math_inline_paren(state, silent: bool) -> bool:
    """行内 \\(...\\)。允许跨行；\\( 和 \\) 自身被转义时不算。"""
    src = state.src
    pos = state.pos
    if not src.startswith("\\(", pos):
        return False
    if _is_escaped(src, pos):
        return False
    end = src.find("\\)", pos + 2, state.posMax)
    while end != -1 and _is_escaped(src, end):
        end = src.find("\\)", end + 2, state.posMax)
    if end == -1:
        return False
    content = src[pos + 2 : end]
    if not content.strip():
        return False
    if silent:
        return True
    token = state.push("math_inline", "math", 0)
    token.content = content
    token.markup = "\\("
    state.pos = end + 2
    return True


def _block_math_lines(state, startLine: int, endLine: int, close_marker: str):
    """从 startLine+1 开始找独占一行的关闭标记，返回行号或 None。"""
    next_line = startLine
    while True:
        next_line += 1
        if next_line >= endLine:
            return None
        pos = state.bMarks[next_line] + state.tShift[next_line]
        maximum = state.eMarks[next_line]
        if pos < maximum and state.sCount[next_line] < state.blkIndent:
            return None
        if state.src[pos:maximum].strip() == close_marker:
            return next_line


def _math_block_dollar(state, startLine: int, endLine: int, silent: bool) -> bool:
    """块级 $$：单独一行的 $$ 开/闭（可含空行），以及独立成段的 $$...$$。

    单行的 $$...$$ 只有在块起始位置才成为公式块；出现在段落中间时交给
    行内规则（与旧实现、demo 的“文本优先级”一致）。段落可以被 $$ fence
    中断；但单行 $$...$$ 不中断段落。
    """
    if state.is_code_block(startLine):
        return False
    pos = state.bMarks[startLine] + state.tShift[startLine]
    maximum = state.eMarks[startLine]
    if pos + 2 > maximum or state.src[pos : pos + 2] != "$$":
        return False
    rest = state.src[pos + 2 : maximum].strip()

    if rest == "":
        close = _block_math_lines(state, startLine, endLine, "$$")
        if close is None:
            return False
        if silent:
            return True
        content = state.getLines(startLine + 1, close, state.sCount[startLine], True).strip()
        if not content:
            return False
        state.line = close + 1
        token = state.push("math_block", "math", 0)
        token.content = content
        token.markup = "$$"
        token.meta = {"multiline": True}
        token.map = [startLine, state.line]
        return True

    if rest.endswith("$$") and len(rest) > 2:
        if silent:
            return False
        content = rest[:-2].strip()
        if not content:
            return False
        state.line = startLine + 1
        token = state.push("math_block", "math", 0)
        token.content = content
        token.markup = "$$"
        token.meta = {"multiline": False}
        token.map = [startLine, state.line]
        return True

    return False


def _math_block_bracket(state, startLine: int, endLine: int, silent: bool) -> bool:
    """块级 \\[...\\]：独占行开闭，或单行 \\[ ... \\]（可中断段落）。"""
    if state.is_code_block(startLine):
        return False
    pos = state.bMarks[startLine] + state.tShift[startLine]
    maximum = state.eMarks[startLine]
    if pos + 2 > maximum or state.src[pos : pos + 2] != "\\[":
        return False
    rest = state.src[pos + 2 : maximum].strip()

    if rest == "":
        close = _block_math_lines(state, startLine, endLine, "\\]")
        if close is None:
            return False
        if silent:
            return True
        content = state.getLines(startLine + 1, close, state.sCount[startLine], True).strip()
        if not content:
            return False
        state.line = close + 1
        token = state.push("math_block", "math", 0)
        token.content = content
        token.markup = "\\["
        token.meta = {"multiline": True}
        token.map = [startLine, state.line]
        return True

    if rest.endswith("\\]") and len(rest) > 2:
        content = rest[:-2].strip()
        if not content:
            return False
        if silent:
            return True
        state.line = startLine + 1
        token = state.push("math_block", "math", 0)
        token.content = content
        token.markup = "\\["
        token.meta = {"multiline": False}
        token.map = [startLine, state.line]
        return True

    return False


def _render_math_inline(self, tokens, idx, options, env) -> str:
    token = tokens[idx]
    content = _html.escape(_tidy_math_segment(token.content), quote=False)
    return f'<span class="arithmatex">\\({content}\\)</span>'


def _render_math_block(self, tokens, idx, options, env) -> str:
    token = tokens[idx]
    content = _html.escape(_tidy_math_segment(token.content), quote=False)
    if (token.meta or {}).get("multiline"):
        body = "\\[\n" + content + "\n\\]"
    else:
        body = "\\[" + content + "\\]"
    return f'<div class="arithmatex">{body}</div>\n'


# ---------------------------------------------------------------------------
# 行内属性 {: #id .cls width=300 }
# ---------------------------------------------------------------------------
def _safe_attrs(attrs: dict[str, str]) -> dict[str, str]:
    """移除事件处理属性（旧实现会把 onclick 等原样输出）。"""
    return {k: v for k, v in attrs.items() if not k.lower().startswith("on")}


def _merge_attrs(token, attrs: dict[str, str]) -> None:
    for key, value in attrs.items():
        if key == "class" and token.attrs and token.attrs.get("class"):
            token.attrSet("class", f"{token.attrs['class']} {value}")
        else:
            token.attrSet(key, value)


_ATTR_SYNTAX = re.compile(r"\{:\s*([^{}]*?)\s*\}\s*$", re.S)


def _heading_attrs_rule(state) -> None:
    """标题末尾的 {: #id .cls } 作用到 heading_open 上。"""
    tokens = state.tokens
    for i, token in enumerate(tokens):
        if token.type != "heading_open" or i + 1 >= len(tokens):
            continue
        inline = tokens[i + 1]
        if inline.type != "inline":
            continue
        match = _ATTR_SYNTAX.search(inline.content)
        if not match:
            continue
        try:
            _end, attrs = _parse_attrs("{" + match.group(1).strip() + "}")
        except ParseError:
            continue
        inline.content = inline.content[: match.start()].rstrip()
        _merge_attrs(token, _safe_attrs(attrs))


def _attr_target(children, index):
    """取紧邻属性块之前的元素起始 token；属性只作用于图片/代码/链接/强调等。"""
    k = index - 1
    if k < 0:
        return None
    token = children[k]
    if token.nesting == 0:
        return token if token.type in ("image", "code_inline") else None
    if token.nesting < 0:
        depth = 0
        while k >= 0:
            current = children[k]
            if current.nesting < 0:
                depth += 1
            elif current.nesting > 0:
                depth -= 1
                if depth == 0:
                    return current
            k -= 1
    return None


def _inline_attr_rule(state) -> None:
    """把行内元素后的 {: ... } 合并到对应元素。

    必须放在 inline 之后的 core 阶段：强调在 inline 解析末尾才由分隔符
    后处理生成 strong_open/em_open，若在 inline 规则里取 token 会拿不到。
    """
    for block in state.tokens:
        if block.type != "inline" or not block.children:
            continue
        children = block.children
        i = 0
        while i < len(children):
            child = children[i]
            if child.type != "text" or not child.content.startswith("{:"):
                i += 1
                continue
            try:
                end, attrs = _parse_attrs("{" + child.content[2:])
            except ParseError:
                i += 1
                continue
            target = _attr_target(children, i)
            if target is None:
                i += 1
                continue
            _merge_attrs(target, _safe_attrs(attrs))
            child.content = child.content[2 + end :]
            if not child.content:
                children.pop(i)
            else:
                i += 1


# ---------------------------------------------------------------------------
# 目录
# ---------------------------------------------------------------------------
_IDCOUNT_RE = re.compile(r"^(.*)_(\d+)$")
_SLUG_RE = re.compile(r"[^\w\s-]")


def _slugify(value: str) -> str:
    """与旧 Python-Markdown toc 扩展一致的 slugify（ASCII、空格转 -）。"""
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    value = _SLUG_RE.sub("", value).strip().lower()
    return re.sub(r"[-\s]+", "-", value)


def _unique_id(value: str, used: set[str]) -> str:
    while value in used or not value:
        match = _IDCOUNT_RE.match(value)
        if match:
            value = f"{match.group(1)}_{int(match.group(2)) + 1}"
        else:
            value = f"{value}_1"
    used.add(value)
    return value


def _nest_toc_tokens(toc_list: list[dict]) -> list[dict]:
    """同 Python-Markdown nest_toc_tokens：容忍跳级，把子项挂到最近父项。"""
    ordered: list[dict] = []
    if not toc_list:
        return ordered
    items = [dict(item, children=[]) for item in toc_list]
    last = items.pop(0)
    levels = [last["level"]]
    ordered.append(last)
    parents: list[dict] = []
    while items:
        item = items.pop(0)
        current = item["level"]
        if current < levels[-1]:
            levels.pop()
            to_pop = 0
            for parent in reversed(parents):
                if current <= parent["level"]:
                    to_pop += 1
                else:
                    break
            if to_pop:
                levels = levels[:-to_pop]
                parents = parents[:-to_pop]
            levels.append(current)
        if current == levels[-1]:
            (parents[-1]["children"] if parents else ordered).append(item)
        else:
            last["children"].append(item)
            parents.append(last)
            levels.append(current)
        last = item
    return ordered


def _strip_tags(text: str) -> str:
    while True:
        start = text.find("<!--")
        if start == -1:
            break
        end = text.find("-->", start)
        if end == -1:
            break
        text = f"{text[:start]}{text[end + 3:]}"
    while True:
        start = text.find("<")
        if start == -1:
            break
        end = text.find(">", start)
        if end == -1:
            break
        text = f"{text[:start]}{text[end + 1:]}"
    return " ".join(text.split())


def _plain_inline(inline_token) -> str:
    """取 inline token 的可见文本，用于标题 id 与目录锚文本。"""
    parts: list[str] = []
    for child in inline_token.children or []:
        if child.type in ("text", "code_inline"):
            parts.append(child.content)
        elif child.type in ("math_inline", "math_inline_double"):
            parts.append("\\(" + _tidy_math_segment(child.content) + "\\)")
        elif child.type == "html_inline":
            parts.append(_html.unescape(_strip_tags(child.content)))
        elif child.type in ("softbreak", "hardbreak"):
            parts.append(" ")
    return " ".join("".join(parts).split())


def _toc_rule(state) -> None:
    tokens = state.tokens

    used: set[str] = set()
    for token in tokens:
        attrs = token.attrs or {}
        if "id" in attrs:
            used.add(str(attrs["id"]))
        for child in token.children or []:
            child_attrs = child.attrs or {}
            if "id" in child_attrs:
                used.add(str(child_attrs["id"]))

    toc_tokens: list[dict] = []
    for i, token in enumerate(tokens):
        if token.type != "heading_open":
            continue
        level = int(token.tag[1])
        inline = tokens[i + 1] if i + 1 < len(tokens) else None
        plain = _plain_inline(inline) if inline is not None and inline.type == "inline" else ""
        attrs = token.attrs or {}
        if "id" in attrs:
            heading_id = str(attrs["id"])
        else:
            heading_id = _unique_id(_slugify(plain), used)
            token.attrSet("id", heading_id)
        if 2 <= level <= 4:
            toc_tokens.append({
                "level": level,
                "id": heading_id,
                "name": _html.escape(plain, quote=False),
            })

    state.env["toc_tokens"] = _nest_toc_tokens(toc_tokens)


def _build_toc(toc_tokens: list[dict]) -> str:
    if not toc_tokens:
        return ""

    def build(items: list[dict]) -> str:
        out: list[str] = []
        for item in items:
            link = f'<a href="#{_html.escape(item["id"])}">{item["name"]}</a>'
            if item["children"]:
                out.append(f"<li>{link}<ul>\n{build(item['children'])}</ul>\n</li>\n")
            else:
                out.append(f"<li>{link}</li>\n")
        return "".join(out)

    return '<div class="toc">\n<ul>\n' + build(toc_tokens) + "</ul>\n</div>\n"


# ---------------------------------------------------------------------------
# 代码高亮
# ---------------------------------------------------------------------------
def _highlight_code(code: str, lang: str = "") -> str:
    code = code.strip("\n")
    if lang:
        try:
            lexer = get_lexer_by_name(lang)
        except ClassNotFound:
            lexer = TextLexer()
    else:
        lexer = TextLexer()
    out = highlight(code, lexer, HtmlFormatter(cssclass="codehilite", wrapcode=True))
    return out.rstrip("\n")


def _render_fence(self, tokens, idx, options, env) -> str:
    token = tokens[idx]
    info = (token.info or "").strip()
    lang = info.split()[0] if info else ""
    return _highlight_code(token.content, lang) + "\n"


def _render_code_block(self, tokens, idx, options, env) -> str:
    return _highlight_code(tokens[idx].content) + "\n"


def _render_s_open(self, tokens, idx, options, env) -> str:
    return "<del>"


def _render_s_close(self, tokens, idx, options, env) -> str:
    return "</del>"


# ---------------------------------------------------------------------------
# 解析器构建
# ---------------------------------------------------------------------------
def _build_markdown(*, inline: bool = False) -> MarkdownIt:
    md = MarkdownIt("commonmark", {
        "html": not inline,
        "breaks": not inline,
        "xhtmlOut": True,
        "linkify": False,
        "typographer": False,
    })
    md.enable(["table", "strikethrough"])
    md.use(sub_plugin)

    dollar = math_inline_dollar(allow_space=False, allow_digits=False, allow_double=True)
    md.inline.ruler.before("escape", "math_inline_dollar", dollar)
    md.inline.ruler.before("escape", "math_inline_paren", _math_inline_paren)

    if not inline:
        alt = {"alt": ["paragraph", "reference", "blockquote", "list"]}
        md.block.ruler.before("fence", "math_block_dollar", _math_block_dollar, alt)
        md.block.ruler.before("fence", "math_block_bracket", _math_block_bracket, alt)
        md.core.ruler.after("block", "heading_attrs", _heading_attrs_rule)

    md.core.ruler.after("inline", "inline_attrs", _inline_attr_rule)
    if not inline:
        md.core.ruler.after("inline_attrs", "toc", _toc_rule)

    md.add_render_rule("math_inline", _render_math_inline)
    md.add_render_rule("math_inline_double", _render_math_inline)
    md.add_render_rule("math_block", _render_math_block)
    md.add_render_rule("fence", _render_fence)
    md.add_render_rule("code_block", _render_code_block)
    md.add_render_rule("s_open", _render_s_open)
    md.add_render_rule("s_close", _render_s_close)
    return md


_local = threading.local()


def _markdown() -> MarkdownIt:
    md = getattr(_local, "md", None)
    if md is None:
        md = _build_markdown()
        _local.md = md
    return md


def _inline_markdown() -> MarkdownIt:
    md = getattr(_local, "inline_md", None)
    if md is None:
        md = _build_markdown(inline=True)
        _local.inline_md = md
    return md


# ---------------------------------------------------------------------------
# 公开接口（保持与原实现一致）
# ---------------------------------------------------------------------------
def render(text: str) -> str:
    """Markdown -> HTML 片段。"""
    return _markdown().render(text or "")


def render_with_toc(text: str) -> tuple[str, str]:
    """Markdown -> (HTML, 目录 HTML)。目录取 h2-h4，没有标题时返回空串。"""
    env: dict = {}
    html = _markdown().render(text or "", env)
    toc = _build_toc(env.get("toc_tokens") or [])
    return html, toc


def render_inline(text: str) -> str:
    """行内 Markdown：标题用。不包外层 <p>，不解析裸 HTML。"""
    source = (text or "").strip()
    if not source:
        return ""
    return _inline_markdown().renderInline(source, {})


def strip_inline(text: str) -> str:
    """标题的纯文本版本：去掉公式定界符与强调标记，给 meta / RSS / JSON-LD 用。"""
    plain = re.sub(r"\${1,2}([^$]*)\${1,2}", r"\1", text or "")
    plain = re.sub(r"\\\((.*?)\\\)", r"\1", plain, flags=re.S)
    plain = re.sub(r"\\\[(.*?)\\\]", r"\1", plain, flags=re.S)
    plain = re.sub(r"(?:\*\*|__|~~|`|\*|_)", "", plain)
    plain = re.sub(r"<[^>]*>", "", plain)
    plain = re.sub(r"\\([A-Za-z]+)", r"\1", plain)
    return " ".join(plain.split())


def pygments_css(light_style: str = "friendly", dark_style: str = "one-dark") -> str:
    """生成代码高亮 CSS：浅色为默认，深色挂在 html[data-theme="dark"] 下。

    主题由前端三态开关控制（data-theme），所以不能再用 prefers-color-scheme。
    """
    light = HtmlFormatter(style=light_style).get_style_defs(".codehilite")
    dark = HtmlFormatter(style=dark_style).get_style_defs(".codehilite")
    dark_block = "\n".join("  " + line if line.strip() else line for line in dark.splitlines())
    return (
        "/* 浅色主题 */\n" + light + "\n\n"
        'html[data-theme="dark"] {\n  /* 深色主题 */\n' + dark_block + "\n}\n"
    )


def has_math(html: str) -> bool:
    """正文是否包含数学公式（arithmatex 的产物），用于决定是否加载 MathJax。"""
    return 'class="arithmatex"' in (html or "")
