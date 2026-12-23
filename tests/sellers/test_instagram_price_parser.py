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

    def test_ig07_promo_intro_short_subheaders_sim_and_next_line_colors(self):
        caption = """
Друзья, поступление iPhone 18 серии в наличии!

18 Pro
eSIM:
256GB — 790 000 тг
(Desert / Black / White)
512GB — 910 000 тг
Цвета: чёрный, серебристый

18 Pro Max
SIM+eSIM:
256GB — 910 000 тг
Deep Blue / Cosmic Orange
512GB — 1 140 000 тг
1TB — 1 140 000 тг (eSIM)
"""
        items = InstagramPriceParser.parse(caption, default_city="Астана")
        self.assertEqual(len(items), 5)

        # Ни одно название не содержит рекламного вступления «Друзья, поступление...»
        for it in items:
            self.assertNotIn("Друзья", it.title)
            self.assertNotIn("поступление", it.title.lower())
            self.assertNotIn("серии", it.title.lower())

        # 18 Pro vs 18 Pro Max чётко разделены, цвета с новой строки привязаны, SIM унаследован
        self.assertTrue(items[0].title.startswith("iPhone 18 Pro 256GB"))
        self.assertEqual(items[0].sim_config, "eSIM")
        self.assertEqual(items[0].color, "Desert / Black / White")

        self.assertTrue(items[1].title.startswith("iPhone 18 Pro 512GB"))
        self.assertEqual(items[1].price, 910000.0)
        self.assertEqual(items[1].color, "чёрный / серебристый")

        # Одинаковая цена 910 000 ₸ для другой модели (18 Pro Max 256GB) НЕ потерялась!
        self.assertTrue(items[2].title.startswith("iPhone 18 Pro Max 256GB"))
        self.assertEqual(items[2].sim_config, "SIM+eSIM")
        self.assertEqual(items[2].price, 910000.0)
        self.assertEqual(items[2].color, "Deep Blue / Cosmic Orange")

        # Одинаковая цена 1 140 000 ₸ для 512GB (SIM+eSIM) и 1TB (eSIM) — обе сохранены!
        self.assertEqual(items[3].storage, "512GB")
        self.assertEqual(items[3].price, 1140000.0)
        self.assertEqual(items[4].storage, "1TB")
        self.assertEqual(items[4].sim_config, "eSIM")
        self.assertEqual(items[4].price, 1140000.0)

    def test_ig08_32_line_control_price_list_preserves_all_32_items(self):
        """IG-08: 32 ценовые строки с повторяющимися ценами 910 000 и 1 140 000 для разных конфигураций."""
        blocks = [
            "Друзья, поступление iPhone 18 серии! Астана",
            "18 Pro",
            "eSIM:",
            "256GB Black — 780 000 тг",
            "256GB White — 785 000 тг",
            "256GB Desert — 790 000 тг",
            "256GB Natural — 790 000 тг",
            "512GB Black — 910 000 тг",
            "512GB White — 910 000 тг",
            "512GB Desert — 915 000 тг",
            "1TB Black — 1 140 000 тг",
            "SIM+eSIM:",
            "256GB Black — 810 000 тг",
            "256GB White — 815 000 тг",
            "256GB Desert — 820 000 тг",
            "256GB Natural — 820 000 тг",
            "512GB Black — 940 000 тг",
            "512GB White — 945 000 тг",
            "512GB Desert — 950 000 тг",
            "1TB Black — 1 170 000 тг",
            "18 Pro Max",
            "eSIM:",
            "256GB Black — 910 000 тг",
            "256GB White — 910 000 тг",
            "256GB Desert — 915 000 тг",
            "256GB Natural — 920 000 тг",
            "512GB Black — 1 140 000 тг",
            "512GB White — 1 140 000 тг",
            "512GB Desert — 1 145 000 тг",
            "1TB Black — 1 350 000 тг",
            "SIM+eSIM:",
            "256GB Black — 940 000 тг",
            "256GB White — 945 000 тг",
            "256GB Desert — 950 000 тг",
            "256GB Natural — 950 000 тг",
            "512GB Black — 1 170 000 тг",
            "512GB White — 1 175 000 тг",
            "512GB Desert — 1 180 000 тг",
            "1TB Black — 1 390 000 тг",
        ]
        items = InstagramPriceParser.parse("\n".join(blocks))
        self.assertEqual(len(items), 32)
        pro_count = sum(1 for i in items if i.title.startswith("iPhone 18 Pro ") and not i.title.startswith("iPhone 18 Pro Max"))
        promax_count = sum(1 for i in items if i.title.startswith("iPhone 18 Pro Max "))
        self.assertEqual(pro_count, 16)
        self.assertEqual(promax_count, 16)
        self.assertEqual(sum(1 for i in items if i.price == 910000.0), 4)
        self.assertEqual(sum(1 for i in items if i.price == 1140000.0), 3)

    def test_promo_intro_without_subheader_keeps_brand_family(self):
        """IG-07 регрессия: рекламное вступление без подзаголовка не должно терять модель."""
        items = InstagramPriceParser.parse(
            "Друзья, поступление iPhone 18 серии\n256GB — 645 000 тг\n512GB Black — 910 000 ₸"
        )
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].title, "iPhone 256GB")
        self.assertEqual(items[0].price, 645000.0)
        self.assertEqual(items[0].model_header, "iPhone")
        self.assertEqual(items[1].title, "iPhone 512GB Black")
        self.assertEqual(items[1].color, "Black")

    def test_ig09_rejects_down_payment_installment_and_monthly_payments(self):
        caption = """
iPhone 18 Pro 256GB
Рассрочка 32 000 тг в месяц
Первый взнос 100 000 тг
Первоначальный взнос 150 000 тг
Ежемесячный платёж 45 000 тг
Кредитный платеж 38 000 тг / мес
Предоплата 50 000 тг
Алғашқы жарна 80 000 тг
Айына 29 000 теңге
"""
        items = InstagramPriceParser.parse(caption)
        self.assertEqual(items, [])

    def test_ig11_natural_russian_and_kazakh_sim_headers(self):
        """IG-11: Естественные заголовки SIM из реального формата поста магазина."""
        caption = """
iPhone 18 Pro
С поддержкой физической сим-карты+e-sim, по цене:
256gb-770.000тг.
(Silver)
Без физической сим-карты,только e-sim+e-sim, по цене:
256gb-770.000тг.
(Silver)
"""
        items = InstagramPriceParser.parse(caption, default_city="Астана")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].storage, "256GB")
        self.assertEqual(items[0].sim_config, "SIM+eSIM")
        self.assertEqual(items[0].color, "Silver")
        self.assertEqual(items[0].price, 770000.0)

        self.assertEqual(items[1].storage, "256GB")
        self.assertEqual(items[1].sim_config, "eSIM")
        self.assertEqual(items[1].color, "Silver")
        self.assertEqual(items[1].price, 770000.0)

    def test_ig12_universal_colors_unknown_groups_and_promo_rejection(self):
        """IG-12: Универсальные цвета (Glacier, Burgundy, незнакомые составные) + отсев рекламы."""
        caption = """
iPhone 18 Pro
256gb-770.000тг.
(Silver,Glacier,Black)
256gb-770.000тг.
(Burgundy)
512gb-910.000тг. (Cosmic Mist, Velvet Plum)
1tb-1.140.000тг. (гарантия 1 год)
(бесплатная доставка по Астане)
(оригинал, в наличии)
"""
        items = InstagramPriceParser.parse(caption, default_city="Астана")
        self.assertEqual(len(items), 4)

        self.assertEqual(items[0].storage, "256GB")
        self.assertEqual(items[0].color, "Silver / Glacier / Black")
        self.assertEqual(items[0].price, 770000.0)

        self.assertEqual(items[1].storage, "256GB")
        self.assertEqual(items[1].color, "Burgundy")
        self.assertEqual(items[1].price, 770000.0)

        self.assertEqual(items[2].storage, "512GB")
        self.assertEqual(items[2].color, "Cosmic Mist / Velvet Plum")
        self.assertEqual(items[2].price, 910000.0)

        # Рекламные скобки не должны приниматься за цвет
        self.assertEqual(items[3].storage, "1TB")
        self.assertIsNone(items[3].color)
        self.assertEqual(items[3].price, 1140000.0)

    def test_ig13_full_32_line_control_price_list_verifies_every_field(self):
        """IG-13: Полный 32-строчный прайс в реальном формате с проверкой всех полей каждой строки."""
        specs = [
            ("iPhone 18 Pro", "С поддержкой физической сим-карты+e-sim, по цене:", "256gb-770.000тг.", "(Silver,Glacier,Black)", "256GB", "SIM+eSIM", "Silver / Glacier / Black", 770000.0),
            ("iPhone 18 Pro", None, "256gb-770.000тг.", "(Burgundy)", "256GB", "SIM+eSIM", "Burgundy", 770000.0),
            ("iPhone 18 Pro", None, "512gb-910.000тг.", "(Silver,Glacier)", "512GB", "SIM+eSIM", "Silver / Glacier", 910000.0),
            ("iPhone 18 Pro", None, "512gb-910.000тг.", "(Black,Burgundy)", "512GB", "SIM+eSIM", "Black / Burgundy", 910000.0),
            ("iPhone 18 Pro", None, "1tb-1.080.000тг.", "(Silver)", "1TB", "SIM+eSIM", "Silver", 1080000.0),
            ("iPhone 18 Pro", None, "1tb-1.090.000тг.", "(Glacier)", "1TB", "SIM+eSIM", "Glacier", 1090000.0),
            ("iPhone 18 Pro", None, "1tb-1.100.000тг.", "(Black)", "1TB", "SIM+eSIM", "Black", 1100000.0),
            ("iPhone 18 Pro", None, "1tb-1.140.000тг.", "(Burgundy)", "1TB", "SIM+eSIM", "Burgundy", 1140000.0),
            ("iPhone 18 Pro", "Без физической сим-карты,только e-sim+e-sim, по цене:", "256gb-740.000тг.", "(Silver,Glacier)", "256GB", "eSIM", "Silver / Glacier", 740000.0),
            ("iPhone 18 Pro", None, "256gb-740.000тг.", "(Black,Burgundy)", "256GB", "eSIM", "Black / Burgundy", 740000.0),
            ("iPhone 18 Pro", None, "256gb-770.000тг.", "(Silver)", "256GB", "eSIM", "Silver", 770000.0),
            ("iPhone 18 Pro", None, "512gb-880.000тг.", "(Glacier)", "512GB", "eSIM", "Glacier", 880000.0),
            ("iPhone 18 Pro", None, "512gb-890.000тг.", "(Burgundy)", "512GB", "eSIM", "Burgundy", 890000.0),
            ("iPhone 18 Pro", None, "512gb-910.000тг.", "(Black)", "512GB", "eSIM", "Black", 910000.0),
            ("iPhone 18 Pro", None, "1tb-1.050.000тг.", "(Silver,Black)", "1TB", "eSIM", "Silver / Black", 1050000.0),
            ("iPhone 18 Pro", None, "1tb-1.060.000тг.", "(Glacier,Burgundy)", "1TB", "eSIM", "Glacier / Burgundy", 1060000.0),
            ("iPhone 18 Pro Max", "С поддержкой физической сим-карты+e-sim, по цене:", "256gb-850.000тг.", "(Silver,Glacier)", "256GB", "SIM+eSIM", "Silver / Glacier", 850000.0),
            ("iPhone 18 Pro Max", None, "256gb-850.000тг.", "(Black,Burgundy)", "256GB", "SIM+eSIM", "Black / Burgundy", 850000.0),
            ("iPhone 18 Pro Max", None, "256gb-910.000тг.", "(Cosmic Orange)", "256GB", "SIM+eSIM", "Cosmic Orange", 910000.0),
            ("iPhone 18 Pro Max", None, "512gb-980.000тг.", "(Silver)", "512GB", "SIM+eSIM", "Silver", 980000.0),
            ("iPhone 18 Pro Max", None, "512gb-990.000тг.", "(Glacier)", "512GB", "SIM+eSIM", "Glacier", 990000.0),
            ("iPhone 18 Pro Max", None, "512gb-1.010.000тг.", "(Burgundy)", "512GB", "SIM+eSIM", "Burgundy", 1010000.0),
            ("iPhone 18 Pro Max", None, "1tb-1.140.000тг.", "(Silver,Black)", "1TB", "SIM+eSIM", "Silver / Black", 1140000.0),
            ("iPhone 18 Pro Max", None, "1tb-1.140.000тг.", "(Glacier,Burgundy)", "1TB", "SIM+eSIM", "Glacier / Burgundy", 1140000.0),
            ("iPhone 18 Pro Max", "Без физической сим-карты,только e-sim+e-sim, по цене:", "256gb-810.000тг.", "(Silver)", "256GB", "eSIM", "Silver", 810000.0),
            ("iPhone 18 Pro Max", None, "256gb-820.000тг.", "(Glacier)", "256GB", "eSIM", "Glacier", 820000.0),
            ("iPhone 18 Pro Max", None, "256gb-830.000тг.", "(Burgundy)", "256GB", "eSIM", "Burgundy", 830000.0),
            ("iPhone 18 Pro Max", None, "512gb-940.000тг.", "(Silver,Black)", "512GB", "eSIM", "Silver / Black", 940000.0),
            ("iPhone 18 Pro Max", None, "512gb-950.000тг.", "(Glacier,Burgundy)", "512GB", "eSIM", "Glacier / Burgundy", 950000.0),
            ("iPhone 18 Pro Max", None, "1tb-1.110.000тг.", "(Silver)", "1TB", "eSIM", "Silver", 1110000.0),
            ("iPhone 18 Pro Max", None, "1tb-1.120.000тг.", "(Glacier)", "1TB", "eSIM", "Glacier", 1120000.0),
            ("iPhone 18 Pro Max", None, "1tb-1.140.000тг.", "(Burgundy)", "1TB", "eSIM", "Burgundy", 1140000.0),
        ]
        lines = ["Друзья, поступление iPhone 18 серии в наличии! Астана"]
        prev_model = None
        for model, sim_hdr, price_ln, color_ln, *_ in specs:
            if model != prev_model:
                lines.append(model.replace("iPhone ", ""))
                prev_model = model
            if sim_hdr:
                lines.append(sim_hdr)
            lines.append(price_ln)
            lines.append(color_ln)

        items = InstagramPriceParser.parse("\n".join(lines), default_city="Астана")
        self.assertEqual(len(items), 32)
        for idx, (item, spec) in enumerate(zip(items, specs)):
            model, _sim_hdr, _pl, _cl, exp_storage, exp_sim, exp_color, exp_price = spec
            with self.subTest(row=idx + 1, model=model, storage=exp_storage, sim=exp_sim, color=exp_color):
                self.assertTrue(
                    item.title.startswith(f"{model} {exp_storage}"),
                    f"row {idx + 1}: unexpected title {item.title!r}",
                )
                self.assertEqual(item.storage, exp_storage)
                self.assertEqual(item.sim_config, exp_sim)
                self.assertEqual(item.color, exp_color)
                self.assertEqual(item.price, exp_price)

    def test_ig14_sim_section_preserved_across_models_and_reset_on_new_brand(self):
        """IG-14: SIM-контекст сохраняется при смене модели (семейство→SIM→модель) и сбрасывается на новом бренде."""
        # 1. Контрольный пример Codex с пустыми строками
        caption_spaced = """
Друзья, поступление iPhone 18 серии:

С поддержкой физической сим-карты+e-sim, по цене:

18 Pro
256gb-770.000тг.
(Silver)

18 Pro Max
256gb-850.000тг.
(Glacier)

Без физической сим-карты,только e-sim+e-sim, по цене:

18 Pro
256gb-770.000тг.
(Silver)

📱 Samsung Galaxy S25 Ultra
12/256GB — 580 000 тг
"""
        items = InstagramPriceParser.parse(caption_spaced, default_city="Астана")
        self.assertEqual(len(items), 4)
        self.assertEqual(items[0].title, "iPhone 18 Pro 256GB SIM+eSIM Silver")
        self.assertEqual(items[0].sim_config, "SIM+eSIM")
        self.assertEqual(items[0].price, 770000.0)

        self.assertEqual(items[1].title, "iPhone 18 Pro Max 256GB SIM+eSIM Glacier")
        self.assertEqual(items[1].sim_config, "SIM+eSIM")
        self.assertEqual(items[1].price, 850000.0)

        self.assertEqual(items[2].title, "iPhone 18 Pro 256GB eSIM Silver")
        self.assertEqual(items[2].sim_config, "eSIM")
        self.assertEqual(items[2].price, 770000.0)

        # Независимый блок другого бренда НЕ наследует eSIM от iPhone
        self.assertTrue(items[3].title.startswith("Samsung Galaxy S25 Ultra"))
        self.assertIsNone(items[3].sim_config)
        self.assertEqual(items[3].price, 580000.0)

        # 2. Без пустых строк + сокращённые заголовки SIM+eSIM: / eSIM:
        caption_compact = (
            "Друзья, поступление iPhone 18 серии:\n"
            "SIM+eSIM:\n"
            "18 Pro\n"
            "256gb-770.000тг.\n"
            "(Silver)\n"
            "eSIM:\n"
            "18 Pro\n"
            "256gb-770.000тг.\n"
            "(Silver)\n"
        )
        items_compact = InstagramPriceParser.parse(caption_compact, default_city="Астана")
        self.assertEqual(len(items_compact), 2)
        self.assertEqual(items_compact[0].sim_config, "SIM+eSIM")
        self.assertEqual(items_compact[1].sim_config, "eSIM")

    def test_ig14_real_post_order_32_rows_16_sim_esim_and_16_esim(self):
        """IG-14: Реальный порядок публикации (семейство → SIM → модель → память → цена → цвет): 16 SIM+eSIM + 16 eSIM."""
        sim_esim_rows = [
            ("18 Pro", "256gb-770.000тг.", "(Silver,Glacier,Black)", "iPhone 18 Pro", "256GB", "Silver / Glacier / Black", 770000.0),
            ("18 Pro", "256gb-770.000тг.", "(Burgundy)", "iPhone 18 Pro", "256GB", "Burgundy", 770000.0),
            ("18 Pro", "512gb-910.000тг.", "(Silver,Glacier)", "iPhone 18 Pro", "512GB", "Silver / Glacier", 910000.0),
            ("18 Pro", "512gb-910.000тг.", "(Black,Burgundy)", "iPhone 18 Pro", "512GB", "Black / Burgundy", 910000.0),
            ("18 Pro", "1tb-1.080.000тг.", "(Silver)", "iPhone 18 Pro", "1TB", "Silver", 1080000.0),
            ("18 Pro", "1tb-1.090.000тг.", "(Glacier)", "iPhone 18 Pro", "1TB", "Glacier", 1090000.0),
            ("18 Pro", "1tb-1.100.000тг.", "(Black)", "iPhone 18 Pro", "1TB", "Black", 1100000.0),
            ("18 Pro", "1tb-1.140.000тг.", "(Burgundy)", "iPhone 18 Pro", "1TB", "Burgundy", 1140000.0),
            ("18 Pro Max", "256gb-850.000тг.", "(Silver,Glacier)", "iPhone 18 Pro Max", "256GB", "Silver / Glacier", 850000.0),
            ("18 Pro Max", "256gb-850.000тг.", "(Black,Burgundy)", "iPhone 18 Pro Max", "256GB", "Black / Burgundy", 850000.0),
            ("18 Pro Max", "256gb-910.000тг.", "(Cosmic Orange)", "iPhone 18 Pro Max", "256GB", "Cosmic Orange", 910000.0),
            ("18 Pro Max", "512gb-980.000тг.", "(Silver)", "iPhone 18 Pro Max", "512GB", "Silver", 980000.0),
            ("18 Pro Max", "512gb-990.000тг.", "(Glacier)", "iPhone 18 Pro Max", "512GB", "Glacier", 990000.0),
            ("18 Pro Max", "512gb-1.010.000тг.", "(Burgundy)", "iPhone 18 Pro Max", "512GB", "Burgundy", 1010000.0),
            ("18 Pro Max", "1tb-1.140.000тг.", "(Silver,Black)", "iPhone 18 Pro Max", "1TB", "Silver / Black", 1140000.0),
            ("18 Pro Max", "1tb-1.140.000тг.", "(Glacier,Burgundy)", "iPhone 18 Pro Max", "1TB", "Glacier / Burgundy", 1140000.0),
        ]
        esim_rows = [
            ("18 Pro", "256gb-740.000тг.", "(Silver,Glacier)", "iPhone 18 Pro", "256GB", "Silver / Glacier", 740000.0),
            ("18 Pro", "256gb-740.000тг.", "(Black,Burgundy)", "iPhone 18 Pro", "256GB", "Black / Burgundy", 740000.0),
            ("18 Pro", "256gb-770.000тг.", "(Silver)", "iPhone 18 Pro", "256GB", "Silver", 770000.0),
            ("18 Pro", "512gb-880.000тг.", "(Glacier)", "iPhone 18 Pro", "512GB", "Glacier", 880000.0),
            ("18 Pro", "512gb-890.000тг.", "(Burgundy)", "iPhone 18 Pro", "512GB", "Burgundy", 890000.0),
            ("18 Pro", "512gb-910.000тг.", "(Black)", "iPhone 18 Pro", "512GB", "Black", 910000.0),
            ("18 Pro", "1tb-1.050.000тг.", "(Silver,Black)", "iPhone 18 Pro", "1TB", "Silver / Black", 1050000.0),
            ("18 Pro", "1tb-1.060.000тг.", "(Glacier,Burgundy)", "iPhone 18 Pro", "1TB", "Glacier / Burgundy", 1060000.0),
            ("18 Pro Max", "256gb-810.000тг.", "(Silver)", "iPhone 18 Pro Max", "256GB", "Silver", 810000.0),
            ("18 Pro Max", "256gb-820.000тг.", "(Glacier)", "iPhone 18 Pro Max", "256GB", "Glacier", 820000.0),
            ("18 Pro Max", "256gb-830.000тг.", "(Burgundy)", "iPhone 18 Pro Max", "256GB", "Burgundy", 830000.0),
            ("18 Pro Max", "512gb-940.000тг.", "(Silver,Black)", "iPhone 18 Pro Max", "512GB", "Silver / Black", 940000.0),
            ("18 Pro Max", "512gb-950.000тг.", "(Glacier,Burgundy)", "iPhone 18 Pro Max", "512GB", "Glacier / Burgundy", 950000.0),
            ("18 Pro Max", "1tb-1.110.000тг.", "(Silver)", "iPhone 18 Pro Max", "1TB", "Silver", 1110000.0),
            ("18 Pro Max", "1tb-1.120.000тг.", "(Glacier)", "iPhone 18 Pro Max", "1TB", "Glacier", 1120000.0),
            ("18 Pro Max", "1tb-1.140.000тг.", "(Burgundy)", "iPhone 18 Pro Max", "1TB", "Burgundy", 1140000.0),
        ]

        lines = ["Друзья, поступление iPhone 18 серии:", ""]
        expected = []
        for sim_hdr, sim_val, group_rows in [
            ("С поддержкой физической сим-карты+e-sim, по цене:", "SIM+eSIM", sim_esim_rows),
            ("Без физической сим-карты,только e-sim+e-sim, по цене:", "eSIM", esim_rows),
        ]:
            lines.append(sim_hdr)
            lines.append("")
            prev_short = None
            for short_m, price_ln, color_ln, full_m, exp_st, exp_col, exp_pr in group_rows:
                if short_m != prev_short:
                    lines.append(short_m)
                    prev_short = short_m
                lines.append(price_ln)
                lines.append(color_ln)
                expected.append((full_m, exp_st, sim_val, exp_col, exp_pr))
            lines.append("")

        items = InstagramPriceParser.parse("\n".join(lines), default_city="Астана")
        self.assertEqual(len(items), 32)
        self.assertEqual(sum(1 for it in items if it.sim_config == "SIM+eSIM"), 16)
        self.assertEqual(sum(1 for it in items if it.sim_config == "eSIM"), 16)
        for idx, (item, (full_m, exp_st, exp_sim, exp_col, exp_pr)) in enumerate(zip(items, expected)):
            with self.subTest(row=idx + 1, model=full_m, sim=exp_sim, storage=exp_st, color=exp_col):
                self.assertTrue(item.title.startswith(f"{full_m} {exp_st}"), f"row {idx + 1}: {item.title!r}")
                self.assertEqual(item.storage, exp_st)
                self.assertEqual(item.sim_config, exp_sim)
                self.assertEqual(item.color, exp_col)
                self.assertEqual(item.price, exp_pr)

    def test_ig14_contact_phone_resets_sim_context_in_all_formats(self):
        """IG-14: Контактный номер телефона в любом формате сбрасывает контекст SIM для следующего блока."""
        phone_variants = [
            "+77001234567",
            "+7 700 123 45 67",
            "+7 (700) 123-45-67",
            "Телефон: +7 700 123-45-67",
            "+77172123456",
            "+7 (7172) 123-456",
            "+7 (7172) 12-34-56",
            "Телефон: +7 (7172) 123-456",
            "+7 (727) 250-12-34",
            "8 (7252) 45-67-89",
            "+7 (7212) 12-34-56",
            "+7 (71722) 1-23-45",
        ]
        for phone_line in phone_variants:
            with self.subTest(phone=phone_line):
                caption = (
                    "Друзья, поступление iPhone 18 серии:\n"
                    "SIM+eSIM:\n"
                    "18 Pro\n"
                    "256GB — 770 000 тг\n"
                    f"{phone_line}\n"
                    "iPhone 18 Pro Max\n"
                    "512GB — 930 000 тг\n"
                )
                items = InstagramPriceParser.parse(caption, default_city="Астана")
                self.assertEqual(len(items), 2)
                self.assertEqual(items[0].title, "iPhone 18 Pro 256GB SIM+eSIM")
                self.assertEqual(items[0].sim_config, "SIM+eSIM")
                self.assertEqual(items[0].price, 770000.0)

                self.assertEqual(items[1].title, "iPhone 18 Pro Max 512GB")
                self.assertIsNone(items[1].sim_config)
                self.assertEqual(items[1].price, 930000.0)

    def test_ig14_prices_and_skus_not_mistaken_for_phones(self):
        """IG-14: Цены, диапазоны цен и артикулы не должны ошибочно приниматься за телефоны."""
        caption = (
            "iPhone 18 Pro\n"
            "SIM+eSIM:\n"
            "256GB (A7700123456) — 770 000 тг\n"
            "512GB — 77 000 - 850 000 тг\n"
            "1TB (EAN 4607001234567) — 1 140 000 тг\n"
        )
        items = InstagramPriceParser.parse(caption, default_city="Астана")
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0].sim_config, "SIM+eSIM")
        self.assertEqual(items[0].price, 770000.0)
        self.assertEqual(items[2].sim_config, "SIM+eSIM")
        self.assertEqual(items[2].price, 1140000.0)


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

    def test_ig15_server_ingest_rejects_false_prices_and_keeps_vision(self):
        """IG-15 (P0): Серверный ingest_source() не должен записывать первый взнос и ежемесячный платёж в offers/историю."""
        import sqlite3
        from types import SimpleNamespace
        from domain.social_connector import FetchedPost, SocialPlatform
        from domain.social_pipeline import SocialOfferPipeline
        from domain.social_content import ContentObservation
        from repositories import init_schema_v2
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

        # 1. Только ложные цены (первый взнос 100 000 тг и 32 000 тг в месяц) -> 0 offers, 0 price history
        false_posts = [
            FetchedPost(
                post_id="IG15_DOWN_PAYMENT",
                text="iPhone 18 Pro 256GB — первый взнос 100 000 тг",
                media_urls=[],
                published_at="2026-12-23T10:00:00+00:00",
                platform=SocialPlatform.INSTAGRAM,
                channel_handle="mobilnik_astana",
                post_url="https://www.instagram.com/p/IG15_DOWN_PAYMENT/",
            ),
            FetchedPost(
                post_id="IG15_MONTHLY",
                text="iPhone 18 Pro 256GB — 32 000 тг в месяц",
                media_urls=[],
                published_at="2026-12-23T10:05:00+00:00",
                platform=SocialPlatform.INSTAGRAM,
                channel_handle="mobilnik_astana",
                post_url="https://www.instagram.com/p/IG15_MONTHLY/",
            ),
        ]
        # Предпросмотр тоже должен возвращать 0
        for fp in false_posts:
            self.assertEqual(InstagramPriceParser.parse(fp.text), [])

        res_false = social_ingest.ingest_source(
            src,
            connector=SimpleNamespace(fetch=lambda _h: false_posts),
            conn=db,
            now_iso="2026-12-23T11:00:00+00:00",
        )
        self.assertEqual(res_false.offers, 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offers").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0], 0)

        # 2. Vision/OCR остаётся независимым даже когда текстовый парсер Instagram вернул []
        obs_vision = ContentObservation(
            id="obs_ig15_vision",
            channel_id=src.channel_id,
            seller_id=src.seller_id,
            text="iPhone 18 Pro 256GB — первый взнос 100 000 тг",
            raw_metadata={
                "platform": "instagram",
                "post_url": "https://www.instagram.com/p/IG15_VISION/",
                "vision_items": [
                    {
                        "title": "iPhone 18 Pro 256GB Silver",
                        "price": 770000,
                        "currency": "KZT",
                        "city": "Астана",
                        "confidence": 0.95,
                    }
                ],
            },
            post_id="IG15_VISION",
            observed_at="2026-12-23T11:10:00+00:00",
            expires_at="2026-12-30T11:10:00+00:00",
        )
        pipeline = SocialOfferPipeline(db)
        vision_offers = pipeline.process_observation_sync(obs_vision)
        self.assertEqual(len(vision_offers), 1)
        self.assertEqual(vision_offers[0].price, 770000.0)
        db.close()

    def test_ig16_price_and_phone_on_same_line_preview_and_ingest_match(self):
        """IG-16: Цена и телефон в одной строке распознаются и в предпросмотре, и при серверном импорте, а контекст сбрасывается."""
        import sqlite3
        from types import SimpleNamespace
        from domain.social_connector import FetchedPost, SocialPlatform
        from repositories import init_schema_v2
        from repositories.social_source_repo import SocialSourceRepository
        import social_ingest

        single_line = "iPhone 18 Pro 256GB — 770 000 тг +7 (7172) 123-456"
        preview_single = InstagramPriceParser.parse(single_line, default_city="Астана")
        self.assertEqual(len(preview_single), 1)
        self.assertEqual(preview_single[0].title, "iPhone 18 Pro 256GB")
        self.assertEqual(preview_single[0].price, 770000.0)

        # После строки с ценой и телефоном контекст SIM сбрасывается для следующего блока
        multi_text = (
            "Друзья, поступление iPhone 18 серии:\n"
            "SIM+eSIM:\n"
            "18 Pro\n"
            "256GB — 770 000 тг +7 (7172) 123-456\n"
            "iPhone 18 Pro Max\n"
            "512GB — 930 000 тг\n"
        )
        preview_multi = InstagramPriceParser.parse(multi_text, default_city="Астана")
        self.assertEqual(len(preview_multi), 2)
        self.assertEqual(preview_multi[0].title, "iPhone 18 Pro 256GB SIM+eSIM")
        self.assertEqual(preview_multi[0].sim_config, "SIM+eSIM")
        self.assertEqual(preview_multi[0].price, 770000.0)
        self.assertEqual(preview_multi[1].title, "iPhone 18 Pro Max 512GB")
        self.assertIsNone(preview_multi[1].sim_config)
        self.assertEqual(preview_multi[1].price, 930000.0)

        # Проверяем идентичность поведения при полном серверном ingest_source()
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
        post = FetchedPost(
            post_id="IG16_INLINE_PHONE",
            text=single_line,
            media_urls=[],
            published_at="2026-12-23T10:00:00+00:00",
            platform=SocialPlatform.INSTAGRAM,
            channel_handle="mobilnik_astana",
            post_url="https://www.instagram.com/p/IG16_INLINE_PHONE/",
        )
        res = social_ingest.ingest_source(
            src,
            connector=SimpleNamespace(fetch=lambda _h: [post]),
            conn=db,
            now_iso="2026-12-23T11:00:00+00:00",
        )
        self.assertEqual(res.offers, 1)
        rows = db.execute("SELECT price FROM offers").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(float(rows[0]["price"]), 770000.0)
        db.close()

    def test_ig17_minimal_sim_and_color_variants_do_not_overwrite_price(self):
        """IG-17 (P0): SIM+eSIM (770 000) и eSIM (730 000) сохраняются как 2 разных предложения без подмены цены."""
        import json
        import sqlite3
        from types import SimpleNamespace
        from domain.social_connector import FetchedPost, SocialPlatform
        from repositories import init_schema_v2
        from repositories.social_source_repo import SocialSourceRepository
        import social_ingest

        caption = (
            "Друзья, поступление iPhone 18 серии:\n"
            "SIM+eSIM:\n"
            "18 Pro\n"
            "256GB — 770 000 тг\n"
            "(Silver)\n"
            "256GB — 770 000 тг\n"
            "(Burgundy)\n"
            "eSIM:\n"
            "18 Pro\n"
            "256GB — 730 000 тг\n"
            "(Silver)\n"
        )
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
        post = FetchedPost(
            post_id="IG17_MIN",
            text=caption,
            media_urls=[],
            published_at="2026-12-23T10:00:00+00:00",
            platform=SocialPlatform.INSTAGRAM,
            channel_handle="mobilnik_astana",
            post_url="https://www.instagram.com/p/IG17_MIN/",
        )
        res = social_ingest.ingest_source(
            src,
            connector=SimpleNamespace(fetch=lambda _h: [post]),
            conn=db,
            now_iso="2026-12-23T11:00:00+00:00",
        )
        self.assertEqual(res.offers, 3)

        rows = db.execute("SELECT id, product_id, price, old_price, raw_payload_json FROM offers WHERE is_active = 1").fetchall()
        self.assertEqual(len(rows), 3)
        by_variant = {}
        for r in rows:
            payload = json.loads(r["raw_payload_json"] or "{}")
            v = payload.get("variant") or {}
            by_variant[(v.get("sim_config"), v.get("color"))] = (float(r["price"]), r["old_price"])

        self.assertEqual(by_variant[("SIM+eSIM", "Silver")], (770000.0, None))
        self.assertEqual(by_variant[("SIM+eSIM", "Burgundy")], (770000.0, None))
        self.assertEqual(by_variant[("eSIM", "Silver")], (730000.0, None))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0], 3)
        db.close()

    def test_ig17_full_32_line_ingest_preserves_all_variants_history_and_order_invariance(self):
        """IG-17 (P0): Полный 32-строчный прайс через ingest_source(): 32 offers, 32 history,
        идемпотентность, точечное обновление 1 цены, независимость от порядка строк."""
        import json
        import sqlite3
        from types import SimpleNamespace
        from domain.social_connector import FetchedPost, SocialPlatform
        from repositories import init_schema_v2
        from repositories.social_source_repo import SocialSourceRepository
        import social_ingest

        sim_esim_rows = [
            ("18 Pro", "256gb-770.000тг.", "(Silver,Glacier,Black)", "256GB", "Silver / Glacier / Black", 770000.0),
            ("18 Pro", "256gb-770.000тг.", "(Burgundy)", "256GB", "Burgundy", 770000.0),
            ("18 Pro", "512gb-910.000тг.", "(Silver,Glacier)", "512GB", "Silver / Glacier", 910000.0),
            ("18 Pro", "512gb-910.000тг.", "(Black,Burgundy)", "512GB", "Black / Burgundy", 910000.0),
            ("18 Pro", "1tb-1.080.000тг.", "(Silver)", "1TB", "Silver", 1080000.0),
            ("18 Pro", "1tb-1.090.000тг.", "(Glacier)", "1TB", "Glacier", 1090000.0),
            ("18 Pro", "1tb-1.100.000тг.", "(Black)", "1TB", "Black", 1100000.0),
            ("18 Pro", "1tb-1.140.000тг.", "(Burgundy)", "1TB", "Burgundy", 1140000.0),
            ("18 Pro Max", "256gb-850.000тг.", "(Silver,Glacier)", "256GB", "Silver / Glacier", 850000.0),
            ("18 Pro Max", "256gb-850.000тг.", "(Black,Burgundy)", "256GB", "Black / Burgundy", 850000.0),
            ("18 Pro Max", "256gb-910.000тг.", "(Cosmic Orange)", "256GB", "Cosmic Orange", 910000.0),
            ("18 Pro Max", "512gb-980.000тг.", "(Silver)", "512GB", "Silver", 980000.0),
            ("18 Pro Max", "512gb-990.000тг.", "(Glacier)", "512GB", "Glacier", 990000.0),
            ("18 Pro Max", "512gb-1.010.000тг.", "(Burgundy)", "512GB", "Burgundy", 1010000.0),
            ("18 Pro Max", "1tb-1.140.000тг.", "(Silver,Black)", "1TB", "Silver / Black", 1140000.0),
            ("18 Pro Max", "1tb-1.140.000тг.", "(Glacier,Burgundy)", "1TB", "Glacier / Burgundy", 1140000.0),
        ]
        esim_rows = [
            ("18 Pro", "256gb-730.000тг.", "(Silver,Glacier)", "256GB", "Silver / Glacier", 730000.0),
            ("18 Pro", "256gb-730.000тг.", "(Black,Burgundy)", "256GB", "Black / Burgundy", 730000.0),
            ("18 Pro", "256gb-740.000тг.", "(Silver)", "256GB", "Silver", 740000.0),
            ("18 Pro", "512gb-880.000тг.", "(Glacier)", "512GB", "Glacier", 880000.0),
            ("18 Pro", "512gb-890.000тг.", "(Burgundy)", "512GB", "Burgundy", 890000.0),
            ("18 Pro", "512gb-910.000тг.", "(Black)", "512GB", "Black", 910000.0),
            ("18 Pro", "1tb-1.050.000тг.", "(Silver,Black)", "1TB", "Silver / Black", 1050000.0),
            ("18 Pro", "1tb-1.060.000тг.", "(Glacier,Burgundy)", "1TB", "Glacier / Burgundy", 1060000.0),
            ("18 Pro Max", "256gb-810.000тг.", "(Silver)", "256GB", "Silver", 810000.0),
            ("18 Pro Max", "256gb-820.000тг.", "(Glacier)", "256GB", "Glacier", 820000.0),
            ("18 Pro Max", "256gb-830.000тг.", "(Burgundy)", "256GB", "Burgundy", 830000.0),
            ("18 Pro Max", "512gb-940.000тг.", "(Silver,Black)", "512GB", "Silver / Black", 940000.0),
            ("18 Pro Max", "512gb-950.000тг.", "(Glacier,Burgundy)", "512GB", "Glacier / Burgundy", 950000.0),
            ("18 Pro Max", "1tb-1.110.000тг.", "(Silver)", "1TB", "Silver", 1110000.0),
            ("18 Pro Max", "1tb-1.120.000тг.", "(Glacier)", "1TB", "Glacier", 1120000.0),
            ("18 Pro Max", "1tb-1.140.000тг.", "(Burgundy)", "1TB", "Burgundy", 1140000.0),
        ]

        def build_caption(groups):
            lines = ["Друзья, поступление iPhone 18 серии! Астана", ""]
            for sim_hdr, rows in groups:
                lines.append(sim_hdr)
                lines.append("")
                prev_m = None
                for short_m, price_ln, color_ln, *_ in rows:
                    if short_m != prev_m:
                        lines.append(short_m)
                        prev_m = short_m
                    lines.append(price_ln)
                    lines.append(color_ln)
                lines.append("")
            return "\n".join(lines)

        caption_v1 = build_caption([
            ("С поддержкой физической сим-карты+e-sim, по цене:", sim_esim_rows),
            ("Без физической сим-карты,только e-sim+e-sim, по цене:", esim_rows),
        ])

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
            post_id="IG17_CTRL_32",
            text=caption_v1,
            media_urls=[],
            published_at="2026-12-23T10:00:00+00:00",
            platform=SocialPlatform.INSTAGRAM,
            channel_handle="mobilnik_astana",
            post_url="https://www.instagram.com/p/IG17_CTRL_32/",
        )

        # 1. Первичный импорт: 32 offers, 32 offer_price_history, без искусственного размножения canonical_products
        r1 = social_ingest.ingest_source(
            src,
            connector=SimpleNamespace(fetch=lambda _h: [post_v1]),
            conn=db,
            now_iso="2026-12-23T11:00:00+00:00",
        )
        self.assertEqual(r1.offers, 32)
        offers_v1 = db.execute(
            "SELECT id, product_id, external_sku, price, old_price, raw_payload_json FROM offers WHERE is_active = 1"
        ).fetchall()
        self.assertEqual(len(offers_v1), 32)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0], 32)
        canonical_cnt = db.execute("SELECT COUNT(*) FROM canonical_products").fetchone()[0]
        self.assertGreaterEqual(canonical_cnt, 6)
        self.assertLess(canonical_cnt, 32)

        sku_to_id_v1 = {}
        sim_counts = {"SIM+eSIM": 0, "eSIM": 0}
        for row in offers_v1:
            self.assertIsNone(row["old_price"])
            payload = json.loads(row["raw_payload_json"] or "{}")
            v = payload.get("variant") or {}
            sim_counts[v.get("sim_config")] += 1
            sku_to_id_v1[row["external_sku"]] = row["id"]
        self.assertEqual(sim_counts, {"SIM+eSIM": 16, "eSIM": 16})

        # 2. Повторный импорт того же поста: без дублей и без лишней истории
        r2 = social_ingest.ingest_source(
            src,
            connector=SimpleNamespace(fetch=lambda _h: [post_v1]),
            conn=db,
            now_iso="2026-12-23T12:00:00+00:00",
        )
        self.assertEqual(r2.unchanged, 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offers WHERE is_active = 1").fetchone()[0], 32)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0], 32)

        # 3. Изменение цены ТОЛЬКО одной комплектации (SIM+eSIM 18 Pro 256GB Burgundy: 770k -> 755k)
        sim_esim_edited = list(sim_esim_rows)
        sim_esim_edited[1] = ("18 Pro", "256gb-755.000тг.", "(Burgundy)", "256GB", "Burgundy", 755000.0)
        caption_v2 = build_caption([
            ("С поддержкой физической сим-карты+e-sim, по цене:", sim_esim_edited),
            ("Без физической сим-карты,только e-sim+e-sim, по цене:", esim_rows),
        ])
        post_v2 = FetchedPost(
            post_id="IG17_CTRL_32",
            text=caption_v2,
            media_urls=[],
            published_at="2026-12-23T10:00:00+00:00",
            platform=SocialPlatform.INSTAGRAM,
            channel_handle="mobilnik_astana",
            post_url="https://www.instagram.com/p/IG17_CTRL_32/",
        )
        r3 = social_ingest.ingest_source(
            src,
            connector=SimpleNamespace(fetch=lambda _h: [post_v2]),
            conn=db,
            now_iso="2026-12-23T13:00:00+00:00",
        )
        self.assertEqual(r3.updated, 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offers WHERE is_active = 1").fetchone()[0], 32)
        # Ровно 1 новая запись истории для изменившейся комплектации (32 + 1 = 33)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0], 33)
        # Проверяем, что изменилась только Burgundy SIM+eSIM 256GB, а Silver/Glacier/Black SIM+eSIM осталась 770 000
        offers_v2 = db.execute("SELECT id, external_sku, price, old_price, raw_payload_json FROM offers WHERE is_active = 1").fetchall()
        for row in offers_v2:
            self.assertEqual(row["id"], sku_to_id_v1[row["external_sku"]])
            self.assertIsNone(row["old_price"])
            v = (json.loads(row["raw_payload_json"] or "{}")).get("variant") or {}
            if v.get("model_header") == "iPhone 18 Pro" and v.get("storage") == "256GB" and v.get("sim_config") == "SIM+eSIM":
                if v.get("color") == "Burgundy":
                    self.assertEqual(float(row["price"]), 755000.0)
                elif v.get("color") == "Silver / Glacier / Black":
                    self.assertEqual(float(row["price"]), 770000.0)

        # 4. Перестановка порядка блоков и моделей в публикации не меняет external_sku и offer.id
        caption_reordered = build_caption([
            ("Без физической сим-карты,только e-sim+e-sim, по цене:", list(reversed(esim_rows))),
            ("С поддержкой физической сим-карты+e-sim, по цене:", list(reversed(sim_esim_edited))),
        ])
        post_v3 = FetchedPost(
            post_id="IG17_CTRL_32",
            text=caption_reordered,
            media_urls=[],
            published_at="2026-12-23T10:00:00+00:00",
            platform=SocialPlatform.INSTAGRAM,
            channel_handle="mobilnik_astana",
            post_url="https://www.instagram.com/p/IG17_CTRL_32/",
        )
        social_ingest.ingest_source(
            src,
            connector=SimpleNamespace(fetch=lambda _h: [post_v3]),
            conn=db,
            now_iso="2026-12-23T14:00:00+00:00",
        )
        offers_v3 = db.execute("SELECT id, external_sku FROM offers WHERE is_active = 1").fetchall()
        self.assertEqual(len(offers_v3), 32)
        self.assertEqual({r["external_sku"]: r["id"] for r in offers_v3}, sku_to_id_v1)
        # Цены не менялись — лишней истории не добавилось
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0], 33)
        db.close()

    def test_ig17_telegram_multiline_price_list_preserves_all_variants(self):
        """IG-17/IG-20: Многострочный прайс в Telegram сохраняет все варианты SIM и цветов как отдельные offers."""
        import json
        import sqlite3
        from types import SimpleNamespace
        from domain.social_connector import FetchedPost, SocialPlatform
        from repositories import init_schema_v2
        from repositories.social_source_repo import SocialSourceRepository
        import social_ingest

        caption = (
            "iPhone 18 Pro\n"
            "SIM+eSIM:\n"
            "256GB — 770 000 тг\n"
            "(Silver)\n"
            "256GB — 770 000 тг\n"
            "(Burgundy)\n"
            "eSIM:\n"
            "256GB — 730 000 тг\n"
            "(Silver)\n"
        )
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        init_schema_v2(db)
        src = SocialSourceRepository(db).add_source(
            platform=SocialPlatform.TELEGRAM,
            handle="mobilnik_tg_test",
            url="https://t.me/mobilnik_tg_test",
            seller_id="seller_tg_test",
            channel_id="chan_tg_test",
        )
        post = FetchedPost(
            post_id="1001",
            text=caption,
            media_urls=[],
            published_at="2026-12-23T10:00:00+00:00",
            platform=SocialPlatform.TELEGRAM,
            channel_handle="mobilnik_tg_test",
            post_url="https://t.me/mobilnik_tg_test/1001",
        )
        res = social_ingest.ingest_source(
            src,
            connector=SimpleNamespace(fetch=lambda _h: [post]),
            conn=db,
            now_iso="2026-12-23T11:00:00+00:00",
        )
        self.assertEqual(res.offers, 3)
        rows = db.execute("SELECT price, raw_payload_json FROM offers WHERE is_active = 1").fetchall()
        self.assertEqual(len(rows), 3)
        seen = {
            ((json.loads(r["raw_payload_json"] or "{}").get("variant") or {}).get("sim_config"),
             (json.loads(r["raw_payload_json"] or "{}").get("variant") or {}).get("color")): float(r["price"])
            for r in rows
        }
        self.assertEqual(seen[("SIM+eSIM", "Silver")], 770000.0)
        self.assertEqual(seen[("SIM+eSIM", "Burgundy")], 770000.0)
        self.assertEqual(seen[("eSIM", "Silver")], 730000.0)
        db.close()

    def test_ig18_ai_router_registers_social_price_parse_and_skips_ai_on_rules_hit(self):
        """IG-18: Задача social_price_parse зарегистрирована в ai_router; при успехе правил ИИ не вызывается."""
        import asyncio
        from unittest.mock import AsyncMock, patch
        import ai_router
        from domain.instagram_price_parser import parse_with_ai_router_async

        cfg = ai_router.task_config("social_price_parse")
        self.assertEqual(cfg["audience"], ai_router.INTERNAL)
        self.assertFalse(cfg["fallback"])
        self.assertGreaterEqual(cfg["cache_ttl"], 3600)

        structured = "iPhone 18 Pro\n256GB — 770 000 тг\n(Silver)"
        with patch("ai_router.run", new_callable=AsyncMock) as mock_run:
            res = asyncio.run(parse_with_ai_router_async(structured, default_city="Астана", allow_ai=True))
            mock_run.assert_not_called()
        self.assertEqual(res["source"], "deterministic")
        self.assertFalse(res["ai_used"])
        self.assertEqual(len(res["items"]), 1)
        self.assertEqual(res["items"][0].price, 770000.0)

    def test_ig19_ai_fallback_blocks_down_payments_hallucinations_and_accepts_grounded_text(self):
        """IG-19: Валидатор ответа ИИ пропускает реальные цены из нестандартного текста, но отсекает
        галлюцинации, первый взнос, ежемесячный платёж и выдуманный SIM."""
        import json
        from domain.instagram_price_parser import parse_with_ai_fallback

        # Нестандартный разговорный текст (правила вернут []), содержащий реальную цену 730 тыс и ложные взносы
        tricky_text = (
            "Отдаём запечатанный айфон 18 про на двести пятьдесят шесть гигов, цвет Glacier, "
            "отдадим за 730 тыс.\n"
            "Первый взнос 100 000 тг\n"
            "Рассрочка 32 000 тг в месяц\n"
        )
        self.assertEqual(InstagramPriceParser.parse(tricky_text), [])

        def fake_ai(_prompt: str) -> str:
            return json.dumps([
                {"title": "iPhone 18 Pro 256GB Glacier", "price": 730000, "storage": "256GB", "color": "Glacier", "sim_config": "eSIM"},
                {"title": "iPhone 18 Pro 256GB", "price": 555000},  # галлюцинация (нет в тексте)
                {"title": "iPhone 18 Pro 256GB", "price": 100000},  # первый взнос
                {"title": "iPhone 18 Pro 256GB", "price": 32000},   # ежемесячный платёж
            ])

        items = parse_with_ai_fallback(tricky_text, default_city="Астана", ai_ask=fake_ai)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].price, 730000.0)
        self.assertEqual(items[0].color, "Glacier")
        self.assertEqual(items[0].source_kind, "ai_fallback")
        # В тексте нет упоминания SIM/eSIM — выдуманный ИИ sim_config должен быть сброшен в None
        self.assertIsNone(items[0].sim_config)

    def test_ig20_async_pipeline_uses_ai_fallback_and_handles_ai_unavailable(self):
        """IG-20: SocialOfferPipeline.process_observation_async() вызывает ai_router при пустых правилах,
        сохраняет валидный вариант в БД и безопасно деградирует при AIUnavailable."""
        import asyncio
        import sqlite3
        from unittest.mock import AsyncMock, patch
        import ai_router
        from domain.social_content import ContentObservation
        from domain.social_pipeline import SocialOfferPipeline
        from repositories import init_schema_v2

        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        init_schema_v2(db)
        pipeline = SocialOfferPipeline(db)

        obs = ContentObservation(
            id="obs_ig20_ai",
            seller_id="seller_ig20",
            channel_id="chan_ig20",
            post_id="IG20_POST",
            text="Ребята, отдаём свежий айфон 18 про на двести пятьдесят шесть, цвет Glacier, цена 730 тыс, Астана",
            raw_metadata={"platform": "instagram", "post_url": "https://www.instagram.com/p/IG20_POST/"},
            observed_at="2026-12-23T11:00:00+00:00",
            expires_at="2026-12-30T11:00:00+00:00",
        )

        # 1. ИИ доступен через ai_router -> валидирует и сохраняет 1 Offer в БД
        async def fake_router_run(task, prompt, *, validate=None, **_kwargs):
            self.assertEqual(task, "social_price_parse")
            self.assertIn("<<<ПОСТ_МАГАЗИНА>>>", prompt)
            raw = [{"title": "iPhone 18 Pro 256GB Glacier", "price": 730000, "storage": "256GB", "color": "Glacier"}]
            return {
                "result": validate(raw) if validate else raw,
                "source": "local",
                "provider": "local",
                "model": "qwen3.5:9b",
                "fallback_used": False,
            }

        with patch("ai_router.run", side_effect=fake_router_run), \
             patch("domain.vision_extraction.VisionExtractionEngine.extract_from_observation_async", new_callable=AsyncMock, return_value=[]):
            offers = asyncio.run(pipeline.process_observation_async(obs))

        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].price, 730000.0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offers WHERE is_active = 1").fetchone()[0], 1)

        # 2. ИИ недоступен (AIUnavailable) -> безопасный возврат [] без падения
        obs2 = ContentObservation(
            id="obs_ig20_unavail",
            seller_id="seller_ig20",
            channel_id="chan_ig20",
            post_id="IG20_POST_2",
            text="Отдаём айфон 18 про макс за 850 тыс, Астана",
            raw_metadata={"platform": "instagram", "post_url": "https://www.instagram.com/p/IG20_POST_2/"},
            observed_at="2026-12-23T11:05:00+00:00",
            expires_at="2026-12-30T11:05:00+00:00",
        )
        with patch("ai_router.run", side_effect=ai_router.AIUnavailable("off")), \
             patch("domain.vision_extraction.VisionExtractionEngine.extract_from_observation_async", new_callable=AsyncMock, return_value=[]):
            offers2 = asyncio.run(pipeline.process_observation_async(obs2))
        self.assertEqual(offers2, [])
        db.close()

    def test_ig23_exact_number_grounding_cross_model_and_hallucinated_specs_to_moderation(self):
        """IG-23 (P0): Исключает 70000 внутри 770000, перенос цены между моделями и выдуманные
        характеристики; неподтверждённые позиции направляются в rejected (модерация)."""
        from domain.instagram_price_parser import (
            _price_grounded_in_text,
            _validate_ai_price_payload_detailed,
        )

        text = (
            "iPhone 18 Pro 256GB (Silver) — 770 000 тг\n"
            "iPhone 18 Pro Max 512GB (Glacier) — 980 000 тг\n"
        )
        # 70000 НЕ должно матчиться как подстрока внутри 770000
        self.assertFalse(_price_grounded_in_text(70000.0, text))
        self.assertTrue(_price_grounded_in_text(770000.0, text))
        self.assertTrue(_price_grounded_in_text(980000.0, text))

        ai_rows = [
            # 1. Подстроковая галлюцинация 70000 внутри 770000
            {"title": "iPhone 18 Pro 256GB", "price": 70000, "storage": "256GB"},
            # 2. Перенос цены 770000 с 18 Pro на 18 Pro Max
            {"title": "iPhone 18 Pro Max 256GB", "price": 770000, "model_header": "iPhone 18 Pro Max", "storage": "256GB"},
            # 3. Выдуманная память 512GB для строки с 256GB (770000)
            {"title": "iPhone 18 Pro 512GB", "price": 770000, "model_header": "iPhone 18 Pro", "storage": "512GB"},
            # 4. Выдуманный цвет Purple (в окне 770000 только Silver)
            {"title": "iPhone 18 Pro 256GB Purple", "price": 770000, "model_header": "iPhone 18 Pro", "storage": "256GB", "color": "Purple"},
            # 5. Полностью подтверждённая позиция
            {"title": "iPhone 18 Pro 256GB Silver", "price": 770000, "model_header": "iPhone 18 Pro", "storage": "256GB", "color": "Silver"},
        ]
        verified, rejected = _validate_ai_price_payload_detailed(ai_rows, text, default_city="Астана")
        self.assertEqual(len(verified), 1)
        self.assertEqual(verified[0].price, 770000.0)
        self.assertEqual(verified[0].color, "Silver")

        self.assertEqual(len(rejected), 4)
        reasons = {r["reason"] for r in rejected}
        self.assertIn("price_not_grounded", reasons)
        self.assertIn("price_model_mismatch", reasons)
        self.assertIn("hallucinated_storage", reasons)
        self.assertIn("hallucinated_color", reasons)
        self.assertTrue(all(r.get("needs_moderation") is True for r in rejected))

    def test_ig24_partial_parse_triggers_ai_and_merges_in_async_pipeline(self):
        """IG-24 (P1): При частичном разборе вызывается ИИ, подтверждённые позиции объединяются
        с результатами правил без дублей, а спорные уходят в ai_rejected."""
        import asyncio
        import sqlite3
        from unittest.mock import AsyncMock, patch
        from domain.instagram_price_parser import parse_with_ai_router_async
        from domain.social_content import ContentObservation
        from domain.social_pipeline import SocialOfferPipeline
        from repositories import init_schema_v2

        mixed_text = (
            "iPhone 18 Pro 256GB (Silver) — 770 000 тг\n"
            "Также отдаём запечатанный айфон 18 про макс на 512 гигов, цвет Glacier, за 980 тыс\n"
        )

        async def fake_router_run(task, prompt, *, validate=None, **_kwargs):
            self.assertEqual(task, "social_price_parse")
            raw = [
                # Дубль уже разобранной правилами позиции
                {"title": "iPhone 18 Pro 256GB Silver", "price": 770000, "model_header": "iPhone 18 Pro", "storage": "256GB", "color": "Silver"},
                # Неразобранная правилами позиция
                {"title": "iPhone 18 Pro Max 512GB Glacier", "price": 980000, "model_header": "iPhone 18 Pro Max", "storage": "512GB", "color": "Glacier"},
                # Ложная подстроковая цена — должна уйти в rejected
                {"title": "iPhone 18 Pro 256GB", "price": 70000, "storage": "256GB"},
            ]
            return {
                "result": validate(raw) if validate else raw,
                "source": "local",
                "provider": "local",
                "model": "qwen3.5:9b",
                "fallback_used": False,
            }

        with patch("ai_router.run", side_effect=fake_router_run):
            res = asyncio.run(parse_with_ai_router_async(mixed_text, default_city="Астана", allow_ai=True))

        self.assertTrue(res["partial_parse"])
        self.assertEqual(res["source"], "hybrid")
        self.assertEqual(res["rules_count"], 1)
        self.assertEqual(res["ai_added_count"], 1)
        self.assertEqual(len(res["items"]), 2)
        self.assertEqual(res["rejected_count"], 1)

        # Проверяем полный асинхронный SocialOfferPipeline
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        init_schema_v2(db)
        pipeline = SocialOfferPipeline(db)
        obs = ContentObservation(
            id="obs_ig24_partial",
            seller_id="seller_ig24",
            channel_id="chan_ig24",
            post_id="IG24_POST",
            text=mixed_text,
            raw_metadata={"platform": "instagram", "post_url": "https://www.instagram.com/p/IG24_POST/"},
            observed_at="2026-12-23T11:00:00+00:00",
            expires_at="2026-12-30T11:00:00+00:00",
        )
        with patch("ai_router.run", side_effect=fake_router_run), \
             patch("domain.vision_extraction.VisionExtractionEngine.extract_from_observation_async", new_callable=AsyncMock, return_value=[]):
            offers = asyncio.run(pipeline.process_observation_async(obs))

        self.assertEqual(len(offers), 2)
        prices = sorted(o.price for o in offers)
        self.assertEqual(prices, [770000.0, 980000.0])
        self.assertEqual(len(obs.raw_metadata.get("ai_rejected") or []), 1)
        db.close()

    def test_ig25_reordered_color_groups_preserve_offer_id_sku_and_history(self):
        """IG-25 (P1): Перестановка порядка цветов в цветовой группе сохраняет offer.id,
        external_sku и количество записей в offer_price_history."""
        import sqlite3
        from types import SimpleNamespace
        from domain.social_connector import FetchedPost, SocialPlatform
        from repositories import init_schema_v2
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
            post_id="IG25_COLORS",
            text="iPhone 18 Pro\nSIM+eSIM:\n256gb-770.000тг.\n(Silver,Glacier,Black)\n",
            media_urls=[],
            published_at="2026-12-23T10:00:00+00:00",
            platform=SocialPlatform.INSTAGRAM,
            channel_handle="mobilnik_astana",
            post_url="https://www.instagram.com/p/IG25_COLORS/",
        )
        social_ingest.ingest_source(
            src,
            connector=SimpleNamespace(fetch=lambda _h: [post_v1]),
            conn=db,
            now_iso="2026-12-23T11:00:00+00:00",
        )
        row1 = db.execute("SELECT id, external_sku, price FROM offers WHERE is_active = 1").fetchone()
        self.assertIsNotNone(row1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0], 1)

        # Повторный импорт с переставленными цветами: (Black, Silver, Glacier)
        post_v2 = FetchedPost(
            post_id="IG25_COLORS",
            text="iPhone 18 Pro\nSIM+eSIM:\n256gb-770.000тг.\n(Black, Silver, Glacier)\n",
            media_urls=[],
            published_at="2026-12-23T10:00:00+00:00",
            platform=SocialPlatform.INSTAGRAM,
            channel_handle="mobilnik_astana",
            post_url="https://www.instagram.com/p/IG25_COLORS/",
        )
        social_ingest.ingest_source(
            src,
            connector=SimpleNamespace(fetch=lambda _h: [post_v2]),
            conn=db,
            now_iso="2026-12-23T12:00:00+00:00",
        )
        rows2 = db.execute("SELECT id, external_sku, price FROM offers WHERE is_active = 1").fetchall()
        self.assertEqual(len(rows2), 1)
        self.assertEqual(rows2[0]["id"], row1["id"])
        self.assertEqual(rows2[0]["external_sku"], row1["external_sku"])
        self.assertEqual(float(rows2[0]["price"]), 770000.0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM offer_price_history").fetchone()[0], 1)
        db.close()

    def test_ig23_verified_title_strips_unconfirmed_specs(self):
        """IG-23: Неподтверждённые SIM и регион исключаются из итогового title, собранного из проверенных полей."""
        from domain.instagram_price_parser import _validate_ai_price_payload_detailed

        text = "Отдаём запечатанный айфон 18 про на 256 гб, цвет Glacier, цена 730 тысяч тенге, Астана"
        ai_rows = [
            {
                "title": "iPhone 18 Pro 256GB eSIM Glacier LL/A",
                "model_header": "iPhone 18 Pro",
                "price": 730000,
                "storage": "256GB",
                "color": "Glacier",
                "sim_config": "eSIM",
                "region_or_kit": "LL/A",
            }
        ]
        verified, rejected = _validate_ai_price_payload_detailed(ai_rows, text, default_city="Астана")
        self.assertEqual(len(verified), 1)
        self.assertEqual(rejected, [])
        self.assertIsNone(verified[0].sim_config)
        self.assertIsNone(verified[0].region_or_kit)
        self.assertEqual(verified[0].title, "iPhone 18 Pro 256GB Glacier")
        self.assertNotIn("esim", verified[0].title.lower())
        self.assertNotIn("ll/a", verified[0].title.lower())

    def test_ig24_thousands_word_forms_ru_and_kz_in_partial_parse(self):
        """IG-24: Числовые формы «730 тысяч тенге», «730 тыс.», «730 тысяч», «730 мың», «730 мың теңге»
        распознаются при проверке цены и запускают частичный разбор через ИИ."""
        import asyncio
        from unittest.mock import patch
        from domain.instagram_price_parser import (
            _has_unparsed_commercial_lines,
            _price_grounded_in_text,
            parse_with_ai_router_async,
        )

        forms = [
            "Отдаём айфон 18 про 256 гб цвет Glacier за 730 тысяч тенге",
            "Отдаём айфон 18 про 256 гб цвет Glacier за 730 тыс.",
            "Отдаём айфон 18 про 256 гб цвет Glacier за 730 тысяч",
            "Жаңа айфон 18 про 256 гб түсі Glacier бағасы 730 мың",
            "Жаңа айфон 18 про 256 гб түсі Glacier бағасы 730 мың теңге",
        ]
        for line in forms:
            with self.subTest(line=line):
                self.assertTrue(_price_grounded_in_text(730000.0, line))
                full = f"iPhone 18 Pro Max 512GB (Silver) — 980 000 тг\n{line}\n"
                rules = InstagramPriceParser.parse(full, default_city="Астана")
                self.assertEqual(len(rules), 1)
                self.assertTrue(_has_unparsed_commercial_lines(full, rules))

        # Полный цикл частичного разбора с «730 тысяч тенге»
        partial_post = (
            "iPhone 18 Pro Max 512GB (Silver) — 980 000 тг\n"
            "Отдаём запечатанный айфон 18 про на 256 гб, цвет Glacier, за 730 тысяч тенге\n"
        )

        async def fake_run(task, prompt, *, validate=None, **_kwargs):
            raw = {"items": [
                {"title": "iPhone 18 Pro 256GB Glacier", "model_header": "iPhone 18 Pro", "price": 730000, "storage": "256GB", "color": "Glacier"}
            ]}
            return {"result": validate(raw) if validate else raw, "source": "local", "provider": "local", "model": "qwen3.5:9b", "fallback_used": False}

        with patch("ai_router.run", side_effect=fake_run):
            res = asyncio.run(parse_with_ai_router_async(partial_post, default_city="Астана", allow_ai=True))
        self.assertTrue(res["partial_parse"])
        self.assertEqual(res["source"], "hybrid")
        self.assertEqual(res["rules_count"], 1)
        self.assertEqual(res["ai_added_count"], 1)
        self.assertEqual(sorted(it.price for it in res["items"]), [730000.0, 980000.0])


if __name__ == "__main__":
    unittest.main()
