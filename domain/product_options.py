"""Параметры товара, которые покупатель выбирает внутри карточки.

В выдаче одна карточка, а исполнения различаются внутри неё. Новый параметр — ещё одна запись
в _EXTRACTORS: поле offer["options"] и выбор на странице подхватят его сами.
"""
from __future__ import annotations

import html
import re
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple

import product_key

# Подарок — маркетинг, а не другой товар. Явный: «+ подарок», «+ акция 4 подарка», «+ чехол в подарок».
_EXPLICIT_GIFT_RE = re.compile(
    r"\s*\+\s*(?:(?:акци\w*\s*)?(?:\d+\s*)?подар\w*\s*(?P<rest>.*)|(?P<named>[^+]*?)\s+в\s+подарок\b.*)$",
    re.I,
)
# «Товар + другой товар» — всегда подарок: покупатель сам решает, нужен ли он. Исключение — то, что товаром
# не является: связь и исполнение («+ Cellular», «+ монтажный комплект»), числа («2 двери + 2 ящика»), цвет.
_NOT_A_PRODUCT_RE = re.compile(
    r"^(?:\d|cellular|lte|wi-?fi|bluetooth|[345]g\b|монтажн|установк|беспроводн|проводн|аккумуляторн|сетев|"
    r"sport\s+(?:band|loop)|milanese|trail\s+loop|alpine\s+loop|ocean\s+band|band\b|loop\b|дуб\b)",
    re.I,
)
_PLUS_RE = re.compile(r"\s+\+\s+")
# Состав одного товара, а не второй товар: наборы, продукты, парфюмерия и косметика
_COMPOSITE_RE = re.compile(
    r"^\W*(?:набор|подарочн|печень|конфет|шоколад|карамел|мармелад|торт|чай|кофе|сок|напиток|йогурт|крем|шампунь|"
    r"парфюм|духи|туалетн|happy box)|\bнабор\b|atomiser|/\s*molecule",
    re.I,
)
_BRACKETS_RE = re.compile(r"\[[^\]]*\]|\([^)]*\)")
_MEMORY_PAIR_RE = re.compile(r"\d+\s*/\s*\d+\s*(?:гб|gb|тб|tb)", re.I)


def split_explicit_gift(title: Any) -> Tuple[str, Optional[str]]:
    """(название без подарка, что дарят; пустая строка, если не сказано) или (название, None)."""
    text = html.unescape(str(title or "")).strip()  # магазины присылают плюс и как &#43;
    found = _EXPLICIT_GIFT_RE.search(text)
    if not found or found.start() == 0:
        return text, None
    return text[:found.start()].strip(), (found.group("rest") or found.group("named") or "").strip()


def split_added_product(title: Any) -> Tuple[str, Optional[str]]:
    """Как split_explicit_gift, но и для «Товар + другой товар» без слова «подарок»."""
    main, gift = split_explicit_gift(title)
    if gift is None and _COMPOSITE_RE.search(main):
        return main, None
    # Плюс внутри скобок относится к характеристикам: «[проводная + беспроводная]»
    if _PLUS_RE.search(_BRACKETS_RE.sub(" ", main)) is None:
        return main, gift
    parts = _PLUS_RE.split(main)
    # Первая часть с товаром после плюса; всё, что перед ней, — само исполнение («GPS + Cellular 49 мм»)
    cut = next((i for i, part in enumerate(parts) if i and not _NOT_A_PRODUCT_RE.match(part)), None)
    if cut is None:
        return main, gift
    head = " + ".join(parts[:cut])
    added = parts[cut:]
    if re.match(r"комплект\b", head, re.I):
        head = re.sub(r"^комплект\s+", "", head, flags=re.I)
        # В «Комплекте» порядок случаен: главный товар тот, у кого указана память («Buds + Galaxy S26 8/256Gb»)
        phone = next((part for part in added if _MEMORY_PAIR_RE.search(part)), None)
        if phone and not _MEMORY_PAIR_RE.search(head):
            added = [head] + [part for part in added if part is not phone]
            head = phone
    extra = " + ".join(added)
    return head.strip(), f"{extra} + {gift}" if gift else extra.strip()


# Значение, подпись, образец цвета, основы русских и английских написаний
_COLORS: List[Tuple[str, str, str, str]] = [
    ("black", "Чёрный", "#1f2328", r"ч[её]рн\w*|black|jet\s*black|jetblack|onyx|obsidian|midnight\s*black|charcoal"),
    ("white", "Белый", "#ffffff", r"бел(?:ый|ая|ое|ые|ого|ую)|white|icy\s*white"),
    ("gray", "Серый", "#8a8f98", r"сер(?:ый|ая|ое|ые|ого|ую)|light\s*gr[ae]y|lightgr[ae]y|space\s*gr[ae]y|gr[ae]y|графит\w*|graphite"),
    ("silver", "Серебристый", "#c4c8cf", r"серебр\w*|silver|platinum"),
    ("gold", "Золотой", "#d4af37", r"золот\w*|gold"),
    ("blue", "Синий", "#2563eb", r"син(?:ий|яя|ее|ие|его|юю)|blue|navy|ultramarine"),
    ("lightblue", "Голубой", "#7cc4ef", r"голуб\w*|light\s*blue|sky\s*blue|ice\s*blue|icy\s*blue|icyblue|mist\s*blue|glacier(?:\s+blue)?"),
    ("turquoise", "Бирюзовый", "#14b8a6", r"бирюзов\w*|turquoise|teal|cyan"),
    ("green", "Зелёный", "#2e9e5b", r"зел[её]н\w*|green|мятн\w*|mint|sage|olive|lime"),
    ("red", "Красный", "#d92d20", r"красн\w*|red"),
    ("burgundy", "Бордовый", "#722f37", r"бордов\w*|вишн[её]в\w*|burgundy|maroon|bordeaux|wine"),
    ("pink", "Розовый", "#f29ac0", r"розов\w*|pink"),
    ("purple", "Фиолетовый", "#7c4dbd", r"фиолет\w*|лилов\w*|лавандов\w*|сиренев\w*|purple|violet|lavender|lilac"),
    ("yellow", "Жёлтый", "#f5c518", r"ж[её]лт\w*|yellow"),
    ("orange", "Оранжевый", "#f27a1a", r"оранж\w*|orange"),
    ("brown", "Коричневый", "#7a4f2c", r"коричн\w*|бронзов\w*|brown|bronze|copper|мокко|mocha"),
    ("beige", "Бежевый", "#e0cfb1", r"бежев\w*|beige|латте|кремов\w*|cream|ivory"),
    ("titanium", "Титановый", "#9c9a94", r"титанов\w*|titanium"),
    ("starlight", "Сияющая звезда", "#efe6d8", r"starlight|сияющ\w* звезд\w*"),
    ("midnight", "Тёмная ночь", "#1d2733", r"midnight|т[её]мн\w* ноч\w*"),
]
_COLOR_INFO = {value: (label, swatch) for value, label, swatch, _ in _COLORS}
_SHADE_PREFIX_RE = r"(?:(?:темно|тёмно|светло|ярко|нежно|бледно|глубоко|матово|насыщенно|небесно)-)?"
_COLOR_RES = [
    (value, re.compile(rf"(?<![\w-]){_SHADE_PREFIX_RE}(?:{words})(?![\w])", re.I))
    for value, _, _, words in _COLORS
]
# «черно-оранжевый»: первая часть составного цвета
_COMPOUND_PARTS = {"черно": "black", "чёрно": "black", "бело": "white", "серо": "gray", "сине": "blue",
                   "красно": "red", "зелено": "green", "золотисто": "gold", "розово": "pink"}
_COMPOUND_RE = re.compile(r"(?<![\w-])(" + "|".join(_COMPOUND_PARTS) + r")-(\w+)", re.I)


# Цвет ремешка и материал часов идут после корпуса: «Silver Aluminum case + Sport Band Black» — серебристые
_WATCH_CASE_RE = re.compile(r"\b(?:case|корпус\w*)\b", re.I)


def _extract_color(text: str) -> Optional[str]:
    case = _WATCH_CASE_RE.search(text)
    if case:
        text = text[:case.start()]
    compound = set()
    for match in _COMPOUND_RE.finditer(text):
        compound.add(_COMPOUND_PARTS[match.group(1).lower()])
        compound.update(value for value, regex in _COLOR_RES if regex.fullmatch(match.group(2)))
    if compound:
        return "+".join(sorted(compound))
    # Самая длинная фраза побеждает: "sky blue" это голубой, а не синий и голубой
    spans = sorted(((m.start(), m.end(), value) for value, regex in _COLOR_RES for m in regex.finditer(text)),
                   key=lambda item: (item[0], item[0] - item[1]))
    matches: List[Tuple[int, int, str]] = []
    for span in spans:
        if not matches or span[0] >= matches[-1][1]:
            matches.append(span)
    # Титан — материал: цветом считается, только если другого цвета нет
    painted = [m for m in matches if m[2] != "titanium"]
    matches = painted or matches
    if not matches:
        return None
    found = [matches[-1][2]]
    for current, following in zip(reversed(matches[:-1]), reversed(matches[1:])):
        gap = text[current[1]:following[0]]
        if not re.fullmatch(r"\s*/\s*", gap):
            break
        found.append(current[2])
    return "+".join(sorted(set(found)))


# R18-03 (аудит 18.11): слово цвета в бренде или серии — не цвет товара. «Black Shark … (Burgundy)»
# бордовый, а не чёрный; без маски все исполнения схлопывались в одну группу «чёрный».
_BRAND_COLOR_WORDS_RE = re.compile(
    r"\b(?:black\s*shark|black\s*(?:\+|&|and)?\s*decker|black\s*view|black\s*berry|black\s*diamond|"
    r"red\s*magic|red\s*dragon|orange\s*pi|blue\s*yeti|green\s*lion|white\s*shark|gold\s*star|"
    r"silver\s*crest|golden\s*rose|pink\s*panther)\b", re.I)


def _mask_brand_colors(text: str) -> str:
    return _BRAND_COLOR_WORDS_RE.sub(lambda m: " " * len(m.group(0)), text)


def title_color(title: Any) -> Optional[str]:
    """Цвет из названия: "black" или составной "black+orange"; None, если цвета нет.

    Магазины пишут цвет в конце, поэтому берётся последний: в «Black Shark GT3 серый» он серый.
    Слова подряд — один оттенок («Blue Black», «Sky Blue»), через дефис или косую черту — два цвета.
    Если вне скобок цвет не указан, проверяется содержимое скобок («iPhone 18 Pro (Burgundy)»).
    """
    main = _mask_brand_colors(split_added_product(title)[0] or "")
    return _extract_color(_BRACKETS_RE.sub(" ", main)) or _extract_color(main)


def _color_label(value: str) -> str:
    return " / ".join(_COLOR_INFO[part][0] for part in value.split("+"))


def _color_swatches(value: str) -> List[str]:
    return [_COLOR_INFO[part][1] for part in value.split("+")]


_EXTRACTORS: List[Tuple[str, str, Callable[[Any], Optional[str]], Callable[[str], str], Callable[[str], List[str]]]] = [
    ("color", "Цвет", title_color, _color_label, _color_swatches),
]


def offer_options(title: Any) -> Dict[str, str]:
    """Параметры одного предложения по его названию."""
    out = {}
    for key, _, extract, _, _ in _EXTRACTORS:
        value = extract(title)
        if value:
            out[key] = value
    return out


def build_options(offers: List[Any]) -> List[Dict[str, Any]]:
    """Параметры для выбора в карточке: только те, у которых есть хотя бы два значения."""
    result = []
    for key, label, _, value_label, swatches in _EXTRACTORS:
        groups: Dict[str, List[Any]] = {}
        for offer in offers:
            value = (offer.options or {}).get(key)
            if value:
                groups.setdefault(value, []).append(offer)
        if len(groups) < 2:
            continue
        values = []
        for value, items in groups.items():
            prices = [o.price for o in items if o.is_purchasable]
            values.append({
                "value": value,
                "label": value_label(value),
                "swatches": swatches(value),
                "offers_count": len(items),
                "min_price": min(prices) if prices else None,
            })
        values.sort(key=lambda v: v["label"])
        result.append({"id": key, "label": label, "values": values})
    return result


# Исполнения, которые в базе остаются отдельными товарами со своими ценами, но выбираются в одной
# карточке. Только там, где бренд и модель однозначны: у ноутбуков одно «MacBook Air 13» покрывает
# разные процессоры, и выбор памяти скрыл бы эту разницу.
FAMILY_PARAMS: Dict[str, Tuple[str, ...]] = {
    "Смартфоны": ("storage", "ram"),
    "Планшеты": ("storage", "ram"),
    "Смарт-часы": ("size",),
}
_FAMILY_LABELS = {"storage": "Память", "ram": "Оперативная память", "size": "Размер корпуса"}
_WATCH_SIZE_RE = re.compile(r"(?<![\d.,])(3[89]|4\d|5[0-5])\s?(?:мм|mm)(?![a-zа-я])", re.I)


# Запись «12/512Gb» и «16/1TB»: первое число всегда оперативная память в гигабайтах
_RAM_STORAGE_RE = re.compile(r"(?<![\w.])(\d+)\s*/\s*(\d+)\s*(гб|gb|тб|tb)(?![a-zа-я])", re.I)
# Слова, которые делают другую модель: Note 12 и Note 12 Pro+ — разные телефоны, хотя поле модели у них одно
_TIER_RE = re.compile(
    r"(?<![a-zа-я0-9])(pro|про|plus|плюс|max|макс|ultra|ультра|lite|лайт|mini|мини|air|fe|se|neo|prime|turbo|[45]g)(?![a-zа-я0-9])"
    r"|(?<=[a-zа-я0-9])(\+)",
    re.I,
)
_TIER_ALIASES = {"про": "pro", "плюс": "plus", "+": "plus", "макс": "max", "ультра": "ultra", "лайт": "lite", "мини": "mini"}


_IPHONE_E_TIER_RE = re.compile(r"(?:iphone|айфон)\s*1[5-9]\s*e(?![a-zа-я0-9])", re.I)


def model_tier(title: Any) -> frozenset:
    """Уточнения модели в названии: {"pro", "plus"}, а также {"e"} для iPhone 16e (TG-15)."""
    base = split_added_product(title)[0]
    found = [a or b for a, b in _TIER_RE.findall(base)]
    if _IPHONE_E_TIER_RE.search(base):
        found.append("e")
    return frozenset(_TIER_ALIASES.get(word.lower(), word.lower()) for word in found)


def _gigabytes(title: Any) -> List[float]:
    text = split_added_product(title)[0]
    paired = _RAM_STORAGE_RE.search(text)
    if paired:
        ram, storage, unit = float(paired.group(1)), float(paired.group(2)), paired.group(3).lower()
        return [ram, storage * 1024 if unit in ("тб", "tb") else storage]
    out = []
    for item in product_key.title_variants(text):
        unit = item["unit"]
        if unit in ("гб", "gb"):
            out.append(item["value"])
        elif unit in ("тб", "tb"):
            out.append(item["value"] * 1024)
    return out


def family_params(category: Any, title: Any) -> Dict[str, str]:
    """Параметры исполнения по названию: {"storage": "128", "ram": "6"}, значения в ГБ или мм."""
    wanted = FAMILY_PARAMS.get(str(category or ""), ())
    out: Dict[str, str] = {}
    if "storage" in wanted:
        sizes = sorted(set(_gigabytes(title)))
        if sizes and sizes[-1] >= 16:
            out["storage"] = f"{sizes[-1]:g}"
            if len(sizes) > 1 and sizes[0] <= 32:
                out["ram"] = f"{sizes[0]:g}"
    if "size" in wanted:
        found = _WATCH_SIZE_RE.search(split_added_product(title)[0])
        if found:
            out["size"] = found.group(1)
    return out


# Суббренды считаются брендом производителя, а в модели остаются: «Redmi Note 13» у Xiaomi и у Redmi — один телефон
_SUB_BRANDS = {"redmi": "xiaomi", "poco": "xiaomi"}
_MODEL_MEMORY_RE = re.compile(r"\d+\s*(?:гб|gb|тб|tb)\b", re.I)
_TITLE_SPEC_RE = re.compile(r"\d+\s*(?:гб|gb|тб|tb|мм|mm)(?![a-zа-я])", re.I)


def family_model(brand: Any, model: Any, title: Any) -> str:
    """Модель без цвета: магазины дописывают его к ней («Reno 14F Luminous», «Galaxy S26 sky»).

    С конца модели снимаются слова, которые в названии стоят после памяти или размера: там магазины пишут
    цвет, и он не всегда из словаря. Слова с цифрами и уточнения вроде Pro остаются: они меняют модель.
    """
    brand_word = str(brand or "").lower().strip()
    words = re.findall(r"[\w+]+", _MODEL_MEMORY_RE.sub(" ", str(model or "").lower()))
    main = split_added_product(title)[0].lower()
    specs = list(_TITLE_SPEC_RE.finditer(main))
    after_spec = set(re.findall(r"[\w+]+", main[specs[-1].end():])) if specs else set()
    while len(words) > 1:
        word = words[-1]
        if re.search(r"\d", word) or _TIER_RE.fullmatch(word):
            break
        if word not in after_spec and not title_color(word):
            break
        words.pop()
    # Название бренда в начале модели и суббренд: «Xiaomi Redmi 10» и «Redmi 10» — одно
    while len(words) > 1 and words[0] in (brand_word, _SUB_BRANDS.get(brand_word)):
        words.pop(0)
    if brand_word in _SUB_BRANDS and words[0] != brand_word:
        words.insert(0, brand_word)
    return " ".join(words)


def family_key(product: Any) -> Optional[Tuple[Any, ...]]:
    """Семейство товара или None, если объединять нельзя."""
    if product.category not in FAMILY_PARAMS or not product.brand or not product.model:
        return None
    if (product.item_kind or "device") != "device":
        return None
    brand = str(product.brand).lower().strip()
    return (_SUB_BRANDS.get(brand, brand), family_model(product.brand, product.model, product.title),
            product.category, model_tier(product.title))


def _family_label(param: str, value: str) -> str:
    number = float(value)
    if param == "size":
        return f"{value} мм"
    return f"{number / 1024:g} ТБ" if number >= 1024 else f"{value} ГБ"


def same_variant_ids(category: str, title: str, siblings: List[Dict[str, Any]]) -> List[str]:
    """Товары семейства того же исполнения: они отличаются только цветом, и их предложения — одна карточка.

    Если магазин не указал параметр, это не отличие: «256GB» и «8/256Gb» — одно исполнение.
    """
    current = family_params(category, title)
    tier = model_tier(title)
    out = []
    for row in siblings:
        params = family_params(category, row.get("title"))
        if model_tier(row.get("title")) != tier or not params or not current:
            continue
        shared = set(params) & set(current)
        if shared and all(params[p] == current[p] for p in shared):
            out.append(row["id"])
    return out


def build_family_options(current_id: str, category: str, title: str,
                         siblings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Параметры, значения которых ведут в карточки других исполнений той же модели."""
    current = family_params(category, title)
    tier = model_tier(title)
    rows = [{**s, "params": family_params(category, s.get("title"))} for s in siblings
            if model_tier(s.get("title")) == tier]
    result = []
    for param in FAMILY_PARAMS.get(category, ()):
        if param not in current:
            continue
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            if row["params"].get(param):
                groups.setdefault(row["params"][param], []).append(row)
        if len(groups) < 2:
            continue
        values = []
        for value, items in groups.items():
            def rank(row):
                same = sum(row["params"].get(p) == current.get(p) for p in current if p != param)
                return (row["id"] != current_id, -same, row.get("min_price") or float("inf"))
            prices = [r["min_price"] for r in items if r.get("min_price")]
            values.append({
                "value": value,
                "label": _family_label(param, value),
                "product_id": sorted(items, key=rank)[0]["id"],
                "min_price": min(prices) if prices else None,
                "current": value == current[param],
            })
        values.sort(key=lambda v: float(v["value"]))
        result.append({"id": param, "label": _FAMILY_LABELS[param], "values": values, "navigates": True})
    return result


def family_id(product: Any) -> Optional[str]:
    """Значение колонки canonical_products.family_id: по нему выдача объединяет исполнения."""
    key = family_key(product)
    if key is None:
        return None
    brand, model, category, tier = key
    return "|".join((brand, model, category, "+".join(sorted(tier))))


def refresh_family_ids(conn) -> int:
    """Пересчитывает семейства после сканирования и сортировки. Возвращает число изменённых товаров."""
    marks = ",".join("?" * len(FAMILY_PARAMS))
    rows = conn.execute(
        f"""SELECT id, title, brand, model, category, item_kind, family_id FROM canonical_products
            WHERE category IN ({marks}) OR family_id IS NOT NULL""",
        list(FAMILY_PARAMS),
    ).fetchall()
    updates = []
    for row in rows:
        product = SimpleNamespace(title=row[1], brand=row[2], model=row[3], category=row[4], item_kind=row[5])
        new_id = family_id(product)
        if new_id != row[6]:
            updates.append((new_id, row[0]))
    if updates:
        conn.executemany("UPDATE canonical_products SET family_id = ? WHERE id = ?", updates)
        conn.commit()
    return len(updates)


def mark_gifts(offers: List[Any]) -> bool:
    """Подарок и чистое название у предложений. Возвращает True, если подарок есть хотя бы у одного."""
    any_gift = False
    for offer in offers:
        main, gift = split_added_product(offer.title)
        if gift is not None:
            offer.title = main
            offer.gift = gift
            any_gift = True
    return any_gift
