"""全文搜索：为 posts 建 FTS5（trigram）索引与同步触发器。

trigram tokenizer 对中文子串友好（≥3 个字直接走索引）；更短的查询在
服务层回退到 LIKE。表不存在时（极老 SQLite 无 FTS5）搜索也自动回退 LIKE。
"""
from __future__ import annotations

import sqlalchemy as sa

VERSION = 6
DESCRIPTION = "posts 全文搜索 FTS5 索引（trigram）"


def upgrade(conn: sa.Connection) -> None:
    try:
        conn.execute(
            sa.text(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS posts_fts USING fts5(
                    title, summary, content_md,
                    content='posts', content_rowid='id',
                    tokenize='trigram'
                )
                """
            )
        )
    except Exception:  # pragma: no cover - 无 FTS5 的 SQLite 走 LIKE 回退
        return
    conn.execute(
        sa.text(
            """
            CREATE TRIGGER IF NOT EXISTS posts_fts_ai AFTER INSERT ON posts BEGIN
                INSERT INTO posts_fts(rowid, title, summary, content_md)
                VALUES (new.id, new.title, new.summary, new.content_md);
            END
            """
        )
    )
    conn.execute(
        sa.text(
            """
            CREATE TRIGGER IF NOT EXISTS posts_fts_ad AFTER DELETE ON posts BEGIN
                INSERT INTO posts_fts(posts_fts, rowid, title, summary, content_md)
                VALUES ('delete', old.id, old.title, old.summary, old.content_md);
            END
            """
        )
    )
    conn.execute(
        sa.text(
            """
            CREATE TRIGGER IF NOT EXISTS posts_fts_au AFTER UPDATE OF title, summary, content_md ON posts BEGIN
                INSERT INTO posts_fts(posts_fts, rowid, title, summary, content_md)
                VALUES ('delete', old.id, old.title, old.summary, old.content_md);
                INSERT INTO posts_fts(rowid, title, summary, content_md)
                VALUES (new.id, new.title, new.summary, new.content_md);
            END
            """
        )
    )
    # 用 content 表重建索引（首次建表时 posts 里已有数据）
    conn.execute(sa.text("INSERT INTO posts_fts(posts_fts) VALUES ('rebuild')"))


def downgrade(conn: sa.Connection) -> None:  # pragma: no cover
    conn.execute(sa.text("DROP TRIGGER IF EXISTS posts_fts_au"))
    conn.execute(sa.text("DROP TRIGGER IF EXISTS posts_fts_ad"))
    conn.execute(sa.text("DROP TRIGGER IF EXISTS posts_fts_ai"))
    conn.execute(sa.text("DROP TABLE IF EXISTS posts_fts"))
