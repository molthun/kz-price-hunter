"""Kaspi Магазин: каталог берется из того же JSON, что использует сам сайт.

Раньше страницы открывались через playwright и отдавали около 70 товаров на весь магазин.
Эндпоинт `/yml/product-view/pl/results` листается как угодно глубоко (12 товаров на страницу)
и отдает цену, ссылку, фото и остаток.
"""
import asyncio
import urllib.parse
from typing import Any, Dict, Iterable, List, Optional, Tuple

from scrapers import http as requests
from scrapers.base import CityControl, ScanResult, PagedScraper, merge_city_results, price_value

class KaspiScraper(PagedScraper):
    SHOP_NAME = "Kaspi Магазин"
    SHOP_EMOJI = "🔴"
    PAGE_DELAY_SECONDS = 0.4

    API_URL = "https://kaspi.kz/yml/product-view/pl/results"
    CITY_CODE = "710000000"  # Астана
    DEFAULT_CITIES: Tuple[str, ...] = ("Астана", "Алматы")

    @staticmethod
    def _resolve_city(city_or_code: str) -> Tuple[str, str]:
        from config import CITIES_KZ
        val = str(city_or_code).strip()
        for c in CITIES_KZ.values():
            if val in (c["kaspi_code"], c["name"], c["id"]):
                return str(c["kaspi_code"]), str(c["name"])
        return val if val.isdigit() else "710000000", "Астана"

    def __init__(self, city_code: Optional[str] = None, cities: Optional[Iterable[str]] = None):
        if cities is not None:
            self.cities: Tuple[str, ...] = tuple(cities)
            code, name = self._resolve_city(self.cities[0] if self.cities else "Астана")
        elif city_code is not None:
            code, name = self._resolve_city(city_code)
            self.cities = (name,)
        else:
            # Фоновый обход каталога (SHOP_REGISTRY): Астана + Алматы (docs/REGIONAL_PRICING.md, R1-02)
            self.cities = self.DEFAULT_CITIES
            code, name = self._resolve_city(self.cities[0])
        self.CITY_CODE = code
        self.city_name = name
        self.base_url = "https://kaspi.kz"
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "ru-RU,ru;q=0.9",
            "X-KS-City": self.CITY_CODE,
        }

    @staticmethod
    def _category_code(category_url: str) -> str:
        """Код категории для запроса: /shop/c/smart%20watches/ -> smart watches."""
        path = urllib.parse.urlparse(category_url).path if category_url.startswith("http") else category_url
        slug = path.rstrip("/").split("/c/")[-1]
        return urllib.parse.unquote(slug)

    @staticmethod
    def _cards(payload: Any) -> List[Dict[str, Any]]:
        """Kaspi отдает карточки либо списком в `data`, либо внутри `data.cards`."""
        data = payload.get("data") if isinstance(payload, dict) else payload
        if isinstance(data, list):
            return [c for c in data if isinstance(c, dict) and c.get("id")]
        if isinstance(data, dict):
            return [c for c in (data.get("cards") or []) if isinstance(c, dict) and c.get("id")]
        return []

    def _fetch_page(self, category_name: str, category_url: str, page_num: int) -> List[Dict[str, Any]]:
        code = self._category_code(category_url)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(category_url).query).get("text", [""])[0]
        params = {
            "page": page_num - 1,  # у Kaspi нумерация страниц с нуля
            "q": "" if query else f":category:{code}",
            "text": query,
            "sort": "relevance",
            "qs": "",
            "ui": "d",
            "i": "-1",
            "c": self.CITY_CODE,
        }
        headers = dict(self.headers, Referer=category_url)
        r = requests.get(self.API_URL, params=params, headers=headers, impersonate="chrome124", timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        payload = r.json()
        data = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(data, list) and not (isinstance(data, dict) and isinstance(data.get("cards"), list)):
            raise ValueError("Неожиданная структура каталога Kaspi")
        cards = self._cards(payload)

        products: List[Dict[str, Any]] = []
        for card in cards:
            title = (card.get("title") or "").strip()
            price = price_value(card.get("unitSalePrice") or card.get("unitPrice"))
            if not title or price <= 0:
                continue

            # Товары не в наличии в выбранном городе цены не показывают
            if card.get("stock") is not None and int(card.get("stock") or 0) <= 0:
                continue

            base_price = price_value(card.get("unitPrice"))
            link = card.get("shopLink") or ""
            if link:
                if link.startswith("/p/"):
                    link = f"{self.base_url}/shop{link}"
                elif link.startswith("/shop/"):
                    link = f"{self.base_url}{link}"
                elif link.startswith("/"):
                    link = f"{self.base_url}/shop{link}"
                elif "kaspi.kz/p/" in link and "kaspi.kz/shop/p/" not in link:
                    link = link.replace("kaspi.kz/p/", "kaspi.kz/shop/p/")
                elif not link.startswith("http"):
                    link = f"{self.base_url}/shop/{link.lstrip('/')}"

            images = card.get("previewImages") or []
            image_url = ""
            if images and isinstance(images[0], dict):
                image_url = images[0].get("medium") or images[0].get("large") or images[0].get("small") or ""

            categories = card.get("categoryRu") or card.get("category") or []
            category = categories[-1] if categories else category_name

            # Рассрочка, кредит, бонусы и доставка из того же ответа каталога (0 лишних запросов)
            inst_available = False
            inst_months = None
            monthly_info = card.get("monthlyInstallment")
            if isinstance(monthly_info, dict):
                if monthly_info.get("installment"):
                    inst_available = True
                    try:
                        m_id = int(monthly_info.get("id") or 0)
                        if m_id > 0:
                            inst_months = m_id
                    except (TypeError, ValueError):
                        pass

            bonus_amount = None
            promos = card.get("promo") or []
            if isinstance(promos, list):
                for pr in promos:
                    if not isinstance(pr, dict):
                        continue
                    ptype = str(pr.get("type") or "").upper()
                    if ptype == "LOAN":
                        dur = pr.get("displayDuration")
                        code = str(pr.get("code") or "")
                        try:
                            dur_int = int(dur) if dur is not None else 0
                        except (TypeError, ValueError):
                            dur_int = 0
                        if dur_int > 0 and (code.startswith("00") or inst_available):
                            inst_available = True
                            if inst_months is None or dur_int > inst_months:
                                inst_months = dur_int
                    elif ptype == "BONUS":
                        b_cur = price_value(pr.get("bonusInCurrency"))
                        if b_cur > 0 and (bonus_amount is None or b_cur > bonus_amount):
                            bonus_amount = round(b_cur)

            if bonus_amount is None:
                pmb = price_value(card.get("priceMinusBonus"))
                if 0 < pmb < price:
                    diff = round(price - pmb)
                    if diff > 0:
                        bonus_amount = diff

            bonus_pct = None
            if bonus_amount and price > 0:
                pct = round((bonus_amount * 100.0) / price)
                bonus_pct = max(1, pct)

            monthly_payment = price_value(card.get("creditMonthlyPrice"))
            credit_available = bool(card.get("loanAvailable"))
            raw_delivery = str(card.get("deliveryDuration") or "").strip().lower()
            delivery_type = raw_delivery or None

            products.append({
                "shop": self.SHOP_NAME,
                "id": f"kaspi_{card['id']}",
                "title": title,
                "category": category or category_name,
                "url": link or f"{self.base_url}/shop/search/?text={urllib.parse.quote(title)}",
                "image_url": image_url,
                "price": price,
                "old_price_on_site": base_price if base_price > price else 0,
                "city": self.city_name,
                "installment_available": inst_available,
                "installment_months": inst_months,
                "credit_available": credit_available,
                "monthly_installment": monthly_payment if monthly_payment > 0 else None,
                "bonus_amount": bonus_amount,
                "bonus_pct": bonus_pct,
                "delivery_type": delivery_type,
            })
        return ScanResult(products, complete=not cards)

    def _scrape_sync(self, category_name: str, category_url: str, max_pages: Optional[int] = None) -> ScanResult:
        """Обходит категорию по городам из self.cities; complete=True только если все города завершились полностью."""
        cities = self.cities or (self.city_name,)
        if len(cities) == 1:
            return super()._scrape_sync(category_name, category_url, max_pages=max_pages)

        results: List[Tuple[str, Any]] = []
        orig_code, orig_name = self.CITY_CODE, self.city_name
        try:
            primary = self._resolve_city(cities[0])[1]
            for idx, city in enumerate(cities):
                code, name = self._resolve_city(city)
                if idx:
                    ok, reason = CityControl.check(self.SHOP_NAME, primary, name, self._city_control_snapshot)
                    if not ok:
                        results.append((name, CityControl.skipped(reason)))
                        continue
                self.CITY_CODE = code
                self.city_name = name
                self.headers["X-KS-City"] = code
                res = super()._scrape_sync(category_name, category_url, max_pages=max_pages)
                results.append((name, res))
        finally:
            self.CITY_CODE = orig_code
            self.city_name = orig_name
            self.headers["X-KS-City"] = orig_code
        return merge_city_results(results)

    # Город в ответе Kaspi не возвращается (только параметр c + X-KS-City). Контрольная категория:
    # живьём 19.11.2026 цены части смартфонов в Астане и Алматы различались.
    CITY_CONTROL_URL = "https://kaspi.kz/shop/c/smartphones/"
    CITY_CONTROL_PAGES = 3

    def _city_control_snapshot(self, city: str) -> Dict[str, Any]:
        probe = KaspiScraper(cities=(city,))
        out: Dict[str, Any] = {}
        for page in range(1, self.CITY_CONTROL_PAGES + 1):
            for item in probe._fetch_page("контроль города", self.CITY_CONTROL_URL, page):
                out[item["id"]] = item["price"]
        return out

    async def search(self, query: str, max_items: int = 15):
        if not query.strip() or max_items <= 0:
            return []
        url = f"{self.base_url}/shop/search/?text={urllib.parse.quote(query)}"
        items, seen = [], set()
        for page in range(1, (max_items + 11) // 12 + 1):
            batch = await asyncio.to_thread(self._fetch_page, "Поиск", url, page)
            fresh = [p for p in batch if p["id"] not in seen]
            if not fresh:
                break
            items.extend(fresh)
            seen.update(p["id"] for p in fresh)
            if len(items) >= max_items or getattr(batch, "complete", False):
                break
            await asyncio.sleep(self.PAGE_DELAY_SECONDS)
        return items[:max_items]

    async def search_live(self, query: str, city: Optional[str] = None, max_items: int = 15):
        """Unified live-search contract alias for search_engine."""
        if city:
            code, _ = self._resolve_city(city)
            if code != self.CITY_CODE:
                return await KaspiScraper(city_code=code).search(query, max_items=max_items)
        return await self.search(query, max_items=max_items)
