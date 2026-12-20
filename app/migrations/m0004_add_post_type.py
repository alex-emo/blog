"""给文章加 kind 字段：post 普通文章 / page 独立页面。"""
from __future__ import annotations

import sqlalchemy as sa

VERSION = 4
DESCRIPTION = "posts 增加 kind 字段（文章 / 页面）"


def upgrade(conn: sa.Connection) -> None:
    # 全新数据库由 create_all 直接建出 kind 列，这里判断一下避免重复添加
    columns = {col["name"] for col in sa.inspect(conn).get_columns("posts")}
    if "kind" not in columns:
        conn.execute(
            sa.text("ALTER TABLE posts ADD COLUMN kind VARCHAR(16) NOT NULL DEFAULT 'post'")
        )


def downgrade(conn: sa.Connection) -> None:  # pragma: no cover
    conn.execute(sa.text("ALTER TABLE posts DROP COLUMN kind"))
