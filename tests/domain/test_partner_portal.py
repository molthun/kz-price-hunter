"""Тесты Кабинета магазина (/partner): заявки на владение, Opt-out, разбор прайсов и публикация."""

from __future__ import annotations

import json
import sqlite3
import unittest

from domain.adapter import sync_legacy_product_to_v2
from domain.partner_portal import (
    build_google_sheet_csv_url,
    ensure_partner_schema,
    is_seller_owner,
    list_owner_claims,
    list_partner_sellers,
    parse_text_or_csv_price_list,
    publish_partner_items,
    resolve_owner_claim,
    set_seller_visibility,
    submit_owner_claim,
    verify_claim_automatically,
)
from repositories.schema_v2 import init_schema_v2


class TestPartnerPortal(unittest.TestCase):
    def test_parse_text_and_csv_price_lists(self):
        txt = """
        Apple iPhone 16 Pro 256GB Black — 540 000 ₸
        Samsung Galaxy S25 Ultra 256GB 590000 тг
        Б/у iPhone 14 Pro 128GB - 245 000
        Пустая строка без цены
        """
        items = parse_text_or_csv_price_list(txt, default_city="Астана")
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["price"], 540000)
        self.assertEqual(items[0]["city"], "Астана")
        self.assertEqual(items[0]["condition"], "NEW")
        self.assertEqual(items[2]["condition"], "USED")

        csv_txt = "Название;Цена;Город;Состояние\nMacBook Air M3 16/512;620000;Алматы;NEW\n"
        citems = parse_text_or_csv_price_list(csv_txt)
        self.assertEqual(len(citems), 1)
        self.assertEqual(citems[0]["title"], "MacBook Air M3 16/512")
        self.assertEqual(citems[0]["price"], 620000)

    def test_claim_approval_opt_out_and_publish(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_schema_v2(conn)
        ensure_partner_schema(conn)

        sync_legacy_product_to_v2(conn, {
            "shop": "Мобильник",
            "shop_key": "mobilnik",
            "id": "mob_1",
            "title": "Смартфон Apple iPhone 15 128GB",
            "category": "Смартфоны",
            "url": "https://instagram.com/mobilnik_astana",
            "price": 340000,
            "city": "Астана",
        })
        seller_id = conn.execute("SELECT id FROM sellers LIMIT 1").fetchone()[0]

        # До одобрения обычный пользователь НЕ владелец
        self.assertFalse(is_seller_owner(conn, seller_id, "tg_777", is_admin=False))
        self.assertTrue(is_seller_owner(conn, seller_id, "tg_admin", is_admin=True))

        # Заявка на управление -> одобрение
        claim = submit_owner_claim(conn, seller_id=seller_id, user_id="tg_777", user_label="Директор", claim_type="manage")
        self.assertEqual(claim["status"], "pending")
        self.assertEqual(len(list_owner_claims(conn, status="pending")), 1)

        resolve_owner_claim(conn, claim["id"], "approved")
        self.assertTrue(is_seller_owner(conn, seller_id, "tg_777", is_admin=False))
        self.assertEqual(len(list_partner_sellers(conn, "tg_777", is_admin=False)), 1)

        # Публикация нового прайса от имени магазина
        pub = publish_partner_items(conn, seller_id, [
            {"title": "Apple iPhone 16 Pro 256GB", "price": 540000, "city": "Астана", "condition": "NEW"},
        ])
        self.assertEqual(pub["published"], 1)

        # Opt-out скрывает магазин и все его предложения
        opt = set_seller_visibility(conn, seller_id, visible=False, opt_out=True)
        self.assertFalse(opt["is_active"])
        self.assertTrue(opt["opt_out"])
        active_cnt = conn.execute("SELECT COUNT(*) FROM offers WHERE seller_id = ? AND is_active = 1", (seller_id,)).fetchone()[0]
        self.assertEqual(active_cnt, 0)
        meta = json.loads(conn.execute("SELECT metadata_json FROM sellers WHERE id = ?", (seller_id,)).fetchone()[0])
        self.assertTrue(meta.get("opt_out"))

        # Обратное включение возвращает магазин
        set_seller_visibility(conn, seller_id, visible=True)
        active_cnt2 = conn.execute("SELECT COUNT(*) FROM offers WHERE seller_id = ? AND is_active = 1", (seller_id,)).fetchone()[0]
        self.assertGreaterEqual(active_cnt2, 2)

    def test_verify_code_and_google_sheet_url_validation(self):
        from unittest.mock import MagicMock, patch

        # Google Sheets URL conversion + SSRF protection
        csv_url = build_google_sheet_csv_url("https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit#gid=12345")
        self.assertEqual(csv_url, "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/export?format=csv&gid=12345")
        with self.assertRaises(ValueError):
            build_google_sheet_csv_url("http://127.0.0.1:35540/secret")
        with self.assertRaises(ValueError):
            build_google_sheet_csv_url("https://evil.example.com/spreadsheets/d/12345678901234567890")

        # Автопроверка проверочного кода на сайте магазина
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_schema_v2(conn)
        ensure_partner_schema(conn)
        sync_legacy_product_to_v2(conn, {
            "shop": "TestShop",
            "shop_key": "testshop",
            "id": "ts_1",
            "title": "Ноутбук ASUS Zenbook 14",
            "category": "Ноутбуки",
            "url": "https://testshop.kz/item/1",
            "price": 450000,
            "city": "Алматы",
        })
        seller_id = conn.execute("SELECT id FROM sellers LIMIT 1").fetchone()[0]
        claim = submit_owner_claim(conn, seller_id=seller_id, user_id="tg_999", claim_type="manage")
        self.assertTrue(claim["verify_code"].startswith("KZPH-"))

        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.text = f"verification: {claim['verify_code']}"
        with patch("domain.partner_portal.cffi_requests.get", return_value=fake_resp):
            vr = verify_claim_automatically(conn, claim["id"], "tg_999")
        self.assertTrue(vr["verified"])
        self.assertTrue(is_seller_owner(conn, seller_id, "tg_999", is_admin=False))


if __name__ == "__main__":
    unittest.main()
