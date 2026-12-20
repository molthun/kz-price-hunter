"""Тесты сокращения ложных попаданий в ручной разбор (review) в product_classification.py (v6.88.0)."""

from __future__ import annotations

import unittest

from product_classification import decision, prompt


SAMPLE_CATS = [
    {"id": "books_media", "name": "Книги и медиа", "parent_id": None, "aliases": []},
    {"id": "books", "name": "Книги", "parent_id": "books_media", "aliases": ["книга"]},
    {"id": "home", "name": "Дом и интерьер", "parent_id": None, "aliases": []},
    {"id": "decor", "name": "Текстиль и декор", "parent_id": "home", "aliases": ["штора"]},
    {"id": "electronics", "name": "Электроника", "parent_id": None, "aliases": []},
    {"id": "smartphones", "name": "Смартфоны", "parent_id": "electronics", "aliases": ["смартфон"]},
]


class TestClassificationReviewReduction(unittest.TestCase):
    def test_same_branch_parent_confirms_leaf_instead_of_review(self):
        # Книга уже в «Книги», модель ответила родителем books_media (0.9) -> сохраняем books, apply=True!
        res = decision(
            {"category_id": "books_media", "confidence": 0.9, "reason": "Художественная книга"},
            SAMPLE_CATS,
            current="Книги",
        )
        self.assertIsNotNone(res)
        self.assertEqual(res["category_id"], "books")
        self.assertTrue(res["apply"])

    def test_cross_branch_generic_low_conf_still_goes_to_review(self):
        # Перенос из Книги в Электроника с низкой уверенностью 0.88 -> всё ещё review!
        res = decision(
            {"category_id": "electronics", "confidence": 0.88, "reason": "Возможно электроника"},
            SAMPLE_CATS,
            current="Книги",
        )
        self.assertIsNotNone(res)
        self.assertFalse(res["apply"])

    def test_prompt_uses_only_leaf_categories(self):
        p = prompt(
            {"title": "Штора рулонная 160x170", "source_facts": [], "catalog_facts": []},
            SAMPLE_CATS,
            sources=["Текстиль и декор"],
        )
        # Листовые категории присутствуют, а корневые-контейнеры не отдаются как id выбора
        self.assertIn('"id": "books"', p)
        self.assertIn('"id": "decor"', p)
        self.assertNotIn('"id": "books_media"', p)
        self.assertNotIn('"id": "home"', p)


if __name__ == "__main__":
    unittest.main()
