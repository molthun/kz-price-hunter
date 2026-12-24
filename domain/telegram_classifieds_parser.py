"""Парсер и фильтр частных объявлений Telegram-барахолок (TG-22–TG-26).

Используется только для источников в режиме ``source_mode == "classifieds"``
(например, «IT Барахолка KZ» — https://t.me/s/itbazarkzchannel), не изменяя
поведение парсера магазинных прайсов (4mobile и др.).

Правила:
- Сначала детерминированный разбор структурированной формы объявления;
- Локальный ИИ (existing ``ai_router`` task ``social_price_parse``) вызывается
  только при неоднозначности / частичном разборе с обёрткой ``untrusted_block``
  и строгой проверкой подтверждения цены в локальном тексте;
- Личные данные (телефоны, Telegram user id, @username автора) не попадают в
  названия, публичные API и логи;
- Город берётся строго из явного тега объявления (``#Казахстан`` не является
  локальным городом; конфликтующие локальные города отправляются на модерацию);
- Состояние ``NEW``/``USED``/``OPEN_BOX`` ставится только при подтверждении в тексте,
  иначе честно ``UNKNOWN``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from domain.models import Availability, Condition
from domain.query_parser import KZ_CITIES_MAP


# ---------------------------------------------------------------------------
# Структуры результата
# ---------------------------------------------------------------------------

@dataclass
class ClassifiedsItem:
    title: str
    price: float
    currency: str = "KZT"
    city: str = "Казахстан"
    condition: str = Condition.UNKNOWN
    condition_confirmed: bool = False
    availability: str = Availability.IN_STOCK
    unit: Optional[str] = None
    quantity: Optional[int] = None
    is_bundle: bool = False
    warranty_note: Optional[str] = None
    defect_note: Optional[str] = None
    item_key: str = "main"
    raw_snippet: str = ""
    confidence: float = 0.85
    needs_moderation: bool = False
    moderation_reason: str = ""
    topic: str = ""
    ai_assisted: bool = False


@dataclass
class ClassifiedsRejection:
    post_id: str
    reason: str
    title_preview: str = ""
    original_url: str = ""


@dataclass
class ClassifiedsParseResult:
    items: List[ClassifiedsItem] = field(default_factory=list)
    rejection: Optional[ClassifiedsRejection] = None
    needs_ai_fallback: bool = False
    city: str = "Казахстан"
    city_conflict: bool = False
    condition: str = Condition.UNKNOWN
    topic: str = ""
    original_url: str = ""
    original_namespace: str = ""
    original_post_id: str = ""
    body_text: str = ""


# ---------------------------------------------------------------------------
# Регулярные выражения разбора формы объявления
# ---------------------------------------------------------------------------

_FOOTER_SPLIT_RE = re.compile(
    r"(?im)^\s*(?:Размещено\s+\d{4}[./-]\d{2}[./-]\d{2}|в\s+теме\s+|Пользователем\s+|Перейти\s*к\s+сообщению\s*:)"
)
_TOPIC_RE = re.compile(r"(?im)^\s*в\s+теме\s+(.+?)\s*$")
_ORIG_LINK_RE = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z0-9_]+)/(\d+)(?:[/?#]|$)"
)
_HASHTAG_RE = re.compile(r"#([А-Яа-яЁёҚқҒғҢңӨөҰұҮүҺһІіA-Za-z0-9_-]+)")
_PRICE_FIELD_RE = re.compile(r"(?im)^\s*Цена\s*:\s*(.*)$")
_PII_RE = re.compile(
    r"(?:@[A-Za-z0-9_]{3,}|\bid\s*:\s*\d{5,}|\+?\b[78][\s\-().]*\d{3}[\s\-().]*\d{3}[\s\-().]*\d{2}[\s\-().]*\d{2}\b)"
)

# Теги / признаки типа сделки (TG-24)
_BUY_TAG_RE = re.compile(r"(?iu)(?:^|\s)#?куплю\b|^\s*(?:куплю|ищу|нужен|нужна|нужны|приобрету)\b")
_SELL_TAG_RE = re.compile(r"(?iu)#продам\b")
_SERVICE_TOPIC_RE = re.compile(r"(?iu)(?:подписк\w*\s+на\s+сервис|услуг|работ|ваканси|аренд)")
_SERVICE_TEXT_RE = re.compile(
    r"(?iu)(?:\bподписк[ауи]\b|\bв\s+семью\b|\bаренд[ауе]\b|\bсдам\s+в\s+аренду\b|"
    r"\bуслуги\s+по\b|\bремонт\s+на\s+дому\b|\bнастройка\s+сервер\w*\b|"
    r"\bв\s+месяц\b|\bв\s+год\b|\b/мес\b|\b/год\b)"
)
_EXCHANGE_ONLY_RE = re.compile(r"(?iu)(?:#обмен\b|\bтолько\s+обмен\b|\bобменяю\b)")
_NON_PRICE_RE = re.compile(
    r"(?iu)(?:договорн\w*|ниже\s+рынка|предлагай\w*|в\s*лс|в\s*личк\w*|уточня\w*|бесплатно|даром|обмен)"
)
_INSTALLMENT_RE = re.compile(r"(?iu)(?:рассрочк\w*|перв(?:ый|оначальный)\s+взнос|в\s+кредит|ежемесячн\w*)")

# Состояние (TG-23)
_COND_OPEN_BOX_RE = re.compile(
    r"(?iu)(?:покупал\w*\s+с\s+уценк\w*|\bс\s+уценк\w*|\bуценк[аеи]\b|\bвитринн\w*|\bopen[\s_-]?box\b|вскрыт\w*\s+упаковк\w*)"
)
_COND_USED_RE = re.compile(
    r"(?iu)(?:\bб[/\\.\s-]?у\b|\bбу\b|\bused\b|\bнаработк[аи](?!\s+на\s+отказ)\b|\bв\s+использовании\b|\bпользовал\w*\b|"
    r"\bсостояни[ея]\s*:\s*(?:хорош|отличн|идеальн|нормальн|средн)|"
    r"\bв\s+(?:хорошем|отличном|идеальном)\s+состояни[ия]\b|\bакб\s*:?\s*\d{2,3}\s*%|\bиз\s+минусов\b)"
)
_COND_STRICT_NEW_RE = re.compile(
    r"(?iu)(?:\bабсолютно\s+нов\w*|\bв\s+заводской\s+упаковк\w*|\bзапечатан\w*|"
    r"\bне\s+вскрывал\w*|\bне\s+устанавливал\w*|\bне\s+использовал\w*|\bбез\s+использовани\w*|\bsealed\b)"
)
_COND_EXPLICIT_USED_RE = re.compile(
    r"(?iu)(?:\bб[/\\.\s-]?у\b|\bбу\b|\bused\b|\bнаработк[аи](?!\s+на\s+отказ)\b|\bв\s+использовании\b|\bпользовал\w*\b|\bиз\s+минусов\b)"
)
_COND_NEW_RE = re.compile(
    r"(?iu)(?:\bабсолютно\s+нов\w*|\bнов(?:ый|ая|ое|ые)\b|\bв\s+заводской\s+упаковк\w*|"
    r"\bзапечатан\w*|\bне\s+вскрывал\w*|\bне\s+устанавливал\w*|\bне\s+использовал\w*|\bбез\s+использовани\w*|\bsealed\b)"
)

# Комплекты ПК (TG-25)
_PC_BUNDLE_RE = re.compile(
    r"(?iu)(?:\bкомплект\s+пк\b|\bигровой\s+(?:комплект\s+)?пк\b|\bсистемн(?:ый\s+блок|ик)\b|"
    r"\bсборка\s+пк\b|\bпк\s+в\s+сборе\b)"
)
_GARANTY_RE = re.compile(r"(?iu)(?:гаранти[яию]\s*[^.,;\n]{0,50})")
_DEFECT_RE = re.compile(r"(?iu)(?:из\s+минусов\s*[^.\n]{0,120}|дефект\w*\s*[^.\n]{0,100}|не\s+работает\s+[^.,;\n]{0,60})")

# Количество и единица измерения
_QTY_RE = re.compile(r"(?iu)\b(\d{1,4})\s*(?:шт(?:ук|уки|\.)?)\b")
_UNIT_RE = re.compile(r"(?iu)(?:за\s*(?:1\s*)?|/\s*)(шт(?:уку|ук|\.)?|бухт[ауы]?|комплект|набор|упак(?:овку|\.)?|метр|м)\b")

# Цены
_PRICE_TOKEN_RE = re.compile(
    r"(?iu)(?:^|[\s:(\-–—,/])"
    r"(?:(\d{1,4}(?:[.,]\d)?)\s*[кk](?![а-яa-z0-9])|"
    r"(\d{1,3}(?:[\s.,]\d{3})+|\d{4,8}))"
    r"(?:\s*(?:₸|тг\.?|тенге|kzt))?"
)
_RANGE_RE = re.compile(
    r"(?iu)(\d{1,3}(?:[\s.,]\d{3})+|\d{4,7}|\d{1,4}\s*[кk])\s*(?:₸|тг\.?|тенге)?\s*[-–—]\s*"
    r"(\d{1,3}(?:[\s.,]\d{3})+|\d{4,7}|\d{1,4}\s*[кk])\s*(?:₸|тг\.?|тенге)?"
)
_FOREIGN_CURRENCY_RE = re.compile(r"(?iu)(?:\$|usd|€|eur|₽|руб\.?|rub)")


def strip_service_footer(raw_text: str, channel_handle: str = "") -> Tuple[str, str, str, str, str]:
    """Отделяет тело объявления от служебного футера IT Барахолки (TG-32).

    Ссылку оригинала (``t.me/<ns>/<id>``) извлекает СТРОГО из доверенного футера
    (после «Перейти к сообщению:» / блока футера), никогда не подхватывая
    произвольные цитаты и ссылки из тела объявления.
    """
    text = (raw_text or "").strip()
    if not text:
        return "", "", "", "", ""

    m_footer = _FOOTER_SPLIT_RE.search(text)
    if not m_footer:
        return text, "", "", "", ""

    body = text[:m_footer.start()].strip()
    footer = text[m_footer.start():]

    topic = ""
    m_topic = _TOPIC_RE.search(footer)
    if m_topic:
        topic = m_topic.group(1).strip()

    orig_url = ""
    orig_ns = ""
    orig_pid = ""
    # Предпочитаем ссылку непосредственно после маркера «Перейти к сообщению:» в футере
    m_goto = re.search(r"(?im)Перейти\s*к\s+сообщению\s*:?\s*(.*)$", footer, re.DOTALL)
    link_search_zone = m_goto.group(1) if m_goto else footer
    for m in _ORIG_LINK_RE.finditer(link_search_zone):
        ns, pid = m.group(1), m.group(2)
        if channel_handle and ns.lower() == channel_handle.lower():
            continue
        orig_ns = ns
        orig_pid = pid
        orig_url = f"https://t.me/{ns}/{pid}"
        break

    return body, topic, orig_url, orig_ns, orig_pid


def sanitize_public_text(text: str) -> str:
    """Убирает личные Telegram ID, @username и телефоны из публичного текста."""
    cleaned = _PII_RE.sub("", text or "")
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,.-|")
    return cleaned


def _parse_single_price_token(raw_num: str, is_k: bool = False) -> Optional[float]:
    if not raw_num:
        return None
    try:
        if is_k:
            val = float(raw_num.replace(",", ".").strip()) * 1000.0
        else:
            digits = re.sub(r"[\s.,]", "", raw_num)
            if not digits.isdigit():
                return None
            val = float(int(digits))
    except ValueError:
        return None
    if 500.0 <= val <= 50_000_000.0:
        return val
    return None


def _extract_city_from_tags(body_text: str) -> Tuple[str, bool, bool]:
    """Извлекает город строго из явных тегов объявления.

    Возвращает ``(city, is_kazakhstan_tag, has_conflict)``.
    """
    # Берём верхнюю часть поста (первые 4 непустых строки — там идут теги #продам, #Алматы)
    head_lines = [ln.strip() for ln in body_text.splitlines() if ln.strip()][:5]
    head = "\n".join(head_lines)
    tags = _HASHTAG_RE.findall(head)

    found_cities: List[str] = []
    has_kz_tag = False
    for tag in tags:
        tl = tag.strip().lower().replace("ё", "е")
        if tl in ("казахстан", "рк", "kz", "kazakhstan"):
            has_kz_tag = True
            continue
        if tl in KZ_CITIES_MAP:
            canon = KZ_CITIES_MAP[tl]
            if canon not in found_cities:
                found_cities.append(canon)

    # Проверяем случай «#Алмата / Астана» в шапке тегов
    if found_cities and "/" in head:
        for variant, canon in KZ_CITIES_MAP.items():
            if canon not in found_cities and re.search(rf"(?iu)(?<!\w){re.escape(variant)}(?!\w)", head):
                found_cities.append(canon)

    if len(found_cities) > 1:
        return "Казахстан", has_kz_tag, True
    if len(found_cities) == 1:
        return found_cities[0], has_kz_tag, False
    if has_kz_tag:
        return "Казахстан", True, False
    return "Казахстан", False, False


def _detect_condition(title: str, description: str) -> Tuple[str, bool]:
    """Определяет состояние строго по подтверждённому описанию (TG-23)."""
    combined = f"{title}\n{description}"
    if _COND_OPEN_BOX_RE.search(combined):
        return Condition.OPEN_BOX, True
    if _COND_STRICT_NEW_RE.search(combined) and not _COND_EXPLICIT_USED_RE.search(combined):
        return Condition.NEW, True
    if _COND_USED_RE.search(combined):
        return Condition.USED, True
    if _COND_NEW_RE.search(combined):
        return Condition.NEW, True
    return Condition.UNKNOWN, False


def _normalize_unit(raw_unit: Optional[str]) -> Optional[str]:
    if not raw_unit:
        return None
    u = raw_unit.strip().lower().rstrip(".")
    if u.startswith("шт"):
        return "шт"
    if u.startswith("бухт"):
        return "бухта"
    if u.startswith("упак"):
        return "упаковка"
    if u in ("м", "метр"):
        return "м"
    return u


def _extract_title_and_description(body_text: str) -> Tuple[str, str, str]:
    """Разделяет тело объявления на (title, description, price_line)."""
    price_line = ""
    m_price = _PRICE_FIELD_RE.search(body_text)
    if m_price:
        price_line = m_price.group(1).strip()

    content_lines: List[str] = []
    for ln in body_text.splitlines():
        s = ln.strip()
        if not s or s == ",":
            continue
        if _PRICE_FIELD_RE.match(s):
            continue
        # Строка только из хэштегов и запятых/слэшей
        without_tags = _HASHTAG_RE.sub("", s)
        if not re.sub(r"[\s,/\\|•·-]+", "", without_tags):
            continue
        # Удаляем ведущие хэштеги из первой строки заголовка
        if not content_lines and s.startswith("#"):
            s = re.sub(r"^(?:#[А-Яа-яЁёҚқҒғҢңӨөҰұҮүҺһІіA-Za-z0-9_-]+[\s,/]*)+", "", s).strip()
            if not s:
                continue
        content_lines.append(s)

    if not content_lines:
        return "", "", price_line

    title = sanitize_public_text(content_lines[0])
    description = sanitize_public_text("\n".join(content_lines[1:])) if len(content_lines) > 1 else ""
    return title, description, price_line


def _parse_multi_item_price_line(price_line: str) -> List[Tuple[str, float, Optional[str]]]:
    """Разбирает строку вида ``Клавиатура 24000 тг, Мышка 8000 тг`` с проверкой валюты и единицы (TG-32)."""
    parts = [p.strip() for p in re.split(r"[,;\n]+", price_line) if p.strip()]
    if len(parts) < 2:
        return []
    out: List[Tuple[str, float, Optional[str]]] = []
    for part in parts:
        # Исключаем иностранную валюту без KZT (TG-32)
        if _FOREIGN_CURRENCY_RE.search(part) and not re.search(r"(?iu)(?:₸|тг|тенге|kzt)", part):
            return []
        unit_m = _UNIT_RE.search(part)
        unit = _normalize_unit(unit_m.group(1)) if unit_m else "шт"
        part_clean = _UNIT_RE.sub("", part).strip()
        m = re.match(
            r"(?iu)^([А-Яа-яЁёA-Za-z0-9][А-Яа-яЁёA-Za-z0-9\s\-/()]{1,60}?)\s*[:\-–—]?\s*"
            r"(?:(\d{1,4}(?:[.,]\d)?)\s*[кk](?![а-яa-z0-9])|(\d{1,3}(?:[\s.,]\d{3})+|\d{4,7}))"
            r"\s*(?:₸|тг\.?|тенге|kzt)?\s*$",
            part_clean,
        )
        if not m:
            return []
        name = m.group(1).strip(" :-–—")
        val = _parse_single_price_token(m.group(2) or m.group(3), is_k=bool(m.group(2)))
        if not name or val is None:
            return []
        out.append((name, val, unit))
    return out if len(out) >= 2 else []


def _parse_body_model_prices(title: str, description: str) -> List[Tuple[str, str, float, Optional[int], Optional[str], str, bool]]:
    """Разбирает явные модели с индивидуальной ценой, валютой и состоянием в описании (TG-32)."""
    pattern = re.compile(
        r"(?iu)(?:Модель|Арт(?:икул)?\.?)\s+([A-Za-z0-9][A-Za-z0-9\-/]{2,30})"
        r"([^.\n]{0,120}?)"
        r"(?:(\d{1,4})\s*шт\.?[^.\n]{0,40}?)?"
        r"(?:по|—|-|:)\s*"
        r"(?:(\d{1,4}(?:[.,]\d)?)\s*[кk](?![а-яa-z0-9])|(\d{1,3}(?:[\s.,]\d{3})+|\d{4,7}))"
        r"(\s*(?:₸|тг\.?|тенге|kzt|\$|usd|€|eur|₽|руб\.?|rub)?)"
        r"(?:\s*(?:за\s*(?:1\s*)?|/\s*)(шт(?:уку|ук|\.)?|бухт[ауы]?|комплект|упак(?:овку|\.)?))?"
    )
    matches = list(pattern.finditer(description))
    if len(matches) < 2:
        return []
    out: List[Tuple[str, str, float, Optional[int], Optional[str], str, bool]] = []
    seen_models = set()
    for m in matches:
        model_code = m.group(1).strip()
        if model_code.lower() in seen_models:
            continue
        cur_txt = (m.group(6) or "").strip()
        if cur_txt and _FOREIGN_CURRENCY_RE.search(cur_txt):
            continue
        seen_models.add(model_code.lower())
        qty = int(m.group(3)) if m.group(3) else None
        val = _parse_single_price_token(m.group(4) or m.group(5), is_k=bool(m.group(4)))
        unit = _normalize_unit(m.group(7)) or "шт"
        if val is None:
            continue
        seg = m.group(0)
        seg_cond, seg_conf = _detect_condition(model_code, seg)
        item_title = f"{title} {model_code}".strip() if model_code.lower() not in title.lower() else title
        out.append((model_code, item_title, val, qty, unit, seg_cond, seg_conf))
    return out if len(out) >= 2 else []


def _extract_single_price(price_line: str) -> Tuple[Optional[float], Optional[str]]:
    """Извлекает единственную подтверждённую цену и единицу измерения из поля «Цена»."""
    if not price_line:
        return None, None
    if _FOREIGN_CURRENCY_RE.search(price_line) and not re.search(r"(?iu)(?:₸|тг|тенге|kzt)", price_line):
        return None, None
    # Не парсим как одну цену, если это явный диапазон «18000 - 28000»
    if _RANGE_RE.search(price_line):
        return None, None
    unit_m = _UNIT_RE.search(price_line)
    unit = _normalize_unit(unit_m.group(1)) if unit_m else None
    prices: List[float] = []
    for m in _PRICE_TOKEN_RE.finditer(price_line):
        val = _parse_single_price_token(m.group(1) or m.group(2), is_k=bool(m.group(1)))
        if val is not None:
            prices.append(val)
    if len(prices) == 1:
        return prices[0], unit
    return None, unit


class TelegramClassifiedsParser:
    """Детерминированный парсер объявлений Telegram-барахолок с опциональным ИИ-фолбэком."""

    @classmethod
    def parse(
        cls,
        raw_text: str,
        *,
        post_id: str = "",
        channel_handle: str = "",
        channel_post_url: str = "",
    ) -> ClassifiedsParseResult:
        body, topic, orig_url, orig_ns, orig_pid = strip_service_footer(raw_text, channel_handle=channel_handle)
        effective_url = orig_url or channel_post_url
        res = ClassifiedsParseResult(
            topic=topic,
            original_url=effective_url,
            original_namespace=orig_ns,
            original_post_id=orig_pid,
            body_text=body,
        )
        if not body:
            res.rejection = ClassifiedsRejection(post_id=post_id, reason="empty_post", original_url=effective_url)
            return res

        title, description, price_line = _extract_title_and_description(body)
        title_preview = (title or body.splitlines()[0])[:100]

        # 1. Фильтр типа сделки (TG-24, TG-32: явная проверка нормализованного набора хэштегов)
        head_tag_set = {t.strip().lower().replace("ё", "е") for t in _HASHTAG_RE.findall("\n".join(body.splitlines()[:4]))}
        has_buy_tag = "куплю" in head_tag_set
        has_sell_tag = "продам" in head_tag_set
        has_exchange_tag = "обмен" in head_tag_set

        if has_buy_tag or (_BUY_TAG_RE.search(body[:160]) and not has_sell_tag):
            res.rejection = ClassifiedsRejection(
                post_id=post_id, reason="buy_request", title_preview=title_preview, original_url=effective_url
            )
            return res

        # TG-32: #обмен без #продам — не представлять цену обмена как продажу
        if has_exchange_tag and not has_sell_tag:
            res.rejection = ClassifiedsRejection(
                post_id=post_id, reason="exchange_only", title_preview=title_preview, original_url=effective_url
            )
            return res

        if _SERVICE_TOPIC_RE.search(topic) or _SERVICE_TEXT_RE.search(f"{title}\n{price_line}"):
            res.rejection = ClassifiedsRejection(
                post_id=post_id, reason="service_or_subscription", title_preview=title_preview, original_url=effective_url
            )
            return res

        if _INSTALLMENT_RE.search(price_line):
            res.rejection = ClassifiedsRejection(
                post_id=post_id, reason="installment_or_downpayment", title_preview=title_preview, original_url=effective_url
            )
            return res

        if not title or len(title) < 2:
            res.rejection = ClassifiedsRejection(
                post_id=post_id, reason="non_product", title_preview=title_preview, original_url=effective_url
            )
            return res

        # 2. Город (TG-23)
        city, _is_kz, city_conflict = _extract_city_from_tags(body)
        res.city = city
        res.city_conflict = city_conflict

        # 3. Состояние (TG-23)
        condition, cond_confirmed = _detect_condition(title, description)
        res.condition = condition

        # 4. Признаки комплекта, гарантии, дефектов, количества
        is_bundle = bool(_PC_BUNDLE_RE.search(f"{title}\n{description}"))
        m_war = _GARANTY_RE.search(description)
        warranty_note = m_war.group(0).strip() if m_war else None
        m_def = _DEFECT_RE.search(description)
        defect_note = m_def.group(0).strip() if m_def else None
        m_qty = _QTY_RE.search(f"{title}\n{description}")
        qty = int(m_qty.group(1)) if m_qty else None

        # 5. Проверка «Цена договорная / ниже рынка / пустая цена / только обмен»
        if price_line and _NON_PRICE_RE.search(price_line):
            single_p, _ = _extract_single_price(price_line)
            if single_p is None:
                reason = "exchange_only" if _EXCHANGE_ONLY_RE.search(f"{body[:120]}\n{price_line}") else "no_confirmed_price"
                res.rejection = ClassifiedsRejection(
                    post_id=post_id, reason=reason, title_preview=title_preview, original_url=effective_url
                )
                return res

        if not price_line and _EXCHANGE_ONLY_RE.search(body[:200]):
            res.rejection = ClassifiedsRejection(
                post_id=post_id, reason="exchange_only", title_preview=title_preview, original_url=effective_url
            )
            return res

        # 6. Разбор нескольких позиций с однозначной связью «позиция -> цена» (TG-25, TG-32)
        multi_line = _parse_multi_item_price_line(price_line)
        if multi_line:
            for item_name, item_price, item_unit in multi_line:
                # TG-32: стабильный ключ без индекса idx (перестановка строк не меняет offer.id)
                norm_name = " ".join(item_name.lower().split())
                slug = hashlib.sha1(norm_name.encode("utf-8")).hexdigest()[:10]
                item_cond, item_conf = _detect_condition(item_name, "")
                if not item_conf:
                    item_cond, item_conf = condition, cond_confirmed
                res.items.append(
                    ClassifiedsItem(
                        title=item_name,
                        price=item_price,
                        city=city,
                        condition=item_cond,
                        condition_confirmed=item_conf,
                        unit=item_unit or "шт",
                        is_bundle=bool(_PC_BUNDLE_RE.search(item_name)),
                        warranty_note=warranty_note,
                        defect_note=defect_note,
                        item_key=f"item_{slug}",
                        raw_snippet=price_line[:240],
                        confidence=0.88,
                        needs_moderation=city_conflict,
                        moderation_reason="city_conflict" if city_conflict else "",
                        topic=topic,
                    )
                )
            return res

        # Явные модели с ценами в описании (например, 265815 Legrand 601237 @ 18000, 601238 @ 28000)
        body_models = _parse_body_model_prices(title, description)
        if body_models:
            for model_code, item_title, item_price, item_qty, item_unit, seg_cond, seg_conf in body_models:
                code_slug = re.sub(r"[^a-z0-9]+", "", model_code.lower())[:20] or hashlib.sha1(item_title.lower().encode("utf-8")).hexdigest()[:10]
                res.items.append(
                    ClassifiedsItem(
                        title=item_title,
                        price=item_price,
                        city=city,
                        condition=seg_cond if seg_conf else condition,
                        condition_confirmed=seg_conf or cond_confirmed,
                        unit=item_unit,
                        quantity=item_qty,
                        is_bundle=False,
                        warranty_note=warranty_note,
                        defect_note=defect_note,
                        item_key=f"model_{code_slug}",
                        raw_snippet=f"{item_title}: {int(item_price)} ₸",
                        confidence=0.88,
                        needs_moderation=city_conflict,
                        moderation_reason="city_conflict" if city_conflict else "",
                        topic=topic,
                    )
                )
            return res

        # Диапазон без однозначной привязки моделей -> на модерацию (не дробить и не брать min)
        if price_line and _RANGE_RE.search(price_line):
            res.needs_ai_fallback = True
            res.rejection = ClassifiedsRejection(
                post_id=post_id, reason="ambiguous_price_range", title_preview=title_preview, original_url=effective_url
            )
            return res

        # 7. Одна подтверждённая цена из поля «Цена:»
        price_val, unit = _extract_single_price(price_line)
        if price_val is not None:
            res.items.append(
                ClassifiedsItem(
                    title=title,
                    price=price_val,
                    city=city,
                    condition=condition,
                    condition_confirmed=cond_confirmed,
                    unit=unit or ("шт" if qty and qty > 1 else None),
                    quantity=qty,
                    is_bundle=is_bundle,
                    warranty_note=warranty_note,
                    defect_note=defect_note,
                    item_key="main",
                    raw_snippet=f"{title} — {price_line}"[:240],
                    confidence=0.92 if not city_conflict else 0.72,
                    needs_moderation=city_conflict,
                    moderation_reason="city_conflict" if city_conflict else "",
                    topic=topic,
                )
            )
            return res

        # 8. Если «Цена:» пуста или нестандартна — помечаем для осторожного ИИ-фолбэка / модерации
        if price_line:
            res.needs_ai_fallback = True
        res.rejection = ClassifiedsRejection(
            post_id=post_id, reason="no_confirmed_price", title_preview=title_preview, original_url=effective_url
        )
        return res

    @classmethod
    async def parse_with_ai_fallback(
        cls,
        raw_text: str,
        *,
        post_id: str = "",
        channel_handle: str = "",
        channel_post_url: str = "",
        config: Optional[Dict[str, Any]] = None,
    ) -> ClassifiedsParseResult:
        """Сначала правила, затем существующий ai_router (social_price_parse) при неоднозначности."""
        res = cls.parse(
            raw_text,
            post_id=post_id,
            channel_handle=channel_handle,
            channel_post_url=channel_post_url,
        )
        if res.items or not res.needs_ai_fallback:
            return res

        try:
            import ai_router
            from domain.instagram_price_parser import _price_grounded_in_text, compute_post_content_hash
        except Exception:
            return res

        safe_body = sanitize_public_text(res.body_text)[:1500]
        prompt = (
            "Извлеки только физические товары на продажу с явно указанной ценой в тенге (KZT) "
            "из объявления барахолки. Не выдумывай цены, не дели диапазоны без привязки к моделям, "
            "игнорируй рассрочки, аренду, услуги и запросы «куплю». Верни строго JSON "
            '{"items":[{"title":"...","price":123000,"unit":"шт"}]} или {"items":[]}.\n'
            + ai_router.untrusted_block(safe_body, label="CLASSIFIEDS_POST")
        )
        cache_key = f"cls_v1|{compute_post_content_hash(safe_body)}"
        try:
            ai_res = await ai_router.run("social_price_parse", prompt, cache_key=cache_key, config=config)
            ai_data = ai_res.get("result") if isinstance(ai_res, dict) and "result" in ai_res else ai_res
        except Exception:
            return res

        if not isinstance(ai_data, dict):
            return res
        raw_items = ai_data.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            return res

        validated: List[ClassifiedsItem] = []
        body_tokens = {
            t for t in re.findall(r"[a-zа-яё0-9]{2,}", safe_body.lower())
            if t not in ("продам", "цена", "тенге", "тг", "шт", "новый", "бу", "алматы", "астана", "шымкент", "казахстан")
        }
        _SPEC_UNIT_NEAR_RE = re.compile(
            r"(?iu)\b(\d+)\s*(?:гб|gb|тб|tb|мб|mb|гц|hz|вт|w|мм|mm|см|cm|час\w*|мес\w*|год\w*|лет|rpm|mah|мач|ppi|dpi|px|x\d+)\b"
        )
        _PRICE_CTX_RE = re.compile(r"(?iu)(?:цена|стоимост|отдам|продам|за\s+\d|тг|₸|тенге|kzt|\d+\s*[кk]\b|тыс)")

        for entry in raw_items[:6]:
            if not isinstance(entry, dict):
                continue
            item_title = sanitize_public_text(str(entry.get("title") or "").strip())
            try:
                item_price = float(entry.get("price"))
            except (TypeError, ValueError):
                continue
            if not item_title or not (500.0 <= item_price <= 50_000_000.0):
                continue
            # TG-29: запрет галлюцинаций модели — название должно иметь перекрытие токенов с текстом объявления
            title_tokens = {
                t for t in re.findall(r"[a-zа-яё0-9]{2,}", item_title.lower())
                if t not in ("новый", "бу", "шт", "комплект", "товар")
            }
            if not (title_tokens & body_tokens):
                continue
            # TG-29: строгая проверка подтверждения цены в ценовом контексте (исключая диапазоны и числа характеристик)
            if not _price_grounded_in_text(item_price, safe_body):
                continue
            # Проверяем, что цена встречается на строке с ценовым контекстом и не является единственно числом характеристики/диапазона
            price_int = str(int(item_price))
            k_int = str(int(item_price // 1000)) if item_price % 1000 == 0 else ""
            has_price_line_ctx = False
            for ln in safe_body.splitlines():
                if _RANGE_RE.search(ln):
                    continue
                if not _PRICE_CTX_RE.search(ln):
                    continue
                ln_no_specs = _SPEC_UNIT_NEAR_RE.sub(" ", ln)
                if _price_grounded_in_text(item_price, ln_no_specs) or (
                    k_int and re.search(rf"(?iu)\b{re.escape(k_int)}\s*(?:к|k|тыс\w*)\b", ln_no_specs)
                ):
                    has_price_line_ctx = True
                    break
            if not has_price_line_ctx:
                continue
            slug = hashlib.sha1(" ".join(item_title.lower().split()).encode("utf-8")).hexdigest()[:10]
            validated.append(
                ClassifiedsItem(
                    title=item_title,
                    price=item_price,
                    city=res.city,
                    condition=res.condition,
                    condition_confirmed=res.condition != Condition.UNKNOWN,
                    unit=_normalize_unit(entry.get("unit")),
                    is_bundle=bool(_PC_BUNDLE_RE.search(item_title)),
                    item_key=f"ai_{slug}",
                    raw_snippet=f"{item_title}: {int(item_price)} ₸ (AI)",
                    confidence=0.78,
                    needs_moderation=res.city_conflict,
                    moderation_reason="city_conflict" if res.city_conflict else "",
                    topic=res.topic,
                    ai_assisted=True,
                )
            )

        if validated:
            res.items = validated
            res.rejection = None
        return res
