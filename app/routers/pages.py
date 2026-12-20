"""前台 HTML 页面：首页、文章、标签、搜索。

页面直接调用 service 层拿数据（不绕一圈内部 HTTP），
API 路由只服务浏览器里的 JS 和以后可能的移动端。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pathlib import Path

from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import fonts, links as links_data, markdown_render, page_registry, schemas, views
from app.config import settings
from app.database import get_db
from app.models import Post, PostKind, PostStatus, Tag
from app.services import comments as comment_service
from app.services import posts as post_service
from app.services.stats import public_counts
from app.templating import Pagination, page_url, render
from app.utils.timez import format_dt

router = APIRouter(tags=["pages"], include_in_schema=False)


def _published_count(db: Session) -> int:
    return public_counts(db)["posts"]


def _tag_cloud(db: Session) -> list[schemas.TagWithCount]:
    return post_service.list_tags(db)


def _list_page(
    request: Request,
    db: Session,
    *,
    page: int,
    base_path: str,
    template: str,
    heading: str | None = None,
    tag_slug: str | None = None,
    keyword: str | None = None,
) -> HTMLResponse:
    result = post_service.list_posts(
        db,
        page=page,
        page_size=settings.page_size,
        tag_slug=tag_slug,
        keyword=keyword,
    )
    if result.total > 0 and page > result.total_pages:
        raise HTTPException(status_code=404, detail="页面不存在")
    pagination = Pagination(
        page=result.page,
        total_pages=result.total_pages,
        builder=lambda number: page_url(request, base_path, number),
    )
    items = [post_service.serialize_list_item(db, post) for post in result.items]
    return render(
        request,
        template,
        db=db,
        posts=items,
        has_math=any(markdown_render.has_math(item.title_html) for item in items),
        pagination=pagination,
        total=result.total,
        heading=heading,
        keyword=keyword or "",
        tag_slug=tag_slug,
        tags=_tag_cloud(db),
    )


@router.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)):
    return _list_page(request, db, page=1, base_path="/", template="index.html")


@router.get("/page/{page}", response_class=HTMLResponse)
def home_page(request: Request, page: int, db: Session = Depends(get_db)):
    return _list_page(request, db, page=max(1, page), base_path="/", template="index.html")


@router.get("/tags", response_class=HTMLResponse)
def tags_index(request: Request, db: Session = Depends(get_db)):
    return render(request, "tags.html", db=db, tags=_tag_cloud(db), total=_published_count(db))


@router.get("/tag/{slug}", response_class=HTMLResponse)
def tag_detail(request: Request, slug: str, db: Session = Depends(get_db)):
    tag = db.execute(select(Tag).where(Tag.slug == slug)).scalar_one_or_none()
    if tag is None:
        return render(request, "error.html", db=db, status_code=404, code=404, message="标签不存在")
    return _list_page(
        request,
        db,
        page=1,
        base_path=f"/tag/{slug}",
        template="index.html",
        heading=f"标签：{tag.name}",
        tag_slug=slug,
    )


@router.get("/tag/{slug}/page/{page}", response_class=HTMLResponse)
def tag_page(request: Request, slug: str, page: int, db: Session = Depends(get_db)):
    tag = db.execute(select(Tag).where(Tag.slug == slug)).scalar_one_or_none()
    if tag is None:
        return render(request, "error.html", db=db, status_code=404, code=404, message="标签不存在")
    return _list_page(
        request,
        db,
        page=max(1, page),
        base_path=f"/tag/{slug}",
        template="index.html",
        heading=f"标签：{tag.name}",
        tag_slug=slug,
    )


@router.get("/search", response_class=HTMLResponse)
def search(request: Request, q: str = Query("", max_length=100), db: Session = Depends(get_db)):
    keyword = q.strip()
    return _list_page(
        request,
        db,
        page=1,
        base_path="/search",
        template="search.html",
        heading=f"搜索：{keyword}" if keyword else "搜索",
        keyword=keyword or None,
    )


@router.get("/search/page/{page}", response_class=HTMLResponse)
def search_page(
    request: Request,
    page: int,
    q: str = Query("", max_length=100),
    db: Session = Depends(get_db),
):
    keyword = q.strip()
    return _list_page(
        request,
        db,
        page=max(1, page),
        base_path="/search",
        template="search.html",
        heading=f"搜索：{keyword}" if keyword else "搜索",
        keyword=keyword or None,
    )


def _page_by_slug(db: Session, slug: str) -> Post | None:
    return db.execute(
        select(Post).where(
            Post.slug == slug,
            Post.kind == PostKind.PAGE,
            Post.status == PostStatus.PUBLISHED,
        )
    ).scalar_one_or_none()


def _render_db_page(request: Request, db: Session, spec: page_registry.DbPage):
    page = _page_by_slug(db, spec.slug)
    if page is None:
        message = "页面还没写好" if spec.slug == "about" else "页面不存在"
        return not_found(request, message=message)
    return render(
        request,
        spec.template,
        db=db,
        page=page,
        page_title_html=markdown_render.render_inline(page.title),
        updated=page.updated_at or page.created_at,
        has_math=markdown_render.has_math(page.content_html),
        page_path=spec.path,
        show_add_me=spec.show_add_me,
        back_url=spec.back_url,
        back_label=spec.back_label,
    )


def _db_page_handler(spec: page_registry.DbPage):
    def handler(request: Request, db: Session = Depends(get_db)):
        return _render_db_page(request, db, spec)

    handler.__name__ = f"page_{spec.slug.replace('-', '_')}"
    return handler


# 数据库页面（关于、友链规则……）的访问路径由登记表统一注册；
# 新增页面时只需要在 page_registry.DB_PAGES 里加一项。
for _spec in page_registry.DB_PAGES:
    router.add_api_route(
        _spec.path,
        _db_page_handler(_spec),
        methods=["GET"],
        response_class=HTMLResponse,
    )


@router.get("/links", response_class=HTMLResponse)
def links_page(request: Request, db: Session = Depends(get_db)):
    rules_spec = page_registry.DB_PAGES_BY_SLUG.get("links-rules")
    rules = _page_by_slug(db, rules_spec.slug) if rules_spec else None
    return render(
        request,
        "links.html",
        db=db,
        links=links_data.load_links(),
        rules_url=rules_spec.path if (rules_spec and rules) else None,
    )


_ICON_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


@router.get("/icon")
def site_icon():
    """站点头像的固定地址：/icon。头像设置指向静态文件时直接返回该文件。"""
    avatar = (settings.site_avatar or "").strip()
    if avatar.startswith("/static/"):
        static_root = settings.static_dir.resolve()
        path = (static_root / avatar[len("/static/"):]).resolve()
        if static_root in path.parents and path.is_file():
            return FileResponse(
                path,
                media_type=_ICON_TYPES.get(path.suffix.lower(), "image/png"),
                headers={"Cache-Control": "public, max-age=3600"},
            )
    if avatar.startswith(("http://", "https://")):
        return RedirectResponse(avatar, status_code=302)
    fallback = settings.static_dir / "img" / "avatar.png"
    return FileResponse(
        fallback,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get("/{slug}", response_class=HTMLResponse)
def post_detail(request: Request, slug: str, db: Session = Depends(get_db)):
    post = post_service.get_post_by_slug(db, slug)
    if post is None or post.kind != PostKind.POST or post.status != PostStatus.PUBLISHED:
        return render(request, "error.html", db=db, status_code=404, code=404, message="文章不存在")

    # 阅读量先记内存，由后台定时批量写回；VERY low 延迟下页面显示旧值可接受
    views.record(post.id)
    if settings.views_flush_seconds == 0:
        views.flush()

    prev_post, next_post = post_service.neighbors(db, post)
    title_html = markdown_render.render_inline(post.title)
    page_fonts = fonts.page_fonts(f"{post.title} {post.summary} {post.content_md}")
    return render(
        request,
        "post.html",
        db=db,
        post=post,
        title_html=title_html,
        title_plain=markdown_render.strip_inline(post.title),
        page_fonts=page_fonts,
        toc=post.content_toc,
        has_math=markdown_render.has_math(post.content_html)
        or markdown_render.has_math(title_html),
        prev=prev_post,
        next=next_post,
        comments=comment_service.list_approved_comments(db, post.id),
        published_date=format_dt(post.published_at or post.created_at),
        tags=_tag_cloud(db),
    )


def not_found(request: Request, message: str = "页面不存在") -> HTMLResponse:
    return render(request, "error.html", status_code=404, code=404, message=message)


def bad_request(request: Request, message: str = "请求参数有误", code: int = 400) -> HTMLResponse:
    return render(request, "error.html", status_code=code, code=code, message=message)


def server_error(request: Request) -> HTMLResponse:
    return render(request, "error.html", status_code=500, code=500, message="服务器开小差了")


def busy(request: Request) -> HTMLResponse:
    """连接池等待超时等过载情况：快速返回 503，不让请求挂住。"""
    return render(
        request,
        "error.html",
        status_code=503,
        code=503,
        message="网站当前访问较多，请稍后再试",
    )


__all__ = ["router", "not_found", "bad_request", "server_error", "busy"]
