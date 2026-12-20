"""统计口径、页面隔离、阅读量与重渲染的回归测试。"""
from __future__ import annotations

import argparse
import hashlib

from app.database import SessionLocal
from app.models import Post, PostKind, PostStatus
from app.services import posts as post_service
from app.services import stats as stats_service


def _create(client, login, **data):
    payload = {
        "title": "统计测试",
        "content_md": "## 正文\n\n内容",
        "status": "published",
    }
    payload.update(data)
    response = client.post("/api/admin/posts", headers=login, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_public_stats_counts_posts_and_distinct_tags_only(client, login):
    with SessionLocal() as db:
        before = stats_service.public_counts(db)
        admin_before = stats_service.admin_counts(db)

    post = _create(
        client, login, title="公开统计文章A", tags=["统计标签1", "统计标签2"]
    )
    page = _create(
        client, login, title="公开统计页面A", kind="page", tags=["统计页面标签"]
    )
    draft = _create(
        client, login, title="公开统计草稿A", status="draft", tags=["统计草稿标签"]
    )

    with SessionLocal() as db:
        after = stats_service.public_counts(db)
        admin_after = stats_service.admin_counts(db)

    # 只统计已发布文章（kind=POST）及其标签；页面/草稿都不计入
    assert after["posts"] == before["posts"] + 1
    assert after["tags"] == before["tags"] + 2

    stats_response = client.get("/api/stats")
    assert stats_response.status_code == 200
    assert stats_response.json() == {"posts": after["posts"], "tags": after["tags"]}

    # 后台统计仍包含页面与草稿
    assert admin_after["posts_total"] == admin_before["posts_total"] + 3
    assert admin_after["posts_published"] == admin_before["posts_published"] + 2
    assert admin_after["posts_draft"] == admin_before["posts_draft"] + 1

    admin_response = client.get("/api/admin/stats", headers=login)
    assert admin_response.status_code == 200
    assert admin_response.json() == admin_after
    assert set(admin_response.json()) == {
        "posts_total",
        "posts_published",
        "posts_draft",
        "comments_pending",
        "comments_total",
        "views_total",
    }


def test_article_api_never_returns_pages(client, login):
    page = _create(client, login, title="页面不进文章接口", kind="page")
    draft = _create(client, login, title="草稿不进文章接口", status="draft")

    assert client.get(f"/api/posts/{page['slug']}").status_code == 404
    assert client.get(f"/api/posts/{draft['slug']}").status_code == 404

    listing = client.get("/api/posts", params={"page_size": 50})
    assert listing.status_code == 200
    slugs = [item["slug"] for item in listing.json()["items"]]
    assert page["slug"] not in slugs
    assert draft["slug"] not in slugs


def test_api_read_records_view_without_sync_update(client, published_post, monkeypatch):
    recorded: list[int] = []
    monkeypatch.setattr("app.views.record", lambda post_id: recorded.append(post_id))

    response = client.get(f"/api/posts/{published_post['slug']}")
    assert response.status_code == 200
    assert response.json()["post"]["views"] == 0
    assert recorded == [published_post["id"]]

    # 不再同步 UPDATE 数据库，计数留给 views 后台批量写回
    with SessionLocal() as db:
        assert db.get(Post, published_post["id"]).views == 0


def test_preview_uses_shared_renderer(client, login, monkeypatch):
    calls: list[str] = []
    original = post_service.render_preview

    def spy(content_md: str) -> str:
        calls.append(content_md)
        return original(content_md)

    monkeypatch.setattr(post_service, "render_preview", spy)
    markdown = "## 预览标题\n\n**粗体**"
    response = client.post(
        "/api/admin/preview", headers=login, json={"content_md": markdown}
    )
    assert response.status_code == 200
    assert calls == [markdown]
    html = response.json()["html"]
    assert "<h2" in html
    assert "<strong>" in html


def test_rerender_post_refreshes_html_and_toc():
    with SessionLocal() as db:
        post = Post(
            slug="rerender-unit-test",
            title="重渲染测试",
            summary="",
            content_md="## 新标题\n\n新正文",
            content_html="<p>旧内容</p>",
            content_toc="旧目录",
            kind=PostKind.POST,
            status=PostStatus.DRAFT,
        )
        db.add(post)
        db.commit()
        db.refresh(post)

        post_service.rerender_post(post)

        assert "<h2" in post.content_html
        assert "新标题" in post.content_html
        assert post.content_toc and post.content_toc != "旧目录"
        assert post.summary  # 摘要为空时由 _apply_content 自动生成
        db.rollback()


def test_manage_rerender_reuses_service(client, login, monkeypatch, capsys):
    created = _create(
        client, login, title="运维重渲染测试", content_md="## 运维标题\n\n正文"
    )
    with SessionLocal() as db:
        post = db.get(Post, created["id"])
        post.content_html = "<p>stale</p>"
        post.content_toc = ""
        db.commit()

    calls: list[int] = []
    original = post_service.rerender_post

    def spy(post):
        calls.append(post.id)
        original(post)

    monkeypatch.setattr(post_service, "rerender_post", spy)

    from scripts import manage

    manage.cmd_rerender(argparse.Namespace())

    assert created["id"] in calls
    with SessionLocal() as db:
        post = db.get(Post, created["id"])
        assert "<h2" in post.content_html
        assert "运维标题" in post.content_html
    assert "已重新渲染" in capsys.readouterr().out


def test_resolve_tags_uses_deterministic_fallback_slug():
    name = "!!!"
    expected = "tag-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]
    with SessionLocal() as db:
        tags = post_service.resolve_tags(db, [name])
        assert [tag.slug for tag in tags] == [expected]
        db.rollback()
