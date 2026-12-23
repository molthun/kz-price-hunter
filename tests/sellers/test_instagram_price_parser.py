"""Изолированные юнит-тесты универсального парсера прайсов Instagram (IG-02, v6.99.0)."""

import unittest

from domain.instagram_price_parser import (
    InstagramPriceParser,
    compute_post_content_hash,
    parse_with_ai_fallback,
)
from domain.models import Condition


class TestInstagramPriceParser(unittest.TestCase):
    def test_multiline_price_list_with_header_inheritance_and_sim_separation(self):
        caption = """
🔥 iPhone 16 Pro Max (новые, запечатанные)
256GB Desert / Black / White (eSIM) — 645 000 тг
256GB Natural (SIM+eSIM) — 660 000 ₸
512GB все цвета — 755 000
1TB Black (LL/A) — 890к

📱 Samsung Galaxy S25 Ultra
12/256GB Titanium Black — 570.000 тг
12/512GB (2 SIM) — 635 000 тг

📍 Астана, ул. Бараева 8/1
📞 +7 777 777 87 82
💳 Kaspi Red / Рассрочка 0-0-24
#iphoneastana #mobilnik_astana
"""
        items = InstagramPriceParser.parse(caption, default_city="Алматы")
        self.assertEqual(len(items), 6)

        # 1. Наследование модели + eSIM + группа цветов + город из поста
        i0 = items[0]
        self.assertIn("iPhone 16 Pro Max", i0.title)
        self.assertEqual(i0.storage, "256GB")
        self.assertEqual(i0.sim_config, "eSIM")
        self.assertEqual(i0.color, "Desert / Black / White")
        self.assertEqual(i0.price, 645000.0)
        self.assertEqual(i0.condition, Condition.NEW)
        self.assertEqual(i0.city, "Астана")

        # 2. SIM+eSIM отделён от eSIM разным variant_key
        i1 = items[1]
        self.assertEqual(i1.sim_config, "SIM+eSIM")
        self.assertEqual(i1.price, 660000.0)
        self.assertNotEqual(i0.variant_key(), i1.variant_key())

        # 3. «Голая» цена без валюты внутри прайс-блока + «Все цвета»
        i2 = items[2]
        self.assertEqual(i2.storage, "512GB")
        self.assertEqual(i2.color, "Все цвета")
        self.assertEqual(i2.price, 755000.0)

        # 4. Формат «890к» + регион LL/A
        i3 = items[3]
        self.assertEqual(i3.storage, "1TB")
        self.assertEqual(i3.region_or_kit, "LL/A")
        self.assertEqual(i3.price, 890000.0)

        # 5. Переключение на второй блок модели (Samsung Galaxy S25 Ultra) + точка-разделитель
        i4 = items[4]
        self.assertIn("Samsung Galaxy S25 Ultra", i4.title)
        self.assertEqual(i4.ram, "12GB")
        self.assertEqual(i4.storage, "256GB")
        self.assertEqual(i4.price, 570000.0)

        # 6. 2 SIM
        i5 = items[5]
        self.assertEqual(i5.sim_config, "2 SIM")
        self.assertEqual(i5.price, 635000.0)

    def test_kazakh_language_price_post(self):
        caption = """
📱 iPhone 15 Pro (жаңа)
128GB қара / ақ (екі сим) — 485 000 теңге
256GB барлық түстер бағасы: 530 000 тг
Мекен-жайы: Астана, Бараева көшесі 8/1
"""
        items = InstagramPriceParser.parse(caption)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].price, 485000.0)
        self.assertEqual(items[0].sim_config, "2 SIM")
        self.assertEqual(items[0].color, "қара / ақ")
        self.assertEqual(items[0].city, "Астана")
        self.assertEqual(items[1].price, 530000.0)
        self.assertEqual(items[1].color, "Все цвета")

    def test_conditions_and_discounts_without_false_old_price(self):
        caption = """
iPhone 14 Pro 256GB б/у АКБ 89% — было 340 000 → стало 295 000 тг
MacBook Air 13 M2 256GB витринный образец — 390 000 ₸
iPhone 13 128GB восстановленный — 210 000 тг
"""
        items = InstagramPriceParser.parse(caption)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0].condition, Condition.USED)
        self.assertEqual(items[0].price, 295000.0)
        self.assertEqual(items[0].old_price, 340000.0)
        self.assertEqual(items[1].condition, Condition.OPEN_BOX)
        self.assertIsNone(items[1].old_price)
        self.assertEqual(items[2].condition, Condition.REFURBISHED)

    def test_rejects_phones_years_and_non_price_numbers(self):
        caption = """
Новинки 2025 года уже в наличии!
Звоните +7 701 555 44 33 или пишите в WhatsApp 87771234567
Доставка по всему Казахстану за 24 часа.
Рассрочка Kaspi 0-0-12 и 0-0-24!
"""
        items = InstagramPriceParser.parse(caption)
        self.assertEqual(items, [])

    def test_content_hash_detects_edits(self):
        h1 = compute_post_content_hash("iPhone 16 — 500 000 тг", ["https://cdn/1.jpg"])
        h2 = compute_post_content_hash("iPhone 16  —  500 000 тг\n", ["https://cdn/1.jpg"])
        h3 = compute_post_content_hash("iPhone 16 — 490 000 тг", ["https://cdn/1.jpg"])
        self.assertEqual(h1, h2)
        self.assertNotEqual(h1, h3)

    def test_ai_fallback_rejects_hallucinated_prices(self):
        text = "Отдам отличный новый смартфон iPhone 16 Pro в Астане, отдам за пятьсот сорок тысяч (540000) срочно"
        # Подменяем AI ответом с одной реальной ценой и одной выдуманной
        fake_ai = lambda _prompt: (
            '[{"title": "Apple iPhone 16 Pro", "price": 540000, "condition": "NEW"},'
            ' {"title": "Apple iPhone 16 Pro Max", "price": 999000, "condition": "NEW"}]'
        )
        items = parse_with_ai_fallback(text, ai_ask=fake_ai)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "Apple iPhone 16 Pro")
        self.assertEqual(items[0].price, 540000.0)
        self.assertEqual(items[0].source_kind, "ai_fallback")


class TestInstagramBusinessDiscoveryAndHonestFreshness(unittest.TestCase):
    def test_business_discovery_fetch_carousel_and_check_access(self):
        import json
        from types import SimpleNamespace
        from domain.social_connector import InstagramConnector

        payload = {
            "business_discovery": {
                "id": "17841400000001",
                "username": "mobilnik_astana",
                "media": {
                    "data": [
                        {
                            "id": "180000000001",
                            "caption": "🔥 iPhone 16 Pro\n256GB Desert (eSIM) — 580 000 тг",
                            "media_type": "CAROUSEL_ALBUM",
                            "media_url": "https://cdn.example/cover.jpg",
                            "permalink": "https://www.instagram.com/p/DhO_C0vqY0-/",
                            "timestamp": "2026-12-22T10:00:00+0000",
                            "children": {
                                "data": [
                                    {"id": "c1", "media_type": "IMAGE", "media_url": "https://cdn.example/1.jpg"},
                                    {"id": "c2", "media_type": "IMAGE", "media_url": "https://cdn.example/2.jpg"},
                                ]
                            },
                        }
                    ]
                },
            }
        }
        seen_urls = []

        def fake_get(url, **_kwargs):
            seen_urls.append(url)
            return SimpleNamespace(status_code=200, text=json.dumps(payload), headers={})

        conn = InstagramConnector(
            http_get=fake_get,
            access_token="SECRET_META_TOKEN_123",
            own_business_id="999888777",
        )
        posts = conn.fetch("@mobilnik_astana", limit=10)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0].post_id, "180000000001")
        self.assertEqual(posts[0].post_url, "https://www.instagram.com/p/DhO_C0vqY0-/")
        self.assertEqual(len(posts[0].media_urls), 3)
        self.assertIn("business_discovery.username(mobilnik_astana)", seen_urls[0])

        chk = conn.check_access("@mobilnik_astana")
        self.assertTrue(chk["ok"])
        self.assertEqual(chk["mode"], "business_discovery")
        self.assertEqual(chk["posts_sample"], 1)
        self.assertNotIn("SECRET_META_TOKEN_123", str(chk))

    def test_unchanged_post_does_not_refresh_observed_at_and_edited_post_updates(self):
        import sqlite3
        from types import SimpleNamespace
        from domain.social_connector import FetchedPost, SocialPlatform, SocialSource
        from repositories import init_schema_v2
        from repositories.content_repo import ContentObservationRepository
        from repositories.social_source_repo import SocialSourceRepository
        import social_ingest

        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        init_schema_v2(db)

        src = SocialSourceRepository(db).add_source(
            platform=SocialPlatform.INSTAGRAM,
            handle="mobilnik_astana",
            url="https://instagram.com/mobilnik_astana",
            seller_id="seller_self_65d8db6611",
            channel_id="chan_self_65d8db6611_instagram_mobilnik_astana",
        )

        post_v1 = FetchedPost(
            post_id="DhO_C0vqY0-",
            text="🔥 iPhone 16 Pro Max\n256GB Desert (eSIM) — 645 000 тг\n📍 Астана",
            media_urls=["https://cdn.example/1.jpg"],
            published_at="2026-12-20T10:00:00+00:00",
            platform=SocialPlatform.INSTAGRAM,
            channel_handle="mobilnik_astana",
            post_url="https://www.instagram.com/p/DhO_C0vqY0-/",
        )
        fake_conn = SimpleNamespace(fetch=lambda _h: [post_v1])

        r1 = social_ingest.ingest_source(src, connector=fake_conn, conn=db, now_iso="2026-12-20T12:00:00+00:00")
        self.assertEqual(r1.status, social_ingest.IngestStatus.OK)
        self.assertEqual(r1.observations, 1)
        self.assertEqual(r1.unchanged, 0)
        self.assertGreaterEqual(r1.offers, 1)

        obs_repo = ContentObservationRepository(db)
        obs1 = obs_repo.find_by_post(src.channel_id, "DhO_C0vqY0-")
        self.assertIsNotNone(obs1)
        first_observed_at = obs1.observed_at
        first_expires_at = obs1.expires_at
        self.assertIsNotNone(first_expires_at)

        # Повторный сбор того же неизменённого поста: observed_at и expires_at НЕ меняются!
        r2 = social_ingest.ingest_source(src, connector=fake_conn, conn=db, now_iso="2026-12-22T12:00:00+00:00")
        self.assertEqual(r2.unchanged, 1)
        self.assertEqual(r2.observations, 0)
        obs2 = obs_repo.find_by_post(src.channel_id, "DhO_C0vqY0-")
        self.assertEqual(obs2.observed_at, first_observed_at)
        self.assertEqual(obs2.expires_at, first_expires_at)

        # Редактирование цены в существующем посте -> content_hash меняется -> updated == 1
        post_v2 = FetchedPost(
            post_id="DhO_C0vqY0-",
            text="🔥 iPhone 16 Pro Max\n256GB Desert (eSIM) — 630 000 тг\n📍 Астана",
            media_urls=["https://cdn.example/1.jpg"],
            published_at="2026-12-20T10:00:00+00:00",
            platform=SocialPlatform.INSTAGRAM,
            channel_handle="mobilnik_astana",
            post_url="https://www.instagram.com/p/DhO_C0vqY0-/",
        )
        fake_conn_v2 = SimpleNamespace(fetch=lambda _h: [post_v2])
        r3 = social_ingest.ingest_source(src, connector=fake_conn_v2, conn=db, now_iso="2026-12-22T18:00:00+00:00")
        self.assertEqual(r3.updated, 1)
        self.assertEqual(r3.unchanged, 0)
        self.assertGreaterEqual(r3.offers, 1)
        db.close()

    def test_six_hour_schedule_due_check(self):
        from datetime import datetime, timezone
        from domain.social_connector import SocialPlatform, SocialSource
        import social_ingest

        now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        s_recent = SocialSource(id="s1", platform=SocialPlatform.INSTAGRAM, handle="a", last_fetch_at="2026-12-23T09:00:00+00:00")
        s_due = SocialSource(id="s2", platform=SocialPlatform.INSTAGRAM, handle="b", last_fetch_at="2026-12-23T05:30:00+00:00")
        s_never = SocialSource(id="s3", platform=SocialPlatform.INSTAGRAM, handle="c", last_fetch_at=None)
        self.assertFalse(social_ingest._source_is_due(s_recent, 6.0, now))
        self.assertTrue(social_ingest._source_is_due(s_due, 6.0, now))
        self.assertTrue(social_ingest._source_is_due(s_never, 6.0, now))


if __name__ == "__main__":
    unittest.main()
