"""全文搜索：FTS5 索引可用与 LIKE 回退。"""
from __future__ import annotations

from app.database import SessionLocal
from app.services.posts import _fts_ids


def test_search_finds_content_via_fts(client, login, published_post):
    post_id = published_post["id"]
    response = client.patch(
        f"/api/admin/posts/{post_id}",
        headers=login,
        json={"content_md": "## 小节\n\n薄荷色的量子纠缠记录。"},
    )
    assert response.status_code == 200, response.text

    with SessionLocal() as db:
        ids = _fts_ids(db, "量子纠缠")
        assert ids is not None and post_id in ids
        # 不足 3 个字不走 FTS，回退 LIKE
        assert _fts_ids(db, "量子") is None

    page = client.get("/search", params={"q": "量子纠缠"})
    assert page.status_code == 200
    assert "测试用文章" in page.text

    short = client.get("/search", params={"q": "薄荷"})
    assert short.status_code == 200
    assert "测试用文章" in short.text


def test_search_index_follows_content_update(client, login, published_post):
    post_id = published_post["id"]
    first = client.patch(
        f"/api/admin/posts/{post_id}",
        headers=login,
        json={"content_md": "旧内容关键字甲乙丙。"},
    )
    assert first.status_code == 200, first.text
    second = client.patch(
        f"/api/admin/posts/{post_id}",
        headers=login,
        json={"content_md": "新内容关键字丁戊己。"},
    )
    assert second.status_code == 200, second.text

    with SessionLocal() as db:
        old_ids = _fts_ids(db, "甲乙丙")
        new_ids = _fts_ids(db, "丁戊己")
        assert old_ids is not None and post_id not in old_ids
        assert new_ids is not None and post_id in new_ids
