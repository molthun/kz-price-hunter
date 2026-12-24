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


class TestTelegramV701AcceptanceFixes(unittest.TestCase):
    """TG-06..TG-09: регрессионные и интеграционные тесты по замечаниям приёмки v7.0.0."""

    def test_tg06_reply_sold_html_parsing_separates_quote_and_main_text(self):
        html = """
        <div class="tgme_widget_message" data-post="formobilekz/4269">
          <a class="tgme_widget_message_reply" href="https://t.me/formobilekz/4098">
            <div class="tgme_widget_message_text js-message_reply_text">
              📱 iPhone 16 Pro Max 512Gb 🔋 89% 💵 400 000₸ Внешнее состояние 10/10
            </div>
          </a>
          <div class="tgme_widget_message_text js-message_text">❌<br/>ПРОДАНО</div>
          <time datetime="2026-12-20T12:00:00+00:00"></time>
        </div>
        """
        posts = TelegramChannelConnector().parse_posts(html, "formobilekz")
        self.assertEqual(len(posts), 1)
        p = posts[0]
        self.assertEqual(p.post_id, "4269")
        self.assertEqual(p.reply_to_post_id, "4098")
        self.assertIn("ПРОДАНО", p.text)
        self.assertNotIn("400 000", p.text)

    def test_tg06_reply_sold_deactivates_original_idempotent_and_blocks_old_reactivation(self):
        conn = _make_memory_db()
        src = _seed_fourmobile(conn)
        conn_obj = TelegramChannelConnector()

        # 1. Исходный пост 4098 публикуется 18 декабря
        post_4098 = FetchedPost(
            platform=SocialPlatform.TELEGRAM,
            channel_handle="formobilekz",
            post_id="4098",
            post_url="https://t.me/formobilekz/4098",
            text="📱\niPhone 16 Pro Max 512Gb\n🔋\n89%\nВнешнее состояние 10/10\n💵\n400 000₸",
            published_at="2026-12-18T10:00:00+00:00",
        )
        with patch.object(TelegramChannelConnector, "fetch", return_value=[post_4098]):
            r1 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(r1.active_offers, 1)

        orig = conn.execute(
            "SELECT id, price, is_active, availability FROM offers WHERE channel_id = ?",
            ("chan_fourmobile_telegram_formobilekz",),
        ).fetchone()
        self.assertEqual(orig["is_active"], 1)
        orig_id = orig["id"]

        # 2. Посты 4269 и 4270 (дубль) отвечают «❌ ПРОДАНО» на 4098;
        # пост 4277 отвечает «ПРОДАНО» на ранее не виденный 4022 (не должен создавать оффер!)
        reply_posts = [
            FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id="4269",
                post_url="https://t.me/formobilekz/4269",
                text="❌\nПРОДАНО",
                published_at="2026-12-20T12:00:00+00:00",
                reply_to_post_id="4098",
                reply_to_text="iPhone 16 Pro Max 512Gb 400 000₸",
            ),
            FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id="4270",
                post_url="https://t.me/formobilekz/4270",
                text="❌\nПРОДАНО",
                published_at="2026-12-20T12:01:00+00:00",
                reply_to_post_id="4098",
                reply_to_text="iPhone 16 Pro Max 512Gb 400 000₸",
            ),
            FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id="4277",
                post_url="https://t.me/formobilekz/4277",
                text="❌\nПРОДАНО",
                published_at="2026-12-20T13:00:00+00:00",
                reply_to_post_id="4022",
                reply_to_text="iPhone 16 Pro 256Gb 390 000₸",
            ),
        ]
        with patch.object(TelegramChannelConnector, "fetch", return_value=reply_posts):
            r2 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(r2.sold_events, 3)
            self.assertEqual(r2.active_offers, 0)

        rows = conn.execute(
            "SELECT id, is_active, availability FROM offers WHERE channel_id = ?",
            ("chan_fourmobile_telegram_formobilekz",),
        ).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], orig_id)
        self.assertEqual(rows[0]["is_active"], 0)
        self.assertEqual(rows[0]["availability"], Availability.OUT_OF_STOCK)

        # История цен сохранена и не раздута повторными уведомлениями
        hist = conn.execute(
            "SELECT price FROM offer_price_history WHERE offer_id = ?", (orig_id,)
        ).fetchall()
        self.assertEqual(len(hist), 1)
        self.assertEqual(int(hist[0]["price"]), 400000)

        # 3. Старая сводка (от 19 декабря — ДО продажи 20 декабря) со ссылкой на 4098 не реактивирует товар!
        old_summary = FetchedPost(
            platform=SocialPlatform.TELEGRAM,
            channel_handle="formobilekz",
            post_id="4150",
            post_url="https://t.me/formobilekz/4150",
            text="Б/У Устройства:\n📱\niPhone 16 Pro Max 512Gb\n🔋\n89%-400.000₸(чёрный)",
            published_at="2026-12-19T09:00:00+00:00",
            inline_post_links={2: "4098"},
        )
        with patch.object(TelegramChannelConnector, "fetch", return_value=[old_summary]):
            r3 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(r3.active_offers, 0)

        after_old = conn.execute("SELECT is_active, availability FROM offers WHERE id = ?", (orig_id,)).fetchone()
        self.assertEqual(after_old["is_active"], 0)
        self.assertEqual(after_old["availability"], Availability.OUT_OF_STOCK)

    def test_tg07_single_post_4273_and_summary_4275_share_same_offer_id(self):
        conn = _make_memory_db()
        src = _seed_fourmobile(conn)
        html = """
        <div class="tgme_widget_message" data-post="formobilekz/4273">
          <div class="tgme_widget_message_text js-message_text">
            📱<br/>iPhone 15 128Gb<br/>🔋<br/>76%<br/>💵<br/>200 000₸<br/>Внешнее состояние 10/10
          </div>
          <time datetime="2026-12-20T09:00:00+00:00"></time>
        </div>
        <div class="tgme_widget_message" data-post="formobilekz/4275">
          <div class="tgme_widget_message_text js-message_text">
            20.12.2026<br/>Б/У Устройства:<br/>📱<br/><a href="https://t.me/formobilekz/4273">iPhone 15 128Gb</a><br/>🔋<br/>76%-190.000₸(чёрный)<br/>📱<br/><a href="https://t.me/formobilekz/4259">iPhone 11 128Gb</a><br/>🔋<br/>72%-80.000₸(фиолетовый)
          </div>
          <time datetime="2026-12-20T11:00:00+00:00"></time>
        </div>
        """
        parsed = TelegramChannelConnector().parse_posts(html, "formobilekz")
        self.assertEqual(len(parsed), 2)
        self.assertIn("4273", parsed[1].inline_post_links.values())

        with patch.object(TelegramChannelConnector, "fetch", return_value=parsed):
            res = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(res.status, "OK")
            # Уникальных активных товаров ровно 2 (4273 и 4259), НЕ 3!
            self.assertEqual(res.active_offers, 2)

        rows = conn.execute(
            "SELECT id, price, url, raw_payload_json FROM offers WHERE channel_id = ? ORDER BY price DESC",
            ("chan_fourmobile_telegram_formobilekz",),
        ).fetchall()
        self.assertEqual(len(rows), 2)
        ip15 = rows[0]
        self.assertEqual(int(ip15["price"]), 190000)
        self.assertEqual(ip15["url"], "https://t.me/formobilekz/4273")
        self.assertIn("10/10", ip15["raw_payload_json"])
        self.assertIn("post:4273", ip15["raw_payload_json"])

        hist = conn.execute(
            "SELECT price FROM offer_price_history WHERE offer_id = ? ORDER BY observed_at",
            (ip15["id"],),
        ).fetchall()
        self.assertEqual([int(h["price"]) for h in hist], [200000, 190000])

    def test_tg07_ambiguous_used_summary_without_link_goes_to_moderation(self):
        conn = _make_memory_db()
        src = _seed_fourmobile(conn)
        two_posts = [
            FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id="4045",
                post_url="https://t.me/formobilekz/4045",
                text="📱\niPhone 11 128Gb\n🔋\n72%\n💵\n80 000₸",
                published_at="2026-12-19T08:00:00+00:00",
            ),
            FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id="4047",
                post_url="https://t.me/formobilekz/4047",
                text="📱\niPhone 11 128Gb\n🔋\n72%\n💵\n80 000₸",
                published_at="2026-12-19T09:00:00+00:00",
            ),
        ]
        with patch.object(TelegramChannelConnector, "fetch", return_value=two_posts):
            r1 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(r1.active_offers, 2)

        # Сводка без ссылок на конкретный пост — неоднозначный iPhone 11 128Gb не должен плодить 3-й дубль
        summary_no_links = FetchedPost(
            platform=SocialPlatform.TELEGRAM,
            channel_handle="formobilekz",
            post_id="4280",
            post_url="https://t.me/formobilekz/4280",
            text="Б/У Устройства:\n📱\niPhone 11 128Gb\n🔋\n72%-79.000₸\n📱\niPhone 12 128Gb\n🔋\n81%-115.000₸",
            published_at="2026-12-20T12:00:00+00:00",
        )
        with patch.object(TelegramChannelConnector, "fetch", return_value=[summary_no_links]):
            r2 = social_ingest.ingest_source(src, conn=conn)
            # Добавился только однозначный iPhone 12 (итого 3: 4045, 4047 и iPhone 12; дубль iPhone 11 не создан)
            self.assertEqual(r2.active_offers, 3)

    def test_tg08_admin_template_has_no_hardcoded_karaganda_default(self):
        with open("web/templates/admin.html", encoding="utf-8") as f:
            html = f.read()
        self.assertNotIn('id="tgCityInput" class="tg-input tg-input-city" type="text" value="Караганда"', html)
        self.assertNotIn('id="tgPreviewCity" class="tg-input tg-input-city" type="text" value="Караганда"', html)

    def test_tg09_storage_typo_128b_normalized_without_duplicate(self):
        text = "📱\niPhone 15 Pro 128b\n🔋\n89%\nВнешнее состояние 10/10\n💵\n345.000₸"
        items = InstagramPriceParser.parse(text, default_city="Караганда")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "iPhone 15 Pro 128GB")
        self.assertNotIn("128b", items[0].title.lower())

    def test_tg10_inline_post_links_affect_content_hash_and_reprocess_without_duplicates(self):
        from domain.social_connector import posts_to_observations
        conn = _make_memory_db()
        src = _seed_fourmobile(conn)

        post_v1 = FetchedPost(
            platform=SocialPlatform.TELEGRAM,
            channel_handle="formobilekz",
            post_id="4275",
            post_url="https://t.me/formobilekz/4275",
            text="Б/У Устройства:\n📱\niPhone 15 128Gb\n🔋\n76%-200.000₸(чёрный)",
            published_at="2026-12-20T10:00:00+00:00",
            inline_post_links={2: "4273"},
        )
        # Тот же самый текст, но изменилась ссылка на исходный пост (4273 -> 4299)
        post_v2 = FetchedPost(
            platform=SocialPlatform.TELEGRAM,
            channel_handle="formobilekz",
            post_id="4275",
            post_url="https://t.me/formobilekz/4275",
            text="Б/У Устройства:\n📱\niPhone 15 128Gb\n🔋\n76%-200.000₸(чёрный)",
            published_at="2026-12-20T10:00:00+00:00",
            inline_post_links={2: "4299"},
        )
        h1 = posts_to_observations([post_v1], src)[0].raw_metadata["content_hash"]
        h2 = posts_to_observations([post_v2], src)[0].raw_metadata["content_hash"]
        self.assertNotEqual(h1, h2)

        with patch.object(TelegramChannelConnector, "fetch", return_value=[post_v1]):
            r1 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(r1.unchanged, 0)
            self.assertEqual(r1.active_offers, 1)

        # Повторный импорт без изменений -> unchanged=1
        with patch.object(TelegramChannelConnector, "fetch", return_value=[post_v1]):
            r1_dup = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(r1_dup.unchanged, 1)

        # Импорт с изменённой ссылкой -> повторная обработка (updated=1, unchanged=0)
        with patch.object(TelegramChannelConnector, "fetch", return_value=[post_v2]):
            r2 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(r2.unchanged, 0)
            self.assertEqual(r2.updated, 1)

        # Оба экземпляра (4273 и 4299) имеют собственный instance_id и историю цен без дублей
        rows = conn.execute(
            "SELECT id, url FROM offers WHERE channel_id = ? ORDER BY url",
            ("chan_fourmobile_telegram_formobilekz",),
        ).fetchall()
        self.assertEqual([r["url"] for r in rows], ["https://t.me/formobilekz/4273", "https://t.me/formobilekz/4299"])

    def test_tg11_sequential_summaries_flag_missing_without_auto_sold_and_skip_partial_posts(self):
        import json
        from domain.search_core import offer_availability_check
        conn = _make_memory_db()
        src = _seed_fourmobile(conn)
        # Явная настройка источника для полных ежедневных сводок
        src = SocialSourceRepository(conn).set_full_summary_enabled(src.id, True)

        def _make_summary(post_id: str, published_at: str, ids: list, header: str = "Б/У Устройства:") -> FetchedPost:
            lines = ["20.12.2026", header]
            links = {}
            for idx, pid in enumerate(ids):
                lines.append("📱")
                model_line_idx = len(lines)
                lines.append("iPhone 13 128Gb")
                links[model_line_idx] = str(pid)
                lines.append("🔋")
                lines.append(f"{80 + (idx % 10)}%-180.000₸(чёрный)")
            return FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id=post_id,
                post_url=f"https://t.me/formobilekz/{post_id}",
                text="\n".join(lines),
                published_at=published_at,
                inline_post_links=links,
            )

        base_ids = ["4047", "3570", "4111", "4129", "4201", "4202", "4203", "4204", "4205", "4206", "4207", "4208"]
        reduced_ids = ["4201", "4202", "4203", "4204", "4205", "4206", "4207", "4208", "4209", "4210", "4211"]

        s4275 = _make_summary("4275", "2026-12-20T05:17:59+00:00", base_ids)
        s4279 = _make_summary("4279", "2026-12-21T06:40:49+00:00", base_ids)
        # Частичная подборка с >= 10 ссылками, но заголовком «Новое поступление iPhone» — НЕ полный прайс!
        partial_many = _make_summary(
            "4280", "2026-12-21T12:00:00+00:00", reduced_ids, header="Новое поступление iPhone:"
        )
        s4281 = _make_summary("4281", "2026-12-22T07:23:43+00:00", reduced_ids)
        s4284 = _make_summary("4284", "2026-12-23T06:55:19+00:00", reduced_ids)

        with patch.object(TelegramChannelConnector, "fetch", return_value=[s4275, s4279, partial_many]):
            social_ingest.ingest_source(src, conn=conn)

        # Частичная подборка 4280 (даже с 11 ссылками!) НЕ изменила статус 4047/3570/4111/4129
        for pid in ("4047", "3570", "4111", "4129"):
            row = conn.execute(
                "SELECT id, is_active, availability, raw_payload_json FROM offers WHERE url = ?",
                (f"https://t.me/formobilekz/{pid}",),
            ).fetchone()
            meta = json.loads(row["raw_payload_json"])
            self.assertEqual(row["is_active"], 1)
            self.assertEqual(row["availability"], Availability.IN_STOCK)
            self.assertEqual(meta.get("missing_from_summaries_count", 0), 0)
            self.assertEqual(meta.get("availability_check_status"), "confirmed")

        # После двух последовательных полных сводок без них (4281 и 4284):
        # товары НЕ переводятся в OUT_OF_STOCK, история цен сохранена, покупателю показывается «Уточнить наличие»
        with patch.object(TelegramChannelConnector, "fetch", return_value=[s4281, s4284]):
            social_ingest.ingest_source(src, conn=conn)

        saved_4047_id = None
        for pid in ("4047", "3570", "4111", "4129"):
            row = conn.execute(
                "SELECT id, is_active, availability, raw_payload_json FROM offers WHERE url = ?",
                (f"https://t.me/formobilekz/{pid}",),
            ).fetchone()
            if pid == "4047":
                saved_4047_id = row["id"]
            meta = json.loads(row["raw_payload_json"])
            self.assertEqual(row["is_active"], 1)
            self.assertEqual(row["availability"], Availability.IN_STOCK)
            self.assertEqual(meta.get("missing_from_summaries_count"), 2)
            self.assertEqual(meta.get("missing_from_summary_post_ids"), ["4281", "4284"])
            self.assertEqual(meta.get("availability_check_status"), "needs_verification")
            self.assertTrue(meta.get("needs_availability_check"))
            buyer_info = offer_availability_check(dict(row))
            self.assertTrue(buyer_info["needs_availability_check"])
            self.assertEqual(buyer_info["availability_label"], "Уточнить наличие")

        hist_before = conn.execute(
            "SELECT COUNT(*) FROM offer_price_history WHERE offer_id = ?", (saved_4047_id,)
        ).fetchone()[0]
        self.assertGreaterEqual(hist_before, 1)

        # Повторное появление 4047 в полной сводке 4286 восстанавливает подтверждённое наличие!
        s4286 = _make_summary("4286", "2026-12-24T06:55:19+00:00", ["4047"] + reduced_ids)
        with patch.object(TelegramChannelConnector, "fetch", return_value=[s4286]):
            social_ingest.ingest_source(src, conn=conn)

        row_4047_back = conn.execute(
            "SELECT id, is_active, availability, raw_payload_json FROM offers WHERE url = ?",
            ("https://t.me/formobilekz/4047",),
        ).fetchone()
        self.assertEqual(row_4047_back["id"], saved_4047_id)
        meta_back = json.loads(row_4047_back["raw_payload_json"])
        self.assertEqual(meta_back.get("availability_check_status"), "confirmed")
        self.assertEqual(meta_back.get("missing_from_summaries_count"), 0)
        self.assertFalse(meta_back.get("needs_availability_check"))
        buyer_back = offer_availability_check(dict(row_4047_back))
        self.assertFalse(buyer_back["needs_availability_check"])
        self.assertEqual(buyer_back["availability_label"], "")

        # История цен сохранена
        hist_after = conn.execute(
            "SELECT COUNT(*) FROM offer_price_history WHERE offer_id = ?", (saved_4047_id,)
        ).fetchone()[0]
        self.assertGreaterEqual(hist_after, hist_before)

    def test_tg11_disabled_source_full_summary_setting_never_flags_missing(self):
        import json
        conn = _make_memory_db()
        # По умолчанию full_summary_enabled=False
        src = _seed_fourmobile(conn)
        self.assertFalse(src.full_summary_enabled)

        def _make_summary(post_id: str, published_at: str, ids: list) -> FetchedPost:
            lines = ["20.12.2026", "Б/У Устройства:"]
            links = {}
            for idx, pid in enumerate(ids):
                lines.append("📱")
                links[len(lines)] = str(pid)
                lines.append("iPhone 13 128Gb")
                lines.append("🔋")
                lines.append(f"{80 + (idx % 10)}%-180.000₸(чёрный)")
            return FetchedPost(
                platform=SocialPlatform.TELEGRAM,
                channel_handle="formobilekz",
                post_id=post_id,
                post_url=f"https://t.me/formobilekz/{post_id}",
                text="\n".join(lines),
                published_at=published_at,
                inline_post_links=links,
            )

        base_ids = ["4047", "4201", "4202", "4203", "4204", "4205", "4206", "4207", "4208", "4209", "4210"]
        reduced_ids = ["4201", "4202", "4203", "4204", "4205", "4206", "4207", "4208", "4209", "4210", "4211"]
        with patch.object(TelegramChannelConnector, "fetch", return_value=[
            _make_summary("4275", "2026-12-20T05:00:00+00:00", base_ids),
            _make_summary("4281", "2026-12-22T07:00:00+00:00", reduced_ids),
        ]):
            social_ingest.ingest_source(src, conn=conn)

        row = conn.execute(
            "SELECT is_active, availability, raw_payload_json FROM offers WHERE url = ?",
            ("https://t.me/formobilekz/4047",),
        ).fetchone()
        meta = json.loads(row["raw_payload_json"])
        self.assertEqual(row["is_active"], 1)
        self.assertEqual(meta.get("missing_from_summaries_count", 0), 0)
        self.assertIsNone(meta.get("availability_check_status"))

    def test_tg11_showcase_and_search_serialization_availability_statuses(self):
        import json
        from domain.seller_showcase import group_seller_offers_by_product
        now_iso = datetime.now(timezone.utc).isoformat()
        raw_offers = [
            {
                "id": "off_confirmed",
                "product_id": "prod_1",
                "product_title": "iPhone 15 128GB",
                "channel_id": "chan_tg",
                "channel_name": "4mobile Telegram",
                "channel_type": "telegram",
                "price": 200000.0,
                "condition": "USED",
                "availability": "in_stock",
                "city": "Караганда",
                "url": "https://t.me/formobilekz/4273",
                "observed_at": now_iso,
                "is_active": 1,
                "raw_payload_json": json.dumps({
                    "availability_check_status": "confirmed",
                    "needs_availability_check": False,
                    "missing_from_summaries_count": 0,
                }),
            },
            {
                "id": "off_unconfirmed",
                "product_id": "prod_2",
                "product_title": "iPhone 13 128GB",
                "channel_id": "chan_tg",
                "channel_name": "4mobile Telegram",
                "channel_type": "telegram",
                "price": 180000.0,
                "condition": "USED",
                "availability": "in_stock",
                "city": "Караганда",
                "url": "https://t.me/formobilekz/4047",
                "observed_at": now_iso,
                "is_active": 1,
                "raw_payload_json": json.dumps({
                    "availability_check_status": "unconfirmed",
                    "needs_availability_check": False,
                    "missing_from_summaries_count": 1,
                }),
            },
            {
                "id": "off_needs_verif",
                "product_id": "prod_3",
                "product_title": "iPhone 14 Pro 256GB",
                "channel_id": "chan_tg",
                "channel_name": "4mobile Telegram",
                "channel_type": "telegram",
                "price": 310000.0,
                "condition": "USED",
                "availability": "in_stock",
                "city": "Караганда",
                "url": "https://t.me/formobilekz/3570",
                "observed_at": now_iso,
                "is_active": 1,
                "raw_payload_json": json.dumps({
                    "availability_check_status": "needs_verification",
                    "needs_availability_check": True,
                    "missing_from_summaries_count": 2,
                }),
            },
        ]
        grouped = group_seller_offers_by_product(raw_offers)
        by_offer_id = {ch["offer_id"]: ch for grp in grouped for ch in grp["channels"]}

        self.assertFalse(by_offer_id["off_confirmed"]["needs_availability_check"])
        self.assertEqual(by_offer_id["off_confirmed"]["availability_label"], "")
        self.assertTrue(by_offer_id["off_confirmed"]["is_purchasable"])

        self.assertTrue(by_offer_id["off_unconfirmed"]["needs_availability_check"])
        self.assertEqual(by_offer_id["off_unconfirmed"]["availability_label"], "Уточнить наличие")
        self.assertTrue(by_offer_id["off_unconfirmed"]["is_purchasable"])

        self.assertTrue(by_offer_id["off_needs_verif"]["needs_availability_check"])
        self.assertEqual(by_offer_id["off_needs_verif"]["availability_label"], "Уточнить наличие")
        self.assertTrue(by_offer_id["off_needs_verif"]["is_purchasable"])

    def test_tg13_no_mismerge_iphone16e_demo_dualsim_bundle_or_noisy_olx(self):
        conn = _make_memory_db()
        src = _seed_fourmobile(conn)
        now_iso = datetime.now(timezone.utc).isoformat()

        # Предсоздаём проблемные канонические карточки из реальной БД
        bad_cards = [
            ("prod_16_bundle", "apple:iphone 16:128gb", "Смартфон Apple iPhone 16 128Gb Teal + Наушники Apple AirPods 4 Белый + Адаптер Apple Power Adapter 20W USB-C Белый"),
            ("prod_15_demo", "apple:iphone 15:128gb", "Смартфон Apple iPhone 15 6/128GB Green (3M426ZF/A) Demo"),
            ("prod_16p_dual", "apple:iphone 16 pro:128gb", "Смартфон Apple iPhone 16 Pro Dual Sim 128Gb Black Titanium"),
            ("prod_11_olx", "apple:iphone 11:128gb", "Iphon 11 состаяние харашоый дисплей оригинал"),
        ]
        for pid, ckey, title in bad_cards:
            conn.execute(
                "INSERT INTO canonical_products (id, canonical_key, title, category, created_at, updated_at) VALUES (?, ?, ?, 'smartphones', ?, ?)",
                (pid, ckey, title, now_iso, now_iso),
            )
        conn.commit()

        posts = [
            FetchedPost(
                platform=SocialPlatform.TELEGRAM, channel_handle="formobilekz",
                post_id="4145", post_url="https://t.me/formobilekz/4145",
                text="📱\niPhone 16E 128Gb белый\n🔋\n95%\n💵\n195 000₸",
                published_at="2026-12-20T10:00:00+00:00",
            ),
            FetchedPost(
                platform=SocialPlatform.TELEGRAM, channel_handle="formobilekz",
                post_id="4273", post_url="https://t.me/formobilekz/4273",
                text="📱\niPhone 15 128Gb\n🔋\n76%\n💵\n200 000₸",
                published_at="2026-12-20T11:00:00+00:00",
            ),
            FetchedPost(
                platform=SocialPlatform.TELEGRAM, channel_handle="formobilekz",
                post_id="4027", post_url="https://t.me/formobilekz/4027",
                text="📱\niPhone 16 Pro 128Gb eSIM белый\n🔋\n92%\n💵\n345 000₸",
                published_at="2026-12-20T12:00:00+00:00",
            ),
            FetchedPost(
                platform=SocialPlatform.TELEGRAM, channel_handle="formobilekz",
                post_id="4047", post_url="https://t.me/formobilekz/4047",
                text="📱\niPhone 11 128Gb белый\n🔋\n72%\n💵\n80 000₸",
                published_at="2026-12-20T13:00:00+00:00",
            ),
        ]
        with patch.object(TelegramChannelConnector, "fetch", return_value=posts):
            res = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(res.active_offers, 4)

        by_url = {}
        for r in conn.execute(
            """
            SELECT o.url, o.product_id, cp.title AS cp_title, cp.canonical_key
            FROM offers o JOIN canonical_products cp ON cp.id = o.product_id
            WHERE o.channel_id = 'chan_fourmobile_telegram_formobilekz'
            """
        ).fetchall():
            by_url[r["url"]] = dict(r)

        # 4145 (16e) не склеен с бандлом iPhone 16 + AirPods
        self.assertNotEqual(by_url["https://t.me/formobilekz/4145"]["product_id"], "prod_16_bundle")
        self.assertIn("16e", by_url["https://t.me/formobilekz/4145"]["canonical_key"])
        self.assertNotIn("AirPods", by_url["https://t.me/formobilekz/4145"]["cp_title"])

        # 4273 (iPhone 15) не склеен с Demo
        self.assertNotEqual(by_url["https://t.me/formobilekz/4273"]["product_id"], "prod_15_demo")
        self.assertNotIn("Demo", by_url["https://t.me/formobilekz/4273"]["cp_title"])

        # 4027 (eSIM) не склеен с Dual Sim
        self.assertNotEqual(by_url["https://t.me/formobilekz/4027"]["product_id"], "prod_16p_dual")
        self.assertNotIn("Dual Sim", by_url["https://t.me/formobilekz/4027"]["cp_title"])

        # 4047 (iPhone 11) не склеен с мусорной OLX-карточкой
        self.assertNotEqual(by_url["https://t.me/formobilekz/4047"]["product_id"], "prod_11_olx")
        self.assertNotIn("харашоый", by_url["https://t.me/formobilekz/4047"]["cp_title"])

    def test_tg14_product_detail_and_single_offer_context_expose_availability_check(self):
        import json
        from domain.search_core import SearchCore
        from repositories.search_repo import SearchRepository
        import offer_details

        conn = _make_memory_db()
        _seed_fourmobile(conn)
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO canonical_products (id, canonical_key, title, category, created_at, updated_at) VALUES ('prod_11_clean', 'apple:iphone 11:128gb|clean', 'iPhone 11 128GB', 'smartphones', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO offers (
                id, product_id, seller_id, channel_id, external_sku, url,
                price, currency, city, condition, availability, is_active,
                observed_at, created_at, updated_at, raw_payload_json
            ) VALUES (
                'off_soc_4047_test', 'prod_11_clean', 'seller_fourmobile', 'chan_fourmobile_telegram_formobilekz',
                'SOC-TEST-4047', 'https://t.me/formobilekz/4047',
                80000, 'KZT', 'Караганда', 'USED', 'in_stock', 1, ?, ?, ?, ?
            )
            """,
            (
                now_iso, now_iso, now_iso,
                json.dumps({
                    "availability_check_status": "needs_verification",
                    "needs_availability_check": True,
                    "missing_from_summaries_count": 2,
                }),
            ),
        )
        conn.commit()

        # 1. Карточка товара (/api/v2/products/{product_id})
        prod_data = SearchCore(SearchRepository(conn)).get_canonical_product("prod_11_clean")
        self.assertIsNotNone(prod_data)
        self.assertEqual(len(prod_data["offers"]), 1)
        self.assertTrue(prod_data["offers"][0]["needs_availability_check"])
        self.assertEqual(prod_data["offers"][0]["availability_label"], "Уточнить наличие")

        # 2. Страница отдельного предложения (/api/v2/offers/{offer_id})
        offer_ctx = offer_details.context(conn, "off_soc_4047_test")
        self.assertIsNotNone(offer_ctx)
        self.assertTrue(offer_ctx["selected_offer"]["needs_availability_check"])
        self.assertEqual(offer_ctx["selected_offer"]["availability_label"], "Уточнить наличие")

    def test_tg15_iphone_16_and_16e_never_mix_in_keys_tiers_or_same_variant_ids(self):
        from model_matching import _family_key, extract_canonical_key
        from domain.product_options import model_tier, same_variant_ids

        k16 = extract_canonical_key("Смартфон Apple iPhone 16 128GB Black")
        k16e = extract_canonical_key("Смартфон Apple iPhone 16e 128GB White (MD1R4)")
        self.assertEqual(k16, "apple:iphone 16:128gb")
        self.assertEqual(k16e, "apple:iphone 16e:128gb")
        self.assertNotEqual(_family_key("iPhone 16 128GB"), _family_key("iPhone 16e 128GB"))

        self.assertEqual(model_tier("Apple iPhone 16 128GB"), frozenset())
        self.assertEqual(model_tier("Apple iPhone 16e 128GB"), frozenset({"e"}))
        siblings = [
            {"id": "p16", "title": "Смартфон Apple iPhone 16 128GB Black"},
            {"id": "p16e", "title": "Смартфон Apple iPhone 16e 128GB White"},
        ]
        self.assertEqual(same_variant_ids("Смартфоны", "Смартфон Apple iPhone 16 128GB Black", siblings), ["p16"])
        self.assertEqual(same_variant_ids("Смартфоны", "Смартфон Apple iPhone 16e 128GB White", siblings), ["p16e"])

    def test_tg16_rebind_offer_product_moves_price_history_and_keeps_offer_id(self):
        from repositories.offer_repo import OfferRepository
        conn = _make_memory_db()
        _seed_fourmobile(conn)
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO canonical_products (id, canonical_key, title, category, created_at, updated_at) VALUES ('p_old', 'apple:iphone 16:128gb', 'Apple iPhone 16 128GB', 'Смартфоны', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO canonical_products (id, canonical_key, title, category, created_at, updated_at) VALUES ('p_new', 'apple:iphone 16e:128gb', 'Apple iPhone 16e 128GB', 'Смартфоны', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO offers (
                id, product_id, seller_id, channel_id, external_sku, url,
                price, currency, city, condition, availability, is_active, observed_at, created_at, updated_at
            ) VALUES (
                'off_16e_1', 'p_old', 'seller_fourmobile', 'chan_fourmobile_telegram_formobilekz',
                'SOC-16E-1', 'https://t.me/formobilekz/4145',
                195000, 'KZT', 'Караганда', 'USED', 'in_stock', 1, ?, ?, ?
            )
            """,
            (now_iso, now_iso, now_iso),
        )
        repo = OfferRepository(conn)
        repo.add_price_observation("off_16e_1", 195000.0, None, now_iso)
        conn.commit()

        moved = repo.rebind_offer_product("off_16e_1", "p_new")
        conn.commit()
        self.assertEqual(moved, 1)

        off_row = conn.execute("SELECT id, product_id, external_sku FROM offers WHERE id = 'off_16e_1'").fetchone()
        self.assertEqual(off_row["product_id"], "p_new")
        self.assertEqual(off_row["external_sku"], "SOC-16E-1")

        old_hist = conn.execute("SELECT COUNT(*) FROM offer_price_history WHERE product_id = 'p_old'").fetchone()[0]
        new_hist = conn.execute("SELECT COUNT(*) FROM offer_price_history WHERE product_id = 'p_new' AND offer_id = 'off_16e_1'").fetchone()[0]
        self.assertEqual(old_hist, 0)
        self.assertEqual(new_hist, 1)

    def test_tg17_and_tg18_classifier_fills_metadata_and_normalizes_title_colors(self):
        conn = _make_memory_db()
        src = _seed_fourmobile(conn)
        post = FetchedPost(
            platform=SocialPlatform.TELEGRAM,
            channel_handle="formobilekz",
            post_id="4145",
            post_url="https://t.me/formobilekz/4145",
            text="📱\niPhone 16E 128Gb зелённый\n🔋\n95%\n💵\n195 000₸",
            published_at="2026-12-20T10:00:00+00:00",
        )
        with patch.object(TelegramChannelConnector, "fetch", return_value=[post]):
            res = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(res.active_offers, 1)

        cp = conn.execute(
            """
            SELECT cp.title, cp.brand, cp.model, cp.category
            FROM offers o JOIN canonical_products cp ON cp.id = o.product_id
            WHERE o.url = 'https://t.me/formobilekz/4145'
            """
        ).fetchone()
        self.assertEqual(cp["brand"], "Apple")
        self.assertEqual(cp["category"], "Смартфоны")
        self.assertIsNotNone(cp["model"])
        self.assertIn("16e", cp["title"])
        self.assertIn("128GB", cp["title"])
        self.assertNotIn("зелённый", cp["title"])

    def test_tg12_service_emojis_stripped_from_normalized_titles(self):
        cases = [
            "iPhone 15 Pro 128GB 💵 345 000 ₸",
            "📱 iPhone 15 Pro 128b 💵\n🔋\n89%\n💵\n345.000₸",
        ]
        for text in cases:
            items = InstagramPriceParser.parse(text, default_city="Караганда")
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].title, "iPhone 15 Pro 128GB")
            self.assertNotIn("💵", items[0].title)

    def test_tg21_used_instance_isolation_telegram_olx_telegram(self):
        """TG-21: Telegram → импорт OLX той же модели → повторный сбор Telegram; данные экземпляров независимы."""
        from domain.adapter import prepare_legacy_offer_v2, write_legacy_offers_v2
        from domain.search_core import SearchCore
        from domain.seller_showcase import group_seller_offers_by_product
        from repositories.search_repo import SearchRepository
        import offer_details

        conn = _make_memory_db()
        src = _seed_fourmobile(conn)
        now_iso = datetime.now(timezone.utc).isoformat()

        # 1. Первичный сбор Telegram (пост 4145: 4mobile, Караганда, 94%, 195 000 ₸, без фото)
        tg_post = FetchedPost(
            platform=SocialPlatform.TELEGRAM,
            channel_handle="formobilekz",
            post_id="4145",
            post_url="https://t.me/formobilekz/4145",
            text="📱\niPhone 16E 128Gb белый\n🔋\n94%\nСостояние 10/10\n💵\n195 000₸",
            published_at="2026-12-23T06:55:19+00:00",
        )
        with patch.object(TelegramChannelConnector, "fetch", return_value=[tg_post]):
            res1 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(res1.active_offers, 1)

        tg_row_before = conn.execute(
            "SELECT id, product_id, external_sku, price, city, image_url, raw_payload_json FROM offers WHERE url = 'https://t.me/formobilekz/4145'"
        ).fetchone()
        self.assertIsNotNone(tg_row_before)
        tg_offer_id = tg_row_before["id"]
        tg_sku = tg_row_before["external_sku"]
        prod_id = tg_row_before["product_id"]

        # 2. Импорт OLX объявления той же модели с чужим заголовком (92%, Алматы) и фото olxcdn.com
        olx_item = prepare_legacy_offer_v2(
            {
                "id": "olx_404361556@almaty",
                "shop": "OLX.kz",
                "title": "Apple EAC iPhone 16e 128 гб 92% Айфон 16Е 128 GB 92% Iphone 16e Алматы",
                "category": "Смартфоны",
                "url": "https://www.olx.kz/d/obyavlenie/apple-eac-iphone-16e-128-gb-92-almaty-IDrmEUA.html",
                "image_url": "https://frankfurt.apollo.olxcdn.com:443/v1/files/05f45r0oa8a52-KZ/image;s=600x450",
                "price": 170000.0,
                "condition": "USED",
                "city": "Алматы",
            },
        )
        self.assertEqual(olx_item["product_id"], prod_id)
        write_legacy_offers_v2(conn, [olx_item], now_iso)
        conn.commit()

        # Каноническая карточка не загрязнена заголовком и фото OLX
        cp = conn.execute(
            "SELECT title, image_url, title_offer_id FROM canonical_products WHERE id = ?",
            (prod_id,),
        ).fetchone()
        self.assertNotIn("92%", cp["title"])
        self.assertNotIn("Алматы", cp["title"])
        self.assertNotIn("olxcdn.com", (cp["image_url"] or "").lower())
        self.assertFalse((cp["title_offer_id"] or "").startswith("off_olx_"))

        # При этом сам OLX-оффер сохранил своё фото и цену
        olx_off = conn.execute(
            "SELECT id, price, city, image_url FROM offers WHERE id = 'off_olx_404361556@almaty'"
        ).fetchone()
        self.assertIsNotNone(olx_off)
        self.assertIn("olxcdn.com", olx_off["image_url"])
        self.assertEqual(olx_off["city"], "Алматы")

        # 3. Добавим розничный NEW оффер с чистым каталожным фото — он может задать фото канонической карточке,
        # но Б/У Telegram-оффер всё равно НЕ должен подставлять чужое фото!
        retail_item = prepare_legacy_offer_v2(
            {
                "id": "forte_16e_white@astana",
                "shop": "ForteMarket",
                "title": "Смартфон Apple iPhone 16e 128GB White",
                "category": "Смартфоны",
                "url": "https://market.forte.kz/items/iphone-16e-128gb-white",
                "image_url": "https://object.pscloud.io/darbiz/catalogs/153/clean-16e.webp",
                "price": 398000.0,
                "condition": "NEW",
                "city": "Астана",
            },
        )
        write_legacy_offers_v2(conn, [retail_item], now_iso)
        conn.commit()

        # 4. Повторный сбор Telegram
        with patch.object(TelegramChannelConnector, "fetch", return_value=[tg_post]):
            res2 = social_ingest.ingest_source(src, conn=conn)
            self.assertEqual(res2.active_offers, 1)

        tg_row_after = conn.execute(
            "SELECT id, product_id, external_sku, price, city, image_url, raw_payload_json FROM offers WHERE url = 'https://t.me/formobilekz/4145'"
        ).fetchone()
        self.assertEqual(tg_row_after["id"], tg_offer_id)
        self.assertEqual(tg_row_after["external_sku"], tg_sku)
        self.assertEqual(tg_row_after["price"], 195000.0)
        self.assertEqual(tg_row_after["city"], "Караганда")
        self.assertIsNone(tg_row_after["image_url"])

        # 5. Проверяем слои чтения: SearchCore, offer_details, seller_showcase
        prod_data = SearchCore(SearchRepository(conn)).get_canonical_product(prod_id)
        offers_by_id = {o["id"]: o for o in prod_data["offers"]}
        self.assertIsNone(offers_by_id[tg_offer_id]["image_url"])
        self.assertIn("olxcdn.com", offers_by_id["off_olx_404361556@almaty"]["image_url"])
        self.assertIn("pscloud.io", offers_by_id["off_forte_16e_white@astana"]["image_url"])

        ctx = offer_details.context(conn, tg_offer_id)
        self.assertIsNotNone(ctx)
        self.assertNotIn("92%", ctx["product"]["title"])
        self.assertNotIn("Алматы", ctx["product"]["title"])
        self.assertEqual(ctx["product"]["image_url"], "")
        self.assertIsNone(ctx["selected_offer"]["image_url"])
        self.assertEqual(ctx["product"]["attributes"].get("АКБ"), "94%")

        grouped = group_seller_offers_by_product(
            [
                {
                    "id": tg_offer_id,
                    "product_id": prod_id,
                    "product_title": "Apple iPhone 16e 128GB",
                    "product_image_url": "https://object.pscloud.io/darbiz/catalogs/153/clean-16e.webp",
                    "image_url": None,
                    "channel_id": "chan_fourmobile_telegram_formobilekz",
                    "channel_name": "4mobile (telegram)",
                    "channel_type": "telegram",
                    "price": 195000.0,
                    "condition": "USED",
                    "availability": "in_stock",
                    "city": "Караганда",
                    "url": "https://t.me/formobilekz/4145",
                    "observed_at": now_iso,
                    "is_active": 1,
                }
            ]
        )
        self.assertEqual(len(grouped), 1)
        self.assertIsNone(grouped[0]["image_url"])


if __name__ == "__main__":
    unittest.main()
