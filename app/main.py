"""应用入口：只做组装，业务逻辑在各 router / service 里。"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import TimeoutError as SATimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import devices, palette, models, tokens, views
from app.accesslog import AccessLogMiddleware, setup_access_log
from app.config import settings
from app.database import SessionLocal, engine
from app.pagecache import OverloadMiddleware, PageCacheMiddleware, is_cacheable_path
from app.migrations.runner import upgrade_all
from app.routers import (
    admin_auth,
    admin_comments,
    admin_media,
    admin_pages,
    admin_posts,
    admin_settings,
    feeds,
    pages,
    public_comments,
    public_posts,
)
from app.security import hash_password
from app.site_settings import load_overrides

logger = logging.getLogger("blog")


def run_migrations() -> list[str]:
    executed = upgrade_all(engine)
    for name in executed:
        logger.info("迁移已执行: %s", name)
    return executed


def bootstrap_admin() -> None:
    """首次部署：如果库里没有管理员，用环境变量创建一个。"""
    with SessionLocal() as db:
        exists = db.execute(select(models.AdminUser.id).limit(1)).first()
        if exists:
            return
        import os

        username = os.getenv("ADMIN_USERNAME", "").strip()
        password = os.getenv("ADMIN_PASSWORD", "")
        if not username or not password:
            logger.warning("尚无管理员账号，请设置 ADMIN_USERNAME / ADMIN_PASSWORD")
            return
        db.add(models.AdminUser(username=username, password_hash=hash_password(password)))
        db.commit()
        logger.info("已创建管理员账号: %s", username)


async def _views_flusher() -> None:
    """后台定时把阅读量写回数据库，不占用请求路径。"""
    while True:
        await asyncio.sleep(max(1, settings.views_flush_seconds))
        if views.pending():
            await asyncio.to_thread(views.flush)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    run_migrations()
    bootstrap_admin()
    load_overrides()
    palette.ensure_palette()
    tokens.ensure_tokens()
    # 限制同步路由的线程池规模：不超过数据库连接池上限，避免请求在连接池上成片排队
    try:
        import anyio.to_thread

        limiter = anyio.to_thread.current_default_thread_limiter()
        limiter.total_tokens = settings.threadpool_tokens
    except Exception:  # pragma: no cover - 极端环境下退回 anyio 默认值
        logger.warning("设置线程池上限失败", exc_info=True)
    logger.info(
        "抗突发配置：pool=%d+%d timeout=%.1fs threads=%d cache=%ds inflight=%d",
        settings.db_pool_size,
        settings.db_max_overflow,
        settings.db_pool_timeout,
        settings.threadpool_tokens,
        settings.page_cache_seconds,
        settings.max_inflight_requests,
    )
    if settings.secret_key_is_temporary:
        logger.warning("SECRET_KEY 未配置，正在使用临时密钥，重启后登录态失效")
    views_task = None
    if settings.views_flush_seconds > 0:
        views_task = asyncio.create_task(_views_flusher())
    try:
        yield
    finally:
        if views_task is not None:
            views_task.cancel()
            try:
                await views_task
            except asyncio.CancelledError:
                pass
        if views.pending():
            await asyncio.to_thread(views.flush)


app = FastAPI(
    title=f"{settings.site_name} API",
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/api/docs" if settings.debug else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if settings.debug else None,
)

# 统一响应头：安全头 + 静态资源缓存。
# 服务器直接用隧道回源到 uvicorn，没有 nginx 兜底，安全头必须在这里加。
@app.middleware("http")
async def support_head_requests(request: Request, call_next):
    """HEAD 按 GET 路由，但在响应发送前恢复为 HEAD（Starlette 默认不对 GET 路由补 HEAD）。"""
    if request.method != "HEAD":
        return await call_next(request)
    request.scope["method"] = "GET"
    response = await call_next(request)
    # 恢复 HEAD，让 Response.__call__ 跳过 body，只发响应头；
    # 否则会触发 h11 "Too much data for declared Content-Length"。
    request.scope["method"] = "HEAD"
    return response


@app.middleware("http")
async def add_response_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "public, max-age=604800")
    elif path.startswith("/media/"):
        # 上传文件名带随机串，内容不变，可以长期缓存
        response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
    elif settings.page_cache_seconds > 0 and request.method == "GET" and is_cacheable_path(path):
        # 公开页面允许边缘（Cloudflare）短缓存；浏览器每次都回源验证，避免看到旧内容
        response.headers.setdefault(
            "Cache-Control",
            f"public, max-age=0, s-maxage={settings.page_cache_seconds}",
        )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if path not in ("/api/docs", "/api/openapi.json"):
        host = request.url.hostname or ""
        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        is_https = (
            request.url.scheme == "https"
            or forwarded_proto == "https"
            or (settings.site_url.startswith("https://") and host not in ("127.0.0.1", "localhost", "::1"))
        )
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: https:; "
            "font-src 'self' data:; "
            "connect-src 'self'; "
            "media-src 'self'; "
            "object-src 'none'; "
            "frame-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'self'"
        )
        if is_https:
            csp += "; upgrade-insecure-requests"
        response.headers.setdefault("Content-Security-Policy", csp)
        if is_https:
            # 源站经 Cloudflare Tunnel 直连，nginx 的 HSTS 不会出现在响应里，
            # 由应用统一补发（仅 HTTPS 访问，本地 http 开发不加）。
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
    if path.startswith("/admin") or path.startswith("/api/admin"):
        response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
    return response


# 后台设备白名单：除登录页与设备绑定页外，/admin 与 /api/admin 都要求可信设备 Cookie。
# 新设备只能用服务器命令 `manage device-add` 生成的设备码在 /admin/device 绑定。
_ADMIN_DEVICE_EXEMPT = ("/admin/login", "/admin/device")


@app.middleware("http")
async def admin_device_gate(request: Request, call_next):
    if not settings.admin_device_whitelist:
        return await call_next(request)
    path = request.url.path
    if not (path == "/admin" or path.startswith("/admin/") or path.startswith("/api/admin/")):
        return await call_next(request)
    if path in _ADMIN_DEVICE_EXEMPT:
        return await call_next(request)
    with SessionLocal() as db:
        trusted = devices.is_trusted(request, db)
    if trusted:
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse(
            {
                "detail": "此设备不在后台白名单中。请在服务器执行 "
                "`venv/bin/python -m scripts.manage device-add 设备名` 生成设备码，"
                "然后在 /admin/device 完成绑定。"
            },
            status_code=403,
        )
    return RedirectResponse("/admin/login?device=required", status_code=303)


# 先注册过载保护，再注册页面缓存：最终顺序为 AccessLog → 页面缓存 → 过载保护 →
# 设备白名单 → 响应头 → HEAD 适配 → 路由。缓存命中的请求不会占用过载名额。
app.add_middleware(OverloadMiddleware)
app.add_middleware(PageCacheMiddleware)

if settings.access_log:
    setup_access_log()
    app.add_middleware(AccessLogMiddleware)


# 静态资源；媒体文件生产环境由 nginx 直接托管，这里挂载保证本地开发可用
app.mount("/static", StaticFiles(directory=settings.static_dir, check_dir=False), name="static")
app.mount("/media", StaticFiles(directory=settings.media_dir, check_dir=False), name="media")

# ---- JSON 接口 ----
app.include_router(public_posts.router)
app.include_router(public_comments.router)
app.include_router(admin_auth.router)
app.include_router(admin_posts.router)
app.include_router(admin_comments.router)
app.include_router(admin_media.router)
app.include_router(admin_settings.router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "site": settings.site_name}


# ---- HTML 页面 ----
# 顺序很重要：/admin 和 /rss.xml 必须在 /{slug} 之前注册
app.include_router(feeds.router)
app.include_router(admin_pages.router)
app.include_router(pages.router)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """参数校验失败：API 返回 JSON，页面返回 400 错误页。"""
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": exc.errors()}, status_code=422)
    return pages.bad_request(request, code=422)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """API 返回 JSON，页面返回统一错误页。"""
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    if exc.status_code == 404:
        return pages.not_found(request)
    if exc.status_code >= 500:
        return pages.server_error(request)
    return Response(
        status_code=exc.status_code, content=str(exc.detail), media_type="text/plain; charset=utf-8"
    )


@app.exception_handler(SATimeoutError)
async def db_pool_timeout_handler(request: Request, exc: SATimeoutError):
    """连接池等待超时：快速返回 503 + Retry-After，而不是挂 30 秒或 500。"""
    logger.warning("数据库连接池等待超时: %s", exc)
    headers = {"Retry-After": "5"}
    if request.url.path.startswith("/api/"):
        return JSONResponse(
            {"detail": "服务繁忙，请稍后再试"}, status_code=503, headers=headers
        )
    response = pages.busy(request)
    response.headers["Retry-After"] = "5"
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("未处理的异常: %s", exc)
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "服务器内部错误"}, status_code=500)
    return pages.server_error(request)
