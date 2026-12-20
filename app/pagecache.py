"""抗突发：公开页面短缓存、统计缓存与并发过载保护。

单 worker 部署下，用进程内 TTL 缓存把重复的公开页面 GET 挡在数据库之外；
配合有限的线程池与数据库连接池，避免突发流量把连接池占满。
"""
from __future__ import annotations

import asyncio
import re
import threading
import time
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import page_registry
from app.config import settings

# 只缓存匿名可安全复用的公开页面；文章详情（阅读数 +1）和搜索不缓存。
# 路径规则来自页面登记表，新增页面时不需要再改这里。
_CACHEABLE_PATHS = tuple(re.compile(pattern) for pattern in page_registry.cache_patterns())

_MAX_BODY_BYTES = 2 * 1024 * 1024


def is_cacheable_path(path: str) -> bool:
    return any(pattern.match(path) for pattern in _CACHEABLE_PATHS)


class PageCache:
    """进程内 TTL 缓存；只存完整 HTML 响应（headers + body）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[float, list[tuple[bytes, bytes]], bytes]] = {}

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def get(self, key: str) -> tuple[list[tuple[bytes, bytes]], bytes] | None:
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires_at, headers, body = entry
            if expires_at <= now:
                del self._entries[key]
                return None
            return headers, body

    def set(
        self,
        key: str,
        headers: list[tuple[bytes, bytes]],
        body: bytes,
        ttl: float,
    ) -> None:
        if ttl <= 0:
            return
        now = time.monotonic()
        limit = max(1, settings.page_cache_max_entries)
        with self._lock:
            expired = [k for k, (exp, _, _) in self._entries.items() if exp <= now]
            for k in expired:
                del self._entries[k]
            if len(self._entries) >= limit and key not in self._entries:
                # 简单淘汰最早过期的条目
                oldest = min(self._entries, key=lambda k: self._entries[k][0])
                del self._entries[oldest]
            self._entries[key] = (now + ttl, headers, body)


page_cache = PageCache()

# ---- 侧栏统计缓存：供没有请求 Session 的路径（错误页等）复用 ----
_stats_lock = threading.Lock()
_stats_value: dict[str, int] = {"posts": 0, "tags": 0}


def get_stats_cache() -> dict[str, int]:
    with _stats_lock:
        return dict(_stats_value)


def update_stats_cache(posts: int, tags: int) -> None:
    with _stats_lock:
        _stats_value["posts"] = posts
        _stats_value["tags"] = tags


def invalidate_stats_cache() -> None:
    with _stats_lock:
        _stats_value["posts"] = 0
        _stats_value["tags"] = 0


def invalidate_public_cache() -> None:
    """内容或设置变化后统一清理公开页面缓存与侧栏统计缓存。"""
    page_cache.clear()
    invalidate_stats_cache()


class PageCacheMiddleware:
    """纯 ASGI 公开页面缓存：命中直接返回，不进入线程池与数据库。

    同一 key 的并发未命中请求通过 asyncio.Lock 单飞：只渲染一次，其余等待后直接
    拿缓存结果，避免突发请求同时砸向数据库。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._locks: dict[str, asyncio.Lock] = {}

    async def _send_cached(
        self, cached: tuple[list[tuple[bytes, bytes]], bytes], send: Send
    ) -> None:
        headers, body = cached
        hit_headers = list(headers)
        if not any(k.lower() == b"x-page-cache" for k, _ in hit_headers):
            hit_headers.append((b"x-page-cache", b"HIT"))
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": hit_headers,
            }
        )
        await send({"type": "http.response.body", "body": body, "more_body": False})

    def _lock_for(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            if len(self._locks) > 512:
                for k in [k for k, v in self._locks.items() if not v.locked()]:
                    del self._locks[k]
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope.get("method") != "GET"
            or settings.page_cache_seconds <= 0
        ):
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if not is_cacheable_path(path):
            await self.app(scope, receive, send)
            return

        query = scope.get("query_string", b"").decode("latin-1")
        key = f"{path}?{query}" if query else path

        cached = page_cache.get(key)
        if cached is not None:
            await self._send_cached(cached, send)
            return

        lock = self._lock_for(key)
        async with lock:
            # 等锁期间可能已有其他请求把缓存填好
            cached = page_cache.get(key)
            if cached is not None:
                await self._send_cached(cached, send)
                return

            start_message: Message | None = None
            chunks: list[bytes] = []

            async def send_wrapper(message: Message) -> None:
                nonlocal start_message
                if message["type"] == "http.response.start":
                    start_message = message
                elif message["type"] == "http.response.body":
                    chunk = message.get("body", b"")
                    if chunk:
                        chunks.append(chunk)
                await send(message)

            await self.app(scope, receive, send_wrapper)

            if start_message is None or start_message.get("status") != 200:
                return
            headers = list(start_message.get("headers", []))
            lowered = {k.lower(): v for k, v in headers}
            content_type = lowered.get(b"content-type", b"").decode("latin-1")
            if not content_type.startswith("text/html") or b"set-cookie" in lowered:
                return
            body = b"".join(chunks)
            if not body or len(body) > _MAX_BODY_BYTES:
                return
            # 不把 X-Page-Cache 写进缓存，命中时再补
            stored = [(k, v) for k, v in headers if k.lower() != b"x-page-cache"]
            page_cache.set(key, stored, body, settings.page_cache_seconds)


class OverloadMiddleware:
    """并发过载保护：在途请求超过阈值时快速返回 503，避免无限排队。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._in_flight = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = settings.max_inflight_requests
        if limit > 0 and self._in_flight >= limit:
            await self._reject(send)
            return
        self._in_flight += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self._in_flight -= 1

    async def _reject(self, send: Send) -> None:
        body = "服务繁忙，请稍后再试\n".encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 503,
                "headers": [
                    (b"content-type", b"text/plain; charset=utf-8"),
                    (b"content-length", str(len(body)).encode("ascii")),
                    (b"retry-after", b"2"),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body, "more_body": False})
