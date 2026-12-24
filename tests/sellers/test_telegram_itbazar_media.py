from __future__ import annotations
from tests import test_support  # noqa: F401 isolates DATA_DIR; must precede project imports
"""Интеграционные и модульные тесты TG-22–TG-28: IT Барахолка KZ и универсальные фото Telegram."""

import io
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import offer_details
import social_ingest
from domain.models import Availability, Channel, ChannelType, Condition, Seller
from domain.search_core import SearchCore
from domain.seller_showcase import group_seller_offers_by_product
from domain.social_connector import (
    ConnectorRateLimited,
    ConnectorUnavailable,
    FetchedPost,
    SocialPlatform,
    TelegramChannelConnector,
)
from domain.social_media import (
    MediaError,
    MediaReport,
    TelegramMediaStore,
    check_telegram_media_url,
)
from domain.telegram_classifieds_parser import TelegramClassifiedsParser
from repositories.channel_repo import ChannelRepository
from repositories.schema_v2 import DDL_V2
from repositories.search_repo import SearchRepository
from repositories.seller_repo import SellerRepository
from repositories.social_source_repo import SocialSourceRepository


def _make_jpeg_bytes(color=(30, 120, 210), size=(320, 240)) -> bytes:
    from PIL import Image
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def _make_memory_db() -> sqlite3.Connection:
    from repositories.schema_v2 import init_schema_v2
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_schema_v2(conn)
    return conn


def _seed_itbazar(conn: sqlite3.Connection):
    SellerRepository(conn).save_or_update(
        Seller(
            id="seller_itbazar_kz",
            slug="itbazar-kz",
            name="IT Барахолка KZ",
            domain="t.me/itbazarkzchannel",
            is_active=True,
            metadata={"type": "classifieds_aggregator"},
        )
    )
    ChannelRepository(conn).save_or_update(
        Channel(
            id="chan_itbazar_telegram",
            seller_id="seller_itbazar_kz",
            channel_type=ChannelType.TELEGRAM,
            name="IT Барахолка KZ (Telegram)",
            external_store_id="itbazarkzchannel",
            base_url="https://t.me/itbazarkzchannel",
            is_active=True,
        )
    )
    return SocialSourceRepository(conn).add_source(
        platform=SocialPlatform.TELEGRAM,
        handle="itbazarkzchannel",
        url="https://t.me/s/itbazarkzchannel",
        seller_id="seller_itbazar_kz",
        channel_id="chan_itbazar_telegram",
        enabled=True,
        source_mode="classifieds",
        per_post_city=True,
        max_pages=3,
    )


class TestTG22ConnectorAndPagination(unittest.TestCase):
    def test_pagination_dedup_and_error_handling(self):
        page1 = """
        <html><head><link rel="prev" href="/s/itbazarkzchannel?before=42850"></head><body>
        <div class="tgme_widget_message" data-post="itbazarkzchannel/42851">
          <div class="tgme_widget_message_text js-message_text">#продам, #Алматы<br>Роутер Tenda RX1 Pro<br>Цена:8000 тенге<br>Размещено 2026/12/24<br>Пользователем Test @user, id: 123456<br>Перейтик сообщению: t.me/itbazarkz/265762</div>
          <a class="tgme_widget_message_photo_wrap" style="background-image:url('https://cdn4.telesco.pe/file/photo1.jpg')"></a>
          <div class="tgme_widget_message_link_preview"><a class="tgme_widget_message_photo_wrap" style="background-image:url('https://cdn4.telesco.pe/file/preview_ignore.jpg')"></a></div>
          <time datetime="2026-12-24T05:00:00+00:00"></time>
        </div>
        </body></html>
        """
        page2 = """
        <html><body>
        <div class="tgme_widget_message" data-post="itbazarkzchannel/42851">
          <div class="tgme_widget_message_text js-message_text">Duplicate across pages</div>
        </div>
        <div class="tgme_widget_message" data-post="itbazarkzchannel/42849">
          <div class="tgme_widget_message_text js-message_text">#продам, #Астана<br>SSD Apacer AS350X 512GB<br>Цена:40.000тг</div>
          <div class="tgme_widget_message_grouped_wrap">
            <a class="tgme_widget_message_photo_wrap" style="background-image:url('https://cdn4.telesco.pe/file/alb1.jpg')"></a>
            <a class="tgme_widget_message_photo_wrap" style="background-image:url('https://cdn4.telesco.pe/file/alb2.jpg')"></a>
          </div>
          <time datetime="2026-12-24T04:00:00+00:00"></time>
        </div>
        </body></html>
        """

        class _Resp:
            def __init__(self, status_code, text, headers=None):
                self.status_code = status_code
                self.text = text
                self.headers = headers or {}

        calls = []
        def fake_get(url, **kwargs):
            calls.append(url)
            return _Resp(200, page2 if "before=42850" in url else page1)

        conn = TelegramChannelConnector(http_get=fake_get)
        posts = conn.fetch("itbazarkzchannel", max_pages=3, page_delay=0)
        self.assertEqual(len(calls), 2)
        self.assertEqual([p.post_id for p in posts], ["42851", "42849"])
        # Link preview photo excluded, album photos preserved
        self.assertEqual(posts[0].media_urls, ["https://cdn4.telesco.pe/file/photo1.jpg"])
        self.assertEqual(posts[0].original_url, "https://t.me/itbazarkz/265762")
        self.assertEqual(posts[0].original_post_id, "265762")
        self.assertNotIn("123456", posts[0].body_text)
        self.assertEqual(len(posts[1].media_urls), 2)

        # 429 and 403 are explicit errors, never empty catalog
        with self.assertRaises(ConnectorRateLimited):
            TelegramChannelConnector(http_get=lambda u, **kw: _Resp(429, "", {"Retry-After": "30"})).fetch("itbazarkzchannel")
        with self.assertRaises(ConnectorUnavailable):
            TelegramChannelConnector(http_get=lambda u, **kw: _Resp(403, "")).fetch("itbazarkzchannel")


class TestTG23To25ClassifiedsParser(unittest.TestCase):
    def test_control_posts_parsing_and_filtering(self):
        # 265762: Tenda RX1 Pro, Алматы, 8 000
        r = TelegramClassifiedsParser.parse(
            "#продам\n,\n#Алматы\nwifi 6 роутер tenda rx1 pro\nWiFi 6 роутер Tenda RX1 Pro. Еще на гарантии, покупался в ДНС.\nЦена:8000 тенге\nРазмещено 2026/12/23\nв теме Сетевое\nПользователем User @u, id: 398501903\nПерейтик сообщению:\nt.me/itbazarkz/265762",
            post_id="42838", channel_handle="itbazarkzchannel",
        )
        self.assertEqual(len(r.items), 1)
        self.assertEqual(r.items[0].price, 8000.0)
        self.assertEqual(r.items[0].city, "Алматы")
        self.assertEqual(r.original_url, "https://t.me/itbazarkz/265762")
        self.assertNotIn("398501903", r.items[0].title)

        # 265770: Игровой комплект ПК, Астана, 370к, is_bundle=True
        r = TelegramClassifiedsParser.parse(
            "#продам, #Астана\nИгровой комплект ПК KompTrust\nIntel Core i5-10400F / NVIDIA GeForce GTX 1660 Super 6 Гб / 32 Гб / SSD 512 Гб\nЦена:370к\nПерейтик сообщению: t.me/itbazarkz/265770"
        )
        self.assertEqual(len(r.items), 1)
        self.assertEqual(r.items[0].price, 370000.0)
        self.assertEqual(r.items[0].city, "Астана")
        self.assertTrue(r.items[0].is_bundle)

        # 265778: Apacer AS350X 512GB, Астана, 40.000тг
        r = TelegramClassifiedsParser.parse(
            "#продам, #Астана\nТвердотельный накопитель (SSD) Apacer AS350X 512GB\nГарантия 12 месяцев.\nЦена:40.000тг"
        )
        self.assertEqual(len(r.items), 1)
        self.assertEqual(r.items[0].price, 40000.0)
        self.assertEqual(r.items[0].city, "Астана")

        # 265815: Legrand 601237 (18000) & 601238 (28000)
        r = TelegramClassifiedsParser.parse(
            "#продам, #Алматы\nнавесные пластиковые распределительные щиты Legrand Nedbox\n"
            "Партия новых щитов. Не устанавливались. "
            "Модель 601237 (24+2 модуля) - 6 шт. в наличии по 18000 тг за штуку. "
            "Модель 601238 (36+3 модуля) - 2 шт. в наличии по 28000 тг за штуку.\n"
            "Цена:18000тг - 28000тг за штуку"
        )
        self.assertEqual(len(r.items), 2)
        self.assertEqual([it.price for it in r.items], [18000.0, 28000.0])
        self.assertEqual(r.items[0].condition, Condition.NEW)

        # 265818: Кабель 25000тг/бухта, Астана
        r = TelegramClassifiedsParser.parse(
            "#продам, #Астана\nКпснг-frhf 1х2x0.5\n200м в бухте.\nЦена:25000тг/бухта"
        )
        self.assertEqual(len(r.items), 1)
        self.assertEqual(r.items[0].price, 25000.0)
        self.assertEqual(r.items[0].unit, "бухта")

        # 265823: Bambu Lab P1S, Алматы, 260 000, Б/У, 3 шт.
        r = TelegramClassifiedsParser.parse(
            "#продам, #Алматы\n3D-принтер Bambu Lab P1S\n3D-принтеры Bambu Lab P1S, б/у — 3 шт. Наработка 840 часов.\nЦена:260 000 ₸ за 1 шт."
        )
        self.assertEqual(len(r.items), 1)
        self.assertEqual(r.items[0].price, 260000.0)
        self.assertEqual(r.items[0].condition, Condition.USED)
        self.assertEqual(r.items[0].quantity, 3)

        # 265828: Lenovo Idea Tab, Алматы, 80.000 тг., новый
        r = TelegramClassifiedsParser.parse(
            "#продам, #Алматы\nпланшет Lenovo Idea Tab TB336FU\nАбсолютно новый, в заводской упаковке.\nЦена:80.000 тг."
        )
        self.assertEqual(len(r.items), 1)
        self.assertEqual(r.items[0].price, 80000.0)
        self.assertEqual(r.items[0].condition, Condition.NEW)

        # 265810: Клавиатура 24000, Мышка 8000, Шымкент
        r = TelegramClassifiedsParser.parse(
            "#продам, #Шымкент\nклавиатура, мышка\nПродаются клавиатура за 24000 тг и мышка за 8000 тг.\nЦена:Клавиатура 24000 тг, Мышка 8000 тг"
        )
        self.assertEqual(len(r.items), 2)
        self.assertEqual([(it.title, it.price, it.city) for it in r.items], [("Клавиатура", 24000.0, "Шымкент"), ("Мышка", 8000.0, "Шымкент")])

        # Отклонения: #куплю, подписка #Казахстан, диапазон без привязки к моделям
        r_buy = TelegramClassifiedsParser.parse("#куплю, #Алматы\n32 канальный ip регистратор\nЦена:ниже рынка")
        self.assertEqual(len(r_buy.items), 0)
        self.assertEqual(r_buy.rejection.reason, "buy_request")

        r_sub = TelegramClassifiedsParser.parse(
            "#продам, #Казахстан\nПодписка Google Gemini Pro в семью\nЦена:2500 тенге в месяц, 25к в год\nв теме Подписки на сервисы"
        )
        self.assertEqual(len(r_sub.items), 0)
        self.assertEqual(r_sub.rejection.reason, "service_or_subscription")

        r_rng = TelegramClassifiedsParser.parse("#продам, #Алматы\nКоммутаторы разные\nЦена:18000 - 28000 тг")
        self.assertEqual(len(r_rng.items), 0)
        self.assertEqual(r_rng.rejection.reason, "ambiguous_price_range")


class TestTG26AndTG27IdentityAndMedia(unittest.TestCase):
    def test_ssrf_allowlist_dedup_budget_and_orphan_cleanup(self):
        # Allowed Telegram CDN
        check_telegram_media_url("https://cdn4.telesco.pe/file/abc.jpg")
        # Blocked hosts/schemes/private IPs
        for bad in (
            "http://cdn4.telesco.pe/file/a.jpg",
            "https://127.0.0.1/a.jpg",
            "https://169.254.169.254/latest/meta-data",
            "https://evil.example.com/photo.jpg",
        ):
            with self.assertRaises(MediaError):
                check_telegram_media_url(bad)

        with tempfile.TemporaryDirectory() as tmpdir:
            store = TelegramMediaStore(root_dir=tmpdir, budget_bytes=2 * 1024 * 1024)
            jpg1 = _make_jpeg_bytes((10, 80, 180))
            report = MediaReport()
            cached = store.cache_urls_sync(
                ["https://cdn4.telesco.pe/file/1.jpg", "https://cdn4.telesco.pe/file/1_dup.jpg"],
                media_report=report,
                fetcher=lambda u: jpg1,
            )
            self.assertEqual(len(cached), 1)
            self.assertEqual(report.fetched, 2)
            self.assertEqual(store.cache_stats()["unique_hashes"], 1)

            # Safe file resolution & path traversal blocked
            fname = cached[0]["url"].rsplit("/", 1)[-1]
            self.assertIsNotNone(store.resolve_local_file(fname))
            self.assertIsNone(store.resolve_local_file("../secret.txt"))
            self.assertIsNone(store.resolve_local_file("notahash.jpg"))

            # Non-image / SVG rejected
            with self.assertRaises(MediaError):
                store.store_bytes(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>")

            # Orphan cleanup removes unreferenced files
            conn = _make_memory_db()
            removed = store.cleanup_orphans(conn)
            self.assertGreaterEqual(removed, 2)
            self.assertEqual(store.cache_stats()["files"], 0)

    def test_idempotency_price_edit_album_gallery_and_isolation(self):
        conn = _make_memory_db()
        src = _seed_itbazar(conn)
        jpg1 = _make_jpeg_bytes((40, 140, 200))
        jpg2 = _make_jpeg_bytes((200, 90, 50))
        media_map = {
            "https://cdn4.telesco.pe/file/p1.jpg": jpg1,
            "https://cdn4.telesco.pe/file/p2.jpg": jpg2,
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            store = TelegramMediaStore(root_dir=tmpdir)
            posts_run1 = [
                FetchedPost(
                    platform=SocialPlatform.TELEGRAM,
                    channel_handle="itbazarkzchannel",
                    post_id="42859",
                    post_url="https://t.me/itbazarkzchannel/42859",
                    original_url="https://t.me/itbazarkz/265828",
                    original_namespace="itbazarkz",
                    original_post_id="265828",
                    text="#продам, #Алматы\nпланшет Lenovo Idea Tab TB336FU\nАбсолютно новый, в заводской упаковке.\nЦена:80.000 тг.\nПерейтик сообщению: t.me/itbazarkz/265828",
                    media_urls=["https://cdn4.telesco.pe/file/p1.jpg", "https://cdn4.telesco.pe/file/p2.jpg"],
                    published_at="2026-12-24T06:00:00+00:00",
                ),
                # Второе объявление другого человека той же модели по той же цене — НЕ должно склеиться в 1 offer
                FetchedPost(
                    platform=SocialPlatform.TELEGRAM,
                    channel_handle="itbazarkzchannel",
                    post_id="42860",
                    post_url="https://t.me/itbazarkzchannel/42860",
                    original_url="https://t.me/itbazarkz/265900",
                    original_namespace="itbazarkz",
                    original_post_id="265900",
                    text="#продам, #Астана\nпланшет Lenovo Idea Tab TB336FU\nАбсолютно новый.\nЦена:80.000 тг.\nПерейтик сообщению: t.me/itbazarkz/265900",
                    media_urls=[],
                    published_at="2026-12-24T06:10:00+00:00",
                ),
            ]
            with patch.object(TelegramChannelConnector, "fetch", return_value=posts_run1):
                r1 = social_ingest.ingest_source(src, conn=conn, media_store=store, media_fetcher=lambda u: media_map[u])
                self.assertEqual(r1.active_offers, 2)
                self.assertEqual(r1.media_fetched, 2)

            offers = conn.execute("SELECT id, product_id, external_sku, city, price, url, image_url FROM offers ORDER BY city").fetchall()
            self.assertEqual(len(offers), 2)
            almaty_off = next(o for o in offers if o["city"] == "Алматы")
            astana_off = next(o for o in offers if o["city"] == "Астана")
            self.assertEqual(almaty_off["url"], "https://t.me/itbazarkz/265828")
            self.assertTrue((almaty_off["image_url"] or "").startswith("/api/media/telegram/"))
            # У Астаны нет своего фото -> строго None, НЕ заимствовано у Алматы!
            self.assertIsNone(astana_off["image_url"])

            # Каноническая карточка не получила частное фото
            cp = conn.execute("SELECT image_url FROM canonical_products WHERE id = ?", (almaty_off["product_id"],)).fetchone()
            self.assertFalse(cp["image_url"])

            # /offer/<id> отдаёт весь альбом из 2 фото для Алматы и пусто для Астаны
            ctx_alm = offer_details.context(conn, almaty_off["id"])
            ctx_ast = offer_details.context(conn, astana_off["id"])
            self.assertEqual(len(ctx_alm["selected_offer"].get("gallery_images") or []), 2)
            self.assertTrue(ctx_alm["selected_offer"]["is_private_seller"])
            self.assertIsNone(ctx_ast["selected_offer"]["image_url"])

            # Прогон 2 (идемпотентность): без новых офферов, без новой истории, без дублей медиа
            hist_before = conn.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0]
            with patch.object(TelegramChannelConnector, "fetch", return_value=posts_run1):
                r2 = social_ingest.ingest_source(src, conn=conn, media_store=store, media_fetcher=lambda u: media_map[u])
                self.assertEqual(r2.unchanged, 2)
                self.assertEqual(r2.offers, 0)
            hist_after = conn.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0]
            self.assertEqual(hist_after, hist_before)

            # Прогон 3 (правка цены с 80 000 до 75 000): тот же offer.id, external_sku, +1 точка истории
            edited = [
                FetchedPost(
                    platform=SocialPlatform.TELEGRAM,
                    channel_handle="itbazarkzchannel",
                    post_id="42859",
                    post_url="https://t.me/itbazarkzchannel/42859",
                    original_url="https://t.me/itbazarkz/265828",
                    original_namespace="itbazarkz",
                    original_post_id="265828",
                    text="#продам, #Алматы\nпланшет Lenovo Idea Tab TB336FU\nАбсолютно новый, в заводской упаковке.\nЦена:75.000 тг.\nПерейтик сообщению: t.me/itbazarkz/265828",
                    media_urls=["https://cdn4.telesco.pe/file/p1.jpg", "https://cdn4.telesco.pe/file/p2.jpg"],
                    published_at="2026-12-24T06:00:00+00:00",
                )
            ]
            with patch.object(TelegramChannelConnector, "fetch", return_value=edited):
                r3 = social_ingest.ingest_source(src, conn=conn, media_store=store, media_fetcher=lambda u: media_map[u])
                self.assertEqual(r3.updated, 1)
            almaty_after = conn.execute("SELECT id, external_sku, price FROM offers WHERE id = ?", (almaty_off["id"],)).fetchone()
            self.assertEqual(almaty_after["external_sku"], almaty_off["external_sku"])
            self.assertEqual(almaty_after["price"], 75000.0)
            hist_alm = conn.execute("SELECT COUNT(*) FROM offer_price_history WHERE offer_id = ?", (almaty_off["id"],)).fetchone()[0]
            self.assertEqual(hist_alm, 2)


if __name__ == "__main__":
    unittest.main()
