"""Markdown 渲染。文章发布时渲染一次存库，读接口直接用 HTML，省 CPU。"""
from __future__ import annotations

import html as _html
import re

import markdown
from pygments.formatters import HtmlFormatter

_EXTENSIONS = [
    "fenced_code",   # ``` 代码块
    "codehilite",    # 代码高亮（Pygments）
    "tables",        # 表格
    "toc",           # 标题锚点 + 目录
    "sane_lists",    # 列表解析更符合直觉
    "nl2br",         # 单个换行即换行，中文写作习惯
    "attr_list",     # 允许 {: .cls } 之类的属性
    "pymdownx.tilde",      # ~~删除线~~
    "pymdownx.arithmatex", # 数学公式，输出 \( \) / \[ \] 交给 MathJax
]

_EXTENSION_CONFIGS = {
    "codehilite": {"css_class": "codehilite", "guess_lang": False, "linenums": False},
    "toc": {"permalink": False, "toc_depth": "2-4"},
    "pymdownx.arithmatex": {"generic": True, "smart_dollar": False},
}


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


# 这些命令的花括号参数是"名字/文本"，不能被 \mathrm{} 包起来
_PROTECTED_GROUP = re.compile(
    r"\\(?:begin|end|text|textrm|textbf|textit|mathrm|mathbf|mathit|"
    r"mathbb|mathcal|mathsf|mathtt|operatorname|label|tag|href|url|color|"
    r"hspace|vspace)"
    r"\s*\{[^{}]*\}"
    r"|\\\[[^\]\n]*\]"
)

_BLOCK_MATH = re.compile(r"\$\$(.+?)\$\$", re.S)
_INLINE_MATH = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)\$(?!\$)")


def _tidy_math(text: str) -> str:
    text = _BLOCK_MATH.sub(lambda m: "$$" + _tidy_math_segment(m.group(1)) + "$$", text)
    return _INLINE_MATH.sub(lambda m: "$" + _tidy_math_segment(m.group(1)) + "$", text)


def _normalize_math_blocks(text: str) -> str:
    """让独占一行的 $$ ... $$ 前后各空一行。

    Markdown 只有空行才分段，紧贴正文的 $$ 块会被并进同一个段落，
    arithmatex 就识别不到，只能原样输出。这里补上分段用的空行。
    """
    lines = (text or "").splitlines()
    out: list[str] = []
    i = 0
    in_fence = False
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
        if not in_fence and stripped == "$$":
            j = i + 1
            while j < len(lines) and lines[j].strip() != "$$":
                j += 1
            if j < len(lines):
                if out and out[-1].strip():
                    out.append("")
                # $$ 块内部不能有空行，否则 arithmatex 会把整块当普通段落
                out.append(lines[i])
                out.extend(lines[k] for k in range(i + 1, j) if lines[k].strip())
                out.append(lines[j])
                if j + 1 < len(lines) and lines[j + 1].strip():
                    out.append("")
                i = j + 1
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def _new_markdown() -> markdown.Markdown:
    return markdown.Markdown(extensions=_EXTENSIONS, extension_configs=_EXTENSION_CONFIGS)


_renderer = _new_markdown()


def render(text: str) -> str:
    """Markdown -> HTML 片段。"""
    _renderer.reset()
    return _renderer.convert(_normalize_math_blocks(_tidy_math(text)))


def render_with_toc(text: str) -> tuple[str, str]:
    """Markdown -> (HTML, 目录 HTML)。目录取 h2-h4，没有标题时返回空串。"""
    _renderer.reset()
    html = _renderer.convert(_normalize_math_blocks(_tidy_math(text)))
    toc = getattr(_renderer, "toc", "") or ""
    if "<li>" not in toc:
        toc = ""
    return html, toc


_INLINE = markdown.Markdown(
    extensions=["pymdownx.tilde", "pymdownx.arithmatex"],
    extension_configs={"pymdownx.arithmatex": {"generic": True, "smart_dollar": False}},
)
_STRIP_MATH = re.compile(r"\${1,2}([^$]*)\${1,2}")
_STRIP_MARKS = re.compile(r"(?:\*\*|__|~~|`|\*|_)")


def render_inline(text: str) -> str:
    """行内 Markdown：标题用。只取单段落，去掉外层 <p>。"""
    source = _html.escape((text or "").strip())
    if not source:
        return ""
    _INLINE.reset()
    html = _INLINE.convert(source).strip()
    if html.startswith("<p>") and html.endswith("</p>") and html.count("<p>") == 1:
        html = html[3:-4]
    return html


def strip_inline(text: str) -> str:
    """标题的纯文本版本：去掉公式定界符与强调标记，给 meta / RSS / JSON-LD 用。"""
    plain = _STRIP_MATH.sub(r"\1", text or "")
    plain = _STRIP_MARKS.sub("", plain)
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
