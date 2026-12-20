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
        JOIN offers o ON o.product_id = cp.id AND o.is_active = 1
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


def run_mpn_merge_pass(
    conn: sqlite3.Connection,
    *,
    apply: bool = True,
    max_groups: int = 500,
    batch_size: int = 50,
) -> Dict[str, Any]:
    """Выполняет проход безопасной склейки товаров по MPN батчами."""
    from database import _merge_v2_canonical_products_conn

    groups = find_mpn_merge_groups(conn)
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
