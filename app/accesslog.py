"""访问日志：把每个请求的来访者信息写成一行，输出到 stdout（systemd journal）。

只记录页面与接口请求，跳过 /static/ 与 /media/，避免静态资源刷屏。
"""
from __future__ import annotations

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.deps import client_ip

access_logger = logging.getLogger("blog.access")

_SKIP_PREFIXES = ("/static/", "/media/")


def _clean(value: str | None, limit: int = 200) -> str:
    if not value:
        return "-"
    value = value.replace("\n", " ").replace("\r", " ").replace("\t", " ")
    return value[:limit]


def setup_access_log() -> None:
    """给 blog.access 配一个 stdout handler，避免被 uvicorn 的 log 级别吞掉。"""
    if access_logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", datefmt="%Y-%m-%dT%H:%M:%S%z"))
    access_logger.addHandler(handler)
    access_logger.setLevel(logging.INFO)
    access_logger.propagate = False


class AccessLogMiddleware:
    """纯 ASGI 中间件：记录 IP、方法、路径、状态码、耗时、UA 与来源。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        from starlette.requests import Request

        request = Request(scope)
        path = scope.get("path", "")
        if path.startswith(_SKIP_PREFIXES):
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000
            query = scope.get("query_string", b"").decode("latin-1")
            full_path = f"{path}?{query}" if query else path
            headers = request.headers
            access_logger.info(
                'ip=%s method=%s path=%s status=%d ms=%.1f ua="%s" referer="%s"'
                " cf_ray=%s cf_country=%s",
                client_ip(request),
                scope.get("method", "-"),
                _clean(full_path, 300),
                status_code,
                elapsed_ms,
                _clean(headers.get("user-agent"), 300),
                _clean(headers.get("referer"), 300),
                _clean(headers.get("cf-ray"), 60),
                _clean(headers.get("cf-ipcountry"), 10),
            )
            if status_code >= 500 or elapsed_ms >= 2000:
                access_logger.warning(
                    'SLOW/ERROR ip=%s method=%s path=%s status=%d ms=%.1f ua="%s"',
                    client_ip(request),
                    scope.get("method", "-"),
                    _clean(full_path, 300),
                    status_code,
                    elapsed_ms,
                    _clean(headers.get("user-agent"), 300),
                )
