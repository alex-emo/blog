"""阅读量计数：先记在内存，后台定时批量写回数据库。

文章详情请求不再同步 UPDATE views，避免每次阅读都竞争 SQLite 写锁、
以及与同时渲染的写操作抢连接；进程重启时未落盘的计数会丢失（可接受）。
"""
from __future__ import annotations

import logging
import threading

from sqlalchemy import update

from app.database import SessionLocal
from app.models import Post

logger = logging.getLogger("blog")

_lock = threading.Lock()
_pending: dict[int, int] = {}


def record(post_id: int) -> None:
    with _lock:
        _pending[post_id] = _pending.get(post_id, 0) + 1


def pending() -> dict[int, int]:
    with _lock:
        return dict(_pending)


def flush() -> int:
    """把内存中的阅读量合并写回数据库；失败时放回队列下次重试。"""
    with _lock:
        if not _pending:
            return 0
        batch = dict(_pending)
        _pending.clear()
    try:
        with SessionLocal() as db:
            for post_id, count in batch.items():
                db.execute(
                    update(Post).where(Post.id == post_id).values(views=Post.views + count)
                )
            db.commit()
        return sum(batch.values())
    except Exception:
        with _lock:
            for post_id, count in batch.items():
                _pending[post_id] = _pending.get(post_id, 0) + count
        logger.warning("阅读量批量写回失败，%d 次计数已放回队列", sum(batch.values()), exc_info=True)
        return 0
