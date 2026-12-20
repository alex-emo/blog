"""友链数据：放在 app/data/links.json，改这个文件即可增删。

不建表是刻意的：友链数量少、更新频率低，JSON 比数据库更好改，
也方便部署时直接覆盖 / 让 PR 改。
"""
from __future__ import annotations

import json
from pathlib import Path

_DATA = Path(__file__).resolve().parent / "data" / "links.json"


def load_links() -> list[dict]:
    try:
        raw = json.loads(_DATA.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = raw.get("links", raw) if isinstance(raw, dict) else raw
    links = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        url = str(item.get("url", "")).strip()
        if not name or not url:
            continue
        links.append(
            {
                "name": name,
                "url": url,
                "avatar": str(item.get("avatar", "")).strip(),
                "description": str(item.get("description", "")).strip(),
            }
        )
    return links
