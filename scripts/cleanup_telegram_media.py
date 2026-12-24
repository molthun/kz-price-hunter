#!/usr/bin/env python3
"""Регламентная уборка непривязанных локальных медиафайлов Telegram (TG-27 / TG-33).

Использование:
    python3 scripts/cleanup_telegram_media.py --dry-run
    python3 scripts/cleanup_telegram_media.py --apply
"""

from __future__ import annotations

import argparse
import json
import sys

from database import get_connection
from domain.social_media import TelegramMediaStore


def main() -> int:
    parser = argparse.ArgumentParser(description="Безопасная уборка непривязанных фото Telegram")
    parser.add_argument("--apply", action="store_true", help="Удалить непривязанные файлы (иначе dry-run)")
    parser.add_argument("--dry-run", action="store_true", help="Только посчитать кандидаты на удаление")
    args = parser.parse_args()

    dry_run = not args.apply
    store = TelegramMediaStore()
    before = store.cache_stats()
    conn = get_connection()
    try:
        removed = store.cleanup_orphans(conn, dry_run=dry_run)
    finally:
        conn.close()
    after = store.cache_stats()
    print(json.dumps({
        "ok": True,
        "dry_run": dry_run,
        "orphan_files": removed,
        "before": before,
        "after": after,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
