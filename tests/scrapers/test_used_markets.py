"""Контрактные тесты скраперов вторичного рынка: OLX.kz, Kaspi Объявления, Breezy.kz."""

from __future__ import annotations

import unittest

from scrapers.breezy import BreezyScraper
from scrapers.kaspi_obyav import KaspiObyavScraper
from scrapers.olx import OlxScraper


class TestUsedMarketScrapers(unittest.TestCase):
    def test_olx_parse_response_filters_junk_and_sets_used(self):
        payload = {
            "metadata": {"total_elements": 2},
            "data": [
                {
                    "id": 404231766,
                    "title": "Google Pixel 7 Pro 128GB",
                    "url": "https://www.olx.kz/d/obyavlenie/google-pixel-7-pro-128gb-IDrm79c.html",
                    "created_time": "2026-12-20T10:56:28+05:00",
                    "location": {"city": {"name": "Алматы"}},
                    "photos": [{"link": "https://cdn.olx.kz/img;s={width}x{height}"}],
                    "params": [
                        {"key": "price", "value": {"value": 85000, "currency": "KZT"}},
                        {"key": "state", "value": {"key": "used"}},
                    ],
                },
                {
                    "id": 404231767,
                    "title": "Скупка сломанных телефонов на запчасти",
                    "url": "https://www.olx.kz/d/obyavlenie/skupka-ID2.html",
                    "location": {"city": {"name": "Алматы"}},
                    "params": [{"key": "price", "value": {"value": 10000, "currency": "KZT"}}],
                },
                {
                    "id": 404231768,
                    "title": "iPhone 15 Pro 256GB",
                    "url": "https://www.olx.kz/d/obyavlenie/iphone-15-ID3.html",
                    "location": {"city": {"name": "Астана"}},
                    "params": [{"key": "price", "value": {"value": 100, "currency": "KZT"}}],  # < 5000 мусор
                },
            ],
        }
        res = OlxScraper.parse_response(payload, "OLX: Смартфоны (Б/У)", page=1)
        items = list(res)
        self.assertEqual(len(items), 1)
        self.assertTrue(res.complete)
        it = items[0]
        self.assertEqual(it["id"], "olx_404231766")
        self.assertEqual(it["price"], 85000)
        self.assertEqual(it["condition"], "USED")
        self.assertEqual(it["city"], "Алматы")
        self.assertEqual(it["image_url"], "https://cdn.olx.kz/img;s=600x450")

    def test_kaspi_obyav_parse_page_and_pagination(self):
        html = """
        <div data-test-id="listing-item">
          <a href="/a/noutbuk-macbook-air-124474165">
            <div data-product-id="124474165">
              <source type="image/jpeg" srcset="https://cdn-obyavleniya.kaspi.kz/1.jpg" />
              <div class="listing-item-horizontal__title">MacBook Air M2 16/256GB</div>
              <div class="listing-item-horizontal__price">350 000 ₸</div>
              <div class="listing-item-horizontal__meta">Актобе, сегодня</div>
            </div>
          </a>
        </div>
        <div data-test-id="listing-item">
          <a href="/a/skupka-124474166">
            <div data-product-id="124474166">
              <div class="listing-item-horizontal__title">Скупка ноутбуков дорого</div>
              <div class="listing-item-horizontal__price">50 000 ₸</div>
              <div class="listing-item-horizontal__meta">Алматы, сегодня</div>
            </div>
          </a>
        </div>
        <a href="/elektronika/computery/noutbuki/?page=2">2</a>
        """
        res = KaspiObyavScraper.parse_page(html, "Kaspi Объявления: Ноутбуки (Б/У)", page=1)
        items = list(res)
        self.assertEqual(len(items), 1)
        self.assertFalse(res.complete)
        it = items[0]
        self.assertEqual(it["id"], "kaspiobyav_124474165")
        self.assertEqual(it["price"], 350000)
        self.assertEqual(it["city"], "Актобе")
        self.assertEqual(it["condition"], "USED")

        res2 = KaspiObyavScraper.parse_page(html, "Kaspi Объявления: Ноутбуки (Б/У)", page=2)
        self.assertTrue(res2.complete)

    def test_breezy_parse_page_extracts_refurbished_and_installment(self):
        self.assertEqual(BreezyScraper.build_page_url("https://breezy.kz/smartphone/", 1), "https://breezy.kz/smartphone/")
        self.assertEqual(BreezyScraper.build_page_url("https://breezy.kz/smartphone/", 2), "https://breezy.kz/smartphone/page=2/")

        html = """
        <div class="product_wrap">
          <a class="product_link" href="/smartphone/apple-iphone-16-pro-max-256-gb-mywx3">
            <img class="product_img" src="https://cdn.new-brz.net/test.jpg" alt="Apple iPhone 16 Pro Max 256 ГБ" />
          </a>
          <div class="product_name">Apple iPhone 16 Pro Max 256 ГБ Desert Titanium</div>
          <div class="price_block_old">699 990</div>
          <div class="price_block_val">399 990 ₸</div>
          <div class="price_block_part">16 666 ₸</div>
          <div class="price_block_count">х 24 мес.</div>
        </div>
        """
        res = BreezyScraper.parse_page(html, "Breezy: Смартфоны (Б/У с гарантией)", page=1)
        items = list(res)
        self.assertEqual(len(items), 1)
        self.assertTrue(res.complete)  # < 24 карточек
        it = items[0]
        self.assertEqual(it["id"], "breezy_apple-iphone-16-pro-max-256-gb-mywx3")
        self.assertEqual(it["price"], 399990)
        self.assertEqual(it["old_price_on_site"], 699990)
        self.assertEqual(it["condition"], "REFURBISHED")
        self.assertTrue(it["installment_available"])
        self.assertEqual(it["installment_months"], 24)
        self.assertEqual(it["monthly_installment"], 16666)


if __name__ == "__main__":
    unittest.main()
