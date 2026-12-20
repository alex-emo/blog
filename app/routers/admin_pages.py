"""后台 HTML 页面：只负责会话校验和外壳渲染，数据由浏览器调 /api/admin/* 接口。"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app import devices, models, palette
from app.config import settings
from app.database import get_db
from app.deps import client_ip, get_current_admin_optional
from app.ratelimit import rate_limiter
from app.security import create_device_token
from app.site_settings import grouped_fields
from app.templating import render

router = APIRouter(prefix="/admin", tags=["admin-pages"], include_in_schema=False)


def _login_redirect(request: Request) -> RedirectResponse:
    target = request.url.path
    if request.url.query:
        target += f"?{request.url.query}"
    return RedirectResponse(f"/admin/login?next={quote(target, safe='')}", status_code=303)


def _shell(request: Request, name: str, admin: models.AdminUser, **context) -> HTMLResponse:
    return render(
        request,
        name,
        admin=admin,
        nav=context.pop("nav", ""),
        **context,
    )


def _safe_next(next_url: str | None) -> str:
    """只允许站内跳转，避免开放重定向。"""
    return next_url if next_url and next_url.startswith("/") and not next_url.startswith("//") else "/admin"


@router.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    next: str = "/admin",
    admin: models.AdminUser | None = Depends(get_current_admin_optional),
    db: Session = Depends(get_db),
):
    trusted = devices.is_trusted(request, db)
    if admin is not None and trusted:
        return RedirectResponse("/admin", status_code=303)
    target = _safe_next(next)
    return render(
        request,
        "admin/login.html",
        db=db,
        next_url=target,
        device_trusted=trusted,
        device_required=request.query_params.get("device") == "required",
    )


@router.get("/device", response_class=HTMLResponse)
def device_page(
    request: Request,
    next: str = "/admin",
    db: Session = Depends(get_db),
):
    return render(
        request,
        "admin/device.html",
        db=db,
        next_url=_safe_next(next),
        device_trusted=devices.is_trusted(request, db),
    )


@router.post("/device", response_class=HTMLResponse)
def device_enroll(
    request: Request,
    code: str = Form(""),
    next: str = Form("/admin"),
    db: Session = Depends(get_db),
):
    ip = client_ip(request)
    wait = rate_limiter.check(f"device-enroll:{ip}", 300, 10)
    if wait > 0:
        return render(
            request,
            "admin/device.html",
            db=db,
            status_code=429,
            next_url=_safe_next(next),
            device_trusted=False,
            error=f"尝试过于频繁，请 {int(wait) + 1} 秒后再试",
        )
    device = devices.redeem_code(db, code, request)
    if device is None:
        return render(
            request,
            "admin/device.html",
            db=db,
            status_code=400,
            next_url=_safe_next(next),
            device_trusted=False,
            error="设备码无效或已过期，请在服务器上重新生成设备码",
        )
    response = RedirectResponse(_safe_next(next), status_code=303)
    response.set_cookie(
        key=settings.device_cookie,
        value=create_device_token(device.id),
        max_age=settings.device_cookie_max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return response


@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse)
def dashboard(
    request: Request,
    admin: models.AdminUser | None = Depends(get_current_admin_optional),
):
    if admin is None:
        return _login_redirect(request)
    return _shell(request, "admin/dashboard.html", admin, nav="dashboard")


@router.get("/posts", response_class=HTMLResponse)
def posts_page(
    request: Request,
    admin: models.AdminUser | None = Depends(get_current_admin_optional),
):
    if admin is None:
        return _login_redirect(request)
    return _shell(request, "admin/posts.html", admin, nav="posts")


@router.get("/posts/new", response_class=HTMLResponse)
def new_post_page(
    request: Request,
    admin: models.AdminUser | None = Depends(get_current_admin_optional),
):
    if admin is None:
        return _login_redirect(request)
    return _shell(request, "admin/editor.html", admin, nav="posts", post_id=None)


@router.get("/posts/{post_id}/edit", response_class=HTMLResponse)
def edit_post_page(
    request: Request,
    post_id: int,
    admin: models.AdminUser | None = Depends(get_current_admin_optional),
    db: Session = Depends(get_db),
):
    if admin is None:
        return _login_redirect(request)
    return _shell(request, "admin/editor.html", admin, nav="posts", post_id=post_id)


@router.get("/settings", response_class=HTMLResponse)
def settings_page(
    request: Request,
    admin: models.AdminUser | None = Depends(get_current_admin_optional),
):
    if admin is None:
        return _login_redirect(request)
    return _shell(
        request,
        "admin/settings.html",
        admin,
        nav="settings",
        groups=grouped_fields(),
        default_seed=palette.DEFAULT_SEED,
    )


@router.get("/comments", response_class=HTMLResponse)
def comments_page(
    request: Request,
    admin: models.AdminUser | None = Depends(get_current_admin_optional),
):
    if admin is None:
        return _login_redirect(request)
    return _shell(request, "admin/comments.html", admin, nav="comments")
