"""后台站点设置接口：读取字段定义、保存改动。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

import logging

from app import models, palette, schemas, site_settings, tokens
from app.deps import require_admin, require_admin_csrf

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin-settings"])


def _payload() -> schemas.SiteSettingsOut:
    return schemas.SiteSettingsOut(fields=site_settings.field_meta())


@router.get("/settings", response_model=schemas.SiteSettingsOut)
def read_settings(admin: models.AdminUser = Depends(require_admin)):
    return _payload()


@router.patch("/settings", response_model=schemas.SiteSettingsOut)
def update_settings(
    payload: schemas.SiteSettingsUpdate,
    admin: models.AdminUser = Depends(require_admin_csrf),
):
    try:
        site_settings.save(payload.values)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # 外观设置变化后，立即重生成 palette.css 与 tokens.css
    try:
        palette.regenerate_palette()
    except Exception:  # noqa: BLE001 - 配色生成失败不应阻断设置保存
        logger.warning("配色文件生成失败（设置已保存）", exc_info=True)
    try:
        tokens.write_tokens()
    except Exception:  # noqa: BLE001 - 变量文件生成失败不应阻断设置保存
        logger.warning("设计变量文件生成失败（设置已保存）", exc_info=True)
    return _payload()
