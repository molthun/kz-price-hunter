"""Pulser (pulser.kz): компьютеры, ноутбуки, комплектующие и периферия, Алматы / Казахстан.

Чистый SSR-каталог (Yii2 / Dvizh):
- Карточка: `div.maincard[data-key]`
- Название и ссылка: `.card-title a[href]`
- Краткие характеристики: `p.card-text`
- Цена: `span.dvizh-shop-price` или `p.price`
- Пагинация: `/category/<slug>/page-{n}-12`
"""
import re
from typing import Any, Dict, List
from urllib.parse import urljoin

from html_soup import make_soup
from scrapers import http as requests
from scrapers.base import PagedScraper, ScanResult, parse_price


class PulserScraper(PagedScraper):
    SHOP_NAME = "Pulser"
    SHOP_EMOJI = "🖥️"
    BASE_URL = "https://pulser.kz"
    CITY = "Алматы"
    PAGE_DELAY_SECONDS = 0.5

    def __init__(self):
        self._session = None

    def _get_session(self) -> requests.Session:
        if self._session is None:
            self._session = requests.Session(impersonate="chrome124")
            self._session.headers.update({"Accept-Language": "ru-RU,ru;q=0.9"})
        return self._session

    @classmethod
    def page_url(cls, category_url: str, page_num: int) -> str:
        base = category_url.rstrip("/")
        if page_num <= 1:
            return base
        return f"{base}/page-{page_num}-12"

    def _fetch_page(self, category_name: str, category_url: str, page_num: int) -> ScanResult:
        url = self.page_url(category_url, page_num)
        r = self._get_session().get(url, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        return self.parse_page(r.text, category_name, page_num)

    @classmethod
    def parse_page(cls, html: str, category_name: str, page_num: int) -> ScanResult:
        soup = make_soup(html)
        cards = soup.select("div.maincard[data-key]")
        products: List[Dict[str, Any]] = []
        seen = set()

        for card in cards:
            pid = (card.get("data-key") or "").strip()
            if not pid or pid in seen:
                continue

            title_el = card.select_one(".card-title a[href]") or card.select_one("a[href*='/product/']")
            if not title_el:
                continue
            title = " ".join(title_el.get_text(" ", strip=True).split())
            rel_url = (title_el.get("href") or "").strip()
            if not title or not rel_url:
                continue

            price_el = card.select_one("span.dvizh-shop-price") or card.select_one("p.price")
            price = parse_price(price_el.get_text(" ", strip=True)) if price_el else 0
            if price <= 0:
                continue

            old_el = card.select_one(".old-price, .price-old, del, s")
            old_price = parse_price(old_el.get_text(" ", strip=True)) if old_el else 0

            desc_el = card.select_one("p.card-text")
            desc = " ".join(desc_el.get_text(" ", strip=True).split()) if desc_el else ""

            img_el = card.select_one("img[src]")
            img_url = ""
            if img_el:
                raw_src = (img_el.get("src") or "").strip()
                if raw_src:
                    img_url = urljoin(cls.BASE_URL, raw_src)

            seen.add(pid)
            products.append({
                "shop": cls.SHOP_NAME,
                "id": f"pulser_{pid}",
                "title": title,
                "category": category_name,
                "url": urljoin(cls.BASE_URL, rel_url),
                "image_url": img_url,
                "description": desc,
                "price": price,
                "old_price_on_site": old_price if old_price > price else 0,
                "city": cls.CITY,
            })

        next_pattern = re.compile(rf"/page-{page_num + 1}-\d+")
        has_next = any(
            next_pattern.search(a.get("href") or "")
            for a in soup.select(".pagination a[href], a[href*='/page-']")
        )
        return ScanResult(products, complete=bool(products or cards) and not has_next)
