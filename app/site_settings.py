"""站点设置：后台可改的参数，存 SQLite，覆盖 .env 的默认值。

设计：只存"被改过"的项；读取时把值直接写回全局 `settings` 单例，
这样模板/逻辑里原来的 `settings.site_name` 全部自动生效，不需要改一圈。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select

from app.config import settings
from app.database import SessionLocal
from app.models import SiteSetting


@dataclass(frozen=True)
class Field:
    key: str          # 数据库 key，同时也是 settings 的属性名
    label: str
    kind: str         # text / textarea / int / bool / color / email / url / timezone
    group: str
    help: str = ""
    minimum: int | None = None
    maximum: int | None = None


FIELDS: tuple[Field, ...] = (
    Field("site_name", "站点名称", "text", "基础信息", "显示在页头、浏览器标题与 RSS"),
    Field("site_description", "站点描述", "textarea", "基础信息", "用于 SEO description 与分享卡片"),
    Field("site_author", "作者名", "text", "基础信息", "页脚版权与文章作者"),
    Field("site_signature", "个性签名", "text", "基础信息", "显示在名片里，支持一行文字"),
    Field("site_url", "站点地址", "url", "基础信息", "带 https://，用于 RSS / sitemap / 分享链接"),
    Field("site_timezone", "时区", "timezone", "基础信息", "例如 Asia/Shanghai"),
    Field("site_avatar", "头像地址", "text", "基础信息", "站内路径或完整 URL，如 /static/img/avatar.png"),
    Field("site_email", "联系邮箱", "email", "联系方式"),
    Field("site_x", "X 用户名", "text", "联系方式", "不带 @"),
    Field("site_telegram", "Telegram 用户名", "text", "联系方式", "不带 @，用于 t.me 链接"),
    Field("site_github", "GitHub 用户名", "text", "联系方式", "不带 @，用于 github.com 链接"),
    Field("accent_color", "主题色", "color", "外观", "留空使用默认蓝色，例如 #2f6fed"),
    Field("page_size", "每页文章数", "int", "显示", minimum=1, maximum=50),
    Field("comment_require_approval", "评论需要审核", "bool", "评论", "开启后评论先进入待审"),
    Field("comment_rate_seconds", "评论间隔（秒）", "int", "评论", "同一 IP 两次评论的最短间隔", 1, 3600),
    Field("comment_attempts_per_hour", "每小时尝试上限", "int", "评论", "含验证码失败，防暴力试码", 1, 1000),
    Field("upload_image_max_width", "图片最大宽度", "int", "上传", "上传图片会被压缩到这个宽度", 320, 4096),
)

BY_KEY = {f.key: f for f in FIELDS}
DEFAULTS = {f.key: getattr(settings, f.key) for f in FIELDS}

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _coerce(field: Field, raw: str):
    """把表单字符串转成 settings 需要的类型；非法值抛 ValueError。"""
    raw = (raw or "").strip()
    if field.kind == "int":
        if not raw:
            return None
        value = int(raw)
        if field.minimum is not None and value < field.minimum:
            raise ValueError(f"{field.label}不能小于 {field.minimum}")
        if field.maximum is not None and value > field.maximum:
            raise ValueError(f"{field.label}不能大于 {field.maximum}")
        return value
    if field.kind == "bool":
        return raw in {"1", "true", "True", "on", "yes"}
    if field.kind == "color":
        if not raw:
            return ""
        if not _HEX_COLOR.match(raw):
            raise ValueError(f"{field.label}需要 #RRGGBB 格式")
        return raw.lower()
    if field.kind == "email":
        if raw and ("@" not in raw or " " in raw):
            raise ValueError("邮箱格式不正确")
        return raw
    if field.kind == "url":
        if not raw:
            return ""
        if not raw.startswith(("http://", "https://")):
            raise ValueError("站点地址需要以 http:// 或 https:// 开头")
        return raw.rstrip("/")
    if field.kind == "timezone":
        try:
            ZoneInfo(raw or "Asia/Shanghai")
        except Exception as exc:  # ZoneInfoNotFoundError
            raise ValueError("时区名称无效，例如 Asia/Shanghai") from exc
        return raw or "Asia/Shanghai"
    return raw[:2000]


def load_overrides() -> None:
    """启动时把库里的覆盖值写回 settings；表不存在（还没迁移）时跳过。"""
    try:
        with SessionLocal() as db:
            rows = db.execute(select(SiteSetting)).scalars().all()
    except Exception:
        return
    for row in rows:
        field = BY_KEY.get(row.key)
        if not field:
            continue
        try:
            value = _coerce(field, row.value)
        except (ValueError, TypeError):
            continue
        if value is not None:
            setattr(settings, field.key, value)


GROUP_ORDER = ("基础信息", "联系方式", "外观", "显示", "评论", "上传")


def grouped_fields() -> list[tuple[str, list[dict]]]:
    """按固定顺序分组，交给后台模板渲染。"""
    meta = field_meta()
    buckets: dict[str, list[dict]] = {name: [] for name in GROUP_ORDER}
    for item in meta:
        buckets.setdefault(item["group"], []).append(item)
    return [(name, items) for name, items in buckets.items() if items]


def current_values() -> dict:
    return {f.key: getattr(settings, f.key) for f in FIELDS}


def field_meta() -> list[dict]:
    """给后台渲染表单用：字段定义 + 当前值。"""
    values = current_values()
    return [
        {
            "key": f.key,
            "label": f.label,
            "kind": f.kind,
            "group": f.group,
            "help": f.help,
            "minimum": f.minimum,
            "maximum": f.maximum,
            "value": values[f.key],
        }
        for f in FIELDS
    ]


def save(values: dict) -> dict:
    """保存改动：只处理已知字段；空值表示删除覆盖，回落到 .env 默认值。"""
    unknown = set(values) - set(BY_KEY)
    if unknown:
        raise ValueError(f"未知设置项: {', '.join(sorted(unknown))}")

    errors: list[str] = []
    coerced: dict[str, object] = {}
    for key, raw in values.items():
        field = BY_KEY[key]
        try:
            coerced[key] = _coerce(field, raw)
        except (ValueError, TypeError) as exc:
            errors.append(str(exc))
    if errors:
        raise ValueError("；".join(errors))

    with SessionLocal() as db:
        for key, value in coerced.items():
            if value is None or value == "":
                db.execute(delete(SiteSetting).where(SiteSetting.key == key))
                setattr(settings, key, DEFAULTS[key])
                continue
            row = db.get(SiteSetting, key)
            stored = "1" if value is True else "0" if value is False else str(value)
            if row is None:
                db.add(SiteSetting(key=key, value=stored))
            else:
                row.value = stored
            setattr(settings, key, value)
        db.commit()
    return current_values()
