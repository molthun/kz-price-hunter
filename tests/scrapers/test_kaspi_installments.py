"""Контрактные тесты извлечения и сохранения рассрочки, бонусов и доставки Kaspi (v6.79.0)."""

from __future__ import annotations

import json
import sqlite3
import unittest
from unittest.mock import MagicMock, patch

from domain.adapter import sync_legacy_product_to_v2
from domain.search_core import offer_payment_terms, offer_promo_terms
from repositories.schema_v2 import init_schema_v2
from scrapers.kaspi import KaspiScraper


SAMPLE_KASPI_PAYLOAD = {
    "data": [
        {
            "id": "120936355",
            "title": "Acer Aspire 3 15.6\" / Intel Core i5-1235U / 16 Гб / SSD 512 Гб",
            "unitSalePrice": 348199,
            "unitPrice": 360000,
            "priceMinusBonus": 337754,
            "loanAvailable": True,
            "creditMonthlyPrice": 14509.0,
            "monthlyInstallment": {
                "id": 24,
                "installment": True,
                "formattedPerMonth": "14 509 ₸",
            },
            "promo": [
                {
                    "code": "0024_111226_311226_BADGE_DEF",
                    "type": "LOAN",
                    "displayDuration": 24,
                },
                {
                    "code": "DEFAULT_BONUS_BADGE_FROM_5K",
                    "type": "BONUS",
                    "bonusInCurrency": 10445,
                },
            ],
            "deliveryDuration": "EXPRESS",
            "shopLink": "/p/acer-aspire-3-120936355/",
            "categoryRu": ["Ноутбуки"],
            "previewImages": [{"medium": "https://resources.cdn-kaspi.kz/img/m/p/test.jpg"}],
        },
        {
            "id": "137623658",
            "title": "Lenovo IdeaPad Slim 3 15.6\" / Ryzen 5 / 16 Гб / SSD 512 Гб",
            "unitSalePrice": 369999,
            "priceMinusBonus": None,
            "loanAvailable": True,
            "creditMonthlyPrice": 15417.0,
            "monthlyInstallment": {
                "id": 12,
                "installment": True,
                "formattedPerMonth": "30 834 ₸",
            },
            "promo": [
                {
                    "code": "0024_BADGE",
                    "type": "LOAN",
                    "displayDuration": 24,
                },
            ],
            "deliveryDuration": "TILL_5_DAYS",
            "shopLink": "/p/lenovo-ideapad-137623658/",
            "categoryRu": ["Ноутбуки"],
            "previewImages": [],
        },
        {
            "id": "999000111",
            "title": "Кабель USB-C Baseus 1м",
            "unitSalePrice": 5000,
            "priceMinusBonus": 4750,
            "loanAvailable": False,
            "creditMonthlyPrice": None,
            "monthlyInstallment": None,
            "promo": [],
            "deliveryDuration": None,
            "shopLink": "/p/baseus-cable-999000111/",
            "categoryRu": ["Кабели"],
            "previewImages": [],
        },
    ]
}


class TestKaspiInstallments(unittest.TestCase):
    def test_kaspi_extracts_installment_bonus_and_delivery(self):
        scraper = KaspiScraper(cities=("Алматы",))
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = SAMPLE_KASPI_PAYLOAD

        with patch("scrapers.kaspi.requests.get", return_value=fake_resp):
            res = scraper._fetch_page("Ноутбуки", "https://kaspi.kz/shop/c/notebooks/", 1)

        items = list(res)
        self.assertEqual(len(items), 3)

        first = items[0]
        self.assertTrue(first["installment_available"])
        self.assertEqual(first["installment_months"], 24)
        self.assertTrue(first["credit_available"])
        self.assertEqual(first["monthly_installment"], 14509.0)
        self.assertEqual(first["bonus_amount"], 10445)
        self.assertEqual(first["bonus_pct"], 3)
        self.assertEqual(first["delivery_type"], "express")

        second = items[1]
        self.assertTrue(second["installment_available"])
        self.assertEqual(second["installment_months"], 24)
        self.assertIsNone(second["bonus_amount"])
        self.assertIsNone(second["bonus_pct"])
        self.assertEqual(second["delivery_type"], "till_5_days")

        third = items[2]
        self.assertFalse(third["installment_available"])
        self.assertIsNone(third["installment_months"])
        self.assertFalse(third["credit_available"])
        self.assertIsNone(third["monthly_installment"])
        self.assertEqual(third["bonus_amount"], 250)
        self.assertEqual(third["bonus_pct"], 5)
        self.assertIsNone(third["delivery_type"])

    def test_adapter_persists_and_clears_promo_terms(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_schema_v2(conn)

        product = {
            "shop": "Kaspi Магазин",
            "id": "kaspi_120936355",
            "title": "Acer Aspire 3 15.6 Core i5 16/512",
            "category": "Ноутбуки",
            "url": "https://kaspi.kz/shop/p/acer-aspire-3-120936355/",
            "image_url": "https://resources.cdn-kaspi.kz/img/m/p/test.jpg",
            "price": 348199,
            "old_price_on_site": 360000,
            "city": "Алматы",
            "installment_available": True,
            "installment_months": 24,
            "credit_available": True,
            "monthly_installment": 14509.0,
            "bonus_amount": 10445,
            "bonus_pct": 3,
            "delivery_type": "express",
        }
        self.assertTrue(sync_legacy_product_to_v2(conn, product))

        row = dict(conn.execute("SELECT * FROM offers WHERE id = 'off_kaspi_120936355'").fetchone())
        self.assertEqual(row["installment_available"], 1)
        self.assertEqual(row["installment_months"], 24)
        self.assertEqual(row["credit_available"], 1)
        self.assertEqual(row["delivery_type"], "express")

        pay = offer_payment_terms(row)
        self.assertEqual(pay, {"installment_available": True, "installment_months": 24, "credit_available": True})

        promo = offer_promo_terms(row)
        self.assertEqual(promo, {"monthly_installment": 14509.0, "bonus_amount": 10445.0, "bonus_pct": 3})

        # Повторный обход без акции очищает рассрочку и promo_terms
        product_no_promo = dict(
            product,
            installment_available=False,
            installment_months=None,
            credit_available=False,
            monthly_installment=None,
            bonus_amount=None,
            bonus_pct=None,
        )
        self.assertTrue(sync_legacy_product_to_v2(conn, product_no_promo))
        row2 = dict(conn.execute("SELECT * FROM offers WHERE id = 'off_kaspi_120936355'").fetchone())
        self.assertEqual(row2["installment_available"], 0)
        self.assertIsNone(row2["installment_months"])
        self.assertEqual(offer_promo_terms(row2), {})
        self.assertNotIn("promo_terms", json.loads(row2["raw_payload_json"] or "{}"))

    def test_halyk_extracts_installment_and_bonus(self):
        from scrapers.halyk import HalykScraper
        payload = {
            "products_total": 1,
            "products": [
                {
                    "id": "1212594304",
                    "name": "Смартфон Apple iPhone 17 Pro Max 512Gb",
                    "price": 786925,
                    "oldprice": 0,
                    "bonusAmount": 30000,
                    "url": "/smartfony/iphone-17-pro-max",
                    "picture": "https://halykmarket.kz/img/test.jpg",
                    "city_offer": {"loanPeriod": 24, "price": 786925},
                }
            ],
        }
        res = HalykScraper.parse_response(payload, "Смартфоны", page=1)
        items = list(res)
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertTrue(it["installment_available"])
        self.assertEqual(it["installment_months"], 24)
        self.assertEqual(it["monthly_installment"], round(786925 / 24))
        self.assertEqual(it["bonus_amount"], 30000)
        self.assertEqual(it["bonus_pct"], 4)


if __name__ == "__main__":
    unittest.main()
