"""
Offer and Price History Repository for KZ Price Hunter 2.0.
"""

from __future__ import annotations

from content_retention import source_free

import json
from typing import List, Optional

from domain.models import Condition, Offer, OfferPriceHistory, utc_now_iso
from domain.price_rules import valid_old_price
from repositories.base import BaseRepository


def _valid_old_price(old_price: Optional[float], price: Optional[float]) -> Optional[float]:
    """Сохраняет old_price только как настоящую скидку (общее правило domain.price_rules)."""
    return valid_old_price(old_price, price)


class OfferRepository(BaseRepository):
    """
    CRUD and query operations for merchant offers and time-series prices.
    """

    def save_or_update(self, offer: Offer) -> Offer:
        sql = """
        INSERT INTO offers (
            id, product_id, seller_id, channel_id, external_sku,
            url, image_url, price, old_price, currency, condition,
            availability, city, payment_methods_json,
            installment_available, installment_months, credit_available,
            delivery_type, pickup_available, warranty, published_at, observed_at,
            expires_at, is_active, raw_payload_json, created_at, updated_at
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        )
        ON CONFLICT(id) DO UPDATE SET
            product_id=excluded.product_id,
            seller_id=excluded.seller_id,
            channel_id=excluded.channel_id,
            external_sku=excluded.external_sku,
            url=excluded.url,
            image_url=COALESCE(excluded.image_url, offers.image_url),
            price=excluded.price,
            old_price=excluded.old_price,
            currency=excluded.currency,
            condition=excluded.condition,
            availability=excluded.availability,
            city=excluded.city,
            payment_methods_json=excluded.payment_methods_json,
            installment_available=excluded.installment_available,
            installment_months=COALESCE(excluded.installment_months, offers.installment_months),
            credit_available=excluded.credit_available,
            delivery_type=COALESCE(excluded.delivery_type, offers.delivery_type),
            pickup_available=excluded.pickup_available,
            warranty=COALESCE(excluded.warranty, offers.warranty),
            published_at=COALESCE(excluded.published_at, offers.published_at),
            observed_at=excluded.observed_at,
            expires_at=excluded.expires_at,
            is_active=excluded.is_active,
            raw_payload_json=excluded.raw_payload_json,
            updated_at=excluded.updated_at
        """
        now = utc_now_iso()
        valid_old = _valid_old_price(offer.old_price, offer.price)
        offer.old_price = valid_old
        params = (
            offer.id,
            offer.product_id,
            offer.seller_id,
            offer.channel_id,
            offer.external_sku,
            offer.url,
            offer.image_url,
            offer.price,
            valid_old,
            offer.currency,
            offer.condition,
            offer.availability,
            offer.city,
            json.dumps(offer.payment_methods, ensure_ascii=False),
            1 if offer.installment_available else 0,
            offer.installment_months,
            1 if offer.credit_available else 0,
            offer.delivery_type,
            1 if offer.pickup_available else 0,
            offer.warranty,
            offer.published_at,
            offer.observed_at or now,
            offer.expires_at,
            1 if offer.is_active else 0,
            json.dumps(source_free(offer.raw_payload), ensure_ascii=False),
            offer.created_at or now,
            now,
        )
        self.execute(sql, params)
        # TG-16 / TG-19: синхронизируем принадлежность исторических наблюдений при смене product_id
        # (только если таблица offer_price_history уже содержит колонку product_id).
        if self._history_has_product_id():
            self.execute(
                """
                UPDATE offer_price_history
                SET product_id = ?
                WHERE offer_id = ? AND COALESCE(product_id, '') != ?
                """,
                (offer.product_id, offer.id, offer.product_id),
            )
        offer.updated_at = now
        return offer

    def _history_has_product_id(self) -> bool:
        """TG-19: проверяет наличие колонки product_id в offer_price_history (совместимость с базовой и мигрированной схемами)."""
        cached = getattr(self, "_hist_has_pid", None)
        if cached is not None:
            return cached
        rows = self.fetchall("PRAGMA table_info(offer_price_history)")
        cols = {(r["name"] if isinstance(r, dict) else r[1]) for r in rows}
        self._hist_has_pid = "product_id" in cols
        return self._hist_has_pid

    def rebind_offer_product(self, offer_id: str, new_product_id: str) -> int:
        """TG-16 / TG-19: атомарно перепривязывает предложение и все его исторические наблюдения к new_product_id,
        сохраняя offer.id, external_sku и все реальные наблюдения цены."""
        self.execute(
            "UPDATE offers SET product_id = ?, updated_at = ? WHERE id = ?",
            (new_product_id, utc_now_iso(), offer_id),
        )
        if not self._history_has_product_id():
            return 0
        cur = self.execute(
            """
            UPDATE offer_price_history
            SET product_id = ?
            WHERE offer_id = ? AND COALESCE(product_id, '') != ?
            """,
            (new_product_id, offer_id, new_product_id),
        )
        return int(cur.rowcount or 0)

    def sync_history_product_ids(self) -> int:
        """TG-16 / TG-19: идемпотентная синхронизация offer_price_history.product_id с offers.product_id.
        Не модифицирует уже синхронизированные записи (возвращает 0 при повторном запуске)."""
        if not self._history_has_product_id():
            return 0
        cur = self.execute(
            """
            UPDATE offer_price_history
            SET product_id = (SELECT o.product_id FROM offers o WHERE o.id = offer_price_history.offer_id)
            WHERE EXISTS (
                SELECT 1 FROM offers o
                WHERE o.id = offer_price_history.offer_id
                  AND COALESCE(offer_price_history.product_id, '') != o.product_id
            )
            """
        )
        return int(cur.rowcount or 0)

    def add_price_observation(
        self,
        offer_id: str,
        price: float,
        old_price: Optional[float] = None,
        observed_at: Optional[str] = None,
    ) -> OfferPriceHistory:
        obs_time = observed_at or utc_now_iso()
        valid_old = _valid_old_price(old_price, price)
        # Измерения линии берутся из предложения в момент наблюдения (V02)
        sql = """
        INSERT OR REPLACE INTO offer_price_history
            (offer_id, price, old_price, observed_at, product_id, seller_id, channel_id, condition, city)
        SELECT ?, ?, ?, ?, o.product_id, o.seller_id, o.channel_id, o.condition, o.city
        FROM (SELECT 1) LEFT JOIN offers o ON o.id = ?
        """
        self.execute(sql, (offer_id, price, valid_old, obs_time, offer_id))
        return OfferPriceHistory(
            offer_id=offer_id,
            price=price,
            old_price=valid_old,
            observed_at=obs_time,
        )

    def get_by_id(self, offer_id: str) -> Optional[Offer]:
        row = self.fetchone("SELECT * FROM offers WHERE id = ?", (offer_id,))
        return Offer.from_row(row) if row else None

    def deactivate_offer(self, offer_id: str) -> bool:
        """Deactivates an offer (sets is_active = 0)."""
        cur = self.execute(
            "UPDATE offers SET is_active = 0, updated_at = ? WHERE id = ?",
            (utc_now_iso(), offer_id),
        )
        return cur.rowcount > 0

    def get_by_channel_sku(self, channel_id: str, external_sku: str) -> Optional[Offer]:
        row = self.fetchone(
            "SELECT * FROM offers WHERE channel_id = ? AND external_sku = ?",
            (channel_id, external_sku),
        )
        return Offer.from_row(row) if row else None

    def find_social_line(
        self,
        channel_id: str,
        product_id: str,
        city: str,
        condition: str,
        external_sku: Optional[str] = None,
    ) -> Optional[Offer]:
        """Предложение соцсети того же канала, товара, города и состояния (и варианта, если задан external_sku)."""
        if external_sku:
            return self.get_by_channel_sku(channel_id, external_sku)
        row = self.fetchone(
            """SELECT * FROM offers
               WHERE channel_id = ? AND product_id = ? AND city = ? AND condition = ? AND external_sku LIKE 'SOC-%'
               ORDER BY is_active DESC, updated_at DESC, id LIMIT 1""",
            (channel_id, product_id, city, condition),
        )
        return Offer.from_row(row) if row else None

    def get_active_offers_for_product(
        self,
        product_id: str,
        city: Optional[str] = None,
        condition: Optional[str] = None,
    ) -> List[Offer]:
        sql = "SELECT * FROM offers WHERE product_id = ? AND is_active = 1"
        params: list = [product_id]
        if city and city != "Казахстан":
            sql += " AND (city = ? OR city = 'Казахстан')"
            params.append(city)
        if condition:
            c_norm = condition.strip().lower()
            if c_norm not in {"all", "any", "*"}:
                c_upper = condition.strip().upper()
                if c_norm in {"б/у", "бу", "used"}:
                    c_upper = "USED"
                elif c_norm in {"новое", "новый", "new"}:
                    c_upper = "NEW"
                elif c_norm in {"уценка", "витрина", "openbox", "open_box"}:
                    c_upper = "OPEN_BOX"
                elif c_norm in {"восстановленный", "refurb", "refurbished"}:
                    c_upper = "REFURBISHED"
                sql += " AND condition = ?"
                params.append(c_upper)
        sql += " ORDER BY price ASC"
        rows = self.fetchall(sql, params)
        return [Offer.from_row(r) for r in rows]


    def get_price_history(self, offer_id: str, limit: int = 100) -> List[OfferPriceHistory]:
        sql = """
        SELECT * FROM (
            SELECT * FROM offer_price_history
            WHERE offer_id = ?
            ORDER BY observed_at DESC
            LIMIT ?
        ) ORDER BY observed_at ASC
        """
        rows = self.fetchall(sql, (offer_id, limit))
        return [OfferPriceHistory.from_row(r) for r in rows]

    def count_offers(self, active_only: bool = True) -> int:
        sql = "SELECT COUNT(*) FROM offers"
        if active_only:
            sql += " WHERE is_active = 1"
        row = self.fetchone(sql)
        return row["COUNT(*)"] if row else 0

    def get_active_offers_with_details_for_seller(
        self,
        seller_id: str,
        city: Optional[str] = None,
        condition: Optional[str] = None,
        category: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[dict]:
        """
        Retrieves active offers for a seller joined with canonical product & channel info.
        """
        sql = """
        SELECT
            o.*,
            cp.title AS product_title,
            cp.category AS product_category,
            cp.brand AS product_brand,
            cp.image_url AS product_image_url,
            c.name AS channel_name,
            c.channel_type AS channel_type,
            c.base_url AS channel_base_url,
            c.is_active AS channel_is_active
        FROM offers o
        LEFT JOIN canonical_products cp ON o.product_id = cp.id
        LEFT JOIN channels c ON o.channel_id = c.id
        WHERE o.seller_id = ? AND o.is_active = 1
        """
        params: list = [seller_id]
        if city and city != "Казахстан":
            sql += " AND (o.city = ? OR o.city = 'Казахстан')"
            params.append(city)
        if condition:
            c_norm = condition.strip().lower()
            if c_norm not in {"all", "any", "*"}:
                c_upper = condition.strip().upper()
                if c_norm in {"б/у", "бу", "used"}:
                    c_upper = "USED"
                elif c_norm in {"новое", "новый", "new"}:
                    c_upper = "NEW"
                elif c_norm in {"уценка", "витрина", "openbox", "open_box"}:
                    c_upper = "OPEN_BOX"
                elif c_norm in {"восстановленный", "refurb", "refurbished"}:
                    c_upper = "REFURBISHED"
                sql += " AND o.condition = ?"
                params.append(c_upper)
        if category:
            sql += " AND cp.category = ?"
            params.append(category)

        sql += " ORDER BY o.price ASC LIMIT ? OFFSET ?"
        params.extend([max(1, min(limit, 200)), max(0, offset)])
        rows = self.fetchall(sql, params)
        return [dict(r) for r in rows]

    def count_active_offers_for_seller(
        self,
        seller_id: str,
        city: Optional[str] = None,
        condition: Optional[str] = None,
        category: Optional[str] = None,
    ) -> int:
        sql = """
        SELECT COUNT(*) as count
        FROM offers o
        LEFT JOIN canonical_products cp ON o.product_id = cp.id
        WHERE o.seller_id = ? AND o.is_active = 1
        """
        params: list = [seller_id]
        if city and city != "Казахстан":
            sql += " AND (o.city = ? OR o.city = 'Казахстан')"
            params.append(city)
        if condition:
            c_norm = condition.strip().lower()
            if c_norm not in {"all", "any", "*"}:
                c_upper = condition.strip().upper()
                if c_norm in {"б/у", "бу", "used"}:
                    c_upper = "USED"
                elif c_norm in {"новое", "новый", "new"}:
                    c_upper = "NEW"
                elif c_norm in {"уценка", "витрина", "openbox", "open_box"}:
                    c_upper = "OPEN_BOX"
                elif c_norm in {"восстановленный", "refurb", "refurbished"}:
                    c_upper = "REFURBISHED"
                sql += " AND o.condition = ?"
                params.append(c_upper)
        if category:
            sql += " AND cp.category = ?"
            params.append(category)
        row = self.fetchone(sql, params)
        return row["count"] if row else 0

    def get_seller_aggregates(self, seller_id: str) -> dict:
        """
        Calculates conditions breakdown, available cities, and categories for a seller.
        """
        cond_sql = """
        SELECT condition, COUNT(*) as count
        FROM offers
        WHERE seller_id = ? AND is_active = 1
        GROUP BY condition
        """
        cond_rows = self.fetchall(cond_sql, (seller_id,))
        conditions_breakdown = {r["condition"]: r["count"] for r in cond_rows if r["condition"]}

        city_sql = """
        SELECT DISTINCT city
        FROM offers
        WHERE seller_id = ? AND is_active = 1 AND city IS NOT NULL AND city != ''
        ORDER BY city ASC
        """
        city_rows = self.fetchall(city_sql, (seller_id,))
        cities = [r["city"] for r in city_rows]

        cat_sql = """
        SELECT DISTINCT cp.category
        FROM offers o
        JOIN canonical_products cp ON o.product_id = cp.id
        WHERE o.seller_id = ? AND o.is_active = 1 AND cp.category IS NOT NULL AND cp.category != ''
        ORDER BY cp.category ASC
        """
        cat_rows = self.fetchall(cat_sql, (seller_id,))
        categories = [r["category"] for r in cat_rows]

        return {
            "conditions_breakdown": conditions_breakdown,
            "cities": cities,
            "categories": categories,
        }
