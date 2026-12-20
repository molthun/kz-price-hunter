"""Тесты ИИ-идентификации Б/У объявлений (Vision + SearXNG + привязка к новым товарам)."""

from __future__ import annotations

import json
import sqlite3
import unittest

from domain.adapter import sync_legacy_product_to_v2
from domain.used_ai_identifier import (
    apply_used_verdict,
    fetch_pending_used_offers,
    is_classified_spam_title,
)
from repositories.schema_v2 import init_schema_v2


class TestUsedAiIdentifier(unittest.TestCase):
    def test_spam_title_detection(self):
        self.assertTrue(is_classified_spam_title("Телефоны Астана"))
        self.assertTrue(is_classified_spam_title("Скупка айфонов дорого"))
        self.assertTrue(is_classified_spam_title("Все модели в наличии оптом и в розницу"))
        self.assertTrue(is_classified_spam_title("iPh"))
        self.assertFalse(is_classified_spam_title("Apple iPhone 14 Pro Max 256GB Deep Purple"))
        self.assertFalse(is_classified_spam_title("Ноутбук Lenovo IdeaPad Slim 3 16/512"))

    def test_apply_verdict_hides_spam_and_links_valid_used_to_new(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_schema_v2(conn)

        # Существующая карточка нового товара
        sync_legacy_product_to_v2(conn, {
            "shop": "Белый Ветер",
            "id": "shopkz_ip16pm",
            "title": "Смартфон Apple iPhone 16 Pro Max 256GB Desert Titanium",
            "category": "Смартфоны",
            "url": "https://shop.kz/offer/ip16pm/",
            "price": 650000,
            "city": "Казахстан",
            "condition": "NEW",
        }, canonical_key="key_new_ip16pm")

        # Б/У объявление с мутным заголовком ("Продам айфон"), но Vision определил iPhone 16 Pro Max 256GB
        sync_legacy_product_to_v2(conn, {
            "shop": "OLX.kz",
            "id": "olx_1001",
            "title": "Продам айфон срочно в идеале",
            "category": "Смартфоны",
            "url": "https://www.olx.kz/d/obyavlenie/1001.html",
            "price": 420000,
            "city": "Алматы",
            "condition": "USED",
        }, canonical_key="key_used_olx_1001")

        # Спам-объявление
        sync_legacy_product_to_v2(conn, {
            "shop": "OLX.kz",
            "id": "olx_spam",
            "title": "Телефоны Астана",
            "category": "Смартфоны",
            "url": "https://www.olx.kz/d/obyavlenie/spam.html",
            "price": 20000,
            "city": "Астана",
            "condition": "USED",
        }, canonical_key="key_used_spam")

        # Фейково-дешёвое Б/У (< 25% от цены нового) — НЕ должно привязываться к новой карточке
        sync_legacy_product_to_v2(conn, {
            "shop": "OLX.kz",
            "id": "olx_fake",
            "title": "Айфон 16 про макс копия",
            "category": "Смартфоны",
            "url": "https://www.olx.kz/d/obyavlenie/fake.html",
            "price": 25000,
            "city": "Алматы",
            "condition": "USED",
        }, canonical_key="key_used_fake")

        pending = fetch_pending_used_offers(conn, limit=10)
        self.assertEqual(len(pending), 3)
        by_id = {p["offer_id"]: p for p in pending}

        # 1. Спам скрывается
        spam_item = by_id["off_olx_spam"]
        r_spam = apply_used_verdict(
            conn, spam_item["offer_id"], spam_item["product_id"], spam_item["canonical_key"],
            spam_item["price"], spam_item["category"],
            {"is_spam": True, "confidence": 0.99, "reason": "Реклама"},
            source="rule",
        )
        self.assertEqual(r_spam["action"], "hidden_spam")
        is_active = conn.execute("SELECT is_active FROM offers WHERE id = 'off_olx_spam'").fetchone()[0]
        self.assertEqual(is_active, 0)

        # 2. Валидное Б/У привязывается к карточке нового iPhone 16 Pro Max 256GB
        valid_item = by_id["off_olx_1001"]
        r_valid = apply_used_verdict(
            conn, valid_item["offer_id"], valid_item["product_id"], valid_item["canonical_key"],
            valid_item["price"], valid_item["category"],
            {
                "is_spam": False,
                "brand": "Apple",
                "model": "iPhone 16 Pro Max",
                "storage_gb": 256,
                "visual_condition": "good",
                "canonical_title": "Смартфон Apple iPhone 16 Pro Max 256GB",
                "confidence": 0.95,
                "reason": "На фото iPhone 16 Pro Max 256GB",
            },
            source="vision",
        )
        self.assertEqual(r_valid["action"], "linked_to_new")
        new_pid = conn.execute("SELECT id FROM canonical_products WHERE canonical_key = 'key_new_ip16pm'").fetchone()[0]
        used_pid = conn.execute("SELECT product_id FROM offers WHERE id = 'off_olx_1001'").fetchone()[0]
        self.assertEqual(used_pid, new_pid)

        # 3. Слишком дешёвое (25 000 ₸ vs 650 000 ₸) остаётся отдельно, не портит карточку нового
        fake_item = by_id["off_olx_fake"]
        r_fake = apply_used_verdict(
            conn, fake_item["offer_id"], fake_item["product_id"], fake_item["canonical_key"],
            fake_item["price"], fake_item["category"],
            {
                "is_spam": False,
                "brand": "Apple",
                "model": "iPhone 16 Pro Max",
                "canonical_title": "Смартфон Apple iPhone 16 Pro Max 256GB",
                "confidence": 0.92,
            },
            source="vision",
        )
        self.assertEqual(r_fake["action"], "kept")
        fake_pid = conn.execute("SELECT product_id FROM offers WHERE id = 'off_olx_fake'").fetchone()[0]
        self.assertNotEqual(fake_pid, new_pid)

        # Повторный запрос pending возвращает 0 — все 3 уже размечены used_ai
        self.assertEqual(fetch_pending_used_offers(conn, limit=10), [])
        raw_payload = json.loads(conn.execute("SELECT raw_payload_json FROM offers WHERE id = 'off_olx_1001'").fetchone()[0])
        self.assertEqual(raw_payload["used_ai"]["source"], "vision")
        self.assertEqual(raw_payload["used_ai"]["visual_condition"], "good")


if __name__ == "__main__":
    unittest.main()
