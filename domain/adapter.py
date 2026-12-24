"""
Adapter layer mapping legacy scraper product dicts to KZ Price Hunter 2.0 entities.
Enables Zero-Downtime Dual-Write without modifying existing scraper implementations.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from domain.price_rules import finite_price, valid_old_price
from scrapers.base import clean_product_title
from domain.models import (
    Availability,
    CanonicalProduct,
    Channel,
    ChannelType,
    Condition,
    Offer,
    OfferPriceHistory,
    Seller,
    utc_now_iso,
)

logger = logging.getLogger("kz_price_hunter.domain.adapter")

from config import SHOP_KEYS

# Cyrillic transliteration mapping for deterministic slug creation
CYRILLIC_TO_LATIN = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo',
    'ж': 'zh', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm',
    'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u',
    'ф': 'f', 'х': 'kh', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'shch',
    'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
    'ә': 'ae', 'ғ': 'gh', 'қ': 'q', 'ң': 'ng', 'ө': 'oe', 'ұ': 'u', 'ү': 'ue', 'һ': 'h', 'і': 'i'
}

_MAIN_DEVICE_CATEGORIES = frozenset({
    "Ноутбуки", "Смартфоны", "Планшеты", "Смарт-часы", "Наушники", "Мониторы", "Телевизоры",
})

_ACCESSORY_CASE_RE = re.compile(
    r"^(?:защитн(?:ая|ое|ый)\s+(?:накладка|чехол)|накладка\b|чехол\b|бампер\b|кейс\s+для\b|крышка\s+для\b|ремешок\b|браслет\s+для\b)",
    re.I,
)
_ACCESSORY_GLASS_RE = re.compile(
    r"^(?:защитн(?:ое|ая)\s+(?:стекло|пл[её]нка)|стекло\s+для\b|пл[её]нка\s+для\b|гидрогелев(?:ая|ое)\s+пл[её]нка)",
    re.I,
)
_ACCESSORY_CABLE_RE = re.compile(
    r"^(?:кабель\s+для\b|зарядн(?:ое|ый)\s+устройство\s+для\b|блок\s+питания\s+для\b|переходник\s+для\b|адаптер\s+для\b)",
    re.I,
)
_ACCESSORY_OTHER_RE = re.compile(
    r"^(?:подставка\s+для\b|охлаждающая\s+подставка|кронштейн\s+для\b|амбушюр|сумка\s+для\b|рюкзак\s+для\b|держатель\s+для\b|стилус\s+для\b|клавиатура\s+для\b)",
    re.I,
)
_FOR_COMPAT_SPLIT_RE = re.compile(r"\bдля\b", re.I)


_MODEL_AD_PREFIX_RE = re.compile(
    r"^(?:срочно\s+продам|продам\s+срочно|продам|продаю|прода[её]тся|прода\b|срочно|отдам|куплю|обмен|торг)\s*[:\-–—.,!]*\s*",
    re.I,
)
_JUNK_MODELS_LOWER = frozenset({
    "продам", "продаю", "продается", "продаётся", "срочно", "куплю", "обмен", "отдам", "торг",
    "оригинал", "новый", "новая", "новые", "б/у", "бу", "в идеальном состоянии", "в хорошем состоянии",
    "подставка", "кронштейн", "накладка", "чехол", "бампер", "стекло", "пленка", "плёнка",
    "кабель", "адаптер", "переходник", "ремешок", "амбушюры", "оперативная память", "озу",
    "блок питания", "клавиатура", "мышь", "наушники", "монитор", "телевизор", "ноутбук",
    "смартфон", "планшет", "принтер", "роутер", "игровой пк", "компьютер", "товар",
    "v8", "11350 04", "pc", "pro", "mini", "plus", "max", "ultra", "gaming", "stand", "holder", "oc", "dual", "tuf", "rog",
})
_JUNK_BRANDS_LOWER = frozenset({
    "no name", "noname", "none", "null", "other", "другое", "без бренда", "нет бренда", "не указан",
    "продам", "срочно", "оригинал", "новый", "б/у",
})


def _clean_brand_and_model(brand: Optional[str], model: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Очищает бренд и модель от объявленческого мусора («Продам ...») и общих слов."""
    clean_b = (brand or "").strip() or None
    if clean_b and (len(clean_b) <= 1 or clean_b.casefold() in _JUNK_BRANDS_LOWER):
        clean_b = None

    clean_m = (model or "").strip() or None
    if clean_m:
        # Убираем объявленческие префиксы (иногда бывают двойные: «Срочно продам ...»)
        for _ in range(2):
            stripped = _MODEL_AD_PREFIX_RE.sub("", clean_m).strip(" -–—,:;.!|/")
            if stripped == clean_m:
                break
            clean_m = stripped
        if not clean_m or len(clean_m) <= 1 or clean_m.casefold() in _JUNK_MODELS_LOWER:
            clean_m = None
    return clean_b, clean_m


def _guard_accessory_classification(
    title: str,
    category: str,
    brand: Optional[str],
    model: Optional[str],
    item_kind: str,
) -> Tuple[str, Optional[str], Optional[str], str]:
    """Не даёт аксессуарам («Защитная накладка ... для Apple MacBook Air») попадать в основные устройства и забирать их бренд/модель."""
    t = (title or "").strip()
    if not t:
        return category, brand, model, item_kind

    target_acc_cat: Optional[str] = None
    if _ACCESSORY_CASE_RE.search(t):
        target_acc_cat = "Чехлы и бамперы"
    elif _ACCESSORY_GLASS_RE.search(t):
        target_acc_cat = "Защитные стекла и пленки"
    elif _ACCESSORY_CABLE_RE.search(t):
        target_acc_cat = "Кабели и зарядные устройства"
    elif _ACCESSORY_OTHER_RE.search(t):
        target_acc_cat = "Электроника"

    if target_acc_cat is None:
        return category, brand, model, item_kind

    new_kind = "accessory"
    new_cat = target_acc_cat if category in _MAIN_DEVICE_CATEGORIES else category
    new_brand = brand
    new_model = model

    parts = _FOR_COMPAT_SPLIT_RE.split(t, maxsplit=1)
    if len(parts) == 2:
        before_cf = parts[0].casefold()
        after_cf = parts[1].casefold()
        if new_brand:
            b_cf = new_brand.casefold()
            if b_cf not in before_cf and b_cf in after_cf:
                new_brand = None
        if new_model:
            m_cf = new_model.casefold()
            m_first = m_cf.split()[0] if m_cf.split() else m_cf
            if m_cf not in before_cf and (m_cf in after_cf or m_first in after_cf):
                new_model = None

    return new_cat, new_brand, new_model, new_kind


def transliterate_to_slug(text: str) -> str:
    res = []
    for ch in text.lower():
        res.append(CYRILLIC_TO_LATIN.get(ch, ch))
    slug = re.sub(r"[^a-zA-Z0-9_]+", "_", "".join(res)).strip("_")
    return slug

# Shop display name / prefix mapping to stable seller slug and channel type
KNOWN_SELLER_MAPPINGS: Dict[str, Tuple[str, str, str]] = {
    "белый ветер": ("shopkz", "Белый Ветер", ChannelType.WEBSITE),
    "shop.kz": ("shopkz", "Белый Ветер", ChannelType.WEBSITE),
    "4mobile": ("fourmobile", "4mobile", ChannelType.DIRECT),
    "kaspi": ("kaspi", "Kaspi Магазин", ChannelType.KASPI),
    "каспи": ("kaspi", "Kaspi Магазин", ChannelType.KASPI),
    "fortemarket": ("fortemarket", "ForteMarket", ChannelType.FORTE),
    "forte": ("fortemarket", "ForteMarket", ChannelType.FORTE),
    "форте": ("fortemarket", "ForteMarket", ChannelType.FORTE),
    "halyk": ("halyk", "Halyk Market", ChannelType.HALYK),
    "халык": ("halyk", "Halyk Market", ChannelType.HALYK),
    "dns": ("dns", "DNS Казахстан", ChannelType.WEBSITE),
    "днс": ("dns", "DNS Казахстан", ChannelType.WEBSITE),
    "технодом": ("technodom", "Technodom", ChannelType.WEBSITE),
    "technodom": ("technodom", "Technodom", ChannelType.WEBSITE),
    "мечта": ("mechta", "Мечта", ChannelType.WEBSITE),
    "mechta": ("mechta", "Мечта", ChannelType.WEBSITE),
    "sulpak": ("sulpak", "Sulpak", ChannelType.WEBSITE),
    "сулпак": ("sulpak", "Sulpak", ChannelType.WEBSITE),
    "alser": ("alser", "Alser", ChannelType.WEBSITE),
    "алсер": ("alser", "Alser", ChannelType.WEBSITE),
    "эврика": ("evrika", "Evrika", ChannelType.WEBSITE),
    "evrika": ("evrika", "Evrika", ChannelType.WEBSITE),
    "moon": ("moon", "Moon", ChannelType.WEBSITE),
    "flip": ("flip", "Flip.kz", ChannelType.WEBSITE),
    "флип": ("flip", "Flip.kz", ChannelType.WEBSITE),
    "tgrad": ("tgrad", "ТехноГрад", ChannelType.WEBSITE),
    "техноград": ("tgrad", "ТехноГрад", ChannelType.WEBSITE),
    "ants": ("ants", "Муравей", ChannelType.WEBSITE),
    "муравей": ("ants", "Муравей", ChannelType.WEBSITE),
    "itmag": ("itmag", "ITMag", ChannelType.WEBSITE),
    "айтмаг": ("itmag", "ITMag", ChannelType.WEBSITE),
    "ispace": ("ispace", "iSpace", ChannelType.WEBSITE),
    "айспейс": ("ispace", "iSpace", ChannelType.WEBSITE),
    "vkusmart": ("vkusmart", "Вкусмарт", ChannelType.WEBSITE),
    "вкусмарт": ("vkusmart", "Вкусмарт", ChannelType.WEBSITE),
    "12 месяцев": ("twelve_months", "12 Месяцев", ChannelType.WEBSITE),
    "двенадцать месяцев": ("twelve_months", "12 Месяцев", ChannelType.WEBSITE),
    "twelve_months": ("twelve_months", "12 Месяцев", ChannelType.WEBSITE),
    "zeta": ("zeta", "ZETA", ChannelType.WEBSITE),
    "зета": ("zeta", "ZETA", ChannelType.WEBSITE),
    "комфорт": ("komfort", "Комфорт", ChannelType.WEBSITE),
    "komfort": ("komfort", "Комфорт", ChannelType.WEBSITE),
    "лемана про": ("lemanapro", "Лемана ПРО", ChannelType.WEBSITE),
    "лемана": ("lemanapro", "Лемана ПРО", ChannelType.WEBSITE),
    "lemanapro": ("lemanapro", "Лемана ПРО", ChannelType.WEBSITE),
    "арбуз": ("arbuz", "Арбуз", ChannelType.WEBSITE),
    "arbuz": ("arbuz", "Arbuz", ChannelType.WEBSITE),
    "мастерок": ("masterok", "МастерОК", ChannelType.WEBSITE),
    "masterok": ("masterok", "МастерОК", ChannelType.WEBSITE),
    "магнум": ("magnum", "Магнум", ChannelType.WEBSITE),
    "magnum": ("magnum", "Магнум", ChannelType.WEBSITE),
    "интертоп": ("intertop", "Интертоп", ChannelType.WEBSITE),
    "intertop": ("intertop", "Интертоп", ChannelType.WEBSITE),
    "кари": ("kari", "Kari", ChannelType.WEBSITE),
    "kari": ("kari", "Kari", ChannelType.WEBSITE),
    "марвин": ("marwin", "Меломан / MARWIN", ChannelType.WEBSITE),
    "меломан": ("marwin", "Меломан / MARWIN", ChannelType.WEBSITE),
    "marwin": ("marwin", "Меломан / MARWIN", ChannelType.WEBSITE),
    "i-teka": ("iteka", "i-Teka", ChannelType.WEBSITE),
    "iteka": ("iteka", "i-Teka", ChannelType.WEBSITE),
    "ай-тека": ("iteka", "i-Teka", ChannelType.WEBSITE),
    "айтека": ("iteka", "i-Teka", ChannelType.WEBSITE),
    "mebel.kz": ("mebel", "Mebel.kz", ChannelType.WEBSITE),
    "mebel": ("mebel", "Mebel.kz", ChannelType.WEBSITE),
    "мебель.кз": ("mebel", "Mebel.kz", ChannelType.WEBSITE),
    "детский мир": ("detmir", "Детский мир", ChannelType.WEBSITE),
    "detmir": ("detmir", "Детский мир", ChannelType.WEBSITE),
    "аскона": ("askona", "Askona", ChannelType.WEBSITE),
    "askona": ("askona", "Askona", ChannelType.WEBSITE),
    "зоомаркет": ("zoomarket", "ZooMarket", ChannelType.WEBSITE),
    "zoomarket": ("zoomarket", "ZooMarket", ChannelType.WEBSITE),
    "планета электроники": ("planeta", "Планета Электроники", ChannelType.WEBSITE),
    "planeta": ("planeta", "Планета Электроники", ChannelType.WEBSITE),
    "kimex": ("kimex", "KIMEX", ChannelType.WEBSITE),
    "кимекс": ("kimex", "KIMEX", ChannelType.WEBSITE),
    "еврофарма": ("europharma", "Europharma", ChannelType.WEBSITE),
    "europharma": ("europharma", "Europharma", ChannelType.WEBSITE),
    "французский дом": ("french_house", "Французский Дом", ChannelType.WEBSITE),
    "french_house": ("french_house", "Французский Дом", ChannelType.WEBSITE),
    "pulser": ("pulser", "Pulser", ChannelType.WEBSITE),
    "al-style": ("alstyle", "Al-Style", ChannelType.WEBSITE),
    "alstyle": ("alstyle", "Al-Style", ChannelType.WEBSITE),
    "olx.kz": ("olx", "OLX.kz", ChannelType.WEBSITE),
    "olx": ("olx", "OLX.kz", ChannelType.WEBSITE),
    "kaspi объявления": ("kaspi_obyav", "Kaspi Объявления", ChannelType.WEBSITE),
    "kaspi_obyav": ("kaspi_obyav", "Kaspi Объявления", ChannelType.WEBSITE),
    "breezy.kz": ("breezy", "Breezy.kz", ChannelType.WEBSITE),
    "breezy": ("breezy", "Breezy.kz", ChannelType.WEBSITE),
}

# Inverted mapping from config.SHOP_KEYS
DISPLAY_TO_SHOP_KEY = {disp.lower(): k for k, disp in SHOP_KEYS.items()}


def resolve_seller_and_channel_meta(shop_name: str, shop_key: Optional[str] = None) -> Tuple[str, str, str]:
    """
    Given a legacy shop name or system shop key,
    returns (seller_slug, seller_display_name, channel_type).
    Guarantees that each merchant receives a distinct, non-empty slug.
    """
    cleaned_name = (shop_name or "").strip()
    cleaned_key = (shop_key or "").strip().lower()

    # 1. Exact match by system shop_key
    if cleaned_key and cleaned_key in SHOP_KEYS:
        disp = SHOP_KEYS[cleaned_key]
        ctype = ChannelType.DIRECT if cleaned_key == "fourmobile" else (
            ChannelType.KASPI if cleaned_key == "kaspi" else (
                ChannelType.FORTE if cleaned_key == "fortemarket" else (
                    ChannelType.HALYK if cleaned_key == "halyk" else (
                        ChannelType.WILDBERRIES if cleaned_key == "wildberries" else (
                            ChannelType.OZON if cleaned_key == "ozon" else ChannelType.WEBSITE
                        )
                    )
                )
            )
        )
        return cleaned_key, disp, ctype

    # 2. Check if shop_name itself is a known system key
    lower_name = cleaned_name.lower()
    if lower_name in SHOP_KEYS:
        return resolve_seller_and_channel_meta(SHOP_KEYS[lower_name], shop_key=lower_name)

    # 3. Check exact display name match from SHOP_KEYS
    if lower_name in DISPLAY_TO_SHOP_KEY:
        k = DISPLAY_TO_SHOP_KEY[lower_name]
        return resolve_seller_and_channel_meta(SHOP_KEYS[k], shop_key=k)

    # 4. Известные написания магазина — точным совпадением, а не вхождением подстроки.
    #
    # Раньше здесь искалось вхождение, и посторонние организации приклеивались к сетям по
    # совпадению букв: «Форте Банк» -> fortemarket, «Мир Каспия» и «Каспийский Берег» -> kaspi,
    # «Технодом Партнёр» -> technodom. Этап 2 плана это прямо запрещает: нельзя объединять
    # продавцов только потому, что названия похожи.
    #
    # Все 38 подключённых сетей определяются точно — по ключу реестра (шаг 1), по имени-ключу
    # (шаг 2) или по отображаемому имени (шаг 3); эта таблица добавляет им альтернативные
    # написания. Незнакомое название уходит на транслитерацию и становится отдельным продавцом:
    # если это действительно та же сеть, их сведёт SellerMatcher по сильным ключам, а не догадка
    # по буквам.
    exact = KNOWN_SELLER_MAPPINGS.get(lower_name)
    if exact:
        return exact

    # 5. Fallback: Transliterate and normalize safely
    slug = transliterate_to_slug(cleaned_name)
    if not slug:
        # Isolated deterministic hash per distinct shop name (never merge to common unknown_seller)
        # Без префикса: идентификатор собирается как f"seller_{slug}", иначе выходит seller_seller_<hash>
        hash_suffix = hashlib.sha256(cleaned_name.encode("utf-8")).hexdigest()[:8]
        slug = f"unnamed_{hash_suffix}"

    return slug, cleaned_name or "Неизвестный продавец", ChannelType.WEBSITE


def canonical_product_id(canonical_key: str) -> str:
    """Идентификатор канонического товара V2 по ключу: один ключ — один товар (и при переносе ключа, P17C-02)."""
    return f"prod_{hashlib.sha256(canonical_key.encode('utf-8')).hexdigest()[:16]}"


def _is_individual_used_item(
    condition: str,
    channel_type: Optional[str],
    seller_id: Optional[str],
    image_url: Optional[str],
) -> bool:
    """TG-21: индивидуальный экземпляр Б/У или частное объявление (OLX/classifieds)."""
    cond_u = str(condition or "").strip().upper()
    if cond_u in (Condition.USED, Condition.OPEN_BOX):
        return True
    if str(channel_type or "").strip().lower() == "classifieds":
        return True
    if str(seller_id or "").strip().lower() == "seller_olx":
        return True
    if "olxcdn.com" in str(image_url or "").lower():
        return True
    return False


_USED_AD_NOISE_RE = re.compile(
    r"(?iu)(?:\b(?:продам|срочно|торг|обмен|идеал\w*|отличн\w*|хорош\w*|состояни[ея]|акб|батаре[яи]|"
    r"алматы|астана|караганда|шымкент|актобе|павлодар|усть-каменогорск|семей|костанай|атырау|актау|тараз|"
    r"б/у|бу|eac|рст|оригинал)\b|\b\d{2,3}\s*%)"
)
_STORAGE_EXTRACT_RE = re.compile(r"(?iu)\b(32|64|128|256|512)\s*(?:gb|гб)\b|\b([124])\s*(?:tb|тб)\b")


def _canonical_model_title_for_used(
    raw_title: str,
    brand: Optional[str],
    model: Optional[str],
    canonical_key: Optional[str],
) -> str:
    """TG-21: строит чистое каноническое название модели без текста частного объявления."""
    storage_str = ""
    for src in (canonical_key or "", raw_title or ""):
        m = _STORAGE_EXTRACT_RE.search(src)
        if m:
            storage_str = f"{m.group(1)}GB" if m.group(1) else f"{m.group(2)}TB"
            break
    if brand and model:
        b = str(brand).strip()
        mod = str(model).strip()
        base = mod if mod.lower().startswith(b.lower()) else f"{b} {mod}"
        if storage_str and storage_str.lower() not in base.lower().replace(" ", ""):
            return f"{base} {storage_str}".strip()
        return base.strip()
    cleaned = _USED_AD_NOISE_RE.sub(" ", str(raw_title or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-/|")
    return cleaned or str(raw_title or "").strip()


def prepare_legacy_offer_v2(
    product: Dict[str, Any],
    canonical_key: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Значения v2 для товара legacy без обращения к базе: продавец, канал, канонический товар
    и предложение. None — цена вне допустимого диапазона, записывать нечего.

    Считается до захвата блокировки записи: разбор названия и адреса — чистый Python, а под
    блокировкой каждый шаг ждёт GIL наравне с потоками обхода (6.5.1).
    """
    from model_matching import extract_canonical_key

    pid = str(product["id"])
    shop_name = product.get("shop", "Белый Ветер")
    city = product.get("city", "Казахстан")
    title = clean_product_title(product["title"]) or product["title"]
    category = product.get("category", "")
    url = product.get("url") or ""
    image_url = product.get("image_url") or ""
    description = ""  # Foreign descriptions must not be persisted.

    price = finite_price(product.get("price"))
    if price is None or price > 10_000_000:
        return None

    old_price = valid_old_price(product.get("old_price_on_site") or product.get("old_price"), price)
    if old_price is not None and old_price > 10_000_000:
        old_price = None

    canonical_key = canonical_key or product.get("canonical_key") or extract_canonical_key(title)
    if not canonical_key:
        from domain.product_options import split_added_product
        norm_title = re.sub(r"[^a-zA-Z0-9а-яА-ЯёЁ]+", "_", split_added_product(title)[0].lower()).strip("_")
        canonical_key = f"norm:{category}:{norm_title}" if category else f"norm:{norm_title}"

    # 1. Resolve Seller & 2. Resolve Channel
    seller_slug, seller_name, channel_type = resolve_seller_and_channel_meta(
        shop_name, shop_key=product.get("shop_key")
    )
    seller_id = f"seller_{seller_slug}"
    channel_id = f"chan_{seller_slug}_{channel_type}"

    raw_sid = product.get("seller_id")
    raw_sname = product.get("seller") or product.get("seller_name")
    raw_mkt = product.get("marketplace")
    shop_key = (product.get("shop_key") or "").lower()

    mkt_seller_id = None
    ext_store_id = None

    is_mp = (
        bool(raw_mkt)
        or channel_type in (
            ChannelType.WILDBERRIES,
            ChannelType.OZON,
            ChannelType.KASPI,
            ChannelType.FORTE,
            ChannelType.HALYK,
            ChannelType.MARKETPLACE,
        )
        or shop_key in ("wildberries", "ozon", "kaspi", "fortemarket", "halyk")
    )

    if is_mp and raw_sid:
        sid_str = str(raw_sid).strip()
        if ":" in sid_str:
            mkt_prefix, _, ext_id = sid_str.partition(":")
        else:
            mkt_prefix = raw_mkt or shop_key or channel_type or ""
            ext_id = sid_str

        clean_mkt = re.sub(r"[^a-z0-9_]+", "", mkt_prefix.lower())
        clean_ext = re.sub(r"[^a-zA-Z0-9_-]+", "_", ext_id.strip()).strip("_")

        if clean_ext and clean_ext.lower() not in (clean_mkt, "wildberries", "ozon", "kaspi", "forte", "halyk", "none", ""):
            seller_slug = f"mp_{clean_mkt}_{clean_ext}"
            seller_id = f"seller_{seller_slug}"
            mkt_seller_id = f"{clean_mkt}:{clean_ext}"
            ext_store_id = clean_ext

            if clean_mkt in ("wildberries", "wb"):
                channel_type = ChannelType.WILDBERRIES
            elif clean_mkt == "ozon":
                channel_type = ChannelType.OZON
            elif clean_mkt == "kaspi":
                channel_type = ChannelType.KASPI
            elif clean_mkt in ("forte", "fortemarket"):
                channel_type = ChannelType.FORTE
            elif clean_mkt == "halyk":
                channel_type = ChannelType.HALYK
            else:
                channel_type = ChannelType.MARKETPLACE

            channel_id = f"chan_{seller_slug}_{channel_type}"

            if raw_sname and str(raw_sname).strip().lower() not in (clean_mkt, f"{clean_mkt} kz", "wildberries kz", "ozon kz", "kaspi kz"):
                seller_name = str(raw_sname).strip()
            else:
                seller_name = f"{shop_name} ({clean_ext})"

    norm_dom = None
    if channel_type in (ChannelType.WEBSITE, ChannelType.DIRECT) and url:
        from domain.seller_identity import normalize_domain
        norm_dom = normalize_domain(url)

    ident_id = None
    if norm_dom:
        # Идентификатор строится из самого отпечатка, а не только из продавца: иначе второй домен
        # того же продавца конфликтует по первичному ключу, предложение ON CONFLICT ниже его не
        # покрывает, и товар вообще не попадает в v2. Тот же приём уже применён в merge_sellers.
        ident_digest = hashlib.sha256(f"{seller_id}:domain:{norm_dom}".encode("utf-8")).hexdigest()[:16]
        ident_id = f"ident_{ident_digest}"
    elif mkt_seller_id:
        ident_digest = hashlib.sha256(f"{seller_id}:marketplace_seller_id:{mkt_seller_id}".encode("utf-8")).hexdigest()[:16]
        ident_id = f"ident_{ident_digest}"

    # 2b. Canonical Category, Brand and Model Extraction
    from catalog_classifier import CatalogClassifier
    from domain.category import MASTER_TAXONOMY
    from domain.feed_categories import _NOT_A_SECTION_RE, section_category
    _clf = CatalogClassifier()
    _cls_res = _clf.classify_rules(title, raw_category=category)
    if _cls_res and _cls_res.category_name:
        clean_category = _cls_res.category_name
    else:
        _sec_id = section_category(category)
        _tax_names = {c.id: c.name for c in MASTER_TAXONOMY}
        if _sec_id and _sec_id in _tax_names:
            clean_category = _tax_names[_sec_id]
        elif category and _NOT_A_SECTION_RE.search(category):
            _SELLER_FALLBACK_CATEGORY = {
                "kari": "Одежда и обувь",
                "intertop": "Одежда и обувь",
                "kimex": "Одежда и обувь",
                "12mesyatsev": "Инструменты и ремонт",
                "komfort": "Инструменты и ремонт",
                "masterok": "Инструменты и ремонт",
                "lemana": "Инструменты и ремонт",
                "mebelkz": "Мебель",
                "askona": "Мебель",
                "zeta": "Мебель",
                "magnum": "Продукты питания",
                "arbuz": "Продукты питания",
                "vkusmart": "Продукты питания",
                "zoomarket": "Зоотовары",
                "detmir": "Детские товары",
                "franz_house": "Красота и здоровье",
                "europharma": "Красота и здоровье",
                "iteka": "Красота и здоровье",
            }
            clean_category = _SELLER_FALLBACK_CATEGORY.get(seller_slug, "Другое")
        else:
            clean_category = category or "Другое"
    brand = (_cls_res.brand if _cls_res else None) or (str(product.get("brand") or "").strip() or None)
    model = (_cls_res.model if _cls_res else None) or (str(product.get("model") or "").strip() or None)
    item_kind = _cls_res.item_kind if _cls_res else "device"
    clean_category, brand, model, item_kind = _guard_accessory_classification(
        title, clean_category, brand, model, item_kind
    )
    brand, model = _clean_brand_and_model(brand, model)

    # 3. Canonical Product (TG-21: изолируем данные индивидуальных Б/У экземпляров от канонической карточки)
    norm_cond = Condition.normalize(product.get("condition"), default=Condition.NEW)
    is_ind_used = _is_individual_used_item(norm_cond, channel_type, seller_id, image_url)
    canon_title = _canonical_model_title_for_used(title, brand, model, canonical_key) if is_ind_used else title
    canon_image_url = "" if is_ind_used else image_url
    canon_title_offer_id = None if is_ind_used else f"off_{pid}"

    return {
        "seller_id": seller_id,
        "seller_slug": seller_slug,
        "seller_name": seller_name,
        "domain": norm_dom,
        "ident_id": ident_id,
        "marketplace_seller_id": mkt_seller_id,
        "external_store_id": ext_store_id,
        "channel_id": channel_id,
        "channel_type": channel_type,
        "channel_name": f"{seller_name} ({channel_type})",
        "product_id": canonical_product_id(canonical_key),
        "canonical_key": canonical_key,
        "title": title,
        "canonical_title": canon_title,
        "canonical_image_url": canon_image_url,
        "canonical_title_offer_id": canon_title_offer_id,
        "is_individual_used": 1 if is_ind_used else 0,
        "category": clean_category,
        "brand": brand,
        "model": model,
        "item_kind": item_kind,
        "description": description,
        "image_url": image_url,
        # 4. Offer: устойчивый идентификатор из идентификатора товара legacy
        "offer_id": f"off_{pid}",
        "external_sku": pid,
        "url": url,
        "price": price,
        "old_price": old_price,
        "condition": norm_cond,
        "availability": Availability.normalize(product.get("availability"), default=Availability.IN_STOCK),
        "city": city,
        "published_at": product.get("published_at"),
        "installment_available": (
            1 if product.get("installment_available") else 0
            if "installment_available" in product else None
        ),
        "installment_months": (
            int(product["installment_months"])
            if product.get("installment_months") and int(product["installment_months"]) > 0
            else None
        ),
        "credit_available": (
            1 if product.get("credit_available") else 0
            if "credit_available" in product else None
        ),
        "delivery_type": str(product.get("delivery_type") or "").strip() or None,
        "promo_terms": (
            {
                k: v for k, v in {
                    "monthly_installment": product.get("monthly_installment"),
                    "bonus_amount": product.get("bonus_amount"),
                    "bonus_pct": product.get("bonus_pct"),
                }.items() if v is not None
            }
            if any(product.get(k) is not None for k in ("monthly_installment", "bonus_amount", "bonus_pct"))
            else None
        ),
        "has_promo_fields": any(
            k in product for k in ("installment_available", "monthly_installment", "bonus_amount")
        ),
        "available_sizes": (
            _normalize_sizes(product.get("available_sizes"))
            if "available_sizes" in product and product.get("available_sizes") is not None
            else None
        ),
        "feed_specs": product.get("specs") if isinstance(product.get("specs"), dict) and product.get("specs") else None,
        "vendor_code": str(product.get("vendor_code") or "").strip() or None,
        "category_path": str(product.get("category_path") or "").strip() or None,
        # SZ-04: источник с размерами не распознал их у товара — прежние размеры не выдаются за текущие
        "sizes_unknown": bool(product.get("sizes_unknown")) and product.get("available_sizes") is None,
    }


def _normalize_sizes(raw: Any) -> List[str]:
    from domain.sizes import normalize_available_sizes
    return normalize_available_sizes(raw)


def _json_param(rows) -> str:
    return json.dumps(rows, ensure_ascii=False)


CHANNEL_ID_MAX_LEN = 48


def _marketplace_channel_id(seller_id: str, channel_type: str, ext: str) -> str:
    """Канал витрины подтверждённого продавца. Длинный идентификатор продавца заменяется хэшем
    полной тройки: канал остаётся уникальным и не раздувает идентификаторы предложений (R01)."""
    plain = f"chan_{seller_id}_{channel_type}_{ext}" if ext else f"chan_{seller_id}_{channel_type}"
    if len(plain) <= CHANNEL_ID_MAX_LEN:
        return plain
    digest = hashlib.sha256(f"{seller_id}\x00{channel_type}\x00{ext}".encode("utf-8")).hexdigest()[:20]
    return f"chan_h{digest}_{channel_type}"[:CHANNEL_ID_MAX_LEN]


def _resolve_marketplace_sellers(conn: sqlite3.Connection, items: List[Dict[str, Any]]) -> None:
    """Переносит предложения поставщика площадки на подтверждённого продавца (G7-A01).

    Подтверждённый продавец — тот, у кого есть identity `marketplace_seller_id` с этим
    значением или собственный канал этой площадки с тем же номером витрины. Автопродавец
    `seller_mp_<площадка>_<id>`, созданный прежним обходом, кандидатом не считается: иначе
    первый же обход навсегда занимал бы идентификатор. Найден ровно один кандидат —
    предложения пишутся в его существующий канал этой витрины (или в новый канал с номером
    витрины в идентификаторе, чтобы не столкнуться с uq_channels_seller_type_ext). Несколько
    кандидатов — неоднозначность: продавцы не объединяются, предложение остаётся у
    автопродавца. Решение каждый раз считается от исходных значений prepare_legacy_offer_v2,
    поэтому повтор той же порции (откат и запись по одному товару) даёт тот же результат.

    Один запрос на порцию и только если в ней есть поставщики площадок: порции обычных
    магазинов не получают лишнего оператора под блокировкой записи (6.5.1).
    """
    wanted: Dict[str, Dict[str, Any]] = {}
    for it in items:
        value = it.get("marketplace_seller_id")
        if not value:
            continue
        it.setdefault("mp_auto_seller_id", it["seller_id"])
        it.setdefault("mp_auto_channel_id", it["channel_id"])
        it.setdefault("mp_auto_ident_id", it["ident_id"])
        it["seller_id"], it["channel_id"], it["ident_id"] = (
            it["mp_auto_seller_id"], it["mp_auto_channel_id"], it["mp_auto_ident_id"])
        wanted.setdefault(value, {"v": value, "ct": it["channel_type"],
                                  "ext": it.get("external_store_id") or "",
                                  "auto": it["mp_auto_seller_id"]})
    if not wanted:
        return

    rows = conn.execute(
        """
        WITH want AS (
            SELECT json_extract(value, '$.v') AS v, json_extract(value, '$.ct') AS ct,
                   json_extract(value, '$.ext') AS ext, json_extract(value, '$.auto') AS auto
            FROM json_each(?1)
        )
        SELECT w.v, c.seller_id, c.id FROM want w
        JOIN channels c ON c.channel_type = w.ct
            AND lower(c.external_store_id) IN (lower(w.ext), lower(w.v))
            AND c.seller_id != w.auto
        UNION
        SELECT w.v, si.seller_id, NULL FROM want w
        JOIN seller_identities si ON si.identity_type = 'marketplace_seller_id'
            AND lower(si.identity_value) = lower(w.v)
            AND si.seller_id != w.auto
        """,
        (_json_param(list(wanted.values())),),
    ).fetchall()

    candidates: Dict[str, Dict[str, List[str]]] = {}
    for value, sid, cid in rows:
        channels = candidates.setdefault(value, {}).setdefault(sid, [])
        if cid:
            channels.append(cid)

    for it in items:
        value = it.get("marketplace_seller_id")
        found = candidates.get(value) if value else None
        if not found:
            continue
        if len(found) > 1:
            logger.warning("Поставщик %s привязан к нескольким продавцам (%s): не объединяем",
                           value, ", ".join(sorted(found)))
            continue
        sid, channels = next(iter(found.items()))
        ext = wanted[value]["ext"]
        it["seller_id"] = sid
        it["channel_id"] = sorted(channels)[0] if channels else _marketplace_channel_id(sid, it["channel_type"], ext)
        digest = hashlib.sha256(f"{sid}:marketplace_seller_id:{value}".encode("utf-8")).hexdigest()[:16]
        it["ident_id"] = f"ident_{digest}"


def write_legacy_offers_v2(
    conn: sqlite3.Connection,
    items: List[Dict[str, Any]],
    timestamp: str,
    seen_sellers: Optional[set] = None,
) -> None:
    """Пишет подготовленные prepare_legacy_offer_v2 предложения в таблицы v2 наборными операторами.

    Порядок и смысл записи те же, что у прежней записи по одному товару: продавцы, отпечатки,
    каналы, канонические товары, предложения, история. Каждый оператор берёт все строки порции
    из одного JSON-параметра (json_each), поэтому на порцию приходится несколько вызовов SQLite,
    а не ~6 на товар: каждый вызов отпускает GIL, и под нагрузкой обхода возврат GIL писателю
    растягивал удержание блокировки записи до минуты (6.5.1).

    Дробные значения обратно из базы через JSON не читаются: SQLite 3.46 выводит REAL в JSON
    с 15 значащими цифрами. Цены (до 10 млн, не больше 15 значащих цифр) переносятся без потерь.

    Запись атомарна (V651-01): все операторы идут в своей точке сохранения, и при ошибке откатываются
    целиком. Иначе канонический товар, записанный раньше упавшего предложения, оставался закреплённым
    за предложением, которого нет в offers, и исправные предложения уже не могли поправить его
    название. seen_sellers пополняется только после успеха: пропуск продавца, чья запись откатилась,
    потерял бы его для следующего товара.
    """
    if not items:
        return

    # 0. Поставщик площадки — к подтверждённому продавцу, если тот однозначно найден
    _resolve_marketplace_sellers(conn, items)

    # 1–2. Продавцы и каналы — по разу на ключ (продавец, домен, канал), в порядке первого появления
    sellers: List[Dict[str, Any]] = []
    new_keys: List[Tuple] = []
    for it in items:
        key = (it["seller_id"], it["domain"], it["channel_id"])
        if (seen_sellers is not None and key in seen_sellers) or key in new_keys:
            continue
        new_keys.append(key)
        sellers.append(it)

    conn.execute("SAVEPOINT legacy_offers_v2")
    try:
        _write_legacy_offers_v2(conn, items, sellers, timestamp)
    except BaseException:
        conn.execute("ROLLBACK TO legacy_offers_v2")
        conn.execute("RELEASE legacy_offers_v2")
        raise
    conn.execute("RELEASE legacy_offers_v2")
    if seen_sellers is not None:
        seen_sellers.update(new_keys)


def _write_legacy_offers_v2(
    conn: sqlite3.Connection,
    items: List[Dict[str, Any]],
    sellers: List[Dict[str, Any]],
    timestamp: str,
) -> None:
    """Операторы write_legacy_offers_v2; выполняются внутри её точки сохранения."""

    if sellers:
        # Строка без домена домен не трогает: COALESCE оставляет прежний, а вставка — NULL
        conn.execute(
            """
            INSERT INTO sellers (id, slug, name, domain, is_active, created_at, updated_at)
            SELECT json_extract(value, '$.seller_id'), json_extract(value, '$.seller_slug'),
                   json_extract(value, '$.seller_name'), json_extract(value, '$.domain'), 1, ?1, ?1
            FROM json_each(?2) WHERE true
            ON CONFLICT(id) DO UPDATE SET
                domain = COALESCE(sellers.domain, excluded.domain),
                updated_at = excluded.updated_at
            """,
            (timestamp, _json_param(sellers)),
        )
        idents = [s for s in sellers if s.get("domain")]
        if idents:
            conn.execute(
                """
                INSERT INTO seller_identities (id, seller_id, identity_type, identity_value, confidence, source, created_at)
                SELECT json_extract(value, '$.ident_id'), json_extract(value, '$.seller_id'), 'domain',
                       json_extract(value, '$.domain'), 1.0, 'product_url', ?1
                FROM json_each(?2) WHERE true
                ON CONFLICT(identity_type, identity_value, seller_id) DO NOTHING
                """,
                (timestamp, _json_param(idents)),
            )
        mp_idents = [s for s in sellers if s.get("marketplace_seller_id")]
        if mp_idents:
            # Без подавления ошибок: сбой записи identity — сбой двойной записи товара, а не
            # молча потерянная привязка (ident_id — хэш продавца и значения, конфликт ключа
            # возможен только по UNIQUE(type, value, seller) и он обработан)
            conn.execute(
                """
                INSERT INTO seller_identities (id, seller_id, identity_type, identity_value, confidence, source, created_at)
                SELECT json_extract(value, '$.ident_id'), json_extract(value, '$.seller_id'), 'marketplace_seller_id',
                       json_extract(value, '$.marketplace_seller_id'), 1.0, 'marketplace', ?1
                FROM json_each(?2) WHERE true
                ON CONFLICT(identity_type, identity_value, seller_id) DO NOTHING
                """,
                (timestamp, _json_param(mp_idents)),
            )
        conn.execute(
            """
            INSERT INTO channels (id, seller_id, channel_type, name, external_store_id, is_active, created_at)
            SELECT json_extract(value, '$.channel_id'), json_extract(value, '$.seller_id'),
                   json_extract(value, '$.channel_type'), json_extract(value, '$.channel_name'),
                   json_extract(value, '$.external_store_id'), 1, ?1
            FROM json_each(?2) WHERE true
            ON CONFLICT(id) DO UPDATE SET
                external_store_id = COALESCE(channels.external_store_id, excluded.external_store_id)
            """,
            (timestamp, _json_param(sellers)),
        )

    # 3. Канонический товар. Название и категорию задаёт одно предложение — первое записавшее
    # (title_offer_id): предложения разных магазинов делят канонический товар, и прежняя запись
    # переписывала его название чужим при каждом обходе, а с ним и полнотекстовый индекс (6.5.1).
    from repositories.schema_v2 import _ensure_column
    _ensure_column(conn, "canonical_products", "item_kind", "TEXT DEFAULT 'device'")
    _ensure_column(conn, "canonical_products", "model", "TEXT")

    conn.execute(
        """
        INSERT INTO canonical_products (
            id, canonical_key, title, category, brand, model, item_kind, description, image_url, title_offer_id, created_at, updated_at
        )
        SELECT json_extract(value, '$.product_id'), json_extract(value, '$.canonical_key'),
               COALESCE(json_extract(value, '$.canonical_title'), json_extract(value, '$.title')),
               json_extract(value, '$.category'),
               json_extract(value, '$.brand'),
               json_extract(value, '$.model'),
               COALESCE(json_extract(value, '$.item_kind'), 'device'),
               json_extract(value, '$.description'),
               COALESCE(json_extract(value, '$.canonical_image_url'), ''),
               json_extract(value, '$.canonical_title_offer_id'), ?1, ?1
        FROM json_each(?2) WHERE true
        ON CONFLICT(id) DO UPDATE SET
            title = CASE WHEN excluded.title_offer_id IS NOT NULL
                           AND (canonical_products.title_offer_id IS NULL
                                OR canonical_products.title_offer_id LIKE 'off_olx_%'
                                OR canonical_products.title_offer_id = excluded.title_offer_id)
                         THEN excluded.title ELSE canonical_products.title END,
            category = CASE WHEN EXISTS (
                                SELECT 1 FROM category_ai_verdicts v
                                WHERE v.product_id = canonical_products.id AND v.applied = 1
                            ) OR EXISTS (
                                SELECT 1 FROM product_category_tags t
                                WHERE t.product_id = canonical_products.id
                            ) THEN canonical_products.category
                            WHEN excluded.title_offer_id IS NOT NULL
                              AND (canonical_products.title_offer_id IS NULL
                                   OR canonical_products.title_offer_id LIKE 'off_olx_%'
                                   OR canonical_products.title_offer_id = excluded.title_offer_id)
                            THEN excluded.category ELSE canonical_products.category END,
            brand = COALESCE(canonical_products.brand, excluded.brand),
            model = COALESCE(canonical_products.model, excluded.model),
            item_kind = COALESCE(canonical_products.item_kind, excluded.item_kind),
            title_offer_id = CASE WHEN excluded.title_offer_id IS NOT NULL
                                    AND (canonical_products.title_offer_id IS NULL
                                         OR canonical_products.title_offer_id LIKE 'off_olx_%')
                                  THEN excluded.title_offer_id
                                  ELSE canonical_products.title_offer_id END,
            description = '',
            image_url = CASE WHEN excluded.image_url != ''
                             THEN excluded.image_url
                             ELSE canonical_products.image_url END,
            updated_at = excluded.updated_at
        """,
        (timestamp, _json_param(items)),
    )

    # 4. Прежние значения предложений — одним чтением: json_group_array отдаёт одну строку
    offer_ids = list(dict.fromkeys(it["offer_id"] for it in items))
    row = conn.execute(
        """
        SELECT json_group_array(json_array(id, price, old_price, product_id, seller_id, channel_id, condition, city))
        FROM offers WHERE id IN (SELECT value FROM json_each(?))
        """,
        (_json_param(offer_ids),),
    ).fetchone()
    state: Dict[str, Tuple] = {r[0]: tuple(r[1:]) for r in json.loads(row[0] or "[]")}

    # 5. Price History: при первой точке, смене цены или смене измерений линии (товар, продавец,
    # канал, состояние, город). Измерения пишутся в саму точку: история не пересчитывается по
    # текущему предложению (V02). Повтор предложения в порции сравнивается с предыдущей записью.
    history: List[Dict[str, Any]] = []
    for it in items:
        dims = (it["product_id"], it["seller_id"], it["channel_id"], it["condition"], it["city"])
        existing = state.get(it["offer_id"])
        if (existing is None or existing[0] != it["price"] or existing[1] != it["old_price"]
                or tuple(existing[2:7]) != dims):
            history.append(it)
        state[it["offer_id"]] = (it["price"], it["old_price"], *dims)

    conn.execute(
        """
        INSERT INTO offers (
            id, product_id, seller_id, channel_id, external_sku,
            url, image_url, price, old_price, currency, condition,
            availability, city, installment_available, installment_months,
            credit_available, delivery_type, published_at, observed_at, is_active,
            created_at, updated_at
        )
        SELECT json_extract(value, '$.offer_id'), json_extract(value, '$.product_id'),
               json_extract(value, '$.seller_id'), json_extract(value, '$.channel_id'),
               json_extract(value, '$.external_sku'), json_extract(value, '$.url'),
               json_extract(value, '$.image_url'), json_extract(value, '$.price'),
               json_extract(value, '$.old_price'), 'KZT', json_extract(value, '$.condition'),
               json_extract(value, '$.availability'), json_extract(value, '$.city'),
               COALESCE(json_extract(value, '$.installment_available'), 0),
               json_extract(value, '$.installment_months'),
               COALESCE(json_extract(value, '$.credit_available'), 0),
               json_extract(value, '$.delivery_type'),
               json_extract(value, '$.published_at'), ?1, 1, ?1, ?1
        FROM json_each(?2) WHERE true
        ON CONFLICT(id) DO UPDATE SET
            product_id = excluded.product_id,
            seller_id = excluded.seller_id,
            channel_id = excluded.channel_id,
            url = excluded.url,
            image_url = CASE WHEN excluded.image_url != '' THEN excluded.image_url ELSE offers.image_url END,
            price = excluded.price,
            old_price = excluded.old_price,
            condition = excluded.condition,
            availability = excluded.availability,
            city = excluded.city,
            installment_available = excluded.installment_available,
            installment_months = excluded.installment_months,
            credit_available = excluded.credit_available,
            delivery_type = COALESCE(excluded.delivery_type, offers.delivery_type),
            observed_at = excluded.observed_at,
            is_active = 1,
            updated_at = excluded.updated_at
        """,
        (timestamp, _json_param(items)),
    )

    promo_updates = [
        {"offer_id": it["offer_id"], "promo_json": json.dumps(it["promo_terms"], ensure_ascii=False)}
        for it in items if it.get("promo_terms")
    ]
    if promo_updates:
        conn.execute(
            """
            UPDATE offers
            SET raw_payload_json = json_set(
                COALESCE(NULLIF(raw_payload_json, ''), '{}'),
                '$.promo_terms',
                json(j.promo_json)
            )
            FROM (
                SELECT json_extract(value, '$.offer_id') AS offer_id,
                       json_extract(value, '$.promo_json') AS promo_json
                FROM json_each(?1)
            ) AS j
            WHERE offers.id = j.offer_id
            """,
            (_json_param(promo_updates),),
        )
    promo_clear_ids = list(dict.fromkeys(
        it["offer_id"] for it in items if it.get("has_promo_fields") and not it.get("promo_terms")
    ))
    if promo_clear_ids:
        conn.execute(
            """UPDATE offers SET raw_payload_json = json_remove(raw_payload_json, '$.promo_terms')
               WHERE id IN (SELECT value FROM json_each(?)) AND raw_payload_json IS NOT NULL
                 AND raw_payload_json != '' AND json_valid(raw_payload_json)""",
            (_json_param(promo_clear_ids),),
        )

    sized_items = [it for it in items if it.get("available_sizes") is not None]
    if sized_items:
        sized_offer_ids = list(dict.fromkeys(it["offer_id"] for it in sized_items))
        conn.execute(
            "DELETE FROM offer_sizes WHERE offer_id IN (SELECT value FROM json_each(?))",
            (_json_param(sized_offer_ids),),
        )
        size_rows = [
            {"offer_id": it["offer_id"], "product_id": it["product_id"], "size": sz}
            for it in sized_items
            for sz in (it.get("available_sizes") or [])
        ]
        if size_rows:
            conn.execute(
                """
                INSERT OR REPLACE INTO offer_sizes (offer_id, product_id, size, updated_at)
                SELECT json_extract(value, '$.offer_id'), json_extract(value, '$.product_id'),
                       json_extract(value, '$.size'), ?1
                FROM json_each(?2)
                """,
                (timestamp, _json_param(size_rows)),
            )
        payload_updates = [
            {"offer_id": it["offer_id"], "sizes_json": json.dumps(it.get("available_sizes") or [], ensure_ascii=False)}
            for it in sized_items
        ]
        conn.execute(
            """
            UPDATE offers
            SET raw_payload_json = json_set(
                COALESCE(NULLIF(raw_payload_json, ''), '{}'),
                '$.available_sizes',
                json(j.sizes_json)
            )
            FROM (
                SELECT json_extract(value, '$.offer_id') AS offer_id,
                       json_extract(value, '$.sizes_json') AS sizes_json
                FROM json_each(?1)
            ) AS j
            WHERE offers.id = j.offer_id
            """,
            (_json_param(payload_updates),),
        )

    # SZ-04: размеры не распознаны — индекс очищается, а в payload нет ни старого, ни «подтверждённо пустого»
    unknown_ids = list(dict.fromkeys(it["offer_id"] for it in items if it.get("sizes_unknown")))
    if unknown_ids:
        conn.execute("DELETE FROM offer_sizes WHERE offer_id IN (SELECT value FROM json_each(?))",
                     (_json_param(unknown_ids),))
        conn.execute(
            """UPDATE offers SET raw_payload_json = json_remove(raw_payload_json, '$.available_sizes')
               WHERE id IN (SELECT value FROM json_each(?)) AND raw_payload_json IS NOT NULL
                 AND raw_payload_json != '' AND json_valid(raw_payload_json)""",
            (_json_param(unknown_ids),),
        )

    if history:
        conn.execute(
            """
            INSERT OR REPLACE INTO offer_price_history
                (offer_id, price, old_price, observed_at, product_id, seller_id, channel_id, condition, city)
            SELECT json_extract(value, '$.offer_id'), json_extract(value, '$.price'),
                   json_extract(value, '$.old_price'), ?1, json_extract(value, '$.product_id'),
                   json_extract(value, '$.seller_id'), json_extract(value, '$.channel_id'),
                   json_extract(value, '$.condition'), json_extract(value, '$.city')
            FROM json_each(?2)
            """,
            (timestamp, _json_param(history)),
        )

    if os.environ.get('CATALOG_CLASSIFICATION_ENABLED')=='1':
        from repositories.classification_repo import ClassificationRepository
        ClassificationRepository(conn).touch([it['product_id'] for it in items])


def sync_legacy_product_to_v2(
    conn: sqlite3.Connection,
    product: Dict[str, Any],
    now: Optional[str] = None,
    canonical_key: Optional[str] = None,
    seen_sellers: Optional[set] = None,
) -> bool:
    """
    Saves or updates a legacy product dict into the v2 tables:
    sellers, channels, canonical_products, offers, offer_price_history.
    Должно выполняться внутри открытой транзакции. Запись товара атомарна: при ошибке
    в v2 не остаётся ничего из этого товара (V651-01).
    """
    item = prepare_legacy_offer_v2(product, canonical_key=canonical_key)
    if item is None:
        return False
    write_legacy_offers_v2(conn, [item], now or utc_now_iso(), seen_sellers=seen_sellers)
    return True
