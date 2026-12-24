"""Универсальный парсер многострочных прайс-листов из публикаций Instagram (IG-02, IG-07..IG-09, v6.99.1).

Назначение:
- Разбирает реальные многострочные прайсы магазинов Казахстана (русский и казахский языки),
  включая несколько товарных блоков в одной публикации с наследованием модели из заголовка.
- Поддерживает короткие подзаголовки моделей (`18 Pro`, `18 Pro Max`, `17 Pro`, `S25 Ultra`)
  с наследованием бренда/семейства (`iPhone`, `Samsung Galaxy`), исключает рекламные вступления
  («Друзья, поступление iPhone 18 серии…») из названия товара.
- Наследует тип SIM (`eSIM`, `SIM+eSIM`, `2 SIM`), память и цвета (включая цвета на следующей
  строке после цены или в подзаголовке).
- Различает разные модели, объёмы памяти, типы SIM и цвета при дедупликации (не схлопывает
  разные конфигурации с одинаковой ценой).
- Исключает ложные цены: первый/первоначальный взнос, ежемесячный платёж, рассрочку, кредит,
  предоплату, телефоны, годы, проценты АКБ и объём памяти.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from domain.models import Availability, Condition
from domain.query_parser import KZ_CITIES_MAP


def _canonical_color_key(color: Optional[str]) -> str:
    """IG-25: Порядко-независимый канонический ключ цветовой группы:
    '(Silver, Glacier, Black)' == '(Black, Silver, Glacier)' -> 'black+glacier+silver'."""
    if not color:
        return ""
    tokens = []
    for part in re.split(r"[,/|;•]+", str(color)):
        norm = re.sub(r"[^a-zа-яёәғқңөұүһі0-9]+", "_", part.strip().lower()).strip("_")
        if norm:
            tokens.append(norm)
    return "+".join(sorted(set(tokens)))


@dataclass
class InstagramPriceItem:
    """Одна распознанная позиция из публикации Instagram."""

    title: str
    price: float
    old_price: Optional[float] = None
    model_header: str = ""
    storage: Optional[str] = None
    ram: Optional[str] = None
    color: Optional[str] = None
    sim_config: Optional[str] = None
    region_or_kit: Optional[str] = None
    condition: str = Condition.NEW
    city: str = "Все"
    availability: str = Availability.IN_STOCK
    confidence: float = 0.85
    raw_line: str = ""
    source_kind: str = "rules"  # "rules" | "ai_fallback"
    battery_pct: Optional[str] = None
    cosmetic_grade: Optional[str] = None
    instance_id: Optional[str] = None

    def variant_key(self) -> str:
        """Стабильный ключ комплектации (IG-08 / IG-17 / IG-25 / TG-03 / TG-07):
        - Если у экземпляра есть точный instance_id (например, post:4273 из одиночного поста
          или ссылки в ежедневной сводке), он является первичным стабильным ключом экземпляра,
          чтобы одиночный пост и сводка ссылались на один и тот же offer.id.
        - Иначе различает модель, память, SIM, цветовую группу, регион, состояние и АКБ/оценку."""
        if self.instance_id and self.instance_id.strip():
            return f"inst:{self.instance_id.strip().lower()}"
        base_source = self.model_header.strip() if (self.model_header and self.model_header.strip()) else self.title
        if not self.model_header and self.color:
            # Убираем несортированный цвет из базы title, чтобы перестановка цветов не меняла variant_key
            base_source = re.sub(re.escape(self.color), " ", base_source, flags=re.I)
        base_norm = re.sub(r"[^a-zа-яёәғқңөұүһі0-9]+", "_", base_source.lower()).strip("_")[:96]
        parts = [
            base_norm,
            (self.ram or "").lower(),
            (self.storage or "").lower(),
            (self.sim_config or "").lower(),
            _canonical_color_key(self.color),
            (self.region_or_kit or "").lower(),
            (self.condition or Condition.NEW).lower(),
            (f"bat:{self.battery_pct}" if self.battery_pct else ""),
            (f"grade:{self.cosmetic_grade}" if self.cosmetic_grade else ""),
        ]
        return "|".join(p for p in parts if p)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def compute_post_content_hash(
    text: str,
    media_urls: Optional[Iterable[str]] = None,
    inline_post_links: Optional[Dict[Any, Any]] = None,
) -> str:
    """Детерминированный SHA-256 содержимого поста для отслеживания правок текста, медиа и ссылок (TG-10)."""
    norm_text = " ".join((text or "").split()).strip()
    norm_media = sorted(str(u).strip() for u in (media_urls or ()) if u and str(u).strip())
    payload = f"{norm_text}\n---\n" + "\n".join(norm_media)
    if inline_post_links:
        norm_links: List[Tuple[int, str]] = []
        for k, v in inline_post_links.items():
            v_str = str(v or "").strip()
            if not v_str:
                continue
            try:
                k_int = int(k)
            except (TypeError, ValueError):
                k_int = -1
            norm_links.append((k_int, v_str))
        if norm_links:
            norm_links.sort()
            payload += "\n---\n" + "\n".join(f"{k}:{v}" for k, v in norm_links)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ===== Паттерны очистки, валют, памяти, SIM, цветов, состояний (RU + KZ) =====

_PHONE_RE = re.compile(
    r"(?<![A-Za-zА-Яа-яЁё\d.])(?:\+?7|8)[\s\-()]*7(?:[\s\-()]*\d){9}(?![A-Za-zА-Яа-яЁё\d])"
)
_PRICE_RANGE_IN_PHONE_RE = re.compile(r"000\s*[-–—]\s*\d")
_PHONE_TRAILING_CURRENCY_RE = re.compile(r"^\s*(?:тенге|теңге|тг\.?|₸|kzt)\b", re.I)


def _is_valid_phone_match(line: str, m: re.Match) -> bool:
    seg = m.group(0)
    if _PRICE_RANGE_IN_PHONE_RE.search(seg):
        return False
    if _PHONE_TRAILING_CURRENCY_RE.match(line[m.end():]):
        return False
    if seg.startswith("7") and not seg.startswith("+7") and " - " in seg:
        return False
    return True


def _contains_phone_number(line: str) -> bool:
    """Универсально распознаёт мобильные и городские номера Казахстана (11 цифр: +7/8 + 7xxxxxxxxx),
    не путая их с ценами, диапазонами цен и артикулами."""
    if not line:
        return False
    return any(_is_valid_phone_match(line, m) for m in _PHONE_RE.finditer(line))


def _mask_phones(line: str) -> str:
    return _PHONE_RE.sub(
        lambda m: ("X" * len(m.group(0))) if _is_valid_phone_match(line, m) else m.group(0),
        line,
    )


def _strip_phones(line: str) -> str:
    """Удаляет валидные телефонные номера (и опциональный префикс «Телефон:»/«Тел:») из строки (IG-16)."""
    if not line:
        return ""
    out = _PHONE_RE.sub(
        lambda m: " " if _is_valid_phone_match(line, m) else m.group(0),
        line,
    )
    out = re.sub(r"(?i)(?:^|\s)(?:телефон|тел\.?|tel\.?|phone)\s*[:\-–—]*\s*(?=$|\s)", " ", out)
    return " ".join(out.split()).strip(" ,;:-–—")
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
_HANDLE_OR_TAG_RE = re.compile(r"(?:^|\s)[@#][a-zа-яё0-9._-]+", re.I)

# IG-09: Контакты, адреса, доставка, рассрочка, первый взнос, ежемесячный платёж (RU + KZ)
_NON_PRODUCT_LINE_RE = re.compile(
    r"(?i)(?:whatsapp|ватсап|вацап|direct|директ|инстаграм|instagram|telegram|телеграм|"
    r"адрес|мекен[- ]?жай|ул\.|улица|проспект|пр\.|көшесі|тд\b|трц\b|этаж|бутик|офис|"
    r"доставка|жеткізу|самовывоз|график\s+работы|режим\s+работы|жұмыс\s+уақыты|"
    r"рассрочк\w*|бөліп\s+төлеу|кредит\w*|kaspi\s*(?:red|gold|qr|pay|0-0-12|0-0-24)|"
    r"перв(?:ый|оначальн\w*)\s+взнос|алғашқы\s+жарна|бастапқы\s+жарна|"
    r"предоплат\w*|аванс\b|залог\b|депозит\b|переплат\w*|доплат\w*|"
    r"ежемесячн\w*|в\s+месяц\b|/\s*мес\.?\b|айына\b|ай\s+сайын\b|"
    r"кредитн\w*\s+плат[её]ж|плат[её]ж\s+в\s+месяц|ай\s+сайынғы\s+төлем|"
    r"звоните|пишите|хабарласыңыз|тапсырыс|заказ\s+в|"
    r"подписывайтесь|тіркеліңіз|обмен\s+и\s+возврат|trade[- ]?in)"
)

# Рекламные вступления («Друзья, поступление iPhone 18 серии», «Обновлённый прайс на …»)
_PROMO_INTRO_RE = re.compile(
    r"(?i)(?:\bдрузья\b|\bпривет\b|\bдобр(?:ый|ого)\s+дн|\bпоступлени[ея]\b|\bновинк[аи]\b|"
    r"\bвстречайте\b|\bактуальн(?:ый|ые)\s+(?:прайс|цены)\b|\bсерии\b|\bлинейк[аи]\b|"
    r"\bу\s+нас\s+в\s+наличии\b|\bсалем\b|\bсәлем\b|\bдостар\b|\bжаңа\s+түсім\b)"
)

# Бренды / семейства устройств
_BRAND_FAMILY_PATTERNS: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"(?i)\b(?:iphone|айфон)\b"), "iPhone"),
    (re.compile(r"(?i)\b(?:ipad|айпад)\b"), "iPad"),
    (re.compile(r"(?i)\b(?:macbook|макбук)\b"), "MacBook"),
    (re.compile(r"(?i)\b(?:apple\s*watch)\b"), "Apple Watch"),
    (re.compile(r"(?i)\b(?:airpods)\b"), "AirPods"),
    (re.compile(r"(?i)\b(?:samsung\s+galaxy|galaxy)\b"), "Samsung Galaxy"),
    (re.compile(r"(?i)\b(?:xiaomi|redmi|poco)\b"), "Xiaomi"),
    (re.compile(r"(?i)\b(?:google\s+pixel|pixel)\b"), "Google Pixel"),
    (re.compile(r"(?i)\b(?:playstation|ps\s*5|ps\s*4)\b"), "PlayStation"),
    (re.compile(r"(?i)\b(?:dyson|дайсон)\b"), "Dyson"),
)

# Полные заголовки модели (содержат бренд/линейку)
_HEADER_BRAND_OR_TYPE_RE = re.compile(
    r"(?i)\b(?:"
    r"iphone|айфон|ipad|айпад|macbook|макбук|airpods|apple\s*watch|imac|mac\s*mini|"
    r"samsung|galaxy|xiaomi|redmi|poco|huawei|honor|realme|oppo|vivo|oneplus|google\s*pixel|pixel|nothing\s*phone|"
    r"sony|playstation|ps\s*5|ps\s*4|xbox|nintendo\s*switch|steam\s*deck|"
    r"dyson|дайсон|roborock|dreame|yandex|яндекс\s*станция|алиса|jbl|marshall|garmin|"
    r"asus|lenovo|acer|hp|msi|dell|lg|bosch|tefal|philips|canon|nikon|gopro|dji|"
    r"смартфон|ноутбук|планшет|наушник|телевизор|пылесос|часы|приставка|фен|стайлер|"
    r"телефондар|смартфондар|ноутбуктер|сағаттар"
    r")\b"
)

# IG-07: Короткие подзаголовки моделей без повтора бренда («18 Pro», «18 Pro Max», «17 Air», «S25 Ultra», «Pro Max»)
_SHORT_MODEL_SUBHEADER_RE = re.compile(
    r"^(?:"
    r"(?:1[1-9]|20)\s*(?:pro\s*max|pro|plus|mini|air|ultra|e)?|"
    r"(?:pro\s*max|pro|air|plus|mini|ultra)|"
    r"s2[1-9]\s*(?:ultra|plus|\+|fe)?|"
    r"z\s*(?:fold|flip)\s*\d+|"
    r"tab\s*[as]\d+(?:\s*(?:ultra|plus|fe))?|"
    r"note\s*\d+(?:\s*(?:pro\s*\+|pro\s*plus|pro|s))?|"
    r"watch\s*(?:ultra\s*\d*|series\s*\d+|se\s*\d*)"
    r")(?:\s*\([^)]*\))?$",
    re.I,
)

# Память: 12/256GB, 8/256, 256GB, 512 гб, 128b (опечатка), 1TB, 2 ТБ, 256 (в начале строки)
_RAM_ROM_RE = re.compile(r"\b(4|6|8|12|16|18|24|32|36|48|64)\s*/\s*(64|128|256|512|1024|2048)\s*(?:gb|гб|tb|тб)?\b", re.I)
_STORAGE_EXPLICIT_RE = re.compile(r"\b(32|64|128|256|512)\s*(?:gb|гб|b\b)|\b([124])\s*(?:tb|тб)\b", re.I)
_STORAGE_BARE_START_RE = re.compile(r"^(?:[-•*▪️▫️🔹🔸✅⚡🔥📱💻⌚🎧\s]*)(64|128|256|512|1024)(?=\s*(?:gb|гб|\b))", re.I)

# TG-03: Б/У экземпляры (процент АКБ, внешняя оценка 9/10..10/10) и отметки «ПРОДАНО»
_BATTERY_PCT_RE = re.compile(r"(?i)(?:🔋\s*|акб\s*|батаре[яи]\s*)?\b([5-9]\d|100)\s*%")
_COSMETIC_GRADE_RE = re.compile(r"(?i)(?:внешн\w*\s+состояни\w*|состояни\w*)\s*[:\-]?\s*(\d{1,2}\s*/\s*10)")
_SOLD_MARKER_RE = re.compile(r"(?i)(?:❌\s*)?(?:\bпродан[оа]?\b|\bсатылды\b|\bsold\b|\bнет\s+в\s+наличии\b|\bбронь\b)")

# SIM / eSIM конфигурации (строгий порядок: сначала «без физ. SIM / только eSIM», затем комбинированные!)
_SIM_PATTERNS: Tuple[Tuple[re.Pattern, str], ...] = (
    (
        re.compile(
            r"(?i)(?:"
            r"без\s+физическ\w*\s+(?:сим(?:[- ]?карт\w*)?|sim)|"
            r"физикалық\s+(?:sim|сим)[- ]?сіз|"
            r"\b(?:2\s*e[- ]?sim|dual\s*e[- ]?sim|e[- ]?sim\s*\+\s*e[- ]?sim|"
            r"только\s+e[- ]?sim|тек\s+e[- ]?sim|only\s+e[- ]?sim)\b"
            r")"
        ),
        "eSIM",
    ),
    (
        re.compile(
            r"(?i)(?:"
            r"(?:с\s+поддержк\w*\s+)?физическ\w*\s+(?:сим(?:[- ]?карт\w*)?|sim)\s*\+\s*(?:e[- ]?sim|есим)|"
            r"физикалық\s+(?:сим(?:[- ]?карт\w*)?|sim)\s*\+\s*(?:e[- ]?sim|есим)|"
            r"\b(?:sim\s*\+\s*e[- ]?sim|e[- ]?sim\s*\+\s*sim|nano[- ]?sim\s*\+\s*e[- ]?sim|"
            r"1\s*sim\s*\+\s*e[- ]?sim|физ\.?\s*(?:sim|сим)\s*\+\s*(?:e[- ]?sim|есим)|"
            r"сим(?:[- ]?карт\w*)?\s*\+\s*(?:e[- ]?sim|есим))\b"
            r")"
        ),
        "SIM+eSIM",
    ),
    (
        re.compile(
            r"(?i)\b(?:2\s*(?:физ\.?\s*|физическ\w*\s+)?(?:sim|сим(?:[- ]?карт\w*)?)|dual\s*sim|"
            r"две\s+(?:физическ\w*\s+)?сим(?:[- ]?карт\w*)?|екі\s+(?:физикалық\s+)?(?:sim|сим)|sim\s*\+\s*sim)\b"
        ),
        "2 SIM",
    ),
    (re.compile(r"(?i)\b(?:e[- ]?sim|есим)\b"), "eSIM"),
    (
        re.compile(
            r"(?i)\b(?:1\s*(?:физ\.?\s*)?(?:sim|сим)|nano[- ]?sim|физ\.?\s*(?:sim|сим)|"
            r"одна\s+физическ\w*\s+сим(?:[- ]?карт\w*)?)\b"
        ),
        "SIM",
    ),
)

# Региональные коды / комплектация
_REGION_KIT_RE = re.compile(
    r"(?i)\b(ll/a|kh/a|jp/a|za/a|zp/a|ch/a|hn/a|ru/a|kz|global|глобал|еас|eac|ростест|рст|"
    r"китай|япония|америка|сша|корея|оаэ|дубай|индия|европа|"
    r"без\s+коробки|полный\s+комплект|толық\s+жинақ|в\s+коробке|с\s+коробкой)\b"
)

# Цвета и группы цветов (EN + RU + KZ) + универсальный парсер цвет-токенов (IG-12)
_COLOR_GROUP_RE = re.compile(
    r"(?i)\b(?:все\s+цвета|любой\s+цвет|в\s+ассортименте|барлық\s+түстер|түстері\s+бар|all\s+colors)\b"
)
_COLOR_WORDS_RE = re.compile(
    r"(?i)\b(?:"
    r"desert\s+titanium|natural\s+titanium|black\s+titanium|white\s+titanium|blue\s+titanium|"
    r"titanium\s+(?:black|gray|grey|silver|blue|white|violet|yellow|jade|pink|gold)|"
    r"space\s+(?:gray|grey|black)|midnight|starlight|ultramarine|teal|pink|silver|gold|graphite|sierra\s+blue|"
    r"alpine\s+green|deep\s+purple|sky\s+blue|cosmic\s+orange|sage|lavender|mist\s+blue|deep\s+blue|ice\s+blue|"
    r"glacier|burgundy|obsidian|porcelain|hazel|aloe|amber|cobalt|onyx|marble|navy|emerald|crimson|"
    r"wine|maroon|plum|terracotta|champagne|copper|coral|peach|olive|sand|ivory|pearl|mocha|indigo|cyan|turquoise|"
    r"desert|natural|black|white|blue|green|red|yellow|purple|violet|gray|grey|orange|beige|cream|bronze|mint|"
    r"ч[её]рн(?:ый|ая|ое|ые)|бел(?:ый|ая|ое|ые)|[сc]ин(?:ий|яя|ее|ие)|голуб(?:ой|ая|ое)|"
    r"зел[её]н+(?:ый|ая|ое)|красн(?:ый|ая|ое)|розов(?:ый|ая|ое)|золотист(?:ый|ая)|золот(?:ой|ая)|"
    r"серебрист(?:ый|ая)|сер(?:ый|ая|ое)|фиолетов(?:ый|ая)|титан(?:овый|овая)?|песочн(?:ый|ая)|"
    r"натуральн(?:ый|ая)|графит(?:овый)?|бежев(?:ый|ая)|оранжев(?:ый|ая)|ж[её]лт(?:ый|ая)|"
    r"бордов(?:ый|ая|ое)|бургунди|изумрудн(?:ый|ая)|лавандов(?:ый|ая)|мятн(?:ый|ая)|кремов(?:ый|ая)|"
    r"бирюзов(?:ый|ая)|оливков(?:ый|ая)|кораллов(?:ый|ая)|шоколадн(?:ый|ая)|персиков(?:ый|ая)|"
    r"қара|ақ|көк|жасыл|қызыл|алтын|күміс|сұр|қызғылт|күлгін|сары"
    r")\b"
)

_COLOR_TOKEN_SHAPE_RE = re.compile(
    r"^[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі][A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі\s\-]{1,28}$"
)
_COLOR_STOP_WORDS_RE = re.compile(
    r"(?i)\b(?:"
    r"наличи\w*|гаранти\w*|доставк\w*|рассрочк\w*|кредит\w*|скидк\w*|акци\w*|подар\w*|"
    r"оригинал\w*|нов(?:ый|ая|ое|ые|инк\w*)|запечатан\w*|активирован\w*|витрин\w*|уцен\w*|б/у|бу|"
    r"обмен\w*|trade[- ]?in|kaspi|halyk|каспи|халык|звонит\w*|пишит\w*|адрес\w*|"
    r"астан\w*|алмат\w*|шымкент\w*|караганд\w*|казахстан\w*|поступлен\w*|друзья|привет|"
    r"цен(?:а|ы|е|ой)|прайс\w*|баға\w*|sim|e[- ]?sim|сим|есим|gb|tb|гб|тб|"
    r"коробк\w*|комплект\w*|чехол|стекл\w*|акб|батаре\w*|верси\w*|сери\w*|модел\w*|"
    r"только|поддержк\w*|физическ\w*|заказ\w*|предзаказ\w*|оплат\w*|взнос\w*|месяц\w*|год\w*|мес|"
    r"магазин\w*|уточняй\w*|остал\w*|штук\w*|шт|бесплатн\w*|официальн\w*|быстр\w*|"
    r"global|глобал|eac|еас|ростест|рст|япони\w*|америк\w*|кита\w*|коре\w*|дуба\w*|оаэ|инди\w*|европ\w*|"
    r"apple|iphone|samsung|galaxy|xiaomi|redmi|poco|ipad|macbook|airpods|watch|"
    r"pro|max|ultra|air|mini|plus|series|edition|не|нет|без|для|при|или|под|по|на|от|до|"
    r"қолда|бар|жаңа|жеңілдік|жеткізу|кепілдік|жарна|айына|тек|және"
    r")\b"
)
_PAREN_GROUP_RE = re.compile(r"\(([^()]{2,120})\)")

# Состояния товара (RU + KZ + EN)
_COND_REFURB_RE = re.compile(r"(?i)\b(?:восстановленн\w*|refurbished|refurb|как\s+новый\s+после\s+сц|после\s+ремонта|қалпына\s+келтірілген)\b")
_COND_OPEN_BOX_RE = re.compile(r"(?i)\b(?:витринн\w*|витрина|open[- ]?box|распечатан\w*|вскрыт\w*\s+коробк\w*|уценк\w*|уцен[её]нн\w*|демо[- ]?образ\w*|активирован\w*)\b")
_COND_USED_RE = re.compile(r"(?i)\b(?:б/у|б\.у\.|бу\b|used|с\s+пробегом|состояние\s+\d+/\d+|акб\s*\d{2}%|батарея\s*\d{2}%|қолданылған|ұсталған)\b")
_COND_NEW_RE = re.compile(r"(?i)\b(?:нов(?:ый|ая|ое|ые)|запечатан\w*|не\s+активирован\w*|new|sealed|жаңа)\b")

# Ценовые паттерны
_CURRENCY_RE = re.compile(r"[ \u00a0]*(?:тенге|теңге|тг\.?|₸|kzt|т\b)", re.I)
_PRICE_KW_BEFORE_RE = re.compile(r"(?:цена|стоимость|прайс|бағасы|баға|от)\s*[:\-–—]?\s*$", re.I)
_DASH_BEFORE_RE = re.compile(r"(?:[-–—:=→]|->)\s*$")
_DISCOUNT_MARKER_RE = re.compile(r"(?:→|->|—>|вместо|было|стало|скидка|старая\s+цена|новая\s+цена|жеңілдік)", re.I)

# Числовые прогоны: «645 000», «645.000», «1 299 000», «645000»
_NUM_RUN_RE = re.compile(r"(?<!\d)(\d{1,3}(?:[ \u00a0.]\d{3})+|\d{4,8})(?!\d)")
_K_PRICE_RE = re.compile(r"(?<!\d)(\d{1,4}(?:[.,]\d)?)[ \u00a0]*[кk](?![a-zа-яё0-9])", re.I)

# Эмодзи / маркеры списка в начале строки (не трогаем числа памяти «256GB», «12/256GB», «1TB» и «18 Pro»)
_LEADING_BULLET_RE = re.compile(
    r"^(?:\s*(?:\d{1,2}[.)]\s+|[\-–—•*·▪▫◦●○◆◇▸▹►▶✔✅☑🔥⚡💥💎📱💻⌚🎧🎮📷🖥📺✨⭐️🌟📍🔴🟢🔵🟡🟠🟣⚫️⚪️]+\s*))+"
)

MIN_VALID_PRICE_KZT = 1_500.0
MAX_VALID_PRICE_KZT = 50_000_000.0


def _mask_non_prices(line: str) -> str:
    """Маскирует телефоны, URL, память, годы (2020–2029) и проценты, сохраняя индексы строки."""
    out = _mask_phones(line)
    out = _URL_RE.sub(lambda m: "X" * len(m.group(0)), out)
    out = _RAM_ROM_RE.sub(lambda m: "X" * len(m.group(0)), out)
    out = _STORAGE_EXPLICIT_RE.sub(lambda m: "X" * len(m.group(0)), out)
    out = re.sub(r"\b202\d\b", lambda m: "X" * len(m.group(0)), out)
    out = re.sub(r"\b\d{1,3}\s*%", lambda m: "X" * len(m.group(0)), out)
    return out


def _detect_condition(text: str, default: str = Condition.NEW) -> str:
    if _COND_REFURB_RE.search(text):
        return Condition.REFURBISHED
    if _COND_OPEN_BOX_RE.search(text):
        return Condition.OPEN_BOX
    if _COND_USED_RE.search(text):
        return Condition.USED
    if _COND_NEW_RE.search(text):
        return Condition.NEW
    return default


def _detect_city(text: str, default: str = "Все") -> str:
    low = (text or "").lower()
    for variant, canonical in KZ_CITIES_MAP.items():
        if re.search(r"\b" + re.escape(variant) + r"\b", low):
            return canonical
    return default


def _detect_brand_family(text: str) -> Optional[str]:
    for rx, family in _BRAND_FAMILY_PATTERNS:
        if rx.search(text):
            return family
    return None


def _extract_sim_config(text: str) -> Optional[str]:
    for rx, label in _SIM_PATTERNS:
        if rx.search(text):
            return label
    return None


def _extract_storage_and_ram(text: str) -> Tuple[Optional[str], Optional[str]]:
    m_rr = _RAM_ROM_RE.search(text)
    if m_rr:
        ram_gb = int(m_rr.group(1))
        rom_gb = int(m_rr.group(2))
        rom_str = f"{rom_gb // 1024}TB" if rom_gb >= 1024 and rom_gb % 1024 == 0 else f"{rom_gb}GB"
        return rom_str, f"{ram_gb}GB"

    m_st = _STORAGE_EXPLICIT_RE.search(text)
    if m_st:
        if m_st.group(1):
            return f"{int(m_st.group(1))}GB", None
        if m_st.group(2):
            return f"{int(m_st.group(2))}TB", None

    m_bare = _STORAGE_BARE_START_RE.search(text)
    if m_bare:
        val = int(m_bare.group(1))
        return (f"{val // 1024}TB" if val == 1024 else f"{val}GB"), None
    return None, None


def _is_valid_color_token(token: str) -> bool:
    """Проверяет, что токен похож на название цвета (включая незнакомые/составные), а не на рекламу или характеристики."""
    tok = " ".join((token or "").strip(" .,:;!?-–—•·\"'").split())
    if not tok or not _COLOR_TOKEN_SHAPE_RE.match(tok):
        return False
    words = tok.split()
    if len(words) > 3:
        return False
    if _COLOR_STOP_WORDS_RE.search(tok):
        return False
    if _REGION_KIT_RE.search(tok) or _extract_sim_config(tok):
        return False
    if _COND_REFURB_RE.search(tok) or _COND_OPEN_BOX_RE.search(tok) or _COND_USED_RE.search(tok) or _COND_NEW_RE.search(tok):
        return False
    return True


def _parse_color_group_tokens(fragment: str, *, strict_known: bool = False) -> Optional[str]:
    """Разбирает список цветов через ',', '/', '|', ';', '•' без жёсткой привязки к словарю Apple (IG-12)."""
    raw = (fragment or "").strip()
    if not raw:
        return None
    if _COLOR_GROUP_RE.search(raw):
        return "Все цвета"
    # Снимаем внешние скобки и префиксы «цвет:», «в цветах:»
    if (raw.startswith("(") and raw.endswith(")")) or (raw.startswith("[") and raw.endswith("]")):
        raw = raw[1:-1].strip()
    raw = re.sub(r"(?i)^(?:в\s+цветах|в\s+цвете|цвета|цвет|түстері|түстер)\s*[:\-–—]?\s*", "", raw).strip()
    if not raw or _NON_PRODUCT_LINE_RE.search(raw) or _PROMO_INTRO_RE.search(raw):
        return None
    if _extract_sim_config(raw) or _REGION_KIT_RE.search(raw):
        return None
    if _COND_REFURB_RE.search(raw) or _COND_OPEN_BOX_RE.search(raw) or _COND_USED_RE.search(raw) or _COND_NEW_RE.search(raw):
        return None

    parts = [p.strip(" .,:;!?-–—•·\"'") for p in re.split(r"[,/|;•]+|\s+(?:и|and)\s+", raw, flags=re.I)]
    parts = [p for p in parts if p]
    if not parts or len(parts) > 10:
        return None

    valid: List[str] = []
    seen = set()
    known_hits = 0
    for p in parts:
        if not _is_valid_color_token(p):
            return None
        if _COLOR_WORDS_RE.search(p):
            known_hits += 1
        key = p.casefold()
        if key not in seen:
            seen.add(key)
            valid.append(p)

    if not valid:
        return None
    if strict_known and known_hits == 0:
        return None
    return " / ".join(valid[:8])


def _extract_colors(text: str) -> Optional[str]:
    if not text:
        return None
    if _COLOR_GROUP_RE.search(text):
        return "Все цвета"
    found: List[str] = []
    seen = set()

    # 1. Скобочные цветовые группы (например «(Silver,Glacier,Black)», «(Burgundy)», «(Cosmic Mist, Velvet Plum)»)
    outside_text = text
    for m_par in _PAREN_GROUP_RE.finditer(text):
        parsed_group = _parse_color_group_tokens(m_par.group(1), strict_known=False)
        if parsed_group and parsed_group != "Все цвета":
            outside_text = outside_text.replace(m_par.group(0), " ")
            for tok in parsed_group.split(" / "):
                key = tok.casefold()
                if key not in seen:
                    seen.add(key)
                    found.append(tok)

    # 2. Известные названия цветов вне уже разобранных скобок
    for m in _COLOR_WORDS_RE.finditer(outside_text):
        raw = " ".join(m.group(0).strip().split())
        key = raw.casefold()
        if key not in seen:
            seen.add(key)
            found.append(raw)

    if not found:
        return None
    return " / ".join(found[:8])


def _extract_region_or_kit(text: str) -> Optional[str]:
    found: List[str] = []
    seen = set()
    for m in _REGION_KIT_RE.finditer(text):
        val = " ".join(m.group(1).strip().split())
        key = val.casefold()
        if key not in seen:
            seen.add(key)
            found.append(val.upper() if "/" in val or len(val) <= 3 else val)
    return ", ".join(found[:3]) if found else None


def _extract_prices_from_line(line: str, in_price_block: bool = False) -> List[Tuple[float, int, int]]:
    """Извлекает цены (value, start, end) в координатах исходной строки."""
    masked = _mask_non_prices(line)
    entries: List[Tuple[float, int, int]] = []

    for m in _NUM_RUN_RE.finditer(masked):
        raw = m.group(1)
        before = masked[:m.start()]
        after = masked[m.end():]
        has_currency = bool(_CURRENCY_RE.match(after))
        has_kw = bool(_PRICE_KW_BEFORE_RE.search(before))
        has_dash = bool(_DASH_BEFORE_RE.search(before))
        has_separator = (" " in raw or "\u00a0" in raw or "." in raw)
        raw_digits = re.sub(r"[ \u00a0.]", "", raw)
        try:
            val = float(raw_digits)
        except ValueError:
            continue
        if not (MIN_VALID_PRICE_KZT <= val <= MAX_VALID_PRICE_KZT):
            continue
        if not has_currency and not has_kw:
            if not (has_dash and (has_separator or (in_price_block and val >= 10_000 and val % 100 == 0))):
                continue
        entries.append((val, m.start(1), m.end(1)))

    for m in _K_PRICE_RE.finditer(masked):
        try:
            val = float(m.group(1).replace(",", ".")) * 1000.0
        except ValueError:
            continue
        if MIN_VALID_PRICE_KZT <= val <= MAX_VALID_PRICE_KZT:
            entries.append((val, m.start(1), m.end()))

    if len(entries) < 2 and _DISCOUNT_MARKER_RE.search(masked):
        pair_entries: List[Tuple[float, int, int]] = []
        for m in _NUM_RUN_RE.finditer(masked):
            raw_digits = re.sub(r"[ \u00a0.]", "", m.group(1))
            try:
                val = float(raw_digits)
            except ValueError:
                continue
            if MIN_VALID_PRICE_KZT <= val <= MAX_VALID_PRICE_KZT:
                pair_entries.append((val, m.start(1), m.end(1)))
        if len(pair_entries) >= 2:
            entries = pair_entries[-2:]

    entries.sort(key=lambda e: e[1])
    deduped: List[Tuple[float, int, int]] = []
    for e in entries:
        if deduped and e[1] < deduped[-1][2]:
            continue
        deduped.append(e)
    return deduped


_STORAGE_TYPO_FIX_RE = re.compile(r"\b(32|64|128|256|512|1024)\s*[bб]\b", re.I)


def _normalize_storage_typos(text: str) -> str:
    """TG-09 / TG-18: нормализует объём памяти (128b / 128Gb / 128Гб → 128GB), суффикс 16E → 16e и опечатки цветов."""
    if not text:
        return text
    out = _STORAGE_TYPO_FIX_RE.sub(r"\1GB", text)
    out = re.sub(r"\b(\d{2,4})\s*(?:gb|гб)\b", r"\1GB", out, flags=re.I)
    out = re.sub(r"\b(\d)\s*(?:tb|тб)\b", r"\1TB", out, flags=re.I)
    out = re.sub(r"\b(1[5-9])\s*E\b", r"\1e", out)
    out = re.sub(r"зелённый", "зелёный", out, flags=re.I)
    out = re.sub(r"cиний", "синий", out, flags=re.I)  # латинская 'c' -> кириллическая 'с'
    return out


def is_sold_status_text(text: str) -> bool:
    """TG-06: возвращает True, если основной текст сообщения — уведомление о продаже (ПРОДАНО/САТЫЛДЫ/SOLD)."""
    if not text or not text.strip():
        return False
    cleaned = " ".join(text.split())
    if not _SOLD_MARKER_RE.search(cleaned):
        return False
    # Убедимся, что это именно статус продажи, а не длинный многострочный прайс-лист
    if len(cleaned) <= 120 and not _extract_prices_from_line(cleaned, in_price_block=False):
        return True
    return False


_SERVICE_EMOJI_RE = re.compile(
    r"[💵💰💸💳🏷🔋📱💻⌚🎧🎮📷🖥📺✨⭐️🌟🔥⚡💥💎📍✅☑️❌✔️🟢🔴🟡🔵⚪⚫🟣🟠📞☎️👇⬇️➡️⬅️📦🎁🆕💯❗️‼️\ufe0f]+"
)


def _strip_service_emojis(text: str) -> str:
    """TG-12: удаляет служебные эмодзи и маркеры цены/статуса из нормализованных названий."""
    if not text:
        return text
    return " ".join(_SERVICE_EMOJI_RE.sub(" ", text).split()).strip(" :-–—•·,")


def _clean_header_text(line: str) -> str:
    text = _URL_RE.sub("", line)
    text = _HANDLE_OR_TAG_RE.sub("", text)
    text = _LEADING_BULLET_RE.sub("", text)
    text = _normalize_storage_typos(text)
    text = _strip_service_emojis(text)
    text = re.sub(r"[:\-–—•·\s]+$", "", text).strip()
    return " ".join(text.split())


def _strip_condition_and_sim_from_header(header: str) -> str:
    """Оставляет чистое имя модели из заголовка блока без служебных слов и рекламных вставок."""
    h = re.sub(r"\([^)]*(?:нов|запечат|б/у|бу|витрин|уценк|гарант|наличи|жаңа|sim|esim|сим)[^)]*\)", "", header, flags=re.I)
    for rx, _lbl in _SIM_PATTERNS:
        h = rx.sub("", h)
    h = re.sub(
        r"\b(?:в\s+наличии|қолда\s+бар|прайс[- ]?лист|прайс|актуальные\s+цены|цены\s+на|бағалар|"
        r"друзья|привет|поступление|новинки|новинка|встречайте|серии|серия|линейка|линейки)\b",
        "",
        h,
        flags=re.I,
    )
    return " ".join(h.split()).strip(" :-–—•·,!")


def _extract_standalone_color_line(cleaned: str) -> Optional[str]:
    """Возвращает строку цветов, если строка без цены содержит только цвета (в скобках или без, IG-12)."""
    if not cleaned or _HEADER_BRAND_OR_TYPE_RE.search(cleaned) or _SHORT_MODEL_SUBHEADER_RE.match(cleaned):
        return None
    if _COLOR_GROUP_RE.search(cleaned):
        rem = _COLOR_GROUP_RE.sub("", cleaned)
        rem = re.sub(r"[\s,./;:()\-–—•·]+", "", rem)
        if len(rem) <= 2:
            return "Все цвета"
    # Строка целиком в скобках: «(Silver,Glacier,Black)», «(Burgundy)», «(Cosmic Mist, Velvet Plum)»
    m_full_par = re.match(r"^\(([^()]{2,120})\)$", cleaned.strip())
    if m_full_par:
        return _parse_color_group_tokens(m_full_par.group(1), strict_known=False)
    # Строка без скобок: допускаем незнакомые цвета в списке, если есть хотя бы 1 известный цвет
    return _parse_color_group_tokens(cleaned, strict_known=True)


def _is_sim_or_storage_subheader(cleaned: str) -> Tuple[Optional[str], Optional[str]]:
    """Распознаёт подзаголовок SIM и/или памяти — как краткий («eSIM:», «256GB»), так и естественный (IG-11)."""
    if not cleaned or len(cleaned) > 120:
        return None, None
    if _HEADER_BRAND_OR_TYPE_RE.search(cleaned) or _SHORT_MODEL_SUBHEADER_RE.match(cleaned):
        return None, None
    sim = _extract_sim_config(cleaned)
    storage, _ = _extract_storage_and_ram(cleaned)
    if not sim and not storage:
        return None, None
    rem = cleaned
    for rx, _lbl in _SIM_PATTERNS:
        rem = rx.sub("", rem)
    rem = _RAM_ROM_RE.sub("", rem)
    rem = _STORAGE_EXPLICIT_RE.sub("", rem)
    rem = re.sub(
        r"(?i)\b(?:версия|версии|модели|модель|вариант|варианты|память|жад|только|тек|"
        r"с|без|поддержкой|поддержка|физической|физическая|физ|сим|карты|карта|по|цене|цена|цены|бағасы|"
        r"на|две|одна|физические|физикалық|қолдауымен|бар|сіз)\b",
        "",
        rem,
    )
    rem = re.sub(r"[\s,./;:()\-–—•·+!]+", "", rem)
    if len(rem) <= 4:
        return sim, storage
    return None, None


def _compose_title(
    base_model: str,
    *,
    ram: Optional[str],
    storage: Optional[str],
    sim_cfg: Optional[str],
    color: Optional[str],
    region_kit: Optional[str],
    fallback_left: str = "",
) -> str:
    base_model = _strip_service_emojis(_normalize_storage_typos(base_model))
    fallback_left = _strip_service_emojis(_normalize_storage_typos(fallback_left))
    parts: List[str] = [base_model] if base_model else []
    base_low = base_model.lower()
    if ram and storage:
        mem = f"{ram}/{storage}"
        if mem.lower() not in base_low:
            parts.append(mem)
    elif storage and storage.lower() not in base_low:
        parts.append(storage)
    if sim_cfg and sim_cfg.lower() not in base_low:
        parts.append(sim_cfg)
    if color and color.lower() not in base_low:
        parts.append(color)
    if region_kit and region_kit.lower() not in base_low:
        parts.append(region_kit)
    if len(parts) <= 1 and fallback_left and fallback_left.lower() not in base_low:
        parts.append(fallback_left)
    return " ".join(" ".join(parts).split()).strip()


class InstagramPriceParser:
    """Универсальный детерминированный парсер многострочных прайсов Instagram (RU + KZ)."""

    @classmethod
    def parse(
        cls,
        text: str,
        *,
        default_city: str = "Все",
        default_condition: str = Condition.NEW,
        line_post_links: Optional[Dict[int, str]] = None,
    ) -> List[InstagramPriceItem]:
        if not text or not text.strip():
            return []

        raw_lines = [ln.strip() for ln in text.splitlines()]
        links_map: Dict[int, str] = {}
        if line_post_links:
            for k, v in line_post_links.items():
                try:
                    links_map[int(k)] = str(v).strip()
                except (TypeError, ValueError):
                    pass
        post_city = _detect_city(text, default=default_city)
        post_condition = _detect_condition(text, default=default_condition)

        current_brand_family: Optional[str] = None
        current_header = ""
        current_header_cond = post_condition
        current_section_sim: Optional[str] = None
        current_header_sim: Optional[str] = None
        current_header_storage: Optional[str] = None
        current_header_color: Optional[str] = None
        current_header_region: Optional[str] = None
        current_header_battery: Optional[str] = None
        current_header_grade: Optional[str] = None
        current_header_post_id: Optional[str] = None
        post_sold = False
        items: List[InstagramPriceItem] = []
        last_item_can_take_next_color = False

        for line_idx, raw_line in enumerate(raw_lines):
            if not raw_line:
                last_item_can_take_next_color = False
                continue

            # IG-16: строка может содержать и товарное предложение с ценой, и контактный телефон.
            # Маскируем/вырезаем телефон, разбираем оставшуюся часть, а после строки с телефоном
            # обязательно сбрасываем контекст для последующих строк.
            line_has_phone = _contains_phone_number(raw_line)
            work_line = _strip_phones(raw_line) if line_has_phone else raw_line

            if not work_line or work_line.startswith("#") or _NON_PRODUCT_LINE_RE.search(work_line):
                last_item_can_take_next_color = False
                if line_has_phone:
                    current_brand_family = None
                    current_header = ""
                    current_section_sim = None
                    current_header_sim = None
                    current_header_storage = None
                    current_header_color = None
                    current_header_region = None
                    current_header_battery = None
                    current_header_grade = None
                    current_header_post_id = None
                continue

            prices = _extract_prices_from_line(
                work_line, in_price_block=bool(current_header or current_brand_family)
            )
            if not prices:
                if line_has_phone:
                    last_item_can_take_next_color = False
                    current_brand_family = None
                    current_header = ""
                    current_section_sim = None
                    current_header_sim = None
                    current_header_storage = None
                    current_header_color = None
                    current_header_region = None
                    current_header_battery = None
                    current_header_grade = None
                    continue
                cleaned = _clean_header_text(work_line)
                if not cleaned or _URL_RE.search(work_line):
                    last_item_can_take_next_color = False
                    continue

                # 0a. Отдельная строка «ПРОДАНО» / «❌ ПРОДАНО» / «САТЫЛДЫ» (TG-03)
                if _SOLD_MARKER_RE.search(cleaned) and not _HEADER_BRAND_OR_TYPE_RE.search(cleaned):
                    post_sold = True
                    last_item_can_take_next_color = False
                    continue

                # 0b. Отдельная строка «Внешнее состояние 10/10» (TG-03)
                m_grade = _COSMETIC_GRADE_RE.search(cleaned)
                if m_grade and not _HEADER_BRAND_OR_TYPE_RE.search(cleaned):
                    grade_val = re.sub(r"\s+", "", m_grade.group(1))
                    if items and not items[-1].cosmetic_grade and items[-1].condition == Condition.USED:
                        items[-1].cosmetic_grade = grade_val
                    else:
                        current_header_grade = grade_val
                    if not _COND_NEW_RE.search(cleaned):
                        current_header_cond = Condition.USED
                    continue

                # 0c. Отдельная строка процента АКБ («89%», «🔋 77%», «АКБ 83%») (TG-03)
                m_bat = _BATTERY_PCT_RE.search(cleaned)
                if m_bat and len(cleaned) <= 24 and not _HEADER_BRAND_OR_TYPE_RE.search(cleaned):
                    current_header_battery = f"{m_bat.group(1)}%"
                    if not _COND_NEW_RE.search(cleaned):
                        current_header_cond = Condition.USED
                    continue

                # 1. Цвета на следующей строке после товара (IG-07 / IG-12)
                c_val = _extract_standalone_color_line(cleaned)
                if c_val:
                    if last_item_can_take_next_color and items and not items[-1].color:
                        prev = items[-1]
                        prev.color = c_val
                        prev.title = _compose_title(
                            prev.title,
                            ram=None, storage=None, sim_cfg=None,
                            color=c_val, region_kit=None,
                        )
                        last_item_can_take_next_color = False
                    else:
                        current_header_color = c_val
                        last_item_can_take_next_color = False
                    continue

                last_item_can_take_next_color = False

                # 2. Подзаголовок только SIM / память («eSIM:», «SIM+eSIM», «С поддержкой физической сим-карты+e-sim...»)
                sub_sim, sub_storage = _is_sim_or_storage_subheader(cleaned)
                if sub_sim or sub_storage:
                    if sub_sim:
                        current_section_sim = sub_sim
                        current_header_sim = sub_sim
                    if sub_storage:
                        current_header_storage = sub_storage
                    continue

                # 3. Рекламное вступление («Друзья, поступление iPhone 18 серии»):
                # запоминаем только бренд/семейство, но НЕ делаем его заголовком модели!
                if _PROMO_INTRO_RE.search(cleaned):
                    fam = _detect_brand_family(cleaned)
                    if fam:
                        if current_brand_family and fam != current_brand_family:
                            current_section_sim = None
                            current_header_sim = None
                        current_brand_family = fam
                    continue

                # 4. Короткий подзаголовок модели («18 Pro», «18 Pro Max», «S25 Ultra»)
                stripped_hdr = _strip_condition_and_sim_from_header(cleaned)
                if _SHORT_MODEL_SUBHEADER_RE.match(stripped_hdr):
                    fam = current_brand_family
                    if not fam and re.match(r"^(?:1[1-9]|20)\b", stripped_hdr):
                        fam = "iPhone"
                    elif not fam and re.match(r"^(?:s2\d|z\s*(?:fold|flip)|tab\s*[as]\d+)", stripped_hdr, re.I):
                        fam = "Samsung Galaxy"
                    if fam and current_brand_family and fam != current_brand_family:
                        current_section_sim = None
                    if fam:
                        current_brand_family = fam
                    current_header = f"{fam} {stripped_hdr}".strip() if fam else stripped_hdr
                    current_header_cond = _detect_condition(cleaned, default=post_condition)
                    # IG-14: сохраняем SIM-контекст секции при переходе к модели (18 Pro → 18 Pro Max)
                    current_header_sim = _extract_sim_config(cleaned) or current_section_sim
                    current_header_storage, _ = _extract_storage_and_ram(cleaned)
                    current_header_color = _extract_colors(cleaned)
                    current_header_region = _extract_region_or_kit(cleaned)
                    current_header_battery = None
                    current_header_grade = None
                    current_header_post_id = links_map.get(line_idx)
                    continue

                # 5. Полный заголовок модели («🔥 iPhone 16 Pro Max (новые)», «📱 Samsung Galaxy S25 Ultra»)
                if len(cleaned) <= 110 and _HEADER_BRAND_OR_TYPE_RE.search(cleaned):
                    fam = _detect_brand_family(cleaned)
                    # IG-14: сбрасываем SIM-секцию при переходе к независимому товарному блоку/бренду
                    if fam != current_brand_family or fam is None:
                        current_section_sim = None
                    if fam:
                        current_brand_family = fam
                    else:
                        current_brand_family = None
                    current_header = stripped_hdr
                    current_header_cond = _detect_condition(cleaned, default=post_condition)
                    current_header_sim = _extract_sim_config(cleaned) or current_section_sim
                    current_header_storage, _ = _extract_storage_and_ram(cleaned)
                    current_header_color = _extract_colors(cleaned)
                    current_header_region = _extract_region_or_kit(cleaned)
                    current_header_battery = None
                    current_header_grade = None
                    current_header_post_id = links_map.get(line_idx)
                continue

            # === Строка с ценой ===
            if len(prices) >= 2:
                first_p, last_p = prices[0][0], prices[-1][0]
                if first_p > last_p and _DISCOUNT_MARKER_RE.search(work_line):
                    price, old_price = last_p, first_p
                else:
                    price, old_price = first_p, None
            else:
                price, old_price = prices[0][0], None

            left = work_line[:prices[0][1]].strip()
            left = re.sub(
                r"(?:цена|стоимость|бағасы|баға|было|стало|старая\s+цена|новая\s+цена|от)\s*[:\-–—]*\s*$",
                "",
                left,
                flags=re.I,
            ).strip()
            left = _LEADING_BULLET_RE.sub("", left).strip(" :-–—•*·,")
            left = _strip_service_emojis(left)

            right = work_line[prices[-1][2]:].strip()
            storage, ram = _extract_storage_and_ram(left)
            if not storage:
                r_storage, r_ram = _extract_storage_and_ram(right)
                storage = r_storage or current_header_storage
                if not ram and r_ram:
                    ram = r_ram
            sim_cfg = _extract_sim_config(left) or _extract_sim_config(right) or current_header_sim
            region_kit = _extract_region_or_kit(left) or _extract_region_or_kit(right) or current_header_region
            color = _extract_colors(left) or _extract_colors(right) or current_header_color
            m_bat_line = _BATTERY_PCT_RE.search(work_line)
            battery_pct = (f"{m_bat_line.group(1)}%" if m_bat_line else None) or current_header_battery
            m_grade_line = _COSMETIC_GRADE_RE.search(work_line)
            cosmetic_grade = (re.sub(r"\s+", "", m_grade_line.group(1)) if m_grade_line else None) or current_header_grade
            line_sold = bool(_SOLD_MARKER_RE.search(work_line))
            line_avail = Availability.OUT_OF_STOCK if line_sold else Availability.IN_STOCK

            # Убираем префикс АКБ («72%-» / «🔋 72%») из left, чтобы не попадал в fallback_left
            left_clean = _BATTERY_PCT_RE.sub("", left).strip(" :-–—•*·,")
            if left_clean != left:
                left = left_clean

            line_cond = _detect_condition(left, default=_detect_condition(right, default=current_header_cond))
            if (battery_pct or cosmetic_grade) and line_cond == Condition.NEW and not _COND_NEW_RE.search(work_line):
                line_cond = Condition.USED
            line_city = _detect_city(left, default=_detect_city(right, default=post_city))

            has_own_model = bool(_HEADER_BRAND_OR_TYPE_RE.search(left))
            short_model_match = None
            if current_brand_family == "iPhone":
                short_model_match = re.match(
                    r"^((?:1[1-9]|20)\s*(?:pro\s*max|pro|plus|mini|air|ultra|e)?)(?!\s*(?:/|gb|гб|tb|тб))\b",
                    left,
                    re.I,
                )
            if has_own_model:
                fam = _detect_brand_family(left)
                if fam:
                    current_brand_family = fam
                full_title = _compose_title(
                    left, ram=None, storage=None,
                    sim_cfg=(sim_cfg if sim_cfg and sim_cfg.lower() not in left.lower() else None),
                    color=(color if color and color.lower() not in left.lower() else None),
                    region_kit=None,
                )
                used_header = ""
            elif short_model_match and current_brand_family:
                # Строка вида «18 Pro Max 256GB (eSIM) — 910 000 тг» внутри блока бренда
                sub_model = f"{current_brand_family} {short_model_match.group(1).strip()}"
                full_title = _compose_title(
                    sub_model,
                    ram=ram,
                    storage=storage,
                    sim_cfg=sim_cfg,
                    color=color,
                    region_kit=region_kit,
                )
                used_header = sub_model
            elif current_header:
                full_title = _compose_title(
                    current_header,
                    ram=ram,
                    storage=storage,
                    sim_cfg=sim_cfg,
                    color=color,
                    region_kit=region_kit,
                    fallback_left=left,
                )
                used_header = current_header
            elif current_brand_family:
                # Рекламное вступление без подзаголовка («Друзья, поступление iPhone 18 серии»
                # + «256GB — 645 000 тг»): модель = семейство + суффиксы строки,
                # а не одна только память.
                full_title = _compose_title(
                    current_brand_family,
                    ram=ram,
                    storage=storage,
                    sim_cfg=sim_cfg,
                    color=color,
                    region_kit=region_kit,
                    fallback_left=left,
                )
                used_header = current_brand_family
            else:
                if len(left) < 4:
                    last_item_can_take_next_color = False
                    continue
                full_title = left
                used_header = ""

            if len(full_title) < 4:
                last_item_can_take_next_color = False
                continue

            linked_pid = links_map.get(line_idx) or current_header_post_id
            items.append(
                InstagramPriceItem(
                    title=" ".join(full_title.split()),
                    price=price,
                    old_price=old_price,
                    model_header=used_header,
                    storage=storage,
                    ram=ram,
                    color=color,
                    sim_config=sim_cfg,
                    region_or_kit=region_kit,
                    condition=line_cond,
                    city=line_city,
                    availability=line_avail,
                    confidence=0.9 if (used_header or has_own_model) else 0.75,
                    raw_line=raw_line,
                    source_kind="rules",
                    battery_pct=battery_pct,
                    cosmetic_grade=cosmetic_grade,
                    instance_id=(f"post:{linked_pid}" if linked_pid else None),
                )
            )
            current_header_battery = None
            current_header_grade = None
            if line_has_phone:
                last_item_can_take_next_color = False
                current_brand_family = None
                current_header = ""
                current_section_sim = None
                current_header_sim = None
                current_header_post_id = None
                current_header_storage = None
                current_header_color = None
                current_header_region = None
            else:
                last_item_can_take_next_color = True

        if post_sold and len(items) == 1:
            items[0].availability = Availability.OUT_OF_STOCK

        # IG-08: Дедупликация по полному (variant_key, price) — разные модели, память, SIM, цвета и б/у экземпляры
        # сохраняются отдельно даже при совпадении цены (например 910 000 или 1 140 000).
        deduped: List[InstagramPriceItem] = []
        seen = set()
        for it in items:
            key = (it.variant_key(), round(it.price, 2))
            if key in seen:
                continue
            seen.add(key)
            deduped.append(it)
        return deduped


_FULL_GROUPED_NUM_RE = re.compile(r"(?<!\d)(\d{1,3}(?:[ \u00a0.]\d{3})+|\d{4,8})(?!\d)")
_THOUSANDS_WORD_NUM_RE = re.compile(
    r"(?<!\d)(\d{1,4}(?:[.,]\d)?)[ \u00a0]*(?:[кk]|тысяч[аи]?|тыс\.?|мың)(?![a-zа-яёәғқңөұүһі0-9])",
    re.I,
)


def _extract_exact_numbers_from_text(text: str) -> set:
    """IG-23: Извлекает множество ПОЛНЫХ целых чисел из текста (без подстроковых совпадений 70000 в 770000)."""
    nums = set()
    masked = _mask_non_prices(text or "")
    for m in _FULL_GROUPED_NUM_RE.finditer(masked):
        raw = re.sub(r"[ \u00a0.]", "", m.group(1))
        if raw.isdigit():
            nums.add(int(raw))
    for m in _THOUSANDS_WORD_NUM_RE.finditer(masked):
        try:
            val = int(round(float(m.group(1).replace(",", ".")) * 1000))
            nums.add(val)
        except ValueError:
            continue
    return nums


def _price_grounded_in_text(price: float, text: str) -> bool:
    """IG-23: Строгая проверка полного числового совпадения цены в тексте (исключает 70000 внутри 770000)."""
    if not (MIN_VALID_PRICE_KZT <= price <= MAX_VALID_PRICE_KZT):
        return False
    p_int = int(round(price))
    return p_int in _extract_exact_numbers_from_text(text)


def _price_is_only_on_non_product_line(price: float, text: str) -> bool:
    """IG-19/IG-23: True, если полное число цены встречается ТОЛЬКО на запрещённых строках
    (первый взнос, рассрочка, ежемесячный платёж, кредит, контакты)."""
    p_int = int(round(price))
    matched_any = False
    for raw_ln in (text or "").splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        if p_int not in _extract_exact_numbers_from_text(ln):
            continue
        matched_any = True
        work_ln = _strip_phones(ln) if _contains_phone_number(ln) else ln
        if work_ln and not work_ln.startswith("#") and not _NON_PRODUCT_LINE_RE.search(work_ln):
            return False
    return matched_any


def _line_has_other_price(line: str, exclude_price: Optional[int] = None) -> bool:
    nums = _extract_exact_numbers_from_text(line)
    for n in nums:
        if MIN_VALID_PRICE_KZT <= n <= MAX_VALID_PRICE_KZT and n != exclude_price:
            return True
    return False


def _price_context_windows(price: float, text: str) -> List[str]:
    """IG-23: Строит точное локальное контекстное окно для каждой строки с полным числом `price`:
    - вверх: только заголовки модели/SIM/памяти без цен (останавливается на предыдущей товарной строке);
    - вниз: следующая строка, только если это чистая строка цветов (`_extract_standalone_color_line`)."""
    p_int = int(round(price))
    lines = [ln.strip() for ln in (text or "").splitlines()]
    windows: List[str] = []
    for idx, ln in enumerate(lines):
        if not ln:
            continue
        if p_int not in _extract_exact_numbers_from_text(ln):
            continue
        work_ln = _strip_phones(ln) if _contains_phone_number(ln) else ln
        if not work_ln or work_ln.startswith("#") or _NON_PRODUCT_LINE_RE.search(work_ln):
            continue

        # Собираем только заголовки выше (не захватывая чужие товарные строки с ценами)
        above: List[str] = []
        for j in range(idx - 1, max(-1, idx - 5), -1):
            prev = lines[j]
            if not prev:
                continue
            if prev.startswith("#") or _contains_phone_number(prev) or _NON_PRODUCT_LINE_RE.search(prev):
                break
            if _line_has_other_price(prev):
                break
            if _extract_standalone_color_line(_clean_header_text(prev)):
                # Строка цветов относится к предыдущему товару, пропускаем
                continue
            above.append(prev)
        above.reverse()

        window_lines = list(above) + [work_ln]
        if idx + 1 < len(lines) and lines[idx + 1]:
            nxt = lines[idx + 1]
            if not _line_has_other_price(nxt) and _extract_standalone_color_line(_clean_header_text(nxt)):
                window_lines.append(nxt)
        windows.append("\n".join(window_lines))
    return windows


def _extract_model_signature_tokens(text: str) -> set:
    """Выделяет отличительные маркеры модели (pro max / pro / ultra / air / mini / plus / номера поколений)."""
    low = (text or "").lower()
    sig = set()
    if re.search(r"\bpro\s*max\b|\bпро\s*макс\b", low):
        sig.add("pro_max")
    elif re.search(r"\bpro\b|\bпро\b", low):
        sig.add("pro")
    if re.search(r"\bultra\b|\bультра\b", low):
        sig.add("ultra")
    if re.search(r"\bair\b|\bэйр\b", low):
        sig.add("air")
    if re.search(r"\bmini\b|\bмини\b", low):
        sig.add("mini")
    if re.search(r"\bplus\b|\bплюс\b", low):
        sig.add("plus")
    for m in re.finditer(r"\b(1[1-9]|20|s2[1-9]|ps\s*[45])\b", low):
        sig.add(m.group(1).replace(" ", ""))
    return sig


_SPOKEN_STORAGE_MAP = {
    "128GB": (r"\b128\b", r"сто\s+двадцать\s+восемь"),
    "256GB": (r"\b256\b", r"двести\s+пятьдесят\s+шесть"),
    "512GB": (r"\b512\b", r"пятьсот\s+двенадцать"),
    "1TB": (r"\b1\s*(?:tb|тб)\b", r"\b1024\b", r"один\s+терабайт"),
    "2TB": (r"\b2\s*(?:tb|тб)\b", r"два\s+терабайта"),
}


def _storage_grounded_in_window(storage: str, window: str) -> bool:
    if not storage:
        return True
    w_storage, _ = _extract_storage_and_ram(window)
    if w_storage and w_storage.upper() == storage.upper():
        return True
    for pat in _SPOKEN_STORAGE_MAP.get(storage.upper(), ()):
        if re.search(pat, window, re.I):
            return True
    return False


def _color_grounded_in_window(color: str, window: str) -> Optional[str]:
    """Оставляет только те токены цвета из ответа ИИ, которые реально встречаются в контекстном окне."""
    if not color:
        return None
    if color == "Все цвета":
        return "Все цвета" if _COLOR_GROUP_RE.search(window) else None
    w_low = window.lower()
    kept = []
    for part in re.split(r"[,/|;•]+", color):
        tok = part.strip()
        if not tok:
            continue
        if tok.lower() in w_low:
            kept.append(tok)
    return " / ".join(kept) if kept else None


def _has_unparsed_commercial_lines(text: str, rule_items: List[InstagramPriceItem]) -> bool:
    """IG-24: True, если после детерминированного разбора в тексте остались неразобранные
    коммерческие строки (частичный разбор, требующий добора через ИИ)."""
    if not text or not text.strip():
        return False
    parsed_raw = {it.raw_line.strip() for it in rule_items if it.raw_line}
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if not ln or ln in parsed_raw or ln.startswith("#"):
            continue
        work = _strip_phones(ln) if _contains_phone_number(ln) else ln
        if not work or _NON_PRODUCT_LINE_RE.search(work) or _URL_RE.search(work):
            continue
        cleaned = _clean_header_text(work)
        if not cleaned:
            continue
        if _extract_standalone_color_line(cleaned):
            continue
        sub_sim, sub_st = _is_sim_or_storage_subheader(cleaned)
        if sub_sim or sub_st:
            continue
        if _PROMO_INTRO_RE.search(cleaned):
            continue
        stripped = _strip_condition_and_sim_from_header(cleaned)
        if _SHORT_MODEL_SUBHEADER_RE.match(stripped):
            continue
        # Обычный чистый заголовок модели без цены — не считаем неразобранной ценовой строкой
        nums = _extract_exact_numbers_from_text(work)
        has_price_like = any(MIN_VALID_PRICE_KZT <= n <= MAX_VALID_PRICE_KZT for n in nums)
        if has_price_like:
            return True
    return False


def _text_worth_ai_fallback(text: str) -> bool:
    """True, если в тексте есть признаки коммерческого поста (цифры/валюта/бренд), но правила не сработали."""
    if not text or len(text.strip()) < 10:
        return False
    has_non_blocked_line = False
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        work = _strip_phones(s) if _contains_phone_number(s) else s
        if work and not _NON_PRODUCT_LINE_RE.search(work):
            has_non_blocked_line = True
            break
    if not has_non_blocked_line:
        return False
    return bool(
        _CURRENCY_RE.search(text)
        or _HEADER_BRAND_OR_TYPE_RE.search(text)
        or re.search(r"\d{4,7}", re.sub(r"[ \u00a0.]", "", text))
    )


def _build_ai_price_prompt(text: str) -> str:
    """Строит безопасный промпт для ai_router.run('social_price_parse', ...) с untrusted_block."""
    try:
        from ai_router import untrusted_block
        data_block = untrusted_block((text or "")[:3500], label="ПОСТ_МАГАЗИНА")
    except Exception:
        data_block = f"<<<ПОСТ_МАГАЗИНА>>>\n{(text or '')[:3500]}\n<<</ПОСТ_МАГАЗИНА>>>"
    return (
        "Извлеки список товаров и их ПОЛНЫХ цен в тенге (KZT) из текста поста магазина (RU/KZ/EN).\n"
        "СТРОГИЕ ПРАВИЛА:\n"
        "1. НЕ выдумывай цены, модели, память, SIM или цвета, которых нет в тексте.\n"
        "2. ПОЛНОСТЬЮ ИГНОРИРУЙ первый/первоначальный взнос, предоплату, ежемесячный платёж, рассрочку и кредит.\n"
        "3. Различай конфигурации SIM (SIM+eSIM, eSIM, 2 SIM, SIM) и цветовые группы как отдельные позиции.\n"
        "4. Верни СТРОГО JSON-объект вида {\"items\": [...]} без пояснений:\n"
        '{"items": [{"title": "iPhone 18 Pro 256GB", "price": 770000, "model_header": "iPhone 18 Pro", '
        '"storage": "256GB", "ram": null, "color": "Silver", "sim_config": "eSIM", '
        '"region_or_kit": null, "condition": "NEW"}]}\n'
        "Если товаров с полной ценой нет — верни {\"items\": []}.\n\n"
        f"{data_block}"
    )


def _build_verified_ai_title(
    raw_title: str,
    model_header: str,
    *,
    ram: Optional[str],
    storage: Optional[str],
    sim_cfg: Optional[str],
    color: Optional[str],
    region_kit: Optional[str],
    cand_color: Optional[str] = None,
) -> str:
    """IG-23: Формирует итоговое название товара СТРОГО из проверенных и подтверждённых текстом полей,
    исключая неподтверждённые SIM, цвета, регионы и память из сырого ответа ИИ."""
    base = model_header.strip() if (model_header and len(model_header.strip()) >= 3) else raw_title
    # Очищаем базу от любых SIM, регионов, памяти и цветов, чтобы оставить только проверенные поля
    base = _strip_condition_and_sim_from_header(base)
    base = _REGION_KIT_RE.sub(" ", base)
    base = _RAM_ROM_RE.sub(" ", base)
    base = _STORAGE_EXPLICIT_RE.sub(" ", base)
    if cand_color:
        for tok in re.split(r"[,/|;•]+", cand_color):
            t = tok.strip()
            if t:
                base = re.sub(r"(?i)\b" + re.escape(t) + r"\b", " ", base)
    base = _COLOR_WORDS_RE.sub(" ", base)
    base = re.sub(r"\(\s*\)", " ", base)
    base = " ".join(base.split()).strip(" :-–—•·,()")
    if len(base) < 3:
        base = " ".join(_strip_condition_and_sim_from_header(raw_title).split()).strip(" :-–—•·,()")
    return _compose_title(
        base,
        ram=ram,
        storage=storage,
        sim_cfg=sim_cfg,
        color=color,
        region_kit=region_kit,
    )


def _validate_ai_price_payload_detailed(
    raw_or_parsed: Any,
    text: str,
    *,
    default_city: str = "Все",
    default_condition: str = Condition.NEW,
) -> Tuple[List[InstagramPriceItem], List[Dict[str, Any]]]:
    """Жёсткий анти-галлюцинационный валидатор ответа ИИ (IG-19 / IG-23):
    - проверяет ПОЛНОЕ числовое совпадение цены (исключает 70000 внутри 770000);
    - проверяет, что цена не стоит только на строке первого взноса/рассрочки/ежемесячного платежа;
    - проверяет принадлежность цены конкретной модели, памяти, SIM и цвету по локальному окну текста;
    - все неподтверждённые/спорные позиции возвращает в `rejected` с причиной для модерации."""
    parsed = raw_or_parsed
    if isinstance(raw_or_parsed, str):
        m = re.search(r"\[.*\]", raw_or_parsed, re.S)
        if not m:
            return [], []
        try:
            parsed = json.loads(m.group(0))
        except ValueError:
            return [], []
    elif isinstance(raw_or_parsed, dict):
        if isinstance(raw_or_parsed.get("items"), list):
            parsed = raw_or_parsed["items"]
        elif "title" in raw_or_parsed and "price" in raw_or_parsed:
            parsed = [raw_or_parsed]
        else:
            return [], []
    if not isinstance(parsed, list):
        return [], []

    post_city = _detect_city(text, default=default_city)
    verified: List[InstagramPriceItem] = []
    rejected: List[Dict[str, Any]] = []
    seen = set()

    for row in parsed:
        if not isinstance(row, dict):
            continue
        title = " ".join(str(row.get("title") or "").split()).strip()
        try:
            price = float(row.get("price") or 0)
        except (TypeError, ValueError):
            rejected.append({"raw": row, "reason": "invalid_price", "needs_moderation": True})
            continue
        if len(title) < 4 or _NON_PRODUCT_LINE_RE.search(title):
            rejected.append({"raw": row, "reason": "invalid_title", "needs_moderation": True})
            continue
        if not _price_grounded_in_text(price, text):
            rejected.append({"raw": row, "reason": "price_not_grounded", "needs_moderation": True})
            continue
        if _price_is_only_on_non_product_line(price, text):
            rejected.append({"raw": row, "reason": "down_payment_or_installment", "needs_moderation": True})
            continue

        windows = _price_context_windows(price, text)
        if not windows:
            rejected.append({"raw": row, "reason": "price_context_not_found", "needs_moderation": True})
            continue

        raw_storage = str(row.get("storage") or "").strip()
        raw_ram = str(row.get("ram") or "").strip()
        storage, ram = _extract_storage_and_ram(
            f"{raw_ram}/{raw_storage}" if raw_ram and raw_storage else (raw_storage or title)
        )
        if not ram and raw_ram:
            _, ram = _extract_storage_and_ram(f"{raw_ram}/256GB")

        row_sig = _extract_model_signature_tokens(f"{row.get('model_header') or ''} {title}")
        row_fam = _detect_brand_family(f"{row.get('model_header') or ''} {title}")
        raw_sim = str(row.get("sim_config") or "").strip()
        cand_sim = _extract_sim_config(raw_sim) if raw_sim else _extract_sim_config(title)
        raw_color = str(row.get("color") or "").strip()
        cand_color = _parse_color_group_tokens(raw_color, strict_known=False) if raw_color else _extract_colors(title)

        # Ищем контекстное окно цены, с которым согласуются бренд, модель, память и SIM (IG-23)
        matched_window: Optional[str] = None
        mismatch_reason = "price_model_mismatch"
        for win in windows:
            win_fam = _detect_brand_family(win)
            if row_fam and win_fam and row_fam != win_fam:
                mismatch_reason = "price_brand_mismatch"
                continue
            win_sig = _extract_model_signature_tokens(win)
            if row_sig and win_sig:
                # Исключаем перенос цены между разными моделями (например 18 Pro vs 18 Pro Max, 17 vs 18)
                if ("pro_max" in row_sig and "pro" in win_sig and "pro_max" not in win_sig) or (
                    "pro" in row_sig and "pro_max" not in row_sig and "pro_max" in win_sig and "pro" not in win_sig
                ):
                    mismatch_reason = "price_model_mismatch"
                    continue
                row_gens = {t for t in row_sig if re.fullmatch(r"(?:1[1-9]|20|s2[1-9]|ps[45])", t)}
                win_gens = {t for t in win_sig if re.fullmatch(r"(?:1[1-9]|20|s2[1-9]|ps[45])", t)}
                if row_gens and win_gens and row_gens.isdisjoint(win_gens):
                    mismatch_reason = "price_model_mismatch"
                    continue
            if storage and not _storage_grounded_in_window(storage, win):
                mismatch_reason = "hallucinated_storage"
                continue
            win_sim = _extract_sim_config(win)
            if cand_sim and win_sim and cand_sim != win_sim:
                mismatch_reason = "price_sim_mismatch"
                continue
            matched_window = win
            break

        if matched_window is None:
            rejected.append({"raw": row, "reason": mismatch_reason, "needs_moderation": True})
            continue

        # Проверяем SIM и цвет строго в найденном контекстном окне (не допускаем выдуманных характеристик!)
        win_sim = _extract_sim_config(matched_window)
        if cand_sim and not win_sim:
            # Если ИИ явно выдумал SIM, которого нет в окне цены — сбрасываем в None
            sim_cfg = None
        else:
            sim_cfg = cand_sim or win_sim

        grounded_color = _color_grounded_in_window(cand_color, matched_window) if cand_color else None
        if raw_color and not grounded_color:
            rejected.append({"raw": row, "reason": "hallucinated_color", "needs_moderation": True})
            continue

        raw_region = str(row.get("region_or_kit") or "").strip()
        region_kit = _extract_region_or_kit(raw_region) if raw_region else _extract_region_or_kit(title)
        if region_kit and region_kit.lower() not in matched_window.lower():
            region_kit = None

        model_header = " ".join(str(row.get("model_header") or "").split()).strip()
        if model_header:
            model_header = _strip_condition_and_sim_from_header(model_header)
        cond = Condition.normalize(row.get("condition"), default=_detect_condition(title, default=default_condition))
        verified_title = _build_verified_ai_title(
            title,
            model_header,
            ram=ram,
            storage=storage,
            sim_cfg=sim_cfg,
            color=grounded_color,
            region_kit=region_kit,
            cand_color=cand_color,
        )
        if len(verified_title) < 4:
            rejected.append({"raw": row, "reason": "invalid_title", "needs_moderation": True})
            continue

        item = InstagramPriceItem(
            title=verified_title,
            price=price,
            model_header=model_header,
            storage=storage,
            ram=ram,
            color=grounded_color,
            sim_config=sim_cfg,
            region_or_kit=region_kit,
            condition=cond,
            city=post_city,
            availability=Availability.IN_STOCK,
            confidence=0.78,
            raw_line=verified_title,
            source_kind="ai_fallback",
        )
        key = (item.variant_key(), round(item.price, 2))
        if key in seen:
            continue
        seen.add(key)
        verified.append(item)
    return verified, rejected


def _validate_ai_price_payload(
    raw_or_parsed: Any,
    text: str,
    *,
    default_city: str = "Все",
    default_condition: str = Condition.NEW,
) -> List[InstagramPriceItem]:
    verified, _rejected = _validate_ai_price_payload_detailed(
        raw_or_parsed, text, default_city=default_city, default_condition=default_condition
    )
    return verified


def _merge_rule_and_ai_items(
    rule_items: List[InstagramPriceItem],
    ai_items: List[InstagramPriceItem],
) -> Tuple[List[InstagramPriceItem], int]:
    """IG-24: Объединяет результаты правил (приоритет) и подтверждённые результаты ИИ без дублей."""
    merged = list(rule_items)
    seen_exact = {(it.variant_key(), round(it.price, 2)) for it in rule_items}
    seen_coarse = {
        (
            _detect_brand_family(it.title) or "",
            frozenset(_extract_model_signature_tokens(it.title)),
            (it.storage or "").upper(),
            (it.sim_config or "").upper(),
            _canonical_color_key(it.color),
            round(it.price, 2),
        )
        for it in rule_items
    }
    added = 0
    for it in ai_items:
        ek = (it.variant_key(), round(it.price, 2))
        ck = (
            _detect_brand_family(it.title) or "",
            frozenset(_extract_model_signature_tokens(it.title)),
            (it.storage or "").upper(),
            (it.sim_config or "").upper(),
            _canonical_color_key(it.color),
            round(it.price, 2),
        )
        if ek in seen_exact or ck in seen_coarse:
            continue
        seen_exact.add(ek)
        seen_coarse.add(ck)
        merged.append(it)
        added += 1
    return merged, added


def parse_with_ai_fallback(
    text: str,
    *,
    default_city: str = "Все",
    default_condition: str = Condition.NEW,
    ai_ask: Optional[Callable[[str], Optional[str]]] = None,
) -> List[InstagramPriceItem]:
    """Синхронный гибридный разбор (IG-19 / IG-24): сначала правила; при пустом ИЛИ частичном разборе —
    переданный `ai_ask` с жёсткой верификацией каждой цены и характеристик и объединением результатов."""
    rule_items = InstagramPriceParser.parse(
        text, default_city=default_city, default_condition=default_condition
    )
    partial = bool(rule_items) and _has_unparsed_commercial_lines(text, rule_items)
    if (rule_items and not partial) or ai_ask is None or not _text_worth_ai_fallback(text):
        return rule_items

    raw = ai_ask(_build_ai_price_prompt(text))
    if not raw:
        return rule_items
    ai_items, _rejected = _validate_ai_price_payload_detailed(
        raw, text, default_city=default_city, default_condition=default_condition
    )
    merged, _added = _merge_rule_and_ai_items(rule_items, ai_items)
    return merged


async def parse_with_ai_router_async(
    text: str,
    *,
    default_city: str = "Все",
    default_condition: str = Condition.NEW,
    allow_ai: bool = True,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """IG-18/IG-19/IG-23/IG-24: Асинхронный гибридный разбор через единый ai_router (`social_price_parse`).

    1. Сначала запускает детерминированный `InstagramPriceParser.parse()`. Если все коммерческие строки
       разобраны — ИИ не вызывается (`source="deterministic"`, 0 вызовов GPU).
    2. Если правила вернули `[]` ИЛИ разбор частичный (`_has_unparsed_commercial_lines`), и `allow_ai=True`,
       вызывается локальный ИИ через `ai_router.run("social_price_parse", ...)` с кэшем по `content_hash`,
       жёстким валидатором `IG-23`, направлением отклонённых позиций в `rejected` (модерация) и
       объединением с результатами правил (`source="hybrid"`).
    3. При недоступности ИИ (`AIUnavailable`) безопасно возвращает уже найденные правилами позиции.
    """
    t0 = time.monotonic()
    rule_items = InstagramPriceParser.parse(
        text, default_city=default_city, default_condition=default_condition
    )
    partial = bool(rule_items) and _has_unparsed_commercial_lines(text, rule_items)

    if rule_items and not partial:
        return {
            "items": rule_items,
            "rejected": [],
            "rejected_count": 0,
            "rules_count": len(rule_items),
            "ai_added_count": 0,
            "partial_parse": False,
            "source": "deterministic",
            "ai_used": False,
            "provider": None,
            "model": None,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        }

    if not allow_ai or not _text_worth_ai_fallback(text):
        return {
            "items": rule_items,
            "rejected": [],
            "rejected_count": 0,
            "rules_count": len(rule_items),
            "ai_added_count": 0,
            "partial_parse": partial,
            "source": "deterministic",
            "ai_used": False,
            "provider": None,
            "model": None,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        }

    import ai_router
    cache_key = f"v4|{compute_post_content_hash(text)}|{default_city}|{default_condition}"
    prompt = _build_ai_price_prompt(text)

    def _validate(raw_resp: Any) -> Any:
        v_items, v_rej = _validate_ai_price_payload_detailed(
            raw_resp, text, default_city=default_city, default_condition=default_condition
        )
        return {"items": [it.to_dict() for it in v_items], "rejected": v_rej}

    try:
        res = await ai_router.run(
            "social_price_parse",
            prompt,
            validate=_validate,
            cache_key=cache_key,
            config=config,
        )
    except ai_router.AIUnavailable:
        return {
            "items": rule_items,
            "rejected": [],
            "rejected_count": 0,
            "rules_count": len(rule_items),
            "ai_added_count": 0,
            "partial_parse": partial,
            "source": "ai_unavailable",
            "ai_used": False,
            "provider": None,
            "model": None,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        }
    except Exception:
        return {
            "items": rule_items,
            "rejected": [],
            "rejected_count": 0,
            "rules_count": len(rule_items),
            "ai_added_count": 0,
            "partial_parse": partial,
            "source": "ai_error",
            "ai_used": False,
            "provider": None,
            "model": None,
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
        }

    payload = res.get("result")
    if isinstance(payload, dict):
        raw_rows = payload.get("items") or []
        rejected = list(payload.get("rejected") or [])
    elif isinstance(payload, list):
        raw_rows = payload
        rejected = []
    else:
        raw_rows, rejected = [], []

    ai_items: List[InstagramPriceItem] = []
    for row in raw_rows:
        if isinstance(row, InstagramPriceItem):
            ai_items.append(row)
        elif isinstance(row, dict):
            try:
                ai_items.append(InstagramPriceItem(**row))
            except TypeError:
                continue

    merged, added = _merge_rule_and_ai_items(rule_items, ai_items)
    src_name = "hybrid" if (rule_items and added > 0) else (res.get("source") or "ai")
    return {
        "items": merged,
        "rejected": rejected,
        "rejected_count": len(rejected),
        "rules_count": len(rule_items),
        "ai_added_count": added,
        "partial_parse": partial,
        "source": src_name,
        "ai_used": True,
        "provider": res.get("provider"),
        "model": res.get("model"),
        "latency_ms": round((time.monotonic() - t0) * 1000, 1),
    }
