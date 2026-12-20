"""Скрапер Breezy.kz — проверенная б/у и восстановленная техника Apple/Samsung/ноутбуки с гарантией в РК."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from curl_cffi import requests

from scrapers.base import PagedScraper, ScanResult, price_value, validate_product_item

BASE_URL = "https://breezy.kz"
PAGE_SIZE = 24
_MONTHS_RE = re.compile(r"(\d{1,2})\s*мес", re.I)


class BreezyScraper(PagedScraper):
    """Breezy.kz — официальный магазин проверенной б/у и восстановленной техники с гарантией."""

    SHOP_NAME = "Breezy.kz"
    PAGE_DELAY_SECONDS = 1.0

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
        base = category_url.split("?", 1)[0].rstrip("/")
        if page <= 1:
            return f"{base}/"
        return f"{base}/page={page}/"

    @classmethod
    def parse_page(cls, html: str, category_name: str, page: int) -> ScanResult:
        soup = BeautifulSoup(html or "", "html.parser")
        cards = soup.select("div.product_wrap")

        products: List[Dict[str, Any]] = []
        seen_urls = set()

        for card in cards:
            link_el = card.select_one("a.product_link[href]") or card.select_one("a[href]")
            href = (link_el.get("href") or "").strip() if link_el else ""
            if not href or href in seen_urls:
                continue
            seen_urls.add(href)

            title_el = card.select_one(".product_name")
            title = title_el.get_text(" ", strip=True) if title_el else ""
            if not title:
                img_alt = card.select_one("img.product_img")
                title = (img_alt.get("alt") or "").strip() if img_alt else ""
            if not title:
                continue

            price_el = card.select_one(".price_block_val")
            price = price_value(price_el.get_text(" ", strip=True) if price_el else "")
            if price <= 0:
                continue

            old_el = card.select_one(".price_block_old")
            old_price = price_value(old_el.get_text(" ", strip=True) if old_el else "")

            # Рассрочка из карточки Breezy (.price_block_part + .price_block_count)
            part_el = card.select_one(".price_block_part")
            count_el = card.select_one(".price_block_count")
            monthly_payment = price_value(part_el.get_text(" ", strip=True) if part_el else "")
            inst_months = None
            if count_el:
                mm = _MONTHS_RE.search(count_el.get_text(" ", strip=True))
                if mm:
                    m_val = int(mm.group(1))
                    if m_val > 0:
                        inst_months = m_val
            inst_available = bool(inst_months and inst_months > 0)

            img_el = card.select_one("img.product_img") or card.select_one("img")
            img_src = (img_el.get("src") or img_el.get("data-src") or "").strip() if img_el else ""
            image_url = urljoin(BASE_URL, img_src) if img_src else ""

            slug = href.strip("/").split("/")[-1] or hashlib.md5(href.encode("utf-8")).hexdigest()[:12]
            item: Dict[str, Any] = {
                "id": f"breezy_{slug}",
                "shop": cls.SHOP_NAME,
                "title": title,
                "category": category_name,
                "url": urljoin(BASE_URL, href),
                "image_url": image_url,
                "price": price,
                "old_price_on_site": old_price if old_price > price else 0,
                "city": "Казахстан",
                "condition": "REFURBISHED",
                "installment_available": inst_available,
                "installment_months": inst_months,
                "credit_available": inst_available,
                "monthly_installment": monthly_payment if monthly_payment > 0 else None,
            }
            validated = validate_product_item(item)
            if validated is not None:
                products.append(validated)

        complete = len(cards) < PAGE_SIZE
        return ScanResult(products, complete=complete)

    def _fetch_page(self, category_name: str, category_url: str, page: int) -> ScanResult:
        url = self.build_page_url(category_url, page)
        resp = self._get_session().get(url, impersonate="chrome124", timeout=20)
        if resp.status_code != 200:
            raise RuntimeError(f"Breezy.kz returned HTTP {resp.status_code}")
        return self.parse_page(resp.text, category_name, page)
