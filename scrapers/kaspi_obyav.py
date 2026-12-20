"""Скрапер Kaspi Объявления (obyavleniya.kaspi.kz) — вторичный рынок Б/У электроники Казахстана."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from curl_cffi import requests

from scrapers.base import PagedScraper, ScanResult, price_value, validate_product_item

BASE_URL = "https://obyavleniya.kaspi.kz"
MIN_PRICE_KZT = 5000
_PAGE_RE = re.compile(r"[?&]page=(\d+)\b")
_ID_RE = re.compile(r"-(\d+)(?:[/?#]|$)")
_JUNK_TITLE_RE = re.compile(
    r"(?i)\b(скупка|куплю|выкуп|ремонт|замена\s+экрана|на\s+запчасти|разбор|сломан|не\s+работает|аренда|прокат)\b"
)


class KaspiObyavScraper(PagedScraper):
    """Kaspi Объявления — доска Б/У объявлений Казахстана (SSR HTML)."""

    SHOP_NAME = "Kaspi Объявления"
    PAGE_DELAY_SECONDS = 1.2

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
                "Accept-Language": "ru-RU,ru;q=0.9",
            })
        return self._session

    @staticmethod
    def build_page_url(category_url: str, page: int) -> str:
        base = category_url.split("?", 1)[0].rstrip("/") + "/"
        if page <= 1:
            return base
        return f"{base}?page={page}"

    @classmethod
    def parse_page(cls, html: str, category_name: str, page: int) -> ScanResult:
        soup = BeautifulSoup(html or "", "html.parser")
        cards = soup.select('[data-test-id="listing-item"]')

        products: List[Dict[str, Any]] = []
        seen_ids = set()

        for card in cards:
            link_el = card.select_one('a[href*="/a/"]')
            content_el = card.select_one('[data-product-id]')
            href = (link_el.get("href") or "").strip() if link_el else ""
            pid = (content_el.get("data-product-id") or "").strip() if content_el else ""
            if not pid and href:
                m = _ID_RE.search(href)
                if m:
                    pid = m.group(1)
            if not pid or not href or pid in seen_ids:
                continue
            seen_ids.add(pid)

            title_el = card.select_one(".listing-item-horizontal__title")
            title = title_el.get_text(" ", strip=True) if title_el else ""
            if len(title) < 6 or _JUNK_TITLE_RE.search(title):
                continue

            price_el = card.select_one(".listing-item-horizontal__price")
            price = price_value(price_el.get_text(" ", strip=True) if price_el else "")
            if price < MIN_PRICE_KZT:
                continue

            meta_el = card.select_one(".listing-item-horizontal__meta")
            meta_txt = meta_el.get_text(" ", strip=True) if meta_el else ""
            city = meta_txt.split(",", 1)[0].strip() if meta_txt else "Казахстан"
            if not city or len(city) > 40:
                city = "Казахстан"

            image_url = ""
            src_el = card.select_one('source[type="image/jpeg"][srcset]') or card.select_one("source[srcset]")
            if src_el and src_el.get("srcset"):
                image_url = str(src_el.get("srcset")).split(",")[0].strip().split(" ")[0]
            if not image_url:
                img_el = card.select_one("img")
                if img_el:
                    image_url = (img_el.get("src") or img_el.get("data-src") or "").strip()

            item: Dict[str, Any] = {
                "id": f"kaspiobyav_{pid}",
                "shop": cls.SHOP_NAME,
                "title": title,
                "category": category_name,
                "url": urljoin(BASE_URL, href),
                "image_url": image_url,
                "price": price,
                "old_price_on_site": 0,
                "city": city,
                "condition": "USED",
            }
            validated = validate_product_item(item)
            if validated is not None:
                products.append(validated)

        has_next = False
        for a in soup.select('a[href*="page="]'):
            m = _PAGE_RE.search(str(a.get("href") or ""))
            if m and int(m.group(1)) > page:
                has_next = True
                break

        complete = (not cards) or (not has_next)
        return ScanResult(products, complete=complete)

    def _fetch_page(self, category_name: str, category_url: str, page: int) -> ScanResult:
        url = self.build_page_url(category_url, page)
        resp = self._get_session().get(url, impersonate="chrome124", timeout=20)
        if resp.status_code != 200:
            raise RuntimeError(f"Kaspi Объявления returned HTTP {resp.status_code}")
        return self.parse_page(resp.text, category_name, page)
