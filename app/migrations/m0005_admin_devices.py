"""0005：后台设备白名单表。"""
from __future__ import annotations

from sqlalchemy import Connection, inspect, text

from app.models import Base

VERSION = 5


def upgrade(conn: Connection) -> None:
    if "admin_devices" not in inspect(conn).get_table_names():
        Base.metadata.tables["admin_devices"].create(conn)
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_admin_devices_enrolled "
            "ON admin_devices (enrolled_at)"
        )
    )
