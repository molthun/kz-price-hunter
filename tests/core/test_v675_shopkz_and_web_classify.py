"""Тесты v6.75.0: полный разбор YML Белого Ветра (categories/vendor/params) и SearXNG-сверка в классификаторе."""
import asyncio
import json
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, patch


SAMPLE_YML = """<?xml version="1.0" encoding="UTF-8"?>
<yml_catalog date="2026-12-20 00:10">
  <shop>
    <categories>
      <category id="13451">Смартфоны и гаджеты</category>
      <category id="13463" parentId="13451">Сотовые телефоны</category>
      <category id="199" parentId="13463">Смартфоны</category>
    </categories>
    <offers>
      <offer id="142575" available="true">
        <url>https://shop.kz/offer/smartfon-tecno-camon-12/</url>
        <vendor>Tecno Mobile</vendor>
        <vendorCode>CC7-BLUE-64</vendorCode>
        <oldprice>72900</oldprice>
        <price>49990</price>
        <categoryId>199</categoryId>
        <picture>https://static.shop.kz/142575.webp</picture>
        <name>Смартфон Tecno Camon 12, 64GB</name>
        <model>Camon 12</model>
        <param name="Диагональ экрана" unit="дюйм">6.52</param>
        <param name="Оперативная память">4 ГБ</param>
        <description>Отличный смартфон</description>
      </offer>
    </offers>
  </shop>
</yml_catalog>
"""


class _FakeResp:
    status_code = 200

    def iter_content(self, chunk_size=1024):
        yield SAMPLE_YML.encode("utf-8")

    def close(self):
        pass


class _FakeSession:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, *a, **kw):
        return _FakeResp()


class TestV675ShopKzAndWebClassify(unittest.TestCase):
    def test_shopkz_yml_extracts_categories_vendor_and_params(self):
        from scrapers.shopkz import ShopKzScraper

        scraper = ShopKzScraper()
        with patch("scrapers.shopkz.requests.Session", return_value=_FakeSession()):
            res = scraper.scrape_yml("https://shop.kz/bitrix/catalog_export/yandex.php")

        self.assertEqual(len(res), 1)
        it = res[0]
        self.assertEqual(it["category"], "Смартфоны")
        self.assertEqual(it["category_path"], "Смартфоны и гаджеты / Сотовые телефоны / Смартфоны")
        self.assertEqual(it["brand"], "Tecno Mobile")
        self.assertEqual(it["model"], "Camon 12")
        self.assertEqual(it["vendor_code"], "CC7-BLUE-64")
        self.assertEqual(it["specs"]["Диагональ экрана"], "6.52 дюйм")
        self.assertEqual(it["specs"]["Оперативная память"], "4 ГБ")
        self.assertEqual(it["specs"]["Бренд"], "Tecno Mobile")

    def test_classification_prompt_includes_web_search_hints(self):
        import product_classification as pc

        p = pc.prompt(
            {"title": "BF2402-H610", "source_facts": [], "catalog_facts": []},
            [{"id": "laptops", "name": "Ноутбуки", "parent_id": "electronics", "aliases": []}],
            [],
            web_hints=[{"title": "Wintek BF2402 моноблок 23.8", "snippet": "Моноблок ПК на чипсете H610"}],
        )
        self.assertIn("web_search_hints", p)
        self.assertIn("Wintek BF2402", p)

    def test_classification_uses_web_search_when_ai_unsure(self):
        import product_classification as pc

        calls = []

        async def fake_ask(prompt_text):
            calls.append(prompt_text)
            if "web_search_hints" not in prompt_text:
                return {"category_id": None, "confidence": 0.2, "reason": "Непонятный артикул"}
            return {"category_id": "monitors", "confidence": 0.97, "reason": "По интернет-поиску это монитор 27 дюймов"}

        tmp = tempfile.TemporaryDirectory()
        prev = os.environ.get("DATA_DIR")
        os.environ["DATA_DIR"] = tmp.name
        try:
            import importlib
            import config
            importlib.reload(config)
            from database import get_connection, init_db
            from repositories.schema_v2 import init_schema_v2
            from repositories.classification_repo import ClassificationRepository
            from repositories.category_repo import CategoryRepository

            init_db()
            conn = get_connection()
            init_schema_v2(conn)
            conn.execute(
                "INSERT OR IGNORE INTO categories(id, parent_id, name, icon, aliases_json, attributes_schema_json, search_priority, is_active, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("electronics", None, "Электроника", "📱", "[]", "{}", 100, 1, "2026-12-20", "2026-12-20"),
            )
            conn.execute(
                "INSERT OR IGNORE INTO categories(id, parent_id, name, icon, aliases_json, attributes_schema_json, search_priority, is_active, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("monitors", "electronics", "Мониторы", "🖥", "[]", "{}", 85, 1, "2026-12-20", "2026-12-20"),
            )
            conn.execute(
                "INSERT INTO canonical_products(id, canonical_key, title, category, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                ("p_sku_1", "sku_bf2402", "XYZ-2700QHD", "Электроника", "2026-12-20", "2026-12-20"),
            )
            conn.commit()
            conn.close()

            class _DummyClassifier:
                def classify_rules(self, title):
                    return None

            with patch.object(
                pc,
                "lookup_web_context",
                new=AsyncMock(return_value=[{"title": "XYZ-2700QHD 27 inch QHD Monitor", "snippet": "IPS игровой монитор 27 дюймов"}]),
            ):
                stats = asyncio.run(pc.tick(get_connection, fake_ask, "test-model", _DummyClassifier(), limit=1, pause=0))

            self.assertEqual(stats["web_assisted"], 1)
            self.assertEqual(stats["applied"], 1)
            self.assertEqual(len(calls), 2)
        finally:
            if prev is None:
                os.environ.pop("DATA_DIR", None)
            else:
                os.environ["DATA_DIR"] = prev
            tmp.cleanup()
