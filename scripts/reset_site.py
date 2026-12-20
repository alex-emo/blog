"""把站点恢复成"刚部署"的空状态：清空文章、标签、评论、站点设置覆盖，可选清空媒体。

用法（在项目根目录）：
    venv/bin/python -m scripts.reset_site              # 清内容，保留管理员
    venv/bin/python -m scripts.reset_site --keep-admin # 同上（默认行为）
    venv/bin/python -m scripts.reset_site --purge-admin --purge-media
    venv/bin/python -m scripts.reset_site --yes        # 跳过确认

注意：会删除数据库内容与（可选）media/ 下的文件，先备份。
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, select  # noqa: E402

from app import models  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402


def confirm(prompt: str, auto_yes: bool) -> bool:
    if auto_yes:
        return True
    answer = input(f"{prompt} [y/N] ").strip().lower()
    return answer in {"y", "yes"}


def reset_db(purge_admin: bool) -> dict[str, int]:
    stats: dict[str, int] = {}
    with SessionLocal() as db:
        for table in (models.Post, models.Comment, models.Tag):
            result = db.execute(delete(table))
            stats[table.__tablename__] = result.rowcount or 0
        # 覆盖表可能还没建（老库），忽略
        try:
            result = db.execute(delete(models.SiteSetting))
            stats["site_settings"] = result.rowcount or 0
        except Exception:  # noqa: BLE001
            db.rollback()

        if purge_admin:
            try:
                result = db.execute(delete(models.AdminDevice))
                stats["admin_devices"] = result.rowcount or 0
            except Exception:  # noqa: BLE001
                db.rollback()
            result = db.execute(delete(models.AdminUser))
            stats["admin_users"] = result.rowcount or 0
        else:
            remaining = db.execute(select(models.AdminUser.id).limit(1)).first()
            if not remaining:
                print("提示：数据库里没有管理员！请运行 venv/bin/python -m scripts.manage create-admin <用户名>")

        db.commit()
    return stats


def purge_media() -> int:
    media = Path(settings.media_dir)
    if not media.exists():
        return 0
    count = sum(1 for p in media.rglob("*") if p.is_file())
    for entry in media.iterdir():
        if entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="把站点重置为空白模板状态")
    parser.add_argument("--purge-admin", action="store_true", help="连管理员账号一起删除")
    parser.add_argument("--purge-media", action="store_true", help="连 media/ 里的图片一起删除")
    parser.add_argument("--yes", "-y", action="store_true", help="不询问，直接执行")
    args = parser.parse_args()

    print("将删除：所有文章、标签、评论、后台设置覆盖" + ("、管理员账号" if args.purge_admin else ""))
    if args.purge_media:
        print("以及 media/ 下的全部图片文件")
    if not confirm("确认继续？", args.yes):
        print("已取消")
        return

    stats = reset_db(args.purge_admin)
    for name, count in stats.items():
        print(f"清空 {name}: {count} 行")

    if args.purge_media:
        removed = purge_media()
        print(f"删除媒体文件: {removed} 个")

    print("完成。可以访问 /admin 重新开始写文章。")


if __name__ == "__main__":
    main()
