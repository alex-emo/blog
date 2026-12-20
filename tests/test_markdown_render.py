"""Markdown 渲染回归测试：公式、代码、属性、目录与行内接口。"""
from app import markdown_render


def test_math_block_tight_blank_list_quote():
    html = markdown_render.render("前文\n$$\n\nx=1\n\n$$\n后文")
    assert '<div class="arithmatex">\\[\nx=1\n\\]</div>' in html
    assert "<p>$$</p>" not in html
    # 段落可被 $$ fence 中断
    assert "<p>前文</p>" in html and "<p>后文</p>" in html

    tight = markdown_render.render("前文\n$$\na=b\n$$\n后文")
    assert "<p>前文</p>" in tight and "<p>后文</p>" in tight

    lst = markdown_render.render("- 项\n  $$\n  a=b\n  $$\n- 项2")
    assert '<div class="arithmatex">\\[\na=b\n\\]</div>' in lst
    assert "<li>项2</li>" in lst

    quote = markdown_render.render("> $$\n> a=b\n> $$")
    assert "<blockquote>" in quote and '<div class="arithmatex">' in quote


def test_math_inline_delimiter_and_currency():
    html = markdown_render.render("价格 $5 和 $10，然后 $x$，还有 $a$ 与 $b$")
    assert "价格 $5 和 $10，然后" in html
    assert html.count('class="arithmatex"') == 3  # x, a, b

    inline = markdown_render.render("行内 \\(a=b\\) 与 $$x$$ 结束")
    assert '<span class="arithmatex">\\(a=b\\)</span>' in inline
    assert '<span class="arithmatex">\\(x\\)</span>' in inline
    assert "$$" not in inline

    # 单行 $$ 在段首仍是块，在段落中间是行内
    assert '<div class="arithmatex">\\[a=b\\]</div>' in markdown_render.render("$$a=b$$")
    assert '<span class="arithmatex">\\(a=b\\)</span>' in markdown_render.render("前\n$$a=b$$\n后")

    # \[ \] 块可中断段落
    bracket = markdown_render.render("前\n\\[a=b\\]\n后")
    assert "<p>前</p>" in bracket and '<div class="arithmatex">\\[a=b\\]</div>' in bracket


def test_math_tidy_only_inside_math():
    html = markdown_render.render("`$x$` 和 `st` 以及 $log2 x$ 和 $st$")
    assert "<code>$x$</code>" in html and "<code>st</code>" in html
    assert "\\log_2 x" in html and "\\mathrm{st}" in html
    assert '`' not in html

    code = markdown_render.render("```bash\necho $PATH $HOME\n```")
    assert "codehilite" in code
    assert "$PATH" in code and "$HOME" in code
    assert "mathrm" not in code


def test_toc_and_inline_interfaces():
    html, toc = markdown_render.render_with_toc("## 中文标题\n\n### 子标题\n")
    assert '<h2 id="_1">中文标题</h2>' in html
    assert '<h3 id="_2">子标题</h3>' in html
    assert toc == (
        '<div class="toc">\n<ul>\n<li><a href="#_1">中文标题</a><ul>\n'
        '<li><a href="#_2">子标题</a></li>\n</ul>\n</li>\n</ul>\n</div>\n'
    )
    assert markdown_render.render_with_toc("无标题")[1] == ""

    html, toc = markdown_render.render_with_toc("## 标题 {: #custom .cls }\n\n## 标题\n")
    assert '<h2 id="custom" class="cls">标题</h2>' in html
    assert 'href="#custom"' in toc
    assert 'href="#_1"' in toc

    assert markdown_render.render_inline("$x^2$") == '<span class="arithmatex">\\(x^2\\)</span>'
    assert markdown_render.render_inline("~~del~~ ~sub~") == "<del>del</del> <sub>sub</sub>"
    assert markdown_render.render_inline("<b>hi</b>") == "&lt;b&gt;hi&lt;/b&gt;"
    assert markdown_render.strip_inline("$x^2$ 与 \\(y\\)") == "x^2 与 y"
    assert markdown_render.has_math('<span class="arithmatex">\\(x\\)</span>')


def test_code_and_attrs_and_link_safety():
    code = markdown_render.render("~~~python\nprint(1)\n~~~\n\n    indented\n")
    assert code.count('<div class="codehilite">') == 2
    assert '<span class="nb">print</span>' in code
    assert "indented" in code

    html = markdown_render.render(
        "## 标题 {: #id .cls }\n\n![alt](img.png){: .rounded width=300 }\n\n"
        "段落[链接](https://example.com){: target=_blank }\n"
    )
    assert '<h2 id="id" class="cls">标题</h2>' in html
    assert '<img src="img.png" alt="alt" width="300" class="rounded" />' in html
    assert 'target="_blank"' in html

    xss = markdown_render.render(
        "[x](javascript:alert(1)) ![i](img.png){: onclick=\"alert(1)\" .ok }"
    )
    assert 'href="javascript:' not in xss
    assert "onclick" not in xss
    assert 'class="ok"' in xss

    emphasized = markdown_render.render("**粗体**{: .bold } 和 *斜体*{: #em }")
    assert '<strong class="bold">粗体</strong>' in emphasized
    assert '<em id="em">斜体</em>' in emphasized
