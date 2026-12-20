"""RSS 与 sitemap：给订阅器和搜索引擎用。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import page_registry
from app.config import settings
from app.database import get_db
from app.markdown_render import strip_inline
from app.models import Post, PostKind, PostStatus, Tag
from app.utils.timez import to_local

router = APIRouter(tags=["feeds"], include_in_schema=False)

_RSS_HEADERS = {"Cache-Control": "public, max-age=600"}


def _post_link(slug: str) -> str:
    return f"{settings.site_url}/{slug}"


def _cdata(html: str) -> str:
    """CDATA 里不能出现 ]]>，出现时拆成两段。"""
    return "<![CDATA[" + html.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def _published_posts(db: Session, limit: int | None = None) -> list[Post]:
    stmt = (
        select(Post)
        .where(Post.status == PostStatus.PUBLISHED, Post.kind == PostKind.POST)
        .order_by(Post.published_at.desc(), Post.created_at.desc())
    )
    if limit:
        stmt = stmt.limit(limit)
    return list(db.execute(stmt).scalars().all())


@router.get("/rss.xml")
def rss(db: Session = Depends(get_db)) -> Response:
    posts = _published_posts(db, limit=20)
    base = settings.site_url
    items: list[str] = []
    for post in posts:
        when = to_local(post.published_at or post.created_at)
        categories = "".join(
            f"\n      <category>{escape(tag.name)}</category>" for tag in post.tags
        )
        items.append(
            f"""    <item>
      <title>{escape(strip_inline(post.title))}</title>
      <link>{_post_link(post.slug)}</link>
      <guid isPermaLink="true">{_post_link(post.slug)}</guid>
      <pubDate>{format_datetime(when) if when else ''}</pubDate>
      <dc:creator>{escape(settings.site_author)}</dc:creator>
      <description>{escape(post.summary)}</description>{categories}
      <content:encoded>{_cdata(post.content_html)}</content:encoded>
    </item>"""
        )

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>{escape(settings.site_name)}</title>
    <link>{base}/</link>
    <description>{escape(settings.site_description)}</description>
    <language>{escape(settings.site_language)}</language>
    <copyright>© {escape(settings.site_author)} · 文章 {escape(settings.article_license_name)} · 代码 {escape(settings.code_license_name)}</copyright>
    <generator>{escape(settings.site_name)}</generator>
    <lastBuildDate>{format_datetime(to_local(datetime.now(timezone.utc)))}</lastBuildDate>
    <atom:link href="{base}/rss.xml" rel="self" type="application/rss+xml"/>
{chr(10).join(items)}
  </channel>
</rss>
"""
    return Response(xml, media_type="application/rss+xml; charset=utf-8", headers=_RSS_HEADERS)


@router.get("/sitemap.xml")
def sitemap(db: Session = Depends(get_db)) -> Response:
    posts = _published_posts(db)
    base = settings.site_url
    latest = None
    for post in posts:
        when = to_local(post.published_at or post.created_at)
        if when and (latest is None or when > latest):
            latest = when
    home_mod = f"<lastmod>{latest.date().isoformat()}</lastmod>" if latest else ""
    urls = []
    for static_path in page_registry.sitemap_static_paths():
        loc = f"{base}/" if static_path == "/" else f"{base}{static_path}"
        urls.append(f"  <url><loc>{loc}</loc>{home_mod}</url>")

    for post in posts:
        when = to_local(post.published_at or post.created_at)
        lastmod = f"<lastmod>{when.date().isoformat()}</lastmod>" if when else ""
        urls.append(f"  <url><loc>{base}/{post.slug}</loc>{lastmod}</url>")

    tags = (
        db.execute(
            select(Tag)
            .join(Tag.posts)
            .where(Post.status == PostStatus.PUBLISHED, Post.kind == PostKind.POST)
            .distinct()
            .order_by(Tag.name)
        )
        .scalars()
        .all()
    )
    for tag in tags:
        whens = [
            to_local(p.published_at or p.created_at)
            for p in tag.posts
            if p.status == PostStatus.PUBLISHED and p.kind == PostKind.POST
        ]
        whens = [w for w in whens if w]
        tag_mod = f"<lastmod>{max(whens).date().isoformat()}</lastmod>" if whens else ""
        urls.append(f"  <url><loc>{base}/tag/{tag.slug}</loc>{tag_mod}</url>")

    # 独立页面（关于等）也要进 sitemap
    pages = db.execute(
        select(Post)
        .where(Post.status == PostStatus.PUBLISHED, Post.kind == PostKind.PAGE)
        .order_by(Post.slug)
    ).scalars().all()
    for page in pages:
        when = to_local(page.updated_at or page.created_at)
        page_mod = f"<lastmod>{when.date().isoformat()}</lastmod>" if when else ""
        # 独立页的访问路径由页面登记表决定；未登记的数据库页面不对外提供，也不进 sitemap
        path = page_registry.path_for_slug(page.slug)
        if path is None:
            continue
        urls.append(f"  <url><loc>{base}{path}</loc>{page_mod}</url>")

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{chr(10).join(urls)}
</urlset>
"""
    return Response(xml, media_type="application/xml; charset=utf-8", headers=_RSS_HEADERS)


@router.get("/robots.txt")
def robots() -> Response:
    return Response(
        f"User-agent: *\nAllow: /\nDisallow: /admin\nSitemap: {settings.site_url}/sitemap.xml\n",
        media_type="text/plain; charset=utf-8",
        headers=_RSS_HEADERS,
    )


@router.get("/.well-known/security.txt")
def security_txt() -> Response:
    contact = (
        f"mailto:{settings.site_email}" if settings.site_email else f"{settings.site_url}/"
    )
    language = settings.site_language or "zh-CN"
    languages = language if language.lower().startswith("en") else f"{language}, en"
    expires = (datetime.now(timezone.utc) + timedelta(days=365)).strftime(
        "%Y-%m-%dT00:00:00.000Z"
    )
    body = (
        f"Contact: {contact}\n"
        f"Expires: {expires}\n"
        f"Preferred-Languages: {languages}\n"
        f"Canonical: {settings.site_url}/.well-known/security.txt\n"
    )
    return Response(body, media_type="text/plain; charset=utf-8", headers=_RSS_HEADERS)
