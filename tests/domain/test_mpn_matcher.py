"""Тесты безопасной склейки канонических товаров по парт-номеру производителя (MPN)."""

from __future__ import annotations

import sqlite3
import unittest

from domain.adapter import sync_legacy_product_to_v2
from domain.mpn_matcher import (
    extract_mpns,
    extract_strict_device_key,
    find_mpn_merge_groups,
    is_bundle_or_accessory_title,
    run_mpn_merge_pass,
)
from repositories.schema_v2 import init_schema_v2


class TestMpnMatcher(unittest.TestCase):
    def test_extract_mpns_filters_specs_and_keeps_part_numbers(self):
        title = 'Ноутбук ASUS TUF Gaming F16 FX607VJG-TU511W 16" FHD 144Hz Core i5-1235U 16GB DDR5-5600 512GB RTX4060 Win11'
        mpns = extract_mpns(title)
        self.assertIn("FX607VJGTU511W", mpns)
        self.assertNotIn("I51235U", mpns)
        self.assertNotIn("DDR55600", mpns)
        self.assertNotIn("RTX4060", mpns)
        self.assertNotIn("16GB", mpns)

        self.assertIn("UE85U8000HUXCE", extract_mpns('Телевизор Samsung 85" Crystal UHD UE85U8000HUXCE'))
        self.assertIn("MJE94RKA", extract_mpns("Смарт-часы Apple Watch Series 12 GPS (MJE94RK/A)"))

    def test_bundle_detection(self):
        self.assertTrue(is_bundle_or_accessory_title("Холодильник Midea MDRM706BIE70 + робот-пылесос Midea S8+"))
        self.assertTrue(is_bundle_or_accessory_title("Принтер Canon LBP6030B +2 картриджа черный"))
        self.assertTrue(is_bundle_or_accessory_title("Принтер Canon LBP6030B BUNDLE 8468B042AA"))
        self.assertFalse(is_bundle_or_accessory_title("Монитор 27\" Wintek WCH2742B, Black"))

    def test_mpn_merge_groups_and_apply(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_schema_v2(conn)

        # Две разные карточки одного монитора из разных магазинов
        sync_legacy_product_to_v2(conn, {
            "shop": "Белый Ветер",
            "id": "shopkz_100",
            "title": 'Монитор 27" Wintek WCH2742B, Black',
            "category": "Мониторы",
            "url": "https://shop.kz/offer/100/",
            "price": 59990,
            "city": "Казахстан",
        }, canonical_key="key_shopkz_wch2742b")
        sync_legacy_product_to_v2(conn, {
            "shop": "Forte Market",
            "id": "forte_200",
            "title": 'Монитор 27" Wintek WCH2742B черный',
            "category": "Мониторы",
            "url": "https://market.forte.kz/items/200",
            "price": 64284,
            "city": "Астана",
        }, canonical_key="key_forte_wch2742b")

        # Бандл с тем же MPN НЕ должен склеиваться
        sync_legacy_product_to_v2(conn, {
            "shop": "Kaspi Магазин",
            "id": "kaspi_300",
            "title": 'Монитор 27" Wintek WCH2742B + кронштейн в подарок',
            "category": "Мониторы",
            "url": "https://kaspi.kz/shop/p/300/",
            "price": 75000,
            "city": "Алматы",
        }, canonical_key="key_kaspi_bundle")

        # Слишком дешёвый аксессуар (разница > 2x) НЕ должен склеиваться
        sync_legacy_product_to_v2(conn, {
            "shop": "Al-Style",
            "id": "alstyle_400",
            "title": "Кабель питания для Wintek WCH2742B",
            "category": "Кабели",
            "url": "https://al-style.kz/catalog/400/",
            "price": 4500,
            "city": "Алматы",
        }, canonical_key="key_alstyle_cable")

        groups = find_mpn_merge_groups(conn)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["mpn"], "WCH2742B")
        self.assertEqual(groups[0]["products_count"], 2)

        stats = run_mpn_merge_pass(conn, apply=True)
        self.assertEqual(stats["groups_processed"], 1)
        self.assertEqual(stats["offers_moved"], 1)

        # После склейки у основной карточки 2 активных предложения разных продавцов
        primary_pid = groups[0]["primary_product_id"]
        cnt = conn.execute(
            "SELECT COUNT(DISTINCT seller_id) FROM offers WHERE product_id = ? AND is_active = 1",
            (primary_pid,),
        ).fetchone()[0]
        self.assertEqual(cnt, 2)

    def test_strict_device_key_separates_variants_and_rejects_accessories(self):
        # S26+ не должен смешиваться с S26
        k_s26 = extract_strict_device_key("Смартфон Samsung Galaxy S26 12/512GB Black", "Смартфоны")
        k_s26p = extract_strict_device_key("Смартфон Samsung Galaxy S26+ 12/512GB Black", "Смартфоны")
        self.assertEqual(k_s26, "samsung:galaxy_s26:512gb")
        self.assertEqual(k_s26p, "samsung:galaxy_s26plus:512gb")
        self.assertNotEqual(k_s26, k_s26p)

        # Redmi Note 17 Pro Max не должен смешиваться с Pro
        k_pro = extract_strict_device_key("Смартфон Redmi Note 17 Pro 8/256Gb Blue", "Смартфоны")
        k_pm = extract_strict_device_key("Смартфон Xiaomi Redmi Note 17 Pro Max 8/256Gb", "Смартфоны")
        self.assertEqual(k_pro, "xiaomi:redmi_note_17_pro:256gb")
        self.assertEqual(k_pm, "xiaomi:redmi_note_17_promax:256gb")
        self.assertNotEqual(k_pro, k_pm)

        # Galaxy A37 5G и Galaxy A37 с одинаковой памятью склеиваются
        self.assertEqual(
            extract_strict_device_key("Смартфон Samsung Galaxy A37 5G 8/256GB Gray", "Смартфоны"),
            extract_strict_device_key("Смартфон Samsung Galaxy A37 256Gb White", "Смартфоны"),
        )

        # Аксессуар не получает ключ устройства
        self.assertIsNone(extract_strict_device_key("Чехол для Apple iPhone 17 Pro Max 512GB", "Аксессуары"))
        self.assertIsNone(extract_strict_device_key("Геймпад для PlayStation 5 Slim", "Аксессуары"))


if __name__ == "__main__":
    unittest.main()
