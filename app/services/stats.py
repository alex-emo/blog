"""站点统计查询：公开计数与后台统计共用同一套口径。"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Comment, CommentStatus, Post, PostKind, PostStatus, Tag, post_tags


def public_counts(db: Session) -> dict[str, int]:
    """前台计数：已发布的文章数、归属已发布文章的不同标签数（不含独立页面）。"""
    posts = db.scalar(
        select(func.count(Post.id)).where(
            Post.kind == PostKind.POST,
            Post.status == PostStatus.PUBLISHED,
        )
    ) or 0
    tags = db.scalar(
        select(func.count(func.distinct(Tag.id)))
        .select_from(Tag)
        .join(post_tags, post_tags.c.tag_id == Tag.id)
        .join(Post, Post.id == post_tags.c.post_id)
        .where(
            Post.kind == PostKind.POST,
            Post.status == PostStatus.PUBLISHED,
        )
    ) or 0
    return {"posts": int(posts), "tags": int(tags)}


def admin_counts(db: Session) -> dict[str, int]:
    """后台统计：字段与 schemas.AdminStats 一致，文章总数含独立页面。"""

    def count_posts(status: str | None = None) -> int:
        stmt = select(func.count(Post.id))
        if status:
            stmt = stmt.where(Post.status == status)
        return int(db.scalar(stmt) or 0)

    return {
        "posts_total": count_posts(),
        "posts_published": count_posts(PostStatus.PUBLISHED),
        "posts_draft": count_posts(PostStatus.DRAFT),
        "comments_pending": int(
            db.scalar(
                select(func.count(Comment.id)).where(Comment.status == CommentStatus.PENDING)
            )
            or 0
        ),
        "comments_total": int(db.scalar(select(func.count(Comment.id))) or 0),
        "views_total": int(
            db.scalar(select(func.coalesce(func.sum(Post.views), 0))) or 0
        ),
    }
