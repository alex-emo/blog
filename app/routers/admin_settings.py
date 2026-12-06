"""后台站点设置接口：读取字段定义、保存改动。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app import models, schemas, site_settings
from app.deps import require_admin, require_admin_csrf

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
    return _payload()
