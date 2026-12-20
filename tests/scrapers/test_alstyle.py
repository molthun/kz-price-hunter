"""Контрактные тесты скрапера Al-Style (al-style.kz)."""

from __future__ import annotations

import unittest

from scrapers.alstyle import AlStyleScraper

SAMPLE_HTML_PAGE1 = """
<html><body>
<div class="wrapper">
  <div class="p-3">
    <a class="image d-block text-center" href="/catalog/noutbuki/noutbuk_asus_tuf_f16/">
      <img src="https://img.al-style.kz/97496_01.jpg" alt="Ноутбук ASUS TUF Gaming F16" />
    </a>
    <a class="link d-block" href="/catalog/noutbuki/noutbuk_asus_tuf_f16/" title="Ноутбук ASUS TUF Gaming F16 16&quot; Core 5">Ноутбук ASUS TUF Gaming F16 16" Core 5</a>
    <div data-property="article">код: 97496</div>
    <div class="info-last" id="composite_price_97496"><span>тг</span></div>
  </div>
</div>
<div class="wrapper">
  <div class="p-3">
    <a class="image d-block text-center" href="/catalog/noutbuki/noutbuk_no_price/">
      <img src="/svg/noimage.svg" alt="Без цены" />
    </a>
    <a class="link d-block" href="/catalog/noutbuki/noutbuk_no_price/">Ноутбук без цены</a>
    <div class="info-last" id="composite_price_99999"><span>тг</span></div>
  </div>
</div>
<div class="pagination">
  <a href="/catalog/noutbuki/?PAGEN_2=2">2</a>
</div>
</body></html>
"""

SAMPLE_DYNAMIC_JSON = {
    "dynamicBlocks": [
        {
            "ID": "composite_price_97496",
            "CONTENT": (
                '<span class="pb guest"><span class="pb-l">'
                '<small class="pb-t">Розничная цена</small>'
                '<span class="price" data-property="price1">599 990 тг</span>'
                "</span></span>"
            ),
        },
        {
            "ID": "composite_quantity_97496",
            "CONTENT": '<span class="av">В наличии</span>',
        },
    ]
}


class TestAlStyleScraper(unittest.TestCase):
    def test_build_page_url(self):
        self.assertEqual(
            AlStyleScraper.build_page_url("https://al-style.kz/catalog/noutbuki", 1),
            "https://al-style.kz/catalog/noutbuki/",
        )
        self.assertEqual(
            AlStyleScraper.build_page_url("https://al-style.kz/catalog/noutbuki/", 3),
            "https://al-style.kz/catalog/noutbuki/?PAGEN_2=3",
        )

    def test_parse_dynamic_prices(self):
        prices = AlStyleScraper.parse_dynamic_prices(SAMPLE_DYNAMIC_JSON)
        self.assertEqual(prices, {"97496": 599990})

    def test_parse_page_and_pagination(self):
        prices = AlStyleScraper.parse_dynamic_prices(SAMPLE_DYNAMIC_JSON)
        res = AlStyleScraper.parse_page(SAMPLE_HTML_PAGE1, prices, "Al-Style: Ноутбуки", page=1)
        items = list(res)
        self.assertEqual(len(items), 1)
        self.assertFalse(res.complete)  # есть ссылка на PAGEN_2=2

        item = items[0]
        self.assertEqual(item["id"], "alstyle_97496")
        self.assertEqual(item["shop"], "Al-Style")
        self.assertEqual(item["price"], 599990)
        self.assertEqual(item["url"], "https://al-style.kz/catalog/noutbuki/noutbuk_asus_tuf_f16/")
        self.assertEqual(item["image_url"], "https://img.al-style.kz/97496_01.jpg")
        self.assertEqual(item["vendor_code"], "97496")

        # Последняя страница (page=2, ссылок на >2 нет) -> complete=True
        res_last = AlStyleScraper.parse_page(SAMPLE_HTML_PAGE1, prices, "Al-Style: Ноутбуки", page=2)
        self.assertTrue(res_last.complete)


if __name__ == "__main__":
    unittest.main()
