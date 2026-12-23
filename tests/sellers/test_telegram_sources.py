"""TG-01..TG-05: интеграционные и регрессионные тесты Telegram-сборщика и закрытия Instagram.

Покрывает:
- TG-01: проверка доступности публичного канала (check_access) и закрытие автосбора Instagram;
- TG-02: геопривязка источника (city='Караганда') и раздельный учёт городов в рамках одного продавца (4mobile: Астана vs Караганда);
- TG-03: обработка отметок ПРОДАНО / САТЫЛДЫ / SOLD (деактивация предложения с сохранением истории цен);
- TG-04: различение отдельных экземпляров б/у техники (АКБ %, состояние 10/10, instance_id, опечатки 128b/зелённый/cиний);
- TG-05: идемпотентность повторного импорта и отсутствие дублей.
"""
import asyncio
import sqlite3
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from domain.instagram_price_parser import InstagramPriceParser
from domain.models import (
    Availability,
    Channel,
    ChannelType,
    Seller,
)
from domain.social_connector import (
    FetchedPost,
    SocialPlatform,
    SocialSource,
    TelegramChannelConnector,
)
from repositories.channel_repo import ChannelRepository
from repositories.schema_v2 import init_schema_v2
from repositories.seller_repo import SellerRepository
from repositories.social_source_repo import SocialSourceRepository
import social_ingest


def _make_memory_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_schema_v2(conn)
    return conn


def _seed_fourmobile(conn: sqlite3.Connection) -> SocialSource:
    srepo = SellerRepository(conn)
    crepo = ChannelRepository(conn)
    seller = Seller(
        id="seller_fourmobile",
        slug="fourmobile",
        name="4mobile",
        is_active=True,
    )
    srepo.save_or_update(seller)
    crepo.save_or_update(Channel(
        id="chan_fourmobile_direct",
        seller_id="seller_fourmobile",
        channel_type=ChannelType.DIRECT,
        name="4mobile Астана",
        base_url="https://4mobile.kz",
        is_active=True,
    ))
    crepo.save_or_update(Channel(
        id="chan_fourmobile_telegram_formobilekz",
        seller_id="seller_fourmobile",
        channel_type=ChannelType.TELEGRAM,
        name="4mobile Telegram (@formobilekz)",
        external_store_id="formobilekz",
        base_url="https://t.me/formobilekz",
        is_active=True,
    ))
    conn.commit()
    return SocialSourceRepository(conn).add_source(
        platform=SocialPlatform.TELEGRAM,
        handle="formobilekz",
        seller_id="seller_fourmobile",
        channel_id="chan_fourmobile_telegram_formobilekz",
        city="Караганда",
        enabled=True,
    )


class TestTelegramUsedAndSoldParser(unittest.TestCase):
    """TG-03, TG-04: разбор реальных форматов 4mobile (одиночные Б/У посты, сводки, ПРОДАНО)."""

    def test_single_used_post_with_separate_emoji_lines_and_128b_typo(self):
        text = (
            "📱\n"
            "iPhone 15 Pro 128b\n"
            "🔋\n"
            "89%\n"
            "Внешнее состояние 10/10\n"
            "💵\n"
            "345.000₸\n"
            "📍\n"
            "Бухар Жырау 53/8, бутик 4mobile\n"
            "📞\n"
            "+7 700 123 45 67"
        )
        items = InstagramPriceParser.parse(text, default_city="Караганда")
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it.price, 345000.0)
        self.assertEqual(it.storage, "128GB")
        self.assertEqual(it.battery_pct, "89%")
        self.assertEqual(it.cosmetic_grade, "10/10")
        self.assertEqual(it.condition, "USED")
        self.assertEqual(it.availability, Availability.IN_STOCK)
        self.assertEqual(it.city, "Караганда")

    def test_multiline_used_summary_distinguishes_battery_and_color_typos(self):
        text = (
            "Б/У Устройства:\n"
            "📱\n"
            "iPhone 11 128Gb\n"
            "🔋\n"
            "72%-80.000₸(фиолетовый)\n"
            "🔋\n"
            "77%-85.000₸(фиолетовый)\n"
            "📱\n"
            "iPhone 13 128Gb\n"
            "🔋\n"
            "84%-180.000₸(зелённый)\n"
            "🔋\n"
            "88%-190.000₸(cиний)"
        )
        items = InstagramPriceParser.parse(text, default_city="Караганда")
        self.assertEqual(len(items), 4)
        by_price = {int(it.price): it for it in items}
        self.assertEqual(set(by_price.keys()), {80000, 85000, 180000, 190000})
        self.assertEqual(by_price[80000].battery_pct, "72%")
        self.assertEqual(by_price[85000].battery_pct, "77%")
        self.assertNotEqual(by_price[80000].variant_key(), by_price[85000].variant_key())
        self.assertTrue(all(it.condition == "USED" for it in items))
        self.assertTrue(all(it.city == "Караганда" for it in items))
        self.assertIsNotNone(by_price[180000].color)
        self.assertIsNotNone(by_price[190000].color)

    def test_sold_marker_sets_out_of_stock(self):
        for marker in ("ПРОДАНО ❌", "САТЫЛДЫ", "SOLD"):
            text = f"iPhone 14 Pro 256GB\n🔋\n86%\n💵\n310.000₸\n{marker}"
            items = InstagramPriceParser.parse(text, default_city="Караганда")
            self.assertEqual(len(items), 1, f"marker={marker}")
            self.assertEqual(items[0].availability, Availability.OUT_OF_STOCK, f"marker={marker}")


class TestTelegramPipelineIntegration(unittest.TestCase):
    """TG-01..TG-05: полный импорт в SQLite — города, экземпляры Б/У, ПРОДАНО, история цен."""

    def test_single_seller_two_cities_and_distinct_used_instances(self):
        conn = _make_memory_db()
        src = _seed_fourmobile(conn)
        now_iso = datetime.now(timezone.utc).isoformat()

        # Предсуществующее астанинское предложение NEW из прямого канала 4mobile
        conn.execute(
            """
            INSERT INTO canonical_products (id, canonical_key, title, category, brand, created_at, updated_at)
            VALUES ('prod_ip15p', 'apple|iphone_15_pro|128gb', 'Apple iPhone 15 Pro 128GB', 'smartphones', 'Apple', ?, ?)
            """,
            (now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO offers (
                id, product_id, seller_id, channel_id, external_sku, url,
                price, currency, city, condition, availability, is_active, observed_at, created_at, updated_at
            ) VALUES (
                'off_astana_new', 'prod_ip15p', 'seller_fourmobile', 'chan_fourmobile_direct',
                'direct_ip15p_128', 'https://4mobile.kz/ip15p',
                490000, 'KZT', 'Астана', 'new', 'in_stock', 1, ?, ?, ?
            )
            """,
            (now_iso, now_iso, now_iso),
        )
        conn.commit()

        # Два разных Б/У поста iPhone 15 Pro 128GB из Telegram-канала Караганды
        posts = [
            FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id="4269",
                post_url="https://t.me/formobilekz/4269",
                text="📱\niPhone 15 Pro 128b\n🔋\n89%\nВнешнее состояние 10/10\n💵\n345.000₸\n📍\nБухар Жырау 53/8",
                published_at=now_iso,
            ),
            FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id="4270",
                post_url="https://t.me/formobilekz/4270",
                text="📱\niPhone 15 Pro 128b\n🔋\n83%\nВнешнее состояние 9/10\n💵\n330.000₸\n📍\nБухар Жырау 53/8",
                published_at=now_iso,
            ),
        ]

        with patch.object(TelegramChannelConnector, "fetch", return_value=posts):
            res1 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(res1.status, "OK")
            self.assertEqual(res1.offers, 2)

            # Повторный импорт тех же постов — идемпотентность (content_hash совпадает)
            res2 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(res2.unchanged, 2)
            self.assertEqual(res2.offers, 0)

        # Продавец один (не дублирован)
        sellers_cnt = conn.execute("SELECT COUNT(*) FROM sellers").fetchone()[0]
        self.assertEqual(sellers_cnt, 1)

        # Астанинский оффер не затронут
        astana_row = conn.execute("SELECT price, city, condition, is_active FROM offers WHERE id = 'off_astana_new'").fetchone()
        self.assertEqual(astana_row["price"], 490000)
        self.assertEqual(astana_row["city"], "Астана")
        self.assertEqual(astana_row["condition"], "new")
        self.assertEqual(astana_row["is_active"], 1)

        # Два независимых карагандинских Б/У предложения
        tg_rows = conn.execute(
            "SELECT id, price, city, condition, availability, is_active FROM offers WHERE channel_id = ? ORDER BY price",
            ("chan_fourmobile_telegram_formobilekz",),
        ).fetchall()
        self.assertEqual(len(tg_rows), 2)
        self.assertEqual([int(r["price"]) for r in tg_rows], [330000, 345000])
        self.assertTrue(all(r["city"] == "Караганда" for r in tg_rows))
        self.assertTrue(all(str(r["condition"]).lower() == "used" for r in tg_rows))
        self.assertTrue(all(r["is_active"] == 1 for r in tg_rows))

        hist_cnt = conn.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0]
        self.assertEqual(hist_cnt, 2)

    def test_sold_edit_deactivates_offer_and_preserves_price_history(self):
        conn = _make_memory_db()
        src = _seed_fourmobile(conn)
        now_iso = datetime.now(timezone.utc).isoformat()

        post_available = [
            FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id="4288",
                post_url="https://t.me/formobilekz/4288",
                text="📱\niPhone 14 Pro 256GB\n🔋\n87%\nВнешнее состояние 10/10\n💵\n310.000₸",
                published_at=now_iso,
            )
        ]
        with patch.object(TelegramChannelConnector, "fetch", return_value=post_available):
            res1 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(res1.offers, 1)

        before = conn.execute(
            "SELECT id, is_active, availability, price FROM offers WHERE channel_id = ?",
            ("chan_fourmobile_telegram_formobilekz",),
        ).fetchone()
        self.assertEqual(before["is_active"], 1)
        self.assertEqual(before["availability"], Availability.IN_STOCK)

        # Продавец отредактировал пост и дописал ПРОДАНО
        post_sold = [
            FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id="4288",
                post_url="https://t.me/formobilekz/4288",
                text="ПРОДАНО ❌\n📱\niPhone 14 Pro 256GB\n🔋\n87%\nВнешнее состояние 10/10\n💵\n310.000₸",
                published_at=now_iso,
            )
        ]
        with patch.object(TelegramChannelConnector, "fetch", return_value=post_sold):
            res2 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(res2.offers, 1)

        after = conn.execute(
            "SELECT id, is_active, availability, price FROM offers WHERE channel_id = ?",
            ("chan_fourmobile_telegram_formobilekz",),
        ).fetchall()
        self.assertEqual(len(after), 1)
        self.assertEqual(after[0]["id"], before["id"])
        self.assertEqual(after[0]["is_active"], 0)
        self.assertEqual(after[0]["availability"], Availability.OUT_OF_STOCK)

        # История цен сохранена
        hist_rows = conn.execute(
            "SELECT price FROM offer_price_history WHERE offer_id = ?",
            (before["id"],),
        ).fetchall()
        self.assertGreaterEqual(len(hist_rows), 1)
        self.assertEqual(int(hist_rows[0]["price"]), 310000)

    def test_ingest_due_sources_skips_instagram_and_runs_telegram(self):
        conn = _make_memory_db()
        tg_src = _seed_fourmobile(conn)
        SocialSourceRepository(conn).add_source(
            platform=SocialPlatform.INSTAGRAM,
            handle="legacy_shop",
            seller_id="seller_fourmobile",
            channel_id="chan_fourmobile_direct",
            enabled=True,
        )
        class _NoCloseConn:
            def __init__(self, inner):
                self._inner = inner
            def __getattr__(self, name):
                return getattr(self._inner, name)
            def close(self):
                pass

        with patch("database.get_connection", return_value=_NoCloseConn(conn)), \
             patch.object(TelegramChannelConnector, "fetch", return_value=[]) as mock_tg_fetch:
            results = asyncio.run(social_ingest.ingest_due_sources(interval_hours=6.0))

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].source_id, tg_src.id)
        self.assertEqual(results[0].status, "EMPTY")
        mock_tg_fetch.assert_called_once_with("formobilekz")

    def test_telegram_check_access_normalizes_url(self):
        now_iso = datetime.now(timezone.utc).isoformat()
        sample = [
            FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id="4290",
                post_url="https://t.me/formobilekz/4290",
                text="iPhone 15 128GB — 290 000 ₸",
                published_at=now_iso,
            )
        ]
        with patch.object(TelegramChannelConnector, "fetch", return_value=sample):
            res = TelegramChannelConnector().check_access("https://t.me/s/formobilekz")
        self.assertTrue(res["ok"])
        self.assertEqual(res["handle"], "formobilekz")
        self.assertEqual(res["posts_sample"], 1)


if __name__ == "__main__":
    unittest.main()
