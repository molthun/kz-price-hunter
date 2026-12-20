"""Скрапер OLX.kz (olx.kz/api/v1/offers/) — вторичный рынок Б/У электроники Казахстана."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from curl_cffi import requests

from scrapers.base import PagedScraper, ScanResult, price_value, validate_product_item

API_URL = "https://www.olx.kz/api/v1/offers/"
PAGE_SIZE = 40
MIN_PRICE_KZT = 5000

# Отсекаем явный мусор/запчасти/скупку в доске объявлений
_JUNK_TITLE_RE = re.compile(
    r"(?i)\b(скупка|куплю|выкуп|ремонт|замена\s+экрана|на\s+запчасти|разбор|сломан|не\s+работает|аренда|прокат|обмен\s+на)\b"
)


class OlxScraper(PagedScraper):
    """OLX.kz — крупнейшая площадка Б/У объявлений Казахстана (публичный JSON API)."""

    SHOP_NAME = "OLX.kz"
    PAGE_DELAY_SECONDS = 1.5

    def __init__(self):
        super().__init__()
        self._session: Optional[requests.Session] = None

    def _get_session(self) -> requests.Session:
        if self._session is None:
            self._session = requests.Session()
            self._session.headers.update({
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "ru-RU,ru;q=0.9",
            })
        return self._session

    @staticmethod
    def resolve_category_id(category_url: str) -> str:
        raw = (category_url or "").strip()
        if raw.isdigit():
            return raw
        qs = parse_qs(urlparse(raw).query)
        if "category_id" in qs and qs["category_id"]:
            return str(qs["category_id"][0])
        m = re.search(r"category_id=(\d+)", raw)
        if m:
            return m.group(1)
        raise ValueError(f"Не удалось определить category_id OLX из URL: {category_url}")

    @classmethod
    def parse_response(cls, payload: Any, category_name: str, page: int) -> ScanResult:
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ValueError("Неожиданная структура ответа OLX.kz API")

        rows = payload["data"]
        meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        total = meta.get("total_elements")

        products: List[Dict[str, Any]] = []
        seen_ids = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            oid = row.get("id")
            title = (row.get("title") or "").strip()
            url = (row.get("url") or "").strip()
            if not oid or len(title) < 6 or not url or _JUNK_TITLE_RE.search(title):
                continue
            if oid in seen_ids:
                continue
            seen_ids.add(oid)

            price_kzt = 0
            state_key = "used"
            for param in row.get("params") or []:
                if not isinstance(param, dict):
                    continue
                pkey = param.get("key")
                pval = param.get("value") if isinstance(param.get("value"), dict) else {}
                if pkey == "price":
                    currency = str(pval.get("currency") or "KZT").upper()
                    if currency == "KZT":
                        price_kzt = price_value(pval.get("value"))
                elif pkey == "state":
                    state_key = str(pval.get("key") or "used").lower()

            if price_kzt < MIN_PRICE_KZT:
                continue

            condition = "NEW" if state_key == "new" else "USED"

            loc = row.get("location") if isinstance(row.get("location"), dict) else {}
            city_obj = loc.get("city") if isinstance(loc.get("city"), dict) else {}
            city = (city_obj.get("name") or "Казахстан").strip()

            image_url = ""
            photos = row.get("photos") or []
            if photos and isinstance(photos[0], dict):
                link = str(photos[0].get("link") or "")
                if link:
                    image_url = link.replace("{width}x{height}", "600x450")

            item: Dict[str, Any] = {
                "id": f"olx_{oid}",
                "shop": cls.SHOP_NAME,
                "title": title,
                "category": category_name,
                "url": url,
                "image_url": image_url,
                "price": price_kzt,
                "old_price_on_site": 0,
                "city": city,
                "condition": condition,
                "published_at": row.get("created_time") or row.get("last_refresh_time"),
            }
            validated = validate_product_item(item)
            if validated is not None:
                products.append(validated)

        offset = (max(1, page) - 1) * PAGE_SIZE
        total_known = isinstance(total, int) and not isinstance(total, bool) and total >= 0
        complete = (not rows) or (total_known and offset + len(rows) >= total)
        return ScanResult(products, complete=complete)

    def _fetch_page(self, category_name: str, category_url: str, page: int) -> ScanResult:
        cat_id = self.resolve_category_id(category_url)
        offset = (max(1, page) - 1) * PAGE_SIZE
        params = {
            "category_id": cat_id,
            "offset": offset,
            "limit": PAGE_SIZE,
            "filter_enum_state[0]": "used",
            "sort_by": "created_at:desc",
        }
        resp = self._get_session().get(API_URL, params=params, impersonate="chrome124", timeout=20)
        if resp.status_code != 200:
            raise RuntimeError(f"OLX.kz API returned HTTP {resp.status_code}")
        return self.parse_response(resp.json(), category_name, page)
