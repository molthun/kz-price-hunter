"""Репозиторий источников соцсетей (S2-E06, KZ Price Hunter 2.0).

Хранит настройку каналов Telegram и профилей Instagram, чтобы добавление источника
не требовало правки кода. Ошибки сбора сохраняются в last_status/last_error — молчащий
источник не должен выглядеть здоровым.
"""

from __future__ import annotations

from typing import List, Optional

from domain.models import utc_now_iso
from domain.social_connector import SocialSource, normalize_handle, source_id
from repositories.base import BaseRepository


class SocialSourceRepository(BaseRepository):
    """CRUD источников контента и отметки результатов сбора."""

    def _ensure_city_column(self) -> None:
        rows = self.fetchall("PRAGMA table_info(social_sources)")
        cols = {(r["name"] if isinstance(r, dict) else r[1]) for r in rows}
        altered = False
        if "city" not in cols:
            self.execute("ALTER TABLE social_sources ADD COLUMN city TEXT DEFAULT ''")
            altered = True
        if "full_summary_enabled" not in cols:
            self.execute("ALTER TABLE social_sources ADD COLUMN full_summary_enabled INTEGER DEFAULT 0")
            altered = True
        if "source_mode" not in cols:
            self.execute("ALTER TABLE social_sources ADD COLUMN source_mode TEXT DEFAULT 'store'")
            altered = True
        if "per_post_city" not in cols:
            self.execute("ALTER TABLE social_sources ADD COLUMN per_post_city INTEGER DEFAULT 0")
            altered = True
        if "max_pages" not in cols:
            self.execute("ALTER TABLE social_sources ADD COLUMN max_pages INTEGER DEFAULT 1")
            altered = True
        if altered:
            self.commit()

    def save_source(self, source: SocialSource) -> SocialSource:
        self._ensure_city_column()
        now = utc_now_iso()
        mode = str(getattr(source, "source_mode", "store") or "store").strip().lower()
        if mode not in ("store", "classifieds"):
            mode = "store"
        per_post_city = 1 if (getattr(source, "per_post_city", False) or mode == "classifieds") else 0
        full_summary = 0 if mode == "classifieds" else (1 if source.full_summary_enabled else 0)
        max_pages = max(1, min(int(getattr(source, "max_pages", 1) or 1), 5))
        self.execute(
            """
            INSERT INTO social_sources (
                id, platform, handle, url, seller_id, channel_id, city, full_summary_enabled,
                source_mode, per_post_city, max_pages, enabled,
                last_fetch_at, last_status, last_error, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                platform = excluded.platform,
                handle = excluded.handle,
                url = excluded.url,
                seller_id = excluded.seller_id,
                channel_id = excluded.channel_id,
                city = CASE WHEN excluded.source_mode = 'classifieds' THEN ''
                            WHEN excluded.city != '' THEN excluded.city
                            ELSE social_sources.city END,
                full_summary_enabled = excluded.full_summary_enabled,
                source_mode = excluded.source_mode,
                per_post_city = excluded.per_post_city,
                max_pages = excluded.max_pages,
                enabled = excluded.enabled,
                last_fetch_at = excluded.last_fetch_at,
                last_status = excluded.last_status,
                last_error = excluded.last_error,
                updated_at = excluded.updated_at
            """,
            (
                source.id,
                source.platform,
                source.handle,
                source.url,
                source.seller_id,
                source.channel_id,
                "" if mode == "classifieds" else (source.city or "").strip(),
                full_summary,
                mode,
                per_post_city,
                max_pages,
                1 if source.enabled else 0,
                source.last_fetch_at,
                source.last_status,
                source.last_error,
                source.created_at or now,
                now,
            ),
        )
        self.commit()
        source.source_mode = mode
        source.per_post_city = bool(per_post_city)
        source.full_summary_enabled = bool(full_summary)
        source.max_pages = max_pages
        source.updated_at = now
        return source

    def add_source(self, platform: str, handle: str, url: str = "",
                   seller_id: str = "", channel_id: str = "",
                   enabled: bool = True, city: str = "",
                   full_summary_enabled: bool = False,
                   source_mode: str = "store",
                   per_post_city: bool = False,
                   max_pages: int = 1) -> SocialSource:
        """Добавляет или обновляет источник по паре (platform, handle)."""
        normalized = normalize_handle(platform, handle)
        mode = str(source_mode or "store").strip().lower()
        if mode not in ("store", "classifieds"):
            mode = "store"
        source = SocialSource(
            id=source_id(platform, normalized),
            platform=platform,
            handle=normalized,
            url=url,
            seller_id=seller_id,
            channel_id=channel_id,
            city="" if mode == "classifieds" else (city or "").strip(),
            full_summary_enabled=False if mode == "classifieds" else bool(full_summary_enabled),
            source_mode=mode,
            per_post_city=bool(per_post_city or mode == "classifieds"),
            max_pages=max(1, min(int(max_pages or (3 if mode == "classifieds" else 1)), 5)),
            enabled=enabled,
        )
        return self.save_source(source)

    def set_full_summary_enabled(self, source_id_value: str, enabled: bool) -> Optional[SocialSource]:
        self._ensure_city_column()
        source = self.get_by_id(source_id_value)
        if source is None:
            return None
        self.execute(
            "UPDATE social_sources SET full_summary_enabled = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, utc_now_iso(), source_id_value),
        )
        self.commit()
        source.full_summary_enabled = bool(enabled)
        return source

    def set_city(self, source_id_value: str, city: str) -> Optional[SocialSource]:
        self._ensure_city_column()
        source = self.get_by_id(source_id_value)
        if source is None:
            return None
        clean_city = (city or "").strip()
        self.execute(
            "UPDATE social_sources SET city = ?, updated_at = ? WHERE id = ?",
            (clean_city, utc_now_iso(), source_id_value),
        )
        self.commit()
        source.city = clean_city
        return source

    def delete_source(self, source_id_value: str) -> bool:
        cur = self.execute("DELETE FROM social_sources WHERE id = ?", (source_id_value,))
        self.commit()
        return cur.rowcount > 0

    def get_by_id(self, source_id_value: str) -> Optional[SocialSource]:
        row = self.fetchone("SELECT * FROM social_sources WHERE id = ?", (source_id_value,))
        return SocialSource.from_row(row) if row else None

    def get_by_handle(self, platform: str, handle: str) -> Optional[SocialSource]:
        normalized = normalize_handle(platform, handle)
        row = self.fetchone(
            "SELECT * FROM social_sources WHERE platform = ? AND handle = ?",
            (platform, normalized),
        )
        return SocialSource.from_row(row) if row else None

    def get_by_channel_id(self, channel_id: str) -> Optional[SocialSource]:
        if not channel_id:
            return None
        row = self.fetchone("SELECT * FROM social_sources WHERE channel_id = ?", (channel_id,))
        return SocialSource.from_row(row) if row else None

    def list_by_seller_id(self, seller_id: str) -> List[SocialSource]:
        if not seller_id:
            return []
        rows = self.fetchall("SELECT * FROM social_sources WHERE seller_id = ?", (seller_id,))
        return [SocialSource.from_row(r) for r in rows]

    def list_sources(self, enabled_only: bool = False) -> List[SocialSource]:
        sql = "SELECT * FROM social_sources"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY created_at, id"
        return [SocialSource.from_row(row) for row in self.fetchall(sql)]

    def set_enabled(self, source_id_value: str, enabled: bool) -> Optional[SocialSource]:
        source = self.get_by_id(source_id_value)
        if source is None:
            return None
        source.enabled = bool(enabled)
        return self.save_source(source)

    def mark_fetch(self, source_id_value: str, status: str, error: str = "",
                   at: Optional[str] = None) -> Optional[SocialSource]:
        """Фиксирует результат сбора: время попытки, статус и текст ошибки."""
        source = self.get_by_id(source_id_value)
        if source is None:
            return None
        source.last_fetch_at = at or utc_now_iso()
        source.last_status = status
        source.last_error = (error or "")[:500]
        return self.save_source(source)
