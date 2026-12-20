"""由后台设置生成 tokens.css（圆角 / 字号 / 版面宽度 / 透明度 / 焦点等）。

颜色不在本文件：配色由 app/palette.py 按主体色生成 palette.css。
本模块与 palette.py 同构：模板 app/tokens_template.css + 设置值 → 运行时文件
app/static/css/tokens.css（不纳入 git，启动/保存设置时重写）。
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from app.config import settings
from app.site_settings import FIELDS

_TEMPLATE_NAME = "tokens_template.css"

# token 列表由设置元数据派生：样式组 int 字段拼 px 单位，float 字段为纯数值。
# （site_settings 不 import tokens，因此这里不会形成循环依赖。）
_LENGTH_TOKENS = tuple(f.key for f in FIELDS if f.group == "样式" and f.kind == "int")
_NUMBER_TOKENS = tuple(f.key for f in FIELDS if f.group == "样式" and f.kind == "float")


def template_path() -> Path:
    return Path(__file__).with_name(_TEMPLATE_NAME)


def tokens_path() -> Path:
    return Path(settings.static_dir) / "css" / "tokens.css"


def _format_length(value) -> str:
    # 允许小数像素（如 1.5px），整数不显示多余的 .0
    number = float(value)
    return str(int(number)) if number.is_integer() else f"{number:g}"


def _format_number(value) -> str:
    return f"{float(value):g}"


def css_values() -> dict[str, str]:
    values: dict[str, str] = {}
    for name in _LENGTH_TOKENS:
        values[name] = _format_length(getattr(settings, name))
    for name in _NUMBER_TOKENS:
        values[name] = _format_number(getattr(settings, name))
    return values


def render_css() -> str:
    template = template_path().read_text(encoding="utf-8")
    css = template
    for key, value in css_values().items():
        css = css.replace("{{" + key + "}}", value)
    leftover = re.findall(r"\{\{[a-z_]+\}\}", css)
    if leftover:
        raise RuntimeError(f"tokens 模板有未填充的占位符: {sorted(set(leftover))}")
    return css


def write_tokens(path: Path | None = None) -> Path:
    """原子写入 tokens.css，返回写入路径。"""
    target = path or tokens_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    css = render_css()
    fd, tmp_name = tempfile.mkstemp(prefix=".tokens-", suffix=".css", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(css)
        os.replace(tmp_name, target)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return target


def ensure_tokens() -> Path | None:
    """启动时确保 tokens.css 与当前设置一致（与旧文件不同才写，避免无谓改 mtime）。"""
    try:
        target = tokens_path()
        css = render_css()
        if target.exists() and target.read_text(encoding="utf-8") == css:
            return target
        return write_tokens()
    except Exception:
        import logging

        logging.getLogger(__name__).warning("设计变量文件生成失败，沿用现有 tokens.css", exc_info=True)
        return None
