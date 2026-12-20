"""Скрапер Al-Style (al-style.kz) — 1C-Bitrix SSR + композитные блоки цен."""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from curl_cffi import requests

from scrapers.base import PagedScraper, ScanResult, price_value, validate_product_item

BASE_URL = "https://al-style.kz"
_PRICE_ID_RE = re.compile(r"^composite_price_(\d+)$")
_PAGEN_RE = re.compile(r"[?&]PAGEN_\d+=(\d+)\b")
_ARTICLE_RE = re.compile(r"код:\s*(\S+)", re.I)


class AlStyleScraper(PagedScraper):
    """Al-Style (al-style.kz) — крупный казахстанский каталог электроники, ПК, бытовой техники и инструментов."""

    SHOP_NAME = "Al-Style"
    PAGE_DELAY_SECONDS = 0.8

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
                "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
            })
        return self._session

    @staticmethod
    def build_page_url(category_url: str, page: int) -> str:
        base = category_url.split("?", 1)[0].rstrip("/") + "/"
        if page <= 1:
            return base
        return f"{base}?PAGEN_2={page}"

    @staticmethod
    def parse_dynamic_prices(payload: Any) -> Dict[str, int]:
        """Извлекает розничные цены (price1) из JSON-ответа композитных блоков 1C-Bitrix."""
        prices: Dict[str, int] = {}
        if not isinstance(payload, dict):
            return prices
        blocks = payload.get("dynamicBlocks")
        if not isinstance(blocks, list):
            return prices
        for blk in blocks:
            if not isinstance(blk, dict):
                continue
            m = _PRICE_ID_RE.match(str(blk.get("ID") or ""))
            if not m:
                continue
            pid = m.group(1)
            content = blk.get("CONTENT") or ""
            if not content:
                continue
            bs = BeautifulSoup(content, "html.parser")
            price_el = bs.select_one('[data-property="price1"]') or bs.select_one(".price")
            raw_price = price_el.get_text(" ", strip=True) if price_el else content
            val = price_value(raw_price)
            if val > 0:
                prices[pid] = val
        return prices

    @classmethod
    def parse_page(
        cls,
        html: str,
        prices: Dict[str, int],
        category_name: str,
        page: int,
    ) -> ScanResult:
        soup = BeautifulSoup(html or "", "html.parser")
        price_holders = soup.select('[id^="composite_price_"]')
        products: List[Dict[str, Any]] = []
        seen_ids = set()

        for holder in price_holders:
            m = _PRICE_ID_RE.match(str(holder.get("id") or ""))
            if not m:
                continue
            pid = m.group(1)
            if pid in seen_ids:
                continue
            seen_ids.add(pid)

            card = holder.find_parent("div", class_="wrapper") or holder.parent
            if card is None:
                continue

            link_el = card.select_one("a.link[href]") or card.select_one('a[href^="/catalog/"]')
            if not link_el:
                continue
            title = (link_el.get("title") or link_el.get_text(" ", strip=True) or "").strip()
            href = (link_el.get("href") or "").strip()
            if not title or not href:
                continue

            price = prices.get(pid, 0)
            if price <= 0:
                # Fallback: на случай если цена пришла прямо в HTML
                price = price_value(holder.get_text(" ", strip=True))
            if price <= 0:
                continue

            img_el = card.select_one("a.image img") or card.select_one("img")
            img_src = (img_el.get("src") or img_el.get("data-src") or "").strip() if img_el else ""
            if img_src and "noimage" in img_src.lower():
                img_src = ""
            image_url = urljoin(BASE_URL, img_src) if img_src else ""

            art_el = card.select_one('[data-property="article"]')
            vendor_code = None
            if art_el:
                am = _ARTICLE_RE.search(art_el.get_text(" ", strip=True))
                if am:
                    vendor_code = am.group(1)

            item: Dict[str, Any] = {
                "id": f"alstyle_{pid}",
                "shop": cls.SHOP_NAME,
                "title": title,
                "category": category_name,
                "url": urljoin(BASE_URL, href),
                "image_url": image_url,
                "price": price,
                "old_price_on_site": 0,
                "city": "Алматы",
            }
            if vendor_code:
                item["vendor_code"] = vendor_code

            validated = validate_product_item(item)
            if validated is not None:
                products.append(validated)

        # Конец пагинации подтверждён, если в навигации нет ссылки на страницу > page
        has_next = False
        for a in soup.select('a[href*="PAGEN_"]'):
            hm = _PAGEN_RE.search(str(a.get("href") or ""))
            if hm and int(hm.group(1)) > page:
                has_next = True
                break

        complete = not has_next
        return ScanResult(products, complete=complete)

    def _fetch_page(self, category_name: str, category_url: str, page: int) -> ScanResult:
        url = self.build_page_url(category_url, page)
        session = self._get_session()

        resp = session.get(url, impersonate="chrome124", timeout=20)
        if resp.status_code != 200:
            raise RuntimeError(f"Al-Style returned HTTP {resp.status_code}")

        dyn_sep = "&" if "?" in url else "?"
        dyn_url = f"{url}{dyn_sep}bxrand={int(time.time() * 1000)}"
        dyn_resp = session.get(
            dyn_url,
            headers={
                "BX-ACTION-TYPE": "get_dynamic",
                "BX-CACHE-MODE": "HTMLCACHE",
                "BX-REF": url,
            },
            impersonate="chrome124",
            timeout=20,
        )
        prices: Dict[str, int] = {}
        if dyn_resp.status_code == 200:
            try:
                prices = self.parse_dynamic_prices(dyn_resp.json())
            except Exception:
                prices = {}

        return self.parse_page(resp.text, prices, category_name, page)
