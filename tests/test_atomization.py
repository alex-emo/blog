"""原子化回归：页面登记表、导航、缓存路径、sitemap、语言/许可与独立页边界。"""
from __future__ import annotations

from datetime import datetime, timezone

from app import page_registry, pagecache, templating
from app.database import SessionLocal
from app.models import Post, PostKind, PostStatus
from app.services import posts as post_service


def _add_page(slug: str, *, title: str = "独立页") -> int:
    with SessionLocal() as db:
        post = Post(
            slug=slug,
            title=title,
            content_html="<p>正文内容</p>",
            content_md="正文内容",
            kind=PostKind.PAGE,
            status=PostStatus.PUBLISHED,
        )
        db.add(post)
        db.commit()
        return post.id


def _delete_post(post_id: int) -> None:
    with SessionLocal() as db:
        post = db.get(Post, post_id)
        if post is not None:
            db.delete(post)
            db.commit()


def test_page_registry_drives_cache_and_sitemap_paths():
    patterns = page_registry.cache_patterns()
    assert r"^/$" in patterns
    assert r"^/about$" in patterns
    assert r"^/links/rules$" in patterns
    for path in ("/", "/page/2", "/tags", "/tag/python", "/about", "/links", "/links/rules"):
        assert pagecache.is_cacheable_path(path), path
    assert not pagecache.is_cacheable_path("/links-rules")
    assert page_registry.sitemap_static_paths() == ("/", "/tags", "/links")
    assert page_registry.path_for_slug("about") == "/about"
    assert page_registry.path_for_slug("links-rules") == "/links/rules"
    assert page_registry.path_for_slug("not-registered") is None


def test_navigation_comes_from_registry(client):
    response = client.get("/")
    assert response.status_code == 200
    for item in page_registry.nav_items():
        assert f'href="{item.path}"' in response.text
    # 当前页 / 的导航项带 aria-current
    assert 'href="/" aria-current="page"' in response.text


def test_db_page_route_canonical_and_sitemap(client):
    about_id = _add_page("about", title="关于我")
    rules_id = _add_page("links-rules", title="友链规则")
    try:
        page = client.get("/about")
        assert page.status_code == 200
        assert 'rel="canonical" href="http://testserver/about"' in page.text
        assert "关于我" in page.text

        rules = client.get("/links/rules")
        assert rules.status_code == 200
        assert 'rel="canonical" href="http://testserver/links/rules"' in rules.text
        assert 'id="add-me"' in rules.text

        sitemap = client.get("/sitemap.xml").text
        assert "<loc>http://testserver/about</loc>" in sitemap
        assert "<loc>http://testserver/links/rules</loc>" in sitemap
        assert "links-rules" not in sitemap
    finally:
        _delete_post(about_id)
        _delete_post(rules_id)


def test_db_page_not_exposed_as_article_or_comment_target(client):
    post_id = _add_page("about", title="关于")
    try:
        assert client.get("/api/posts/about").status_code == 404
        assert client.get("/api/posts/about/comments").status_code == 404
        response = client.post(
            "/api/posts/about/comments",
            json={
                "author_name": "路人",
                "content": "不应该能评论独立页",
                "captcha_id": "x",
                "captcha_answer": "abcd",
            },
        )
        assert response.status_code == 404
    finally:
        _delete_post(post_id)


def test_pride_window_is_configurable(monkeypatch):
    monkeypatch.setattr(templating.settings, "pride_window_start", "")
    monkeypatch.setattr(templating.settings, "pride_window_end", "")
    assert templating.in_pride_window() is False

    # 全年窗口
    monkeypatch.setattr(templating.settings, "pride_window_start", "01-01")
    monkeypatch.setattr(templating.settings, "pride_window_end", "12-31")
    assert templating.in_pride_window() is True

    # 跨年窗口：反向区间按 >= start 或 <= end 处理
    monkeypatch.setattr(templating.settings, "pride_window_start", "12-20")
    monkeypatch.setattr(templating.settings, "pride_window_end", "01-10")
    assert templating.in_pride_window() is True


def test_security_txt_expires_is_dynamic(client):
    body = client.get("/.well-known/security.txt").text
    expected_year = (datetime.now(timezone.utc).year) + 1
    assert f"Expires: {expected_year}-" in body
    assert "Preferred-Languages: zh-CN" in body


def test_neighbors_only_include_published_articles(client):
    created: list[int] = []
    specs = [
        ("neighbor-prev", "上一篇文章", PostKind.POST, datetime(2099, 1, 1, tzinfo=timezone.utc)),
        ("neighbor-page", "独立页面", PostKind.PAGE, datetime(2099, 1, 2, tzinfo=timezone.utc)),
        ("neighbor-anchor", "当前文章", PostKind.POST, datetime(2099, 1, 3, tzinfo=timezone.utc)),
        ("neighbor-next", "下一篇文章", PostKind.POST, datetime(2099, 1, 4, tzinfo=timezone.utc)),
    ]
    try:
        with SessionLocal() as db:
            for slug, title, kind, published_at in specs:
                post = Post(
                    slug=slug,
                    title=title,
                    content_html="<p>正文</p>",
                    content_md="正文",
                    kind=kind,
                    status=PostStatus.PUBLISHED,
                    published_at=published_at,
                )
                db.add(post)
                db.flush()
                created.append(post.id)
            db.commit()

            anchor = db.query(Post).filter(Post.slug == "neighbor-anchor").one()
            prev_post, next_post = post_service.neighbors(db, anchor)
            assert prev_post is not None and prev_post.slug == "neighbor-prev"
            assert next_post is not None and next_post.slug == "neighbor-next"

        page = client.get("/neighbor-anchor")
        assert page.status_code == 200
        assert 'href="/neighbor-prev"' in page.text
        assert 'href="/neighbor-next"' in page.text
        assert 'href="/neighbor-page"' not in page.text
    finally:
        for post_id in created:
            _delete_post(post_id)
