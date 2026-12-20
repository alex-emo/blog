"""抗突发相关测试：公开页面缓存、统计复用、过载快速失败。"""
from __future__ import annotations

import asyncio

import httpx
import pytest
from sqlalchemy.exc import TimeoutError as SATimeoutError
from starlette.requests import Request

from app.config import settings
from app.main import app
from app.pagecache import (
    OverloadMiddleware,
    PageCacheMiddleware,
    invalidate_stats_cache,
    page_cache,
    update_stats_cache,
)
from app.templating import site_stats


def test_public_page_cache_hit_and_post_invalidation(client, login):
    page_cache.clear()
    first = client.get("/")
    assert first.status_code == 200
    assert first.headers.get("x-page-cache") != "HIT"

    second = client.get("/")
    assert second.status_code == 200
    assert second.headers.get("x-page-cache") == "HIT"
    assert second.content == first.content

    # 文章变更后缓存立即失效，首页马上能看到新文章
    created = client.post(
        "/api/admin/posts",
        headers=login,
        json={
            "title": "缓存失效测试",
            "content_md": "正文内容。",
            "status": "published",
        },
    )
    assert created.status_code == 201, created.text
    third = client.get("/")
    assert third.status_code == 200
    assert third.headers.get("x-page-cache") != "HIT"
    assert "缓存失效测试" in third.text


def test_post_page_is_not_cached(client, published_post):
    page_cache.clear()
    slug = published_post["slug"]
    first = client.get(f"/{slug}")
    second = client.get(f"/{slug}")
    assert first.status_code == second.status_code == 200
    assert first.headers.get("x-page-cache") is None
    assert second.headers.get("x-page-cache") is None
    # 文章详情每次请求都要让阅读数 +1，所以不能进页面缓存
    assert first.text != "" and second.text != ""


def test_cache_only_for_public_get_paths():
    from app.pagecache import is_cacheable_path

    for path in ("/", "/page/2", "/tags", "/tag/python", "/tag/python/page/2", "/about", "/links"):
        assert is_cacheable_path(path), path
    for path in ("/some-post", "/search", "/admin", "/admin/posts", "/api/health"):
        assert not is_cacheable_path(path), path


def test_stats_cache_is_used_when_no_request_session():
    update_stats_cache(7, 3)
    try:
        assert site_stats(None) == {"posts": 7, "tags": 3}
    finally:
        invalidate_stats_cache()
    assert site_stats(None) == {"posts": 0, "tags": 0}


def test_pool_timeout_handlers_return_503_with_retry_after(client):
    from app.main import db_pool_timeout_handler

    def make_request(path: str) -> Request:
        return Request(
            {
                "type": "http",
                "method": "GET",
                "path": path,
                "root_path": "",
                "scheme": "http",
                "headers": [],
                "query_string": b"",
                "server": ("testserver", 80),
            }
        )

    response = asyncio.run(
        db_pool_timeout_handler(make_request("/"), SATimeoutError("pool timeout"))
    )
    assert response.status_code == 503
    assert response.headers["retry-after"] == "5"

    api_response = asyncio.run(
        db_pool_timeout_handler(make_request("/api/health"), SATimeoutError("pool timeout"))
    )
    assert api_response.status_code == 503
    assert api_response.headers["retry-after"] == "5"
    assert "服务繁忙" in api_response.body.decode("utf-8")


def test_overload_middleware_rejects_immediately():
    async def scenario() -> list[dict]:
        old_limit = settings.max_inflight_requests
        settings.max_inflight_requests = 1
        entered = asyncio.Event()
        release = asyncio.Event()

        async def dummy_app(scope, receive, send):
            entered.set()
            await release.wait()
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"text/plain")],
                }
            )
            await send({"type": "http.response.body", "body": b"ok"})

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        middleware = OverloadMiddleware(dummy_app)
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [],
            "query_string": b"",
        }

        async def call() -> list[dict]:
            messages: list[dict] = []

            async def send(message: dict) -> None:
                messages.append(message)

            await middleware(scope, receive, send)
            return messages

        try:
            first_task = asyncio.create_task(call())
            await entered.wait()
            second_messages = await call()
            release.set()
            first_messages = await first_task
            return [first_messages[0], second_messages[0]]
        finally:
            settings.max_inflight_requests = old_limit

    first_start, second_start = asyncio.run(scenario())
    assert first_start["status"] == 200
    assert second_start["status"] == 503
    headers = {k.lower(): v for k, v in second_start["headers"]}
    assert headers[b"retry-after"] == b"2"


def test_page_cache_middleware_serves_second_request(client):
    page_cache.clear()

    async def scenario() -> tuple[list[dict], list[dict]]:
        middleware = PageCacheMiddleware(app)
        receives = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def call() -> list[dict]:
            messages: list[dict] = []

            async def send(message: dict) -> None:
                messages.append(message)

            scope = {
                "type": "http",
                "method": "GET",
                "path": "/",
                "raw_path": b"/",
                "query_string": b"",
                "headers": [],
                "root_path": "",
                "scheme": "http",
                "server": ("testserver", 80),
            }
            await middleware(scope, receive, send)
            return messages

        first = await call()
        second = await call()
        return first, second

    first, second = asyncio.run(scenario())
    assert first[0]["status"] == 200
    assert second[0]["status"] == 200
    second_headers = {k.lower(): v for k, v in second[0]["headers"]}
    assert second_headers.get(b"x-page-cache") == b"HIT"


def test_concurrent_home_requests_all_succeed(client):
    page_cache.clear()

    async def hammer() -> list[int]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
            responses = await asyncio.gather(*[ac.get("/") for _ in range(30)])
        return [r.status_code for r in responses]

    statuses = asyncio.run(hammer())
    assert all(status == 200 for status in statuses), statuses
