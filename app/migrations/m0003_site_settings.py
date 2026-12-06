"""0003：站点设置表，让后台可以改站名、签名、分页、评论策略等，不必改 .env。"""
from __future__ import annotations

from sqlalchemy import Connection, inspect, text

from app.models import Base

VERSION = 3


def upgrade(conn: Connection) -> None:
    if "site_settings" not in inspect(conn).get_table_names():
        Base.metadata.tables["site_settings"].create(conn)
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_site_settings_updated "
            "ON site_settings (updated_at)"
        )
    )
