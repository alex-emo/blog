"""按文章动态生成 CJK 字体子集。

整站字体文件动辄 20MB+，按 unicode-range 切片对中文也没用
（一篇文章的字散布在几十个码点区间，会请求几十个文件）。
这里走另一条路：每篇文章只把用到的字切出来，两个文件、各自一两百 KB，
按内容哈希命名，命中浏览器缓存，文章不变 URL 就不变。

字体缺失（比如没装 Noto Serif CJK）时安静返回 None，页面回退系统字体。
"""
from __future__ import annotations

import hashlib
import logging
import threading
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

from app.config import settings

logger = logging.getLogger("blog.fonts")

_lock = threading.Lock()
_cache: dict[str, dict | None] = {}
_building: set[str] = set()

# 正文里常用的 ASCII 与中文标点，保证混排与标点也来自同一套字
_BASE_CHARS = (
    " !\"#$%&'()*+,-./0123456789:;<=>?@"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~"
    "“”‘’（）《》〈〉「」『』【】〔〕…—～·、。，；：！？￥"
)


# 不同发行版把 Noto CJK 放在不同目录，这里都试一遍
_FONT_CANDIDATES = (
    "/usr/share/fonts/noto-cjk/{name}",
    "/usr/share/fonts/opentype/noto/{name}",
)


def _resolve_source(path: str) -> str:
    """把配置的字体路径换成实际存在的那个（Debian/Arch 目录名不同）。"""
    candidate = Path(path)
    if candidate.exists():
        return str(candidate)
    name = candidate.name
    for pattern in _FONT_CANDIDATES:
        alt = Path(pattern.format(name=name))
        if alt.exists():
            return str(alt)
    return path


def _font_dir() -> Path:
    path = Path(settings.media_dir) / "fonts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _build(source: str, index: int, chars: set[str], target: Path) -> None:
    options = subset.Options()
    options.flavor = "woff2"
    options.layout_features = ["kern", "liga", "ccmp"]
    options.name_IDs = [1, 2, 3, 4, 5, 6]
    options.drop_tables += ["DSIG"]
    font = TTFont(source, fontNumber=index, lazy=True)
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(text="".join(sorted(chars)))
    subsetter.subset(font)
    font.flavor = "woff2"
    font.save(str(target))


def _build_both(key: str, chars: set[str]) -> dict | None:
    cached = {
        "regular": f"/media/fonts/{key}-400.woff2",
        "bold": f"/media/fonts/{key}-700.woff2",
    }
    directory = _font_dir()
    regular = directory / f"{key}-400.woff2"
    bold = directory / f"{key}-700.woff2"
    if regular.exists() and bold.exists():
        return cached
    try:
        _build(_resolve_source(settings.font_regular), settings.font_regular_index, chars, regular)
        _build(_resolve_source(settings.font_bold), settings.font_bold_index, chars, bold)
    except Exception:  # 字体文件缺失或格式不支持时不影响页面
        logger.warning("字体子集生成失败，回退系统字体", exc_info=True)
        return None
    return cached


def page_fonts(text: str, wait: bool = False) -> dict | None:
    """返回 {"regular": url, "bold": url}；不可用时返回 None。

    默认不在请求里同步切字体（要几秒），首次访问先回退系统字体，
    后台线程切完后把结果放进缓存，刷新即可用上。
    """
    chars = set(text or "") | set(_BASE_CHARS)
    key = hashlib.sha1("".join(sorted(chars)).encode("utf-8")).hexdigest()[:16]
    cached_now = {
        "regular": f"/media/fonts/{key}-400.woff2",
        "bold": f"/media/fonts/{key}-700.woff2",
    }
    with _lock:
        if key in _cache:
            return _cache[key]
        directory = _font_dir()
        if (directory / f"{key}-400.woff2").exists() and (
            directory / f"{key}-700.woff2"
        ).exists():
            _cache[key] = cached_now
            return cached_now
        if not wait:
            if key not in _building:
                _building.add(key)

                def worker() -> None:
                    result = _build_both(key, chars)
                    with _lock:
                        _cache[key] = result
                        _building.discard(key)

                threading.Thread(target=worker, name="font-subset", daemon=True).start()
            return None
        result = _build_both(key, chars)
        _cache[key] = result
        return result


def warm(text: str) -> None:
    """发布/重渲染时同步生成，避免首次访问等待。"""
    page_fonts(text, wait=True)
