"""Безопасная склейка канонических товаров разных магазинов по точному парт-номеру производителя (MPN)."""

from __future__ import annotations

from collections import defaultdict
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Tuple

from domain.models import utc_now_iso

# Парт-номер производителя: латиница + цифры, 7..24 символов, с опциональными разделителями (- . /)
_MPN_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z0-9]{2,}[A-Za-z0-9./-]{5,})(?![A-Za-z0-9])")

# Технические характеристики, которые НЕ являются парт-номером товара
_SPEC_TOKEN_RE = re.compile(
    r"^(?:"
    r"\d+(?:GB|TB|MB|KB|MHZ|GHZ|HZ|W|WH|MAH|MM|CM|KG|G|MP|IN|K|V|A|L|ML|DB|RPM|FPS|MS|NM)"
    r"|DDR[345](?:-\d+|L)?"
    r"|LPDDR[45]X?(?:-\d+)?"
    r"|GDDR[567]X?"
    r"|PCIE\d?(?:\.\d)?(?:X\d+)?"
    r"|USB\d(?:\.\d)?|USB-?C|TYPE-?C"
    r"|HDMI\d?(?:\.\d)?|DP\d?(?:\.\d)?"
    r"|WI-?FI\d?[A-Z]?|BT\d(?:\.\d)?"
    r"|RTX\d{3,4}(?:TI|SUPER)?|GTX\d{3,4}(?:TI|SUPER)?|RX\d{3,4}(?:XT|XTX)?"
    r"|I[3579]-\d{4,5}[A-Z]{0,2}|R[3579]-\d{4,5}[A-Z]{0,2}|U[579]-\d{3,4}[A-Z]{0,2}"
    r"|RYZEN\d*|CORE\d*|INTEL\d*|AMD\d*"
    r"|M[1-5](?:PRO|MAX|ULTRA)?"
    r"|\d{3,4}X\d{3,4}"
    r"|FHD\+?|QHD\+?|WQHD\+?|UHD|4K|8K|OLED|AMOLED|IPS|VA|TN|NVME|SATA\d?"
    r"|WIN1[01](?:PRO|HOME)?|DOS|FREEDOS|LINUX|MACOS|IOS\d*|ANDROID\d*"
    r"|5G|4G|LTE|NFC|GPS|ESIM|DUAL-?SIM|IP6[78]|ATX|SFX|MATX|MINI-ITX"
    r"|2280|2242|2230|M\.2|2\.5|3\.5"
    r")$",
    re.I,
)

# Признаки бандла/комплекта с доп. товаром — не склеиваем с одиночным товаром
_BUNDLE_RE = re.compile(
    r"(?:\+\s*\d*\s*[а-яa-z]|bundle|в\s+комплекте\s+с\b|подарок|с\s+подарком|\+\s*картридж|\+\s*робот|\+\s*чехол|\+\s*мышь|\+\s*сумка)",
    re.I,
)

# Предпочитаемые источники для выбора основного названия карточки при склейке
_PREFERRED_SELLERS = {"shopkz", "technodom", "sulpak", "kaspi", "halyk", "alstyle", "pulser"}

# Исключения для второго слоя склейки (смартфоны / планшеты / консоли): только новые устройства, без аксессуаров
_DEVICE_EXCLUDE_RE = re.compile(
    r"(?i)(?:^|[^a-zа-яё0-9])("
    r"чехол|стекл[оа]|пленк|плёнк|кабел|заряд|блок\s+питания|адаптер|ремешок|браслет|амбушюр|"
    r"держател|подставк|бампер|накладк|аккумулятор|батаре|дисплей|матриц|экран\s+для|шлейф|"
    r"корпус\s+для|геймпад|джойстик|контроллер|игра\s+для|диск\s+для|подписк|карта\s+оплат|"
    r"стилус|клавиатур|мышь|док-?станц|переходник|хаб|разветвител|сумк|рюкзак|коробк|набор|"
    r"б/у|витрин|уценк|refurbished|used"
    r")(?=$|[^a-zа-яё0-9])"
)
_STORAGE_RE = re.compile(r"\b(64|128|256|512|1024)\s*(?:gb|гб)\b|\b([12])\s*(?:tb|тб)\b", re.I)
_IPHONE_RE = re.compile(
    r"\b(?:iphone|айфон)\s*(1[1-8]|se(?:\s*[23])?)(?:\s*(pro\s*max|pro|plus|mini|air))?(?=$|[^a-zа-яё0-9])",
    re.I,
)
_GALAXY_RE = re.compile(
    r"\bgalaxy\s+(s2[0-6]|a[0-5]\d|z\s*fold\s*[3-7]|z\s*flip\s*[3-7]|tab\s*s[89]\d?|tab\s*a[89])"
    r"(?:\s*(ultra|plus|\+|fe|lite))?(?=$|[^a-zа-яё0-9+])",
    re.I,
)
_XIAOMI_RE = re.compile(
    r"\b(redmi\s+note\s+\d{2}|redmi\s+\d{1,2}[a-z]?|poco\s+[xfmc]\d{1,2}|xiaomi\s+1[2-5]t?)"
    r"(?:\s*(pro\s*max|pro\s*\+|pro\s*plus|pro|ultra|max|lite))?(?=$|[^a-zа-яё0-9+])",
    re.I,
)
_PS5_RE = re.compile(r"\b(?:playstation\s*5|ps\s*5)(?:\s*(pro|slim))?(?=$|[^a-zа-яё0-9])", re.I)
_MACBOOK_RE = re.compile(
    r"\bmacbook\s+(air|pro)\b.*?\b(13|14|15|16)(?:[.,]\d)?(?:\"|''|\s*дюйм|\s|$)",
    re.I,
)
_MAC_CHIP_RE = re.compile(r"\b(m[1-5])(?:\s*(pro|max|ultra))?\b", re.I)
_RAM_SSD_SLASH_RE = re.compile(r"\b(8|16|18|24|32|36|48|64)\s*/\s*(256|512|1024|2048)\s*(?:gb|гб)?\b", re.I)
_RAM_EXPLICIT_RE = re.compile(r"\b(?:ram\s*|озу\s*)?(8|16|18|24|32|36|48|64)\s*(?:gb|гб)\b", re.I)
_TV_DIAG_RE = re.compile(r"\b(24|32|40|42|43|48|50|55|58|65|70|75|77|83|85|86|98)\s*(?:\"|''|дюйм|inch)", re.I)
_TV_MODEL_RE = re.compile(
    r"\b((?:QE|UE|QA|UA|OLED|QNED|NANO|KD|XR|KDL|L\d{2}|SYA)\d{2}[A-Z0-9]{3,12})\b",
    re.I,
)
_APPLIANCE_BRANDS = (
    "lg", "samsung", "bosch", "beko", "haier", "midea", "atlant", "indesit",
    "candy", "electrolux", "whirlpool", "gorenje", "hisense", "hansa", "weissgauff",
    "dyson", "roborock", "dreame", "tefal", "karcher", "philips", "xiaomi",
)
_APPLIANCE_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,4}\d{2,5}[A-Za-z0-9-]{2,10})(?![A-Za-z0-9])")
_VACUUM_SERIES_RE = re.compile(
    r"\b(?:dyson\s+(v(?:8|10|11|12|15|16)(?:\s*(?:detect|slim|origin|absolute|submarine|outsize))?)"
    r"|roborock\s+(s[78]|q\s*revo|q[578])(?:\s*(?:pro\s*ultra|maxv\s*ultra|maxv|plus|ultra|max|pro))?"
    r"|dreame\s+(l10s|l20|l30|l40|x30|x40|x50|d10|z10|h12|h14)(?:\s*(?:pro\s*ultra|pro|ultra|plus|master))?)\b",
    re.I,
)
_APPLIANCE_EXCLUDE_RE = re.compile(
    r"(?i)(?:фильтр|мешок|мешки|насадк|щетк|щётк|шланг|тряпк|салфетк|ролик|запчаст|ремкомплект|"
    r"уплотнител|полк[аи]\s+для|кронштейн|подставк|чехол|пульт|тэн\b|насос\s+слив|ремень\s+для|"
    r"средство\s+для|таблетк|соль\s+для|порошок|капсул|ополаскивател)"
)
_AIRPODS_RE = re.compile(r"\bairpods\s*(pro\s*2|pro|max|[234])(?=$|[^a-zа-яё0-9])", re.I)
_GALAXY_BUDS_RE = re.compile(r"\bgalaxy\s+buds\s*([23]\s*pro|[23]|fe|live|plus)(?=$|[^a-zа-яё0-9])", re.I)
_SONY_AUDIO_RE = re.compile(r"\b(wh|wf)-?1000xm([3456])\b", re.I)
_RYZEN_CPU_RE = re.compile(r"\bryzen\s+[3579]\s+(\d{4}(?:x3d|xt|x|g|gt|f)?)\b", re.I)
_INTEL_CPU_RE = re.compile(r"\b(?:core\s+)?(i[3579]-\d{4,5}(?:ks|kf|k|f|t)?|ultra\s+[579]\s+\d{3}(?:kf|k|f)?)\b", re.I)
_MONITOR_BRANDS = ("lg", "samsung", "asus", "msi", "aoc", "acer", "dell", "xiaomi", "benq", "philips", "viewsonic", "gigabyte", "lenovo", "hp", "iiyama")
_MONITOR_CODE_RE = re.compile(r"(?<![A-Za-z0-9])((?:24|27|32|34|49|VG|PG|XG|MAG|MPG|G2|G3|G4|G5|G6|G7|S2|S3|U2|P2|Q2|C2|EX|GW|XL|VX|M2|M3)[A-Za-z0-9-]{4,14})(?![A-Za-z0-9])")
_IPAD_RE = re.compile(r"\bipad\s*(pro|air|mini)?(?:\s*(1[0-3](?:\.\d)?|9|10|11))?(?=$|[^a-zа-яё0-9])", re.I)
_GALAXY_TAB_RE = re.compile(r"\bgalaxy\s+tab\s+([as]\d{1,2})(?:\s*(ultra|plus|\+|fe))?(?=$|[^a-zа-яё0-9+])", re.I)
_APPLE_WATCH_RE = re.compile(r"\bapple\s+watch\s*(ultra\s*[23]?|se\s*2?|series\s*(?:[789]|1[01])|s(?:[789]|1[01]))(?=$|[^a-zа-яё0-9])", re.I)
_GALAXY_WATCH_RE = re.compile(r"\bgalaxy\s+watch\s*(ultra|[5678]\s*classic|[5678]|fe)(?=$|[^a-zа-яё0-9])", re.I)
_WATCH_MM_RE = re.compile(r"\b(40|41|42|43|44|45|46|47|49)\s*(?:mm|мм)\b", re.I)
_XBOX_RE = re.compile(r"\bxbox\s+series\s*([xs])(?=$|[^a-zа-яё0-9])", re.I)
_SWITCH_RE = re.compile(r"\bnintendo\s+switch\s*(2|oled|lite)?(?=$|[^a-zа-яё0-9])", re.I)
_STEAM_DECK_RE = re.compile(r"\bsteam\s+deck\s*(oled)?(?=$|[^a-zа-яё0-9])", re.I)
_SSD_LINE_RE = re.compile(
    r"\b(?:samsung\s+(990\s*pro|980\s*pro|970\s*evo\s*plus|870\s*evo|870\s*qvo|t7\s*shield|t7|t9)"
    r"|kingston\s+(nv[23]|kc3000|fury\s*renegade|a400)"
    r"|(?:wd|western\s+digital)\s*(?:black|blue|green)?\s*(sn850x|sn770|sn580|sn570|sn350)"
    r"|crucial\s+(p3\s*plus|p3|p5\s*plus|t500|mx500|bx500)"
    r"|adata\s+(?:xpg\s+)?(legend\s*960|legend\s*800|gammix\s*s70\s*blade|su650)"
    r"|lexar\s+(nm790|nm620))\b",
    re.I,
)
_SSD_CAP_RE = re.compile(r"\b(?:(240|250|256|480|500|512|960|1000|1024|2000|2048|4000|4096)\s*(?:gb|гб)|(1|2|4)\s*(?:tb|тб))\b", re.I)


def extract_strict_device_key(title: str, category: str = "") -> Optional[str]:
    """Строгий ключ `(бренд + точная модель + объём памяти)` для популярных смартфонов, планшетов и PS5."""
    t = (title or "").strip()
    if not t or _DEVICE_EXCLUDE_RE.search(t) or is_bundle_or_accessory_title(t):
        return None
    low = t.lower()
    cat_low = (category or "").lower()

    caps: List[int] = []
    for m in _STORAGE_RE.finditer(low):
        if m.group(1):
            caps.append(int(m.group(1)))
        elif m.group(2):
            caps.append(int(m.group(2)) * 1024)
    storage = max(caps) if caps else None

    if "iphone" in low or "айфон" in low:
        m = _IPHONE_RE.search(low)
        if m and storage and storage >= 64:
            gen = re.sub(r"\s+", "", m.group(1))
            var = re.sub(r"\s+", "", m.group(2) or "")
            esim = ":esim" if ("esim" in low or "e-sim" in low) else ""
            return f"apple:iphone{gen}{var}:{storage}gb{esim}"

    if "galaxy" in low and any(w in cat_low or w in low for w in ("смартфон", "телефон", "планшет", "smartphone", "tablet")):
        m = _GALAXY_RE.search(low)
        if m and storage and storage >= 64:
            mod = re.sub(r"\s+", "", m.group(1))
            var = re.sub(r"\s+", "", (m.group(2) or "").replace("+", "plus"))
            return f"samsung:galaxy_{mod}{var}:{storage}gb"

    if any(w in low for w in ("redmi", "poco", "xiaomi")) and any(w in cat_low or w in low for w in ("смартфон", "телефон")):
        m = _XIAOMI_RE.search(low)
        if m and storage and storage >= 64:
            mod = re.sub(r"\s+", "_", m.group(1).strip())
            var = re.sub(r"\s+", "", (m.group(2) or "").replace("+", "plus"))
            return f"xiaomi:{mod}_{var}:{storage}gb"

    if ("playstation 5" in low or "ps5" in low or "ps 5" in low) and any(
        w in cat_low or w in low for w in ("приставк", "консол", "console", "playstation 5", "ps5")
    ):
        m = _PS5_RE.search(low)
        if m:
            var = (m.group(1) or "std").strip()
            dig = "digital" if ("digital" in low or "без дисковода" in low) else "disc"
            return f"sony:ps5_{var}_{dig}"

    # 5. Apple MacBook (Air / Pro) — строгий ключ: серия + диагональ + чип + RAM + SSD
    if "macbook" in low and any(w in cat_low or w in low for w in ("ноутбук", "laptop", "macbook")):
        mm = _MACBOOK_RE.search(low)
        mc = _MAC_CHIP_RE.search(low)
        if mm and mc and storage and storage >= 256:
            series = mm.group(1).lower()
            diag = mm.group(2)
            chip = (mc.group(1) + (mc.group(2) or "")).lower().replace(" ", "")
            ram = None
            ms = _RAM_SSD_SLASH_RE.search(low)
            if ms:
                ram = int(ms.group(1))
            else:
                ram_cands = [int(x.group(1)) for x in _RAM_EXPLICIT_RE.finditer(low) if int(x.group(1)) <= 64]
                if ram_cands:
                    ram = min(ram_cands)
            if ram:
                return f"apple:macbook_{series}_{diag}_{chip}:{ram}gb_{storage}gb"

    # 6. Телевизоры (диагональ + точный модельный код, без регионального суффикса AUXCE/UXRU)
    if any(w in cat_low or w in low for w in ("телевизор", "tv")) and not _APPLIANCE_EXCLUDE_RE.search(low):
        mtv = _TV_MODEL_RE.search(t)
        mdiag = _TV_DIAG_RE.search(low)
        if mtv:
            code = re.sub(r"(?:AUXCE|UXCE|UXRU|UXKZ|UXUA|XRU|XKZ|RU|KZ)$", "", mtv.group(1).upper())
            if len(code) >= 6:
                diag_part = mdiag.group(1) if mdiag else ""
                return f"tv:{code.lower()}:{diag_part}"

    # 7. Пылесосы (Dyson / Roborock / Dreame) — строгая серия
    if any(w in cat_low or w in low for w in ("пылесос", "vacuum")) and not _APPLIANCE_EXCLUDE_RE.search(low):
        mv = _VACUUM_SERIES_RE.search(low)
        if mv:
            norm = re.sub(r"\s+", "_", mv.group(0).strip().lower())
            return f"vacuum:{norm}"

    # 8. Крупная бытовая техника (стиральные машины, холодильники, посудомойки) — бренд + строгий заводской код
    if any(w in cat_low or w in low for w in ("стиральн", "холодильник", "посудомо", "washing", "refrigerator", "dishwasher")) and not _APPLIANCE_EXCLUDE_RE.search(low):
        brand_hit = next((b for b in _APPLIANCE_BRANDS if re.search(rf"\b{re.escape(b)}\b", low)), None)
        if brand_hit:
            for mc in _APPLIANCE_CODE_RE.finditer(t):
                raw_code = mc.group(1).strip("-")
                if len(raw_code) < 6 or _SPEC_TOKEN_RE.match(raw_code):
                    continue
                letters = sum(c.isalpha() for c in raw_code)
                digits = sum(c.isdigit() for c in raw_code)
                if letters >= 2 and digits >= 2 and not raw_code.islower():
                    norm_code = re.sub(r"[^A-Z0-9]", "", raw_code.upper())
                    kind_tag = (
                        "wash" if ("стиральн" in cat_low or "стиральн" in low)
                        else "fridge" if ("холодильник" in cat_low or "холодильник" in low)
                        else "dish"
                    )
                    return f"appliance:{kind_tag}:{brand_hit}:{norm_code.lower()}"

    # 9. Популярные наушники (AirPods / Galaxy Buds / Sony WH/WF-1000XM)
    if any(w in cat_low or w in low for w in ("наушник", "гарнитур", "headphone", "airpods", "galaxy buds", "1000xm")):
        if "airpods" in low:
            ma = _AIRPODS_RE.search(low)
            if ma:
                mod = re.sub(r"\s+", "", ma.group(1).lower())
                anc = ":anc" if ("anc" in low or "шумопод" in low) else ""
                usbc = ":usbc" if ("usb-c" in low or "type-c" in low) else ""
                return f"audio:apple:airpods_{mod}{anc}{usbc}"
        if "galaxy buds" in low:
            mb = _GALAXY_BUDS_RE.search(low)
            if mb:
                mod = re.sub(r"\s+", "", mb.group(1).lower())
                return f"audio:samsung:buds_{mod}"
        ms = _SONY_AUDIO_RE.search(low)
        if ms:
            return f"audio:sony:{ms.group(1).lower()}1000xm{ms.group(2)}"

    # 10. Процессоры (AMD Ryzen / Intel Core) — строго с разделением BOX и OEM
    if any(w in cat_low or w in low for w in ("процессор", "cpu")) and not any(w in low for w in ("ноутбук", "компьютер", "моноблок", "пк ", "системный блок", "кулер")):
        pack = "box" if re.search(r"\bbox\b", low) else ("oem" if re.search(r"\boem\b", low) else "std")
        mr = _RYZEN_CPU_RE.search(low)
        if mr:
            return f"cpu:amd:ryzen_{mr.group(1).lower()}:{pack}"
        mi = _INTEL_CPU_RE.search(low)
        if mi:
            code = re.sub(r"\s+", "_", mi.group(1).lower())
            return f"cpu:intel:{code}:{pack}"

    # 11. Мониторы — бренд + заводской код модели
    if any(w in cat_low or w in low for w in ("монитор", "monitor")) and not _APPLIANCE_EXCLUDE_RE.search(low):
        mbrand = next((b for b in _MONITOR_BRANDS if re.search(rf"\b{re.escape(b)}\b", low)), None)
        if mbrand:
            for mc in _MONITOR_CODE_RE.finditer(t):
                raw_code = mc.group(1).strip("-")
                if len(raw_code) < 5 or _SPEC_TOKEN_RE.match(raw_code):
                    continue
                letters = sum(c.isalpha() for c in raw_code)
                digits = sum(c.isdigit() for c in raw_code)
                if letters >= 2 and digits >= 2 and not raw_code.islower():
                    norm_code = re.sub(r"[^A-Z0-9]", "", raw_code.upper())
                    return f"monitor:{mbrand}:{norm_code.lower()}"

    # 12. Планшеты (Apple iPad / Samsung Galaxy Tab)
    if any(w in cat_low or w in low for w in ("планшет", "tablet", "ipad", "galaxy tab")):
        if "ipad" in low and storage and storage >= 64:
            mi = _IPAD_RE.search(low)
            if mi:
                line = (mi.group(1) or "std").lower()
                sz = (mi.group(2) or "").split(".")[0]
                mc = _MAC_CHIP_RE.search(low)
                chip = f"_{mc.group(1).lower()}" if mc else ""
                conn_tag = "cell" if any(w in low for w in ("lte", "5g", "cellular")) else "wifi"
                if line != "std" or sz in ("9", "10", "11"):
                    return f"tablet:apple:ipad_{line}{sz}{chip}:{storage}gb:{conn_tag}"
        if "galaxy tab" in low and storage and storage >= 64:
            mt = _GALAXY_TAB_RE.search(low)
            if mt:
                series = mt.group(1).lower()
                var = (mt.group(2) or "").lower().replace("+", "plus")
                conn_tag = "cell" if any(w in low for w in ("lte", "5g")) else "wifi"
                return f"tablet:samsung:tab_{series}_{var}:{storage}gb:{conn_tag}"

    # 13. Смарт-часы (Apple Watch / Samsung Galaxy Watch)
    if any(w in cat_low or w in low for w in ("смарт-час", "умные час", "smartwatch", "apple watch", "galaxy watch")):
        mm_m = _WATCH_MM_RE.search(low)
        mm_val = mm_m.group(1) if mm_m else ""
        if "apple watch" in low:
            mw = _APPLE_WATCH_RE.search(low)
            if mw and mm_val:
                ser = re.sub(r"\s+", "", mw.group(1).lower()).replace("series", "s")
                conn_tag = "cell" if any(w in low for w in ("lte", "cellular")) else "gps"
                return f"watch:apple:{ser}:{mm_val}mm:{conn_tag}"
        if "galaxy watch" in low:
            mw = _GALAXY_WATCH_RE.search(low)
            if mw and mm_val:
                ser = re.sub(r"\s+", "_", mw.group(1).strip().lower())
                conn_tag = "lte" if "lte" in low else "bt"
                return f"watch:samsung:{ser}:{mm_val}mm:{conn_tag}"

    # 14. Игровые приставки (Xbox Series / Nintendo Switch / Steam Deck)
    if any(w in cat_low or w in low for w in ("приставк", "консол", "xbox", "nintendo switch", "steam deck")):
        if "xbox series" in low:
            mx = _XBOX_RE.search(low)
            if mx:
                cap_part = f":{storage}gb" if storage and storage >= 512 else ""
                dig = ":digital" if "digital" in low else ""
                return f"console:xbox:series_{mx.group(1).lower()}{cap_part}{dig}"
        if "nintendo switch" in low:
            msw = _SWITCH_RE.search(low)
            if msw:
                var = (msw.group(1) or "std").lower()
                return f"console:nintendo:switch_{var}"
        if "steam deck" in low and storage and storage >= 256:
            msd = _STEAM_DECK_RE.search(low)
            if msd:
                var = "oled" if msd.group(1) else "lcd"
                return f"console:valve:steam_deck_{var}:{storage}gb"

    # 15. SSD-накопители (Samsung / Kingston / WD / Crucial / ADATA / Lexar)
    if any(w in cat_low or w in low for w in ("ssd", "накопител", "твердотельн")) and not any(w in low for w in ("ноутбук", "компьютер", "моноблок", "пк ")):
        mssd = _SSD_LINE_RE.search(low)
        mcap = _SSD_CAP_RE.search(low)
        if mssd and mcap:
            cap_gb = int(mcap.group(1)) if mcap.group(1) else int(mcap.group(2)) * 1000
            if cap_gb in (1024, 2048, 4096):
                cap_gb = (cap_gb // 1024) * 1000
            norm_line = re.sub(r"\s+", "_", mssd.group(0).strip().lower()).replace("western_digital", "wd")
            hs = ":heatsink" if any(w in low for w in ("heatsink", "радиатор")) else ""
            return f"ssd:{norm_line}:{cap_gb}gb{hs}"

    return None


def extract_mpns(title: str) -> List[str]:
    """Извлекает нормализованные парт-номера производителя (MPN) из названия товара."""
    if not title:
        return []
    found: List[str] = []
    seen = set()
    for m in _MPN_TOKEN_RE.finditer(title):
        raw = m.group(1).strip(".-/")
        if len(raw) < 7 or len(raw) > 24:
            continue
        # Только ASCII латиница/цифры/разделители
        if not raw.isascii():
            continue
        if _SPEC_TOKEN_RE.match(raw):
            continue
        letters = sum(c.isalpha() for c in raw)
        digits = sum(c.isdigit() for c in raw)
        # Минимум 2 буквы и 2 цифры, и нет чисто строчного обычного слова
        if letters < 2 or digits < 2:
            continue
        if raw.islower() and "-" not in raw and "." not in raw and "/" not in raw:
            continue
        norm = re.sub(r"[^A-Z0-9]", "", raw.upper())
        if len(norm) < 7 or norm in seen:
            continue
        seen.add(norm)
        found.append(norm)
    return found


def is_bundle_or_accessory_title(title: str) -> bool:
    """True, если название указывает на бандл/комплект с доп. товаром."""
    return bool(_BUNDLE_RE.search(title or ""))


def find_mpn_merge_groups(
    conn: sqlite3.Connection,
    max_price_ratio: float = 2.0,
    max_group_size: int = 10,
) -> List[Dict[str, Any]]:
    """Находит безопасные группы канонических товаров разных магазинов с одинаковым MPN."""
    rows = conn.execute(
        """
        SELECT cp.id,
               cp.canonical_key,
               cp.title,
               cp.brand,
               COALESCE(cp.item_kind, 'device') AS item_kind,
               COUNT(DISTINCT o.id) AS offers_cnt,
               GROUP_CONCAT(DISTINCT s.slug) AS sellers,
               MIN(o.price) AS min_price
        FROM canonical_products cp
        JOIN offers o ON o.product_id = cp.id AND o.is_active = 1 AND COALESCE(o.condition, 'NEW') = 'NEW'
        JOIN sellers s ON o.seller_id = s.id AND s.is_active = 1
        WHERE cp.canonical_key IS NOT NULL AND cp.canonical_key != ''
        GROUP BY cp.id
        """
    ).fetchall()

    by_bucket: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        pid, ckey, title, brand, item_kind, offers_cnt, sellers_csv, min_price = (
            r[0], r[1], r[2] or "", (r[3] or "").strip().lower(), r[4] or "device",
            int(r[5] or 0), r[6] or "", float(r[7] or 0.0),
        )
        if min_price <= 0 or is_bundle_or_accessory_title(title):
            continue
        mpns = extract_mpns(title)
        if not mpns:
            continue
        sellers = {s.strip().lower() for s in sellers_csv.split(",") if s.strip()}
        entry = {
            "product_id": pid,
            "canonical_key": ckey,
            "title": title,
            "brand": brand,
            "item_kind": item_kind,
            "offers_cnt": offers_cnt,
            "sellers": sellers,
            "min_price": min_price,
        }
        for mpn in mpns:
            by_bucket[(mpn, item_kind)].append(entry)

    groups: List[Dict[str, Any]] = []
    claimed_pids = set()

    # Сортируем по убыванию числа магазинов и длины MPN (более длинный MPN специфичнее)
    ranked = sorted(
        by_bucket.items(),
        key=lambda kv: (-len({s for e in kv[1] for s in e["sellers"]}), -len(kv[0][0]), kv[0][0], kv[0][1]),
    )

    for (mpn, _item_kind), entries in ranked:
        unique_entries = [e for e in entries if e["product_id"] not in claimed_pids]
        if len(unique_entries) < 2:
            continue

        # Отсекаем ценовые выбросы (например, чехол/кабель, ошибочно помеченный как device):
        # берём наибольший кластер товаров, у которых max_price <= min_price * max_price_ratio
        sorted_by_price = sorted(unique_entries, key=lambda e: e["min_price"])
        best_cluster: List[Dict[str, Any]] = []
        for i in range(len(sorted_by_price)):
            lo = sorted_by_price[i]["min_price"]
            hi = lo * max_price_ratio
            cluster = [e for e in sorted_by_price[i:] if e["min_price"] <= hi]
            if len(cluster) > len(best_cluster) or (
                len(cluster) == len(best_cluster)
                and len({s for e in cluster for s in e["sellers"]})
                > len({s for e in best_cluster for s in e["sellers"]})
            ):
                best_cluster = cluster
        unique_entries = best_cluster
        if len(unique_entries) < 2 or len(unique_entries) > max_group_size:
            continue

        all_sellers = {s for e in unique_entries for s in e["sellers"]}
        if len(all_sellers) < 2:
            continue

        # Проверка совместимости брендов (если оба указаны)
        brands = {e["brand"] for e in unique_entries if e["brand"]}
        if len(brands) > 1:
            continue

        # Выбираем основную карточку: больше предложений -> предпочитаемый магазин -> короче/чище -> id
        def _primary_rank(e: Dict[str, Any]) -> Tuple[int, int, int, str]:
            pref = 0 if (e["sellers"] & _PREFERRED_SELLERS) else 1
            return (-e["offers_cnt"], pref, len(e["title"]), e["product_id"])

        ordered = sorted(unique_entries, key=_primary_rank)
        primary = ordered[0]
        sources = ordered[1:]
        if not sources:
            continue

        for e in ordered:
            claimed_pids.add(e["product_id"])

        groups.append({
            "mpn": mpn,
            "primary_key": primary["canonical_key"],
            "primary_product_id": primary["product_id"],
            "source_keys": [s["canonical_key"] for s in sources],
            "sellers_count": len(all_sellers),
            "products_count": len(ordered),
        })

    return groups


def find_device_model_merge_groups(
    conn: sqlite3.Connection,
    max_price_ratio: float = 1.8,
    max_group_size: int = 20,
    min_device_price: float = 25000.0,
) -> List[Dict[str, Any]]:
    """Второй безопасный слой: склейка популярных смартфонов/планшетов/консолей по точному ключу модели и памяти."""
    rows = conn.execute(
        """
        SELECT cp.id,
               cp.canonical_key,
               cp.title,
               cp.category,
               COALESCE(cp.item_kind, 'device') AS item_kind,
               COUNT(DISTINCT o.id) AS offers_cnt,
               GROUP_CONCAT(DISTINCT s.slug) AS sellers,
               MIN(o.price) AS min_price
        FROM canonical_products cp
        JOIN offers o ON o.product_id = cp.id AND o.is_active = 1 AND COALESCE(o.condition, 'NEW') = 'NEW'
        JOIN sellers s ON o.seller_id = s.id AND s.is_active = 1
        WHERE cp.canonical_key IS NOT NULL AND cp.canonical_key != ''
        GROUP BY cp.id
        """
    ).fetchall()

    by_key: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        pid, ckey, title, category, item_kind, offers_cnt, sellers_csv, min_price = (
            r[0], r[1], r[2] or "", r[3] or "", r[4] or "device",
            int(r[5] or 0), r[6] or "", float(r[7] or 0.0),
        )
        if item_kind != "device" or min_price < min_device_price:
            continue
        dkey = extract_strict_device_key(title, category)
        if not dkey:
            continue
        sellers = {s.strip().lower() for s in sellers_csv.split(",") if s.strip()}
        by_key[dkey].append({
            "product_id": pid,
            "canonical_key": ckey,
            "title": title,
            "offers_cnt": offers_cnt,
            "sellers": sellers,
            "min_price": min_price,
        })

    groups: List[Dict[str, Any]] = []
    for dkey, entries in sorted(by_key.items()):
        if len(entries) < 2:
            continue
        # Наибольший ценовой кластер (max <= min * max_price_ratio)
        sorted_by_price = sorted(entries, key=lambda e: e["min_price"])
        best_cluster: List[Dict[str, Any]] = []
        for i in range(len(sorted_by_price)):
            lo = sorted_by_price[i]["min_price"]
            hi = lo * max_price_ratio
            cluster = [e for e in sorted_by_price[i:] if e["min_price"] <= hi]
            if len(cluster) > len(best_cluster):
                best_cluster = cluster
        if len(best_cluster) < 2 or len(best_cluster) > max_group_size:
            continue
        all_sellers = {s for e in best_cluster for s in e["sellers"]}
        if len(all_sellers) < 2:
            continue

        def _primary_rank(e: Dict[str, Any]) -> Tuple[int, int, int, str]:
            pref = 0 if (e["sellers"] & _PREFERRED_SELLERS) else 1
            return (-e["offers_cnt"], pref, len(e["title"]), e["product_id"])

        ordered = sorted(best_cluster, key=_primary_rank)
        primary = ordered[0]
        sources = ordered[1:]
        groups.append({
            "mpn": dkey,
            "primary_key": primary["canonical_key"],
            "primary_product_id": primary["product_id"],
            "source_keys": [s["canonical_key"] for s in sources],
            "sellers_count": len(all_sellers),
            "products_count": len(ordered),
        })

    return groups


def run_mpn_merge_pass(
    conn: sqlite3.Connection,
    *,
    apply: bool = True,
    max_groups: int = 500,
    batch_size: int = 50,
) -> Dict[str, Any]:
    """Выполняет проход безопасной склейки товаров по MPN и строгому ключу устройств батчами."""
    from database import _merge_v2_canonical_products_conn

    groups = find_mpn_merge_groups(conn)
    claimed_keys = {g["primary_key"] for g in groups}
    for g in groups:
        claimed_keys.update(g["source_keys"])
    for dg in find_device_model_merge_groups(conn):
        all_keys = {dg["primary_key"], *dg["source_keys"]}
        if not (all_keys & claimed_keys):
            groups.append(dg)
            claimed_keys.update(all_keys)
    to_process = groups[:max_groups] if max_groups > 0 else groups
    stats = {
        "groups_found": len(groups),
        "groups_processed": 0,
        "offers_moved": 0,
        "history_moved": 0,
        "applied": bool(apply),
    }
    if not apply or not to_process:
        return stats

    now = utc_now_iso()
    for start in range(0, len(to_process), max(1, batch_size)):
        chunk = to_process[start : start + max(1, batch_size)]
        own_tx = not conn.in_transaction
        if own_tx:
            conn.execute("BEGIN IMMEDIATE")
        else:
            conn.execute("SAVEPOINT mpn_merge_batch")
        try:
            for g in chunk:
                res = _merge_v2_canonical_products_conn(
                    conn, g["primary_key"], g["source_keys"], now
                )
                stats["groups_processed"] += 1
                stats["offers_moved"] += int(res.get("offers_moved") or 0)
                stats["history_moved"] += int(res.get("history_moved") or 0)
            if own_tx:
                conn.commit()
            else:
                conn.execute("RELEASE SAVEPOINT mpn_merge_batch")
        except BaseException:
            if own_tx:
                conn.rollback()
            else:
                conn.execute("ROLLBACK TO SAVEPOINT mpn_merge_batch")
                conn.execute("RELEASE SAVEPOINT mpn_merge_batch")
            raise

    return stats
