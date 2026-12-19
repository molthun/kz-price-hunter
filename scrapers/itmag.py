"""ITMag (itmag.kz): компьютерная техника и IT-оборудование, Алматы."""
import hashlib
import json
import re
from typing import Any, Dict, List
from urllib.parse import parse_qs, urljoin, urlparse

from html_soup import make_soup
from scrapers.base import ScanResult, parse_price
from scrapers.schema_listing import SchemaListingScraper


class ItmagScraper(SchemaListingScraper):
    SHOP_NAME = "ITMag"
    SHOP_EMOJI = "💾"
    BASE_URL = "https://itmag.kz"
    ID_PREFIX = "itmag"
    ID_PATTERN = r"/p/(\d+)"

    @classmethod
    def parse_page(cls, html: str, category_name: str, page_num: int, page_url: str = "") -> ScanResult:
        soup = make_soup(html)
        cards = soup.select("article.pc[data-ga4-item], article[data-ga4-item]")
        if not cards:
            return super().parse_page(html, category_name, page_num, page_url=page_url)

        products: List[Dict[str, Any]] = []
        seen = set()

        for card in cards:
            raw_json = card.get("data-ga4-item") or ""
            try:
                ga = json.loads(raw_json)
            except Exception:
                continue
            if not isinstance(ga, dict):
                continue

            title = str(ga.get("item_name") or "").strip()
            price = parse_price(str(ga.get("price") or "0"))
            rel_url = str(ga.get("url") or "").strip()
            if not rel_url:
                a_el = card.select_one("a[href*='/p/']")
                rel_url = (a_el.get("href") or "").strip() if a_el else ""
            if not title or price <= 0 or not rel_url:
                continue

            full_url = urljoin(cls.BASE_URL, rel_url)
            match = re.search(cls.ID_PATTERN, full_url)
            if match:
                pid = match.group(1)
            elif ga.get("item_id"):
                pid = str(ga["item_id"]).strip()
            else:
                pid = "u" + hashlib.md5(title.encode("utf-8")).hexdigest()[:12]
            if pid in seen:
                continue
            seen.add(pid)

            img_el = card.select_one("img")
            img_src = ""
            if img_el:
                raw_src = (img_el.get("src") or img_el.get("data-src") or "").strip()
                if raw_src:
                    img_src = urljoin(cls.BASE_URL, raw_src)

            old_el = card.select_one(".pc__old, .price__old-val, .price__old, .price_old, [class*='old-price'], [class*='old_price']")
            old_price = parse_price(old_el.get_text()) if old_el else 0

            item: Dict[str, Any] = {
                "shop": cls.SHOP_NAME,
                "id": f"{cls.ID_PREFIX}_{pid}",
                "title": title,
                "category": category_name,
                "url": full_url,
                "image_url": img_src,
                "price": price,
                "old_price_on_site": old_price if old_price > price else 0,
                "city": cls.CITY,
            }
            brand = str(ga.get("item_brand") or "").strip()
            if brand:
                item["brand"] = brand
            article = str(ga.get("item_article") or "").strip()
            if article:
                item["vendor_code"] = article
            products.append(item)

        has_next = False
        for link in soup.select(f'a[href*="{cls.PAGE_PARAM}="]'):
            values = parse_qs(urlparse(link["href"]).query).get(cls.PAGE_PARAM, [])
            if any(v.isdigit() and int(v) > page_num for v in values):
                has_next = True
                break

        return ScanResult(products, complete=bool(products or cards) and not has_next)
