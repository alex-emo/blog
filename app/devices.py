"""后台设备白名单：可信设备 Cookie + 服务器命令行一次性设备码。"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.config import settings
from app.deps import client_ip
from app.security import read_device_token


def _code_hash(code: str) -> str:
    return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()


def create_device(db: Session, name: str, ttl: int | None = None) -> tuple[models.AdminDevice, str]:
    """登记一台待绑定设备并返回（设备, 一次性设备码）。"""
    label = (name or "").strip()[:80] or "未命名设备"
    device_id = secrets.token_hex(8)
    code = secrets.token_urlsafe(9)
    now = models.utcnow()
    device = models.AdminDevice(
        id=device_id,
        name=label,
        created_at=now,
        enroll_code_hash=_code_hash(code),
        enroll_expires_at=now + timedelta(seconds=ttl or settings.device_enroll_ttl),
    )
    db.add(device)
    db.commit()
    db.refresh(device)
    return device, code


def redeem_code(db: Session, code: str, request: Request | None = None) -> models.AdminDevice | None:
    """用一次性设备码绑定浏览器；成功返回设备，否则 None。"""
    raw = (code or "").strip()
    if not raw:
        return None
    digest = _code_hash(raw)
    now = models.utcnow()
    pending = db.execute(
        select(models.AdminDevice).where(models.AdminDevice.enrolled_at.is_(None))
    ).scalars().all()
    for device in pending:
        if not device.enroll_code_hash:
            continue
        if not hmac.compare_digest(device.enroll_code_hash, digest):
            continue
        if device.enroll_expires_at is None or device.enroll_expires_at < now:
            return None
        device.enrolled_at = now
        device.enroll_code_hash = None
        device.enroll_expires_at = None
        if request is not None:
            device.last_ip = client_ip(request)
            device.user_agent = (request.headers.get("user-agent") or "")[:300]
        db.commit()
        db.refresh(device)
        return device
    return None


def trusted_device(request: Request, db: Session) -> models.AdminDevice | None:
    """校验当前请求的可信设备 Cookie；有效时顺带刷新最近使用信息（每小时一次）。"""
    token = request.cookies.get(settings.device_cookie)
    if not token:
        return None
    device_id = read_device_token(token)
    if not device_id:
        return None
    device = db.get(models.AdminDevice, device_id)
    if device is None or device.enrolled_at is None:
        return None
    now = models.utcnow()
    if (
        device.last_seen_at is None
        or (now - device.last_seen_at).total_seconds() > 3600
    ):
        device.last_seen_at = now
        device.last_ip = client_ip(request)
        device.user_agent = (request.headers.get("user-agent") or "")[:300]
        db.commit()
    return device


def is_trusted(request: Request, db: Session) -> bool:
    return trusted_device(request, db) is not None


def list_devices(db: Session) -> list[models.AdminDevice]:
    return list(
        db.execute(
            select(models.AdminDevice).order_by(models.AdminDevice.created_at.desc())
        ).scalars().all()
    )


def remove_device(db: Session, identifier: str) -> models.AdminDevice | None:
    """按设备 id 或名称删除（重名时删除最早的那条并返回）。"""
    key = (identifier or "").strip()
    if not key:
        return None
    device = db.get(models.AdminDevice, key)
    if device is None:
        device = db.execute(
            select(models.AdminDevice)
            .where(models.AdminDevice.name == key)
            .order_by(models.AdminDevice.created_at.asc())
        ).scalars().first()
    if device is None:
        return None
    db.delete(device)
    db.commit()
    return device
