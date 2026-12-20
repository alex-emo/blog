"""站点页面登记表：导航、独立页面、缓存白名单与 sitemap 的唯一来源。

新增固定页面时只需要改这里（以及在 pages.py 注册路由），
`pagecache`、`feeds`、模板导航和后台的页面路径都会自动跟随。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BuiltinPage:
    """由代码实现的固定页面（首页、标签、友链列表）。"""

    key: str
    path: str
    label: str
    nav: bool = False
    sitemap: bool = True
    match_prefixes: tuple[str, ...] = ()
    # 缓存路径正则（含分页等动态子路径时将多个正则合并写进同一个 tuple）
    cache_patterns: tuple[str, ...] = ()


@dataclass(frozen=True)
class DbPage:
    """由数据库自定义页面（kind=page）承载的页面。"""

    slug: str
    path: str
    template: str
    label: str
    nav: bool = False
    sitemap: bool = True
    cacheable: bool = True
    show_add_me: bool = False
    back_url: str = ""
    back_label: str = ""
    match_prefixes: tuple[str, ...] = ()


@dataclass(frozen=True)
class NavItem:
    label: str
    path: str
    match_prefixes: tuple[str, ...] = ()

    def is_active(self, path: str) -> bool:
        if self.path == "/":
            return path == "/" or path.startswith("/page/")
        return path == self.path or any(path.startswith(prefix) for prefix in self.match_prefixes)


BUILTIN_PAGES: tuple[BuiltinPage, ...] = (
    BuiltinPage(
        "home", "/", "首页", nav=True,
        match_prefixes=("/page/",),
        cache_patterns=(r"^/$", r"^/page/\d+$"),
    ),
    BuiltinPage(
        "tags", "/tags", "标签", nav=True,
        match_prefixes=("/tags", "/tag/"),
        cache_patterns=(r"^/tags$", r"^/tag/[^/]+$", r"^/tag/[^/]+/page/\d+$"),
    ),
    BuiltinPage(
        "links", "/links", "友链", nav=True,
        match_prefixes=("/links",),
        cache_patterns=(r"^/links$",),
    ),
)

DB_PAGES: tuple[DbPage, ...] = (
    DbPage(
        slug="about", path="/about", template="about.html", label="关于", nav=True,
        match_prefixes=("/about",),
    ),
    DbPage(
        slug="links-rules", path="/links/rules", template="page.html", label="友链规则",
        show_add_me=True, back_url="/links", back_label="← 返回友链",
        match_prefixes=("/links/rules",),
    ),
)

DB_PAGES_BY_SLUG = {page.slug: page for page in DB_PAGES}


def cache_patterns() -> tuple[str, ...]:
    """所有可缓存的公开页面路径正则。"""
    patterns: list[str] = []
    for page in BUILTIN_PAGES:
        patterns.extend(page.cache_patterns)
    patterns.extend(
        rf"^{page.path}$" for page in DB_PAGES if page.cacheable
    )
    return tuple(patterns)


def nav_items() -> tuple[NavItem, ...]:
    """顶部导航顺序：内置页面在前，数据库页面按登记顺序在后。"""
    items: list[NavItem] = []
    for page in BUILTIN_PAGES:
        if page.nav:
            items.append(NavItem(page.label, page.path, page.match_prefixes))
    for page in DB_PAGES:
        if page.nav:
            items.append(NavItem(page.label, page.path, page.match_prefixes))
    return tuple(items)


def sitemap_static_paths() -> tuple[str, ...]:
    """sitemap 中位于最前面的固定页面路径。"""
    return tuple(page.path for page in BUILTIN_PAGES if page.sitemap)


def path_for_slug(slug: str) -> str | None:
    """数据库页面 slug → 访问路径；未登记的页面不对外提供，返回 None。"""
    page = DB_PAGES_BY_SLUG.get(slug)
    return page.path if page else None
