"""Контрактные тесты скрапера Pulser (pulser.kz)."""
import unittest
from scrapers.pulser import PulserScraper


SAMPLE_HTML = """
<html><body>
  <div class="maincard" data-key="28519">
    <a href="/product/noutbuk-acer-aspire-lite-204207">
      <img src="/images/cache/Products/Product28519/img.jpg"/>
    </a>
    <div class="card-title h5"><a href="/product/noutbuk-acer-aspire-lite-204207">Ноутбук Acer Aspire Lite AL15</a></div>
    <p class="card-text">NB Acer Ryzen 5/256GB SSD/8GB/15.6 FHD</p>
    <p class="price"><span class="dvizh-shop-price">269 990</span> ₸</p>
  </div>
  <ul class="pagination">
    <li><a href="/category/noutbuki-notebook">1</a></li>
    <li><a href="/category/noutbuki-notebook/page-2-12">2</a></li>
  </ul>
</body></html>
"""

SAMPLE_LAST_PAGE_HTML = """
<html><body>
  <div class="maincard" data-key="28520">
    <div class="card-title h5"><a href="/product/rtx-5060-204208">Видеокарта RTX 5060 8GB</a></div>
    <p class="price"><span class="dvizh-shop-price">310 000</span> ₸</p>
  </div>
  <ul class="pagination">
    <li><a href="/category/videokarty-videocard">1</a></li>
    <li><a href="/category/videokarty-videocard/page-2-12">2</a></li>
  </ul>
</body></html>
"""


class TestPulserScraper(unittest.TestCase):
    def test_page_url_format(self):
        self.assertEqual(
            PulserScraper.page_url("https://pulser.kz/category/noutbuki-notebook", 1),
            "https://pulser.kz/category/noutbuki-notebook",
        )
        self.assertEqual(
            PulserScraper.page_url("https://pulser.kz/category/noutbuki-notebook", 3),
            "https://pulser.kz/category/noutbuki-notebook/page-3-12",
        )

    def test_parse_page_and_pagination(self):
        res1 = PulserScraper.parse_page(SAMPLE_HTML, "Pulser: 💻 Ноутбуки", 1)
        self.assertEqual(len(res1), 1)
        self.assertFalse(res1.complete)
        it = res1[0]
        self.assertEqual(it["id"], "pulser_28519")
        self.assertEqual(it["shop"], "Pulser")
        self.assertEqual(it["price"], 269990)
        self.assertEqual(it["url"], "https://pulser.kz/product/noutbuk-acer-aspire-lite-204207")
        self.assertIn("Ryzen 5", it["description"])

        res2 = PulserScraper.parse_page(SAMPLE_LAST_PAGE_HTML, "Pulser: 🎮 Видеокарты", 2)
        self.assertEqual(len(res2), 1)
        self.assertTrue(res2.complete)
