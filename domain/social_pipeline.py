"""
Social Offer Pipeline (KZ Price Hunter 2.0).

Превращает сырые наблюдения из соцсетей и мессенджеров (ContentObservation)
в опубликованные предложения (Offer) и канонические товары (CanonicalProduct).

Связывает:
  ContentObservation (Telegram / Instagram)
         ↓
  VisionExtractionEngine (мультимодальное чтение постеров/ценников)
         +
  SocialContentExtractor (текстовый детерминированный разбор)
         ↓
  ExtractedOfferCandidate (валидированные кандидаты)
         ↓
  CanonicalProduct resolution (extract_canonical_key -> ProductRepository)
         ↓
  Seller & Channel resolution (SellerRepository + ChannelRepository)
         ↓
  Offer persistence (OfferRepository -> offers table -> SearchCore index)
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import re
import sqlite3
import uuid
from typing import Any, Dict, List, Optional, Tuple

from domain.models import (
    Availability,
    CanonicalProduct,
    Channel,
    ChannelType,
    Condition,
    Offer,
    Seller,
    utc_now_iso,
)
from domain.freshness_v2 import _parse_iso_utc
from domain.purchasability import offer_expired
from domain.social_media import MediaReport
from domain.social_content import (
    ContentObservation,
    ContentType,
    ExtractedOfferCandidate,
    SocialContentExtractor,
    merge_offer_candidates,
)
from domain.vision_extraction import (
    MIN_VISION_PUBLISH_CONFIDENCE,
    VisionCandidate,
    VisionExtractionEngine,
)
from model_matching import _family_key, extract_canonical_key, sim_variant
import product_key
from repositories.channel_repo import ChannelRepository
from repositories.offer_repo import OfferRepository
from repositories.product_repo import ProductRepository
from repositories.seller_repo import SellerRepository

logger = logging.getLogger("kz_price_hunter.social_pipeline")

# Категорию товара соцсети определяет нормализация; подпись поста её не доказывает (FA69-07)
SOCIAL_DEFAULT_CATEGORY = "Без категории"
MAX_SOCIAL_TITLE = 200
_EPOCH = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)


class SocialOfferPipeline:
    """Конвейер сквозной обработки наблюдений из соцсетей в предложения каталога."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.products = ProductRepository(conn)
        self.sellers = SellerRepository(conn)
        self.channels = ChannelRepository(conn)
        self.offers = OfferRepository(conn)

    def _ensure_seller_and_channel(
        self,
        observation: ContentObservation,
    ) -> Tuple[str, str]:
        """Гарантирует существование активного продавца и канала для наблюдения."""
        seller_id = observation.seller_id
        channel_id = observation.channel_id
        meta = observation.raw_metadata or {}

        # Канал источника принадлежит одному продавцу: чужой seller_id не должен писать в него (FA69R-07)
        channel = self.channels.get_by_id(channel_id) if channel_id else None
        if channel:
            if seller_id and channel.seller_id != seller_id:
                raise ValueError("social_channel_seller_mismatch")
            seller_id = channel.seller_id

        # 1. Продавец: если seller_id передан, но отсутствует в БД — создаём его с этим ID
        seller = self.sellers.get_by_id(seller_id) if seller_id else None
        if not seller:
            handle = str(meta.get("handle") or seller_id or "social_seller").strip().lstrip("@")
            # Совпадение handle на разных платформах не доказывает одного владельца: общего продавца задаёт
            # только подтверждённая связь — seller_id источника (FA69-05)
            platform = str(meta.get("platform") or "telegram").lower()
            slug = f"social_{platform}_{handle}".lower()
            name = str(meta.get("seller_name") or meta.get("title") or f"@{handle}")
            if seller_id:
                seller = Seller(
                    id=seller_id,
                    slug=slug,
                    name=name,
                    is_active=True,
                )
                self.sellers.save_or_update(seller)
            else:
                seller = self.sellers.get_or_create(slug=slug, name=name)
                seller_id = seller.id

        # 2. Канал: если channel_id передан, но отсутствует — создаём его с этим ID
        if not channel:
            platform = str(meta.get("platform") or "telegram").lower()
            ch_type = ChannelType.INSTAGRAM if "instagram" in platform else ChannelType.TELEGRAM
            handle = str(meta.get("handle") or channel_id or "channel").strip().lstrip("@")
            base_url = f"https://t.me/{handle}" if ch_type == ChannelType.TELEGRAM else f"https://instagram.com/{handle}"
            if channel_id:
                channel = Channel(
                    id=channel_id,
                    seller_id=seller_id,
                    channel_type=ch_type,
                    name=f"{platform.title()}: @{handle}",
                    base_url=base_url,
                    is_active=True,
                )
                self.channels.save_or_update(channel)
            else:
                # Подтверждённая общность бизнеса объединяет продавца, но не его разные аккаунты
                channel = self.channels.get_or_create(
                    seller_id=seller_id,
                    channel_type=ch_type,
                    name=f"{platform.title()}: @{handle}",
                    external_store_id=handle.lower(),
                    base_url=base_url,
                )
                channel_id = channel.id

        return seller_id, channel_id

    PROMO_NOISE_RE = re.compile(
        r"\b(?:скидк[аи]|акци[яи]|распродаж[аи]|sale|срочн(?:о|ая)|супер|шок|внимание|горячее|предложение)\b",
        re.IGNORECASE,
    )
    _DEMO_MARKER_RE = re.compile(r"\b(?:demo|демо|витринн\w*|муляж)\b", re.IGNORECASE)
    _NOISY_CANONICAL_RE = re.compile(
        r"\b(?:состаяние|харашоый|срочно|торг|обмен|продам|дисплей\s+оригинал)\b",
        re.IGNORECASE,
    )

    @classmethod
    def _is_compatible_canonical_product(cls, incoming_title: str, existing_title: str) -> Tuple[bool, str]:
        """TG-13: проверяет совместимость входящего предложения с существующей канонической карточкой.
        Запрещает склейку разных моделей (16e vs 16), обычных устройств с Demo, разных SIM (eSIM vs Dual SIM),
        чужих бандлов/подарков (+ AirPods / адаптер) и мусорных OLX-заголовков."""
        inc = str(incoming_title or "").strip()
        ext = str(existing_title or "").strip()
        if not inc or not ext:
            return True, ""

        # 1. Demo / витринный образец не совместим с обычным устройством
        if bool(cls._DEMO_MARKER_RE.search(inc)) != bool(cls._DEMO_MARKER_RE.search(ext)):
            return False, "demo_mismatch"

        # 2. Не наследовать чужие бандлы/подарки («+ AirPods 4 + Адаптер»)
        try:
            from domain.product_options import split_added_product
            inc_gift = split_added_product(inc)[1]
            ext_gift = split_added_product(ext)[1]
            if bool(ext_gift) and not bool(inc_gift):
                return False, "bundle_or_gift_mismatch"
        except Exception:
            if "+" in ext and "+" not in inc:
                return False, "bundle_or_gift_mismatch"

        # 3. Различие eSIM / Dual SIM / NanoSIM+eSIM
        inc_sim = sim_variant(inc)
        ext_sim = sim_variant(ext)
        if inc_sim and ext_sim and inc_sim != ext_sim:
            return False, "sim_variant_mismatch"

        # 4. Разные модели / суффиксы (например, iPhone 16e vs iPhone 16)
        inc_fam = _family_key(inc)
        ext_fam = _family_key(ext)
        if inc_fam and ext_fam and inc_fam != ext_fam:
            return False, "model_mismatch"

        # 5. Мусорный OLX-заголовок в существующей карточке
        if cls._NOISY_CANONICAL_RE.search(ext) and not cls._NOISY_CANONICAL_RE.search(inc):
            return False, "noisy_existing_title"

        return True, ""

    def _title_lookup(self, sql: str, title: str) -> Optional[str]:
        """Значение ключа по названию; копия базы без таблиц кэша считается пустой."""
        title_hash = hashlib.sha256(title.strip().encode("utf-8")).hexdigest()
        try:
            row = self.conn.execute(sql, (title_hash,)).fetchone()
        except sqlite3.OperationalError:
            return None
        return row[0] if row else None

    def _derived_k2_key(self, title: str) -> Optional[str]:
        """k2-ключ существующего товара по разобранному названию.

        Только привязка к уже имеющейся карточке и только там, где название определяет исполнение целиком:
        вариант SIM или прочие отличия в названии оставляют товар отдельным.
        """
        legacy = extract_canonical_key(title) or ""
        family = _family_key(title) or ""
        if "|spec:" in legacy and legacy.split("|spec:", 1)[1].strip():
            return None
        parts = family.split(":")
        if len(parts) != 3 or sim_variant(title):
            return None
        brand, model, capacity = parts
        size = re.fullmatch(r"(\d+)gb", capacity)
        variants = [{"value": int(size.group(1)), "unit": "гб"}] if size else []
        key = product_key.build_key({"brand": brand, "model": model, "variants": variants}, title)
        return key if key and self.products.get_by_canonical_key(key) else None

    def _resolve_canonical_key(self, clean_title: str, raw_title: str) -> str:
        """Общая идентичность товара, без вызова модели (FA69-06).

        Порядок: решение оператора, сохранённый ключ названия (пустой — «не сравнивать»), карточка k2 с таким же
        названием, k2-карточка по разобранному названию, и только потом старый ключ или собственный хэш.
        """
        titles = [t for t in dict.fromkeys((clean_title, raw_title)) if t]
        for title in titles:
            pinned = self._title_lookup("SELECT canonical_key FROM title_key_pins WHERE title_hash = ?", title)
            if pinned:
                return pinned
        for title in titles:
            cached = self._title_lookup("SELECT canonical_key FROM title_canonical_cache WHERE title_hash = ?", title)
            if cached:
                return cached
            if cached == "":
                from database import no_identity_key
                return no_identity_key(title)
        for title in titles:
            rows = self.conn.execute(
                "SELECT DISTINCT canonical_key FROM canonical_products "
                "WHERE title = ? COLLATE NOCASE AND canonical_key LIKE 'k2:%' LIMIT 2",
                (title,),
            ).fetchall()
            if len(rows) == 1:
                return rows[0][0]
        for title in titles:
            derived = self._derived_k2_key(title)
            if derived:
                return derived
        legacy = extract_canonical_key(clean_title) or extract_canonical_key(raw_title)
        if legacy:
            return legacy
        # Детерминированный fallback-ключ для нестандартных названий
        clean = " ".join(raw_title.lower().split())
        return f"k2:social:{hashlib.sha256(clean.encode('utf-8')).hexdigest()[:12]}"

    def _product_for(
        self,
        raw_title: str,
        basis: Optional[Dict[str, Any]],
        *,
        is_bundle: bool = False,
    ) -> Tuple[CanonicalProduct, List[str], str]:
        """Товар, название-основание идентичности и применённая фасовка."""
        clean_title = self.PROMO_NOISE_RE.sub(" ", raw_title)
        clean_title = " ".join(clean_title.split()).strip(" -—:•|,!")[:MAX_SOCIAL_TITLE]
        raw_title = raw_title[:MAX_SOCIAL_TITLE]
        title = clean_title or raw_title
        if is_bundle:
            # TG-25: комплект ПК не склеивается с отдельным процессором или видеокартой
            canonical_key = f"bundle:{hashlib.sha256(' '.join(title.lower().split()).encode('utf-8')).hexdigest()[:14]}"
        else:
            canonical_key = self._resolve_canonical_key(clean_title, raw_title)
        pack = ""
        if basis and (not basis["from_size"] or canonical_key.startswith(("k2:social:", "nokey:"))):
            pack = basis["pack"]
            canonical_key = f"{canonical_key}|{pack}"
            title = f"{title} ({basis['label']})"

        # TG-13: проверяем совместимость с существующей канонической карточкой перед привязкой.
        # Не допускаем склейку с Demo, чужими бандлами/подарками, несовместимым SIM, другой моделью (16e vs 16)
        # или мусорным заголовком.
        existing_prod = self.products.get_by_canonical_key(canonical_key)
        if existing_prod is not None:
            ok_compat, reason = self._is_compatible_canonical_product(title, existing_prod.title)
            if not ok_compat:
                sim_tag = sim_variant(title)
                if reason == "sim_variant_mismatch" and sim_tag:
                    canonical_key = f"{canonical_key}|sim:{sim_tag}"
                elif reason == "model_mismatch":
                    fam = _family_key(title)
                    canonical_key = fam or f"k2:social:{hashlib.sha256(title.lower().encode('utf-8')).hexdigest()[:12]}"
                else:
                    canonical_key = f"{canonical_key}|clean"
                # Если и с новым ключом карточка конфликтует (например, тоже Demo) — изолируем по хэшу
                recheck = self.products.get_by_canonical_key(canonical_key)
                if recheck is not None:
                    ok2, _ = self._is_compatible_canonical_product(title, recheck.title)
                    if not ok2:
                        canonical_key = f"k2:social:{hashlib.sha256(title.lower().encode('utf-8')).hexdigest()[:12]}"

        # TG-17: используем существующий классификатор проекта (CatalogClassifier) для
        # достоверных brand, model и category у новых и исправленных канонических карточек.
        cls_brand: Optional[str] = None
        cls_model: Optional[str] = None
        cls_category: str = SOCIAL_DEFAULT_CATEGORY
        try:
            from catalog_classifier import CatalogClassifier
            clf = CatalogClassifier()
            cls_res = clf.classify_rules(title)
            if cls_res is not None:
                cls_brand = cls_res.brand or clf.extract_brand(title)
                cls_category = cls_res.category_name or SOCIAL_DEFAULT_CATEGORY
                cls_model = cls_res.model or clf.extract_clean_model(title, brand=cls_brand, category=cls_category)
            else:
                cls_brand = clf.extract_brand(title)
                cls_model = clf.extract_clean_model(title, brand=cls_brand, category=cls_category)
        except Exception:
            pass

        product = self.products.get_or_create_canonical(
            canonical_key=canonical_key,
            title=title,
            category=cls_category,
            brand=cls_brand,
            model=cls_model,
        )
        # Если карточка уже существовала с пустыми brand/model или «Без категории» — дозаполняем.
        need_meta_update = (
            (cls_brand and not product.brand)
            or (cls_model and not product.model)
            or (cls_category != SOCIAL_DEFAULT_CATEGORY and product.category in ("", SOCIAL_DEFAULT_CATEGORY, "Разное"))
        )
        if need_meta_update:
            new_brand = product.brand or cls_brand
            new_model = product.model or cls_model
            new_cat = cls_category if product.category in ("", SOCIAL_DEFAULT_CATEGORY, "Разное") else product.category
            self.products.execute(
                "UPDATE canonical_products SET brand = ?, model = ?, category = ?, updated_at = ? WHERE id = ?",
                (new_brand, new_model, new_cat, utc_now_iso(), product.id),
            )
            product.brand = new_brand
            product.model = new_model
            product.category = new_cat
        return product, [t for t in dict.fromkeys((clean_title, raw_title)) if t], pack

    def _resolve_canonical_product(self, raw_title: str, basis: Optional[Dict[str, Any]] = None) -> CanonicalProduct:
        """Сопоставляет название товара с каноническим продуктом или создаёт новый."""
        return self._product_for(raw_title, basis)[0]

    @staticmethod
    def _post_time(observation: ContentObservation) -> str:
        """Момент, к которому относится цена: публикация поста, а не его повторный сбор."""
        return observation.published_at or observation.observed_at or utc_now_iso()

    @staticmethod
    def _candidate_variant_id(cand: ExtractedOfferCandidate) -> str:
        """Устойчивый ключ варианта предложения (IG-17). Пустой для legacy-кандидатов без variant_key."""
        vkey = str(getattr(cand, "variant_key", None) or "").strip().lower()
        return vkey

    @staticmethod
    def _build_social_sku(product_id: str, city: str, condition: str, variant_id: str = "") -> str:
        sku_source = f"{product_id}|{city}|{condition}|v:{variant_id}" if variant_id else f"{product_id}|{city}|{condition}"
        return f"SOC-{hashlib.sha256(sku_source.encode('utf-8')).hexdigest()[:20]}"

    def _select_lines(
        self,
        candidates: List[ExtractedOfferCandidate],
    ) -> List[Tuple[ExtractedOfferCandidate, Optional[Dict[str, Any]]]]:
        """Кандидаты по строкам товар+город+состояние+вариант (IG-17). Одинаковая комплектация внутри поста — меньшая цена."""
        lines: Dict[Tuple[str, str, str, str], Tuple[ExtractedOfferCandidate, Optional[Dict[str, Any]]]] = {}
        for cand in candidates:
            if not cand.raw_title or cand.price is None or cand.price <= 0:
                continue
            basis = cand.price_basis()
            product = self._resolve_canonical_product(cand.raw_title, basis)
            vkey = self._candidate_variant_id(cand)
            key = (product.id, cand.city, cand.condition, vkey)
            if key not in lines or cand.price < lines[key][0].price:
                lines[key] = (cand, basis)
        return list(lines.values())

    def _find_offers_by_instance_or_post(self, channel_id: str, target_post_id: str) -> List[Offer]:
        """TG-06 / TG-07: находит существующие предложения канала, привязанные к конкретному post_id."""
        inst = f"post:{target_post_id}"
        vkey = f"inst:post:{target_post_id}".lower()
        rows = self.offers.fetchall(
            """
            SELECT * FROM offers
            WHERE channel_id = ?
              AND (
                LOWER(COALESCE(json_extract(raw_payload_json, '$.variant.instance_id'), '')) = LOWER(?)
                OR LOWER(COALESCE(json_extract(raw_payload_json, '$.variant_key'), '')) = ?
                OR COALESCE(json_extract(raw_payload_json, '$.source_post_id'), '') = ?
              )
            ORDER BY updated_at DESC
            """,
            (channel_id, inst, vkey, str(target_post_id)),
        )
        return [Offer.from_row(r) for r in rows]

    def _find_later_sold_observation(
        self,
        channel_id: str,
        target_post_id: str,
        incoming_time: str,
        incoming_post_id: str,
        platform: Optional[str] = None,
    ) -> Optional[Dict[str, str]]:
        """TG-06: проверяет, не было ли уже зафиксировано более позднее reply-событие о продаже target_post_id."""
        from domain.instagram_price_parser import is_sold_status_text
        try:
            rows = self.offers.fetchall(
                """
                SELECT post_id, text, published_at, observed_at FROM content_observations
                WHERE channel_id = ?
                  AND COALESCE(json_extract(raw_metadata_json, '$.reply_to_post_id'), '') = ?
                """,
                (channel_id, str(target_post_id)),
            )
        except sqlite3.OperationalError:
            return None
        for r in rows:
            if not is_sold_status_text(r.get("text") or ""):
                continue
            sold_post_id = str(r.get("post_id") or "")
            sold_time = str(r.get("published_at") or r.get("observed_at") or "")
            if self._is_older_or_equal_ts(incoming_time, incoming_post_id, sold_time, sold_post_id, platform):
                return {"sold_at": sold_time, "sold_by_post_id": sold_post_id}
        return None

    @staticmethod
    def _is_older_or_equal_ts(
        incoming_time: str,
        incoming_post_id: str,
        ref_time: str,
        ref_post_id: str,
        platform: Optional[str] = None,
    ) -> bool:
        inc_dt = _parse_iso_utc(incoming_time) or _EPOCH
        ref_dt = _parse_iso_utc(ref_time) or _EPOCH
        if inc_dt != ref_dt:
            return inc_dt <= ref_dt
        if platform == "telegram" and str(incoming_post_id).isdigit() and str(ref_post_id).isdigit():
            return int(incoming_post_id) <= int(ref_post_id)
        return str(incoming_post_id) <= str(ref_post_id)

    def _handle_reply_sold_event(
        self,
        observation: ContentObservation,
        seller_id: str,
        channel_id: str,
    ) -> Tuple[bool, List[Offer]]:
        """TG-06: обрабатывает reply-сообщение «ПРОДАНО/САТЫЛДЫ/SOLD» как событие изменения наличия
        исходного экземпляра. Никогда не создаёт новое предложение и идемпотентно при повторах."""
        from domain.instagram_price_parser import is_sold_status_text
        meta = observation.raw_metadata or {}
        reply_to_post_id = str(meta.get("reply_to_post_id") or "").strip()
        if not reply_to_post_id or not is_sold_status_text(observation.text or ""):
            return False, []

        sold_time = self._post_time(observation)
        sold_post_id = str(observation.post_id or "")
        targets = self._find_offers_by_instance_or_post(channel_id, reply_to_post_id)
        updated: List[Offer] = []
        for existing in targets:
            prev_payload = dict(existing.raw_payload or {})
            already_sold = (
                existing.availability == Availability.OUT_OF_STOCK
                and not existing.is_active
                and bool(prev_payload.get("sold_at"))
            )
            if already_sold:
                # Идемпотентность: повторное уведомление о продаже (напр. 4270 после 4269 -> 4098)
                # не создаёт дублей и не меняет offer.id / историю цен.
                continue
            prev_payload["sold_at"] = sold_time
            prev_payload["sold_by_post_id"] = sold_post_id
            prev_payload["sold_reply_target"] = reply_to_post_id
            own_transaction = not self.conn.in_transaction
            self.offers.execute("BEGIN IMMEDIATE" if own_transaction else "SAVEPOINT social_sold")
            try:
                deactivated = Offer(
                    id=existing.id,
                    product_id=existing.product_id,
                    seller_id=existing.seller_id or seller_id,
                    channel_id=existing.channel_id or channel_id,
                    external_sku=existing.external_sku,
                    url=existing.url,
                    price=existing.price,
                    old_price=existing.old_price,
                    currency=existing.currency,
                    condition=existing.condition,
                    availability=Availability.OUT_OF_STOCK,
                    city=existing.city,
                    published_at=existing.published_at,
                    observed_at=existing.observed_at,
                    expires_at=existing.expires_at,
                    is_active=False,
                    raw_payload=prev_payload,
                )
                saved = self.offers.save_or_update(deactivated)
                self.offers.execute("COMMIT" if own_transaction else "RELEASE SAVEPOINT social_sold")
                updated.append(saved)
            except Exception:
                if own_transaction:
                    self.offers.execute("ROLLBACK")
                else:
                    self.offers.execute("ROLLBACK TO SAVEPOINT social_sold")
                    self.offers.execute("RELEASE SAVEPOINT social_sold")
                raise
        return True, updated

    def process_candidates(
        self,
        observation: ContentObservation,
        candidates: List[ExtractedOfferCandidate],
    ) -> List[Offer]:
        """Превращает готовых кандидатов наблюдения в сохранённые предложения Offer.

        Одно предложение — канал + товар + город + состояние (FA69-03). Актуальна цена самого нового поста, порядок
        обработки на итог не влияет; более старый пост попадает только в историю (FA69-04). Повторный сбор того же
        поста не подтверждает цену: время наблюдения остаётся прежним.
        """
        seller_id, channel_id = self._ensure_seller_and_channel(observation)

        # TG-06: reply-сообщение о продаже — событие изменения наличия исходного экземпляра.
        is_sold_evt, sold_updated = self._handle_reply_sold_event(observation, seller_id, channel_id)
        if is_sold_evt:
            meta = dict(observation.raw_metadata or {})
            meta["sold_event_handled"] = True
            meta["sold_offers_updated"] = len(sold_updated)
            observation.raw_metadata = meta
            return sold_updated

        meta = observation.raw_metadata or {}
        is_classifieds_obs = str(meta.get("source_mode") or "store").strip().lower() == "classifieds"
        if not candidates:
            # TG-31: если ранее опубликованное объявление барахолки отредактировали до #куплю / невалидной цены,
            # деактивируем ТОЛЬКО предложения этого точного объявления (сохраняя историю и не трогая других продавцов).
            if is_classifieds_obs and observation.post_id:
                self._deactivate_post_offers(channel_id, observation, keep_offer_ids=set())
            return []

        saved_offers: List[Offer] = []
        selected = self._select_lines(candidates)
        is_multiline_summary = len(selected) >= 2
        for cand, basis in selected:
            # Решение оператора могло появиться после разбора выше: идентичность перечитывается
            # и пишется под одной блокировкой писателя (FA69R-01)
            own_transaction = not self.conn.in_transaction
            self.offers.execute("BEGIN IMMEDIATE" if own_transaction else "SAVEPOINT social_offer")
            try:
                saved = self._write_line(
                    observation, seller_id, channel_id, cand, basis,
                    is_multiline_summary=is_multiline_summary,
                )
                self.offers.execute("COMMIT" if own_transaction else "RELEASE SAVEPOINT social_offer")
            except Exception:
                if own_transaction:
                    self.offers.execute("ROLLBACK")
                else:
                    self.offers.execute("ROLLBACK TO SAVEPOINT social_offer")
                    self.offers.execute("RELEASE SAVEPOINT social_offer")
                raise
            if saved:
                saved_offers.append(saved)

        # TG-31: если из многотоварного объявления барахолки удалили одну из позиций при правке,
        # деактивируем только исчезнувшие позиции этого поста (сохраняя историю).
        if is_classifieds_obs and observation.post_id:
            self._deactivate_post_offers(
                channel_id, observation, keep_offer_ids={o.id for o in saved_offers}
            )

        # TG-11: безопасная проверка актуальности по последовательным полным ежедневным сводкам
        # (не применяется к частичным публикациям и не помечает товар проданным только по отсутствию).
        present_instance_ids = {
            str(getattr(c, "instance_id", "") or "").strip()
            for c, _ in selected
            if str(getattr(c, "instance_id", "") or "").strip().startswith("post:")
        }
        if self._is_full_summary_observation(observation, present_instance_ids):
            self._reconcile_summary_availability(observation, channel_id, present_instance_ids)

        return saved_offers

    FULL_SUMMARY_MIN_LINKED_ITEMS = 10
    _FULL_SUMMARY_HEADER_RE = re.compile(
        r"(?:б/?у\s+устройств|актуальн\w*\s+(?:прайс|наличи)|полн\w*\s+прайс|прайс[- ]?лист|"
        r"весь\s+ассортимент|в\s+наличии\s*:|список\s+(?:б/?у|устройств|наличи))",
        re.IGNORECASE,
    )
    _PARTIAL_POST_HEADER_RE = re.compile(
        r"(?:поступлени[ея]|новинк[аи]|подборк[аи]|скидк[аи]|распродаж[аи]|акци[яи]|"
        r"топ[- ]?\d+|часть\s+\d+|под\s+заказ|только\s+сегодня|горяч\w+\s+предложени)",
        re.IGNORECASE,
    )

    @classmethod
    def _is_full_summary_observation(
        cls,
        observation: ContentObservation,
        present_instance_ids: set,
    ) -> bool:
        """TG-11: определяет полную ежедневную сводку ТОЛЬКО при одновременном соблюдении:
        1) у источника явно включена настройка full_summary_enabled;
        2) в заголовке публикации (первые 3 непустые строки) явно подтверждён тип полной сводки
           и отсутствуют маркеры частичной подборки (поступление/новинки/скидки/подборка);
        3) достаточно привязанных экземпляров (>= FULL_SUMMARY_MIN_LINKED_ITEMS)."""
        meta = observation.raw_metadata or {}
        if str(meta.get("platform") or "").lower() != "telegram":
            return False
        if str(meta.get("source_mode") or "store").strip().lower() == "classifieds":
            return False
        if not bool(meta.get("source_full_summary_enabled")):
            return False
        if len(present_instance_ids) < cls.FULL_SUMMARY_MIN_LINKED_ITEMS:
            return False
        head_lines = [ln.strip() for ln in (observation.text or "").splitlines() if ln.strip()][:3]
        head_text = " ".join(head_lines)
        if not head_text:
            return False
        if cls._PARTIAL_POST_HEADER_RE.search(head_text):
            return False
        return bool(cls._FULL_SUMMARY_HEADER_RE.search(head_text))

    def _reconcile_summary_availability(
        self,
        observation: ContentObservation,
        channel_id: str,
        present_instance_ids: set,
    ) -> None:
        """TG-11: фиксирует подтверждение или последовательное отсутствие экземпляров в полных сводках
        БЕЗ автоматического перевода в OUT_OF_STOCK / деактивации."""
        summary_post_id = str(observation.post_id or "")
        summary_time = self._post_time(observation)
        rows = self.offers.fetchall(
            """
            SELECT * FROM offers
            WHERE channel_id = ? AND is_active = 1 AND availability != ?
            """,
            (channel_id, Availability.OUT_OF_STOCK),
        )
        for row in rows:
            offer = Offer.from_row(row)
            payload = dict(offer.raw_payload or {})
            inst_id = str((payload.get("variant") or {}).get("instance_id") or "").strip()
            if not inst_id.startswith("post:"):
                continue

            changed = False
            if inst_id in present_instance_ids:
                last_seen = str(payload.get("last_seen_in_summary_at") or "")
                last_seen_pid = str(payload.get("last_seen_in_summary_post_id") or "")
                if not last_seen or not self._is_older_or_equal_ts(
                    summary_time, summary_post_id, last_seen, last_seen_pid, "telegram"
                ) or summary_post_id == last_seen_pid:
                    payload["last_seen_in_summary_post_id"] = summary_post_id
                    payload["last_seen_in_summary_at"] = summary_time
                    payload["missing_from_summaries_count"] = 0
                    payload["missing_from_summary_post_ids"] = []
                    payload["availability_check_status"] = "confirmed"
                    payload["needs_availability_check"] = False
                    changed = True
            else:
                # Хронология: более старая сводка не может помечать более свежий экземпляр
                ref_time = str(payload.get("last_seen_in_summary_at") or offer.published_at or "")
                ref_pid = str(payload.get("last_seen_in_summary_post_id") or payload.get("source_post_id") or "")
                if ref_time and self._is_older_or_equal_ts(
                    summary_time, summary_post_id, ref_time, ref_pid, "telegram"
                ):
                    continue
                missing_ids = list(payload.get("missing_from_summary_post_ids") or [])
                if summary_post_id and summary_post_id not in missing_ids:
                    missing_ids.append(summary_post_id)
                miss_cnt = len(missing_ids)
                payload["missing_from_summary_post_ids"] = missing_ids
                payload["missing_from_summaries_count"] = miss_cnt
                payload["last_missing_summary_post_id"] = summary_post_id
                payload["last_missing_summary_at"] = summary_time
                payload["availability_check_status"] = "needs_verification" if miss_cnt >= 2 else "unconfirmed"
                payload["needs_availability_check"] = bool(miss_cnt >= 2)
                changed = True

            if changed:
                self.offers.execute(
                    "UPDATE offers SET raw_payload_json = ? WHERE id = ?",
                    (json.dumps(payload, ensure_ascii=False), offer.id),
                )

    def _deactivate_post_offers(
        self,
        channel_id: str,
        observation: ContentObservation,
        *,
        keep_offer_ids: set,
    ) -> int:
        """TG-31: деактивирует устаревшие/отменённые позиции конкретного объявления без каскадного удаления."""
        post_id = str(observation.post_id or "").strip()
        meta = observation.raw_metadata or {}
        orig_ns = str(meta.get("original_namespace") or meta.get("handle") or "").strip().lower()
        orig_pid = str(meta.get("original_post_id") or "").strip()
        cls_prefix = f"cls:{orig_ns}:{orig_pid}:%" if (orig_ns and orig_pid) else ""
        if cls_prefix:
            rows = self.offers.fetchall(
                """
                SELECT id FROM offers
                WHERE channel_id = ? AND is_active = 1
                  AND (
                    COALESCE(json_extract(raw_payload_json, '$.source_post_id'), '') = ?
                    OR LOWER(COALESCE(json_extract(raw_payload_json, '$.variant_key'), '')) LIKE ?
                  )
                """,
                (channel_id, post_id, cls_prefix),
            )
        else:
            rows = self.offers.fetchall(
                """
                SELECT id FROM offers
                WHERE channel_id = ? AND is_active = 1
                  AND COALESCE(json_extract(raw_payload_json, '$.source_post_id'), '') = ?
                """,
                (channel_id, post_id),
            )
        deactivated = 0
        now_ts = utc_now_iso()
        for r in rows:
            oid = r["id"]
            if oid in keep_offer_ids:
                continue
            self.offers.execute(
                "UPDATE offers SET is_active = 0, availability = ?, updated_at = ? WHERE id = ?",
                (Availability.OUT_OF_STOCK, now_ts, oid),
            )
            deactivated += 1
        return deactivated

    def _write_line(
        self,
        observation: ContentObservation,
        seller_id: str,
        channel_id: str,
        cand: ExtractedOfferCandidate,
        basis: Optional[Dict[str, Any]],
        *,
        is_multiline_summary: bool = False,
    ) -> Optional[Offer]:
        """Запись одной строки; None — пост старее текущего (остался в истории) или отложен на модерацию."""
        meta = observation.raw_metadata or {}
        platform = str(meta.get("platform") or "").lower()
        post_id = str(observation.post_id or "")
        post_time = self._post_time(observation)
        extra_meta = dict(getattr(cand, "extra_meta", None) or {})
        # TG-32: конфликт города / флаг модерации не выпускается как подтверждённое активное предложение
        if extra_meta.get("needs_moderation"):
            mod_list = list(meta.get("moderation_items") or [])
            mod_list.append({
                "title": cand.raw_title,
                "price": cand.price,
                "city": cand.city,
                "reason": str(extra_meta.get("moderation_reason") or "needs_moderation"),
                "post_id": post_id,
            })
            meta["moderation_items"] = mod_list
            observation.raw_metadata = meta
            return None

        product, titles, pack = self._product_for(
            cand.raw_title,
            basis,
            is_bundle=bool(extra_meta.get("is_bundle")),
        )
        city, condition = cand.city, cand.condition
        variant_id = self._candidate_variant_id(cand)
        cand_instance_id = str(getattr(cand, "instance_id", None) or "").strip()
        external_sku = self._build_social_sku(product.id, city, condition, variant_id)
        existing = self.offers.find_social_line(
            channel_id,
            product.id,
            city,
            condition,
            external_sku=(external_sku if variant_id else None),
        )
        # TG-07: если у кандидата есть точный instance_id (например post:4273 из ссылки в сводке 4275),
        # ищем существующий экземпляр по нему даже если product_id слегка отличался (например добавлен цвет).
        if not existing and cand_instance_id.startswith("post:"):
            linked_pid = cand_instance_id.split(":", 1)[1]
            matches = self._find_offers_by_instance_or_post(channel_id, linked_pid)
            if matches:
                existing = matches[0]
                external_sku = existing.external_sku or external_sku
        # TG-26: для барахолки (cls:<ns>:<orig_post_id>:<item_key>) перепубликация или правка по той же
        # достоверной ссылке оригинала обновляет тот же offer.id и external_sku, сохраняя историю цен.
        if not existing and cand_instance_id.startswith("cls:") and variant_id:
            row = self.offers.fetchone(
                """
                SELECT * FROM offers
                WHERE channel_id = ?
                  AND LOWER(COALESCE(json_extract(raw_payload_json, '$.variant_key'), '')) = ?
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (channel_id, variant_id.lower()),
            )
            if row:
                existing = Offer.from_row(row)
                external_sku = existing.external_sku or external_sku

        # TG-07: неоднозначная идентификация Б/У экземпляра в сводке без ссылки на исходный пост -> модерация.
        if (
            not existing
            and is_multiline_summary
            and platform == "telegram"
            and str(condition).lower() == str(Condition.USED).lower()
            and not cand_instance_id
        ):
            ambiguous_rows = self.offers.fetchall(
                """
                SELECT id FROM offers
                WHERE channel_id = ? AND product_id = ? AND city = ?
                  AND LOWER(condition) = 'used' AND is_active = 1
                  AND COALESCE(json_extract(raw_payload_json, '$.variant.instance_id'), '') != ''
                """,
                (channel_id, product.id, city),
            )
            if len(ambiguous_rows) >= 2:
                mod_list = list(meta.get("moderation_items") or [])
                mod_list.append({
                    "title": cand.raw_title,
                    "price": cand.price,
                    "battery_pct": getattr(cand, "battery_pct", None),
                    "reason": "ambiguous_used_instance",
                    "matching_offer_ids": [r["id"] for r in ambiguous_rows],
                })
                meta["moderation_items"] = mod_list
                observation.raw_metadata = meta
                return None

        old_price = float(cand.old_price) if cand.old_price else None
        price = float(cand.price)

        # TG-06: защита от повторной активации уже проданного экземпляра старым прайсом/сводкой.
        if existing and existing.availability == Availability.OUT_OF_STOCK:
            sold_at = str((existing.raw_payload or {}).get("sold_at") or "")
            sold_by = str((existing.raw_payload or {}).get("sold_by_post_id") or "")
            if sold_at and self._is_older_or_equal_ts(post_time, post_id, sold_at, sold_by, platform):
                self.offers.add_price_observation(existing.id, price, old_price, post_time)
                return None

        later_sold = None
        if cand_instance_id.startswith("post:"):
            later_sold = self._find_later_sold_observation(
                channel_id, cand_instance_id.split(":", 1)[1], post_time, post_id, platform
            )

        previous_post = str((existing.raw_payload or {}).get("source_post_id") or "") if existing else ""
        same_post = bool(existing and post_id and previous_post == post_id)
        if existing and not same_post and self._is_older(post_time, post_id, existing, previous_post, platform):
            self.offers.add_price_observation(existing.id, price, old_price, post_time)
            return None

        # Повторное чтение поста срок не продлевает: действует более ранний (FA69R-06)
        expires_at = observation.expires_at
        if same_post and existing.expires_at:
            expires_at = min(filter(None, (expires_at, existing.expires_at)), key=lambda v: _parse_iso_utc(v) or _EPOCH)
        expired = offer_expired(expires_at) or ContentObservation(expires_at=expires_at).is_expired()
        if later_sold:
            availability = Availability.OUT_OF_STOCK
        else:
            availability = Availability.OUT_OF_STOCK if expired else cand.availability

        observed_at = post_time
        record_history = True
        if same_post:
            # Истечение срока вычислено, а не отредактировано: это не новое измерение цены
            unchanged = (existing.price == price and existing.old_price == old_price
                         and (expired or existing.availability == availability))
            if unchanged:
                observed_at, record_history = existing.observed_at, False
            else:
                # Правка поста — новое измерение: время публикации о ней ничего не говорит
                observed_at = max(
                    (existing.observed_at or "", observation.observed_at or post_time),
                    key=lambda v: _parse_iso_utc(v) or _EPOCH,
                )

        extra_meta = dict(getattr(cand, "extra_meta", None) or {})
        is_classifieds = (
            str(meta.get("source_mode") or "store").strip().lower() == "classifieds"
            or bool(extra_meta.get("is_classifieds"))
        )
        handle = str(meta.get("handle") or "").strip().lstrip("@")
        url = ""
        if is_classifieds and extra_meta.get("original_post_url"):
            url = str(extra_meta["original_post_url"]).strip()
        elif is_classifieds and meta.get("original_url"):
            url = str(meta["original_url"]).strip()
        elif cand_instance_id.startswith("post:") and handle and platform == "telegram":
            # TG-07: ссылка на конкретный экземпляр ведёт на его исходное объявление (напр. /4273)
            url = f"https://t.me/{handle}/{cand_instance_id.split(':', 1)[1]}"
        if not url:
            url = str(meta.get("post_url") or "").strip()
        if not url and same_post:
            url = existing.url
        if not url and observation.post_id and handle and platform == "telegram":
            url = f"https://t.me/{handle}/{observation.post_id}"

        payload: Dict[str, Any] = {"source_post_id": post_id}
        if basis:
            payload["price_basis"] = {k: basis[k] for k in ("is_unit_price", "quantity", "unit", "pack")}
        if later_sold:
            payload["sold_at"] = later_sold["sold_at"]
            payload["sold_by_post_id"] = later_sold["sold_by_post_id"]
        if is_classifieds:
            payload["is_classifieds"] = True
            payload["is_private_seller"] = True
            if extra_meta.get("original_post_url"):
                payload["original_post_url"] = extra_meta["original_post_url"]
            if extra_meta.get("channel_post_url") or meta.get("post_url"):
                payload["channel_post_url"] = extra_meta.get("channel_post_url") or meta.get("post_url")
            if extra_meta.get("topic"):
                payload["topic"] = extra_meta["topic"]
            if extra_meta.get("warranty_note"):
                payload["warranty_note"] = extra_meta["warranty_note"]
            if extra_meta.get("defect_note"):
                payload["defect_note"] = extra_meta["defect_note"]
            if extra_meta.get("is_bundle"):
                payload["is_bundle"] = True
            if "condition_confirmed" in extra_meta:
                payload["condition_confirmed"] = bool(extra_meta["condition_confirmed"])
            if extra_meta.get("needs_moderation"):
                payload["needs_moderation"] = True
                payload["moderation_reason"] = str(extra_meta.get("moderation_reason") or "")
        if variant_id:
            payload["variant_key"] = variant_id
            payload["variant_title"] = cand.raw_title
            prev_variant = dict((existing.raw_payload or {}).get("variant") or {}) if existing else {}
            new_variant = {
                k: v for k, v in {
                    "model_header": cand.model_header,
                    "ram": cand.ram,
                    "storage": cand.storage,
                    "sim_config": cand.sim_config,
                    "color": cand.color,
                    "region_or_kit": cand.region_or_kit,
                    "battery_pct": getattr(cand, "battery_pct", None),
                    "cosmetic_grade": getattr(cand, "cosmetic_grade", None),
                    "instance_id": cand_instance_id or None,
                }.items() if v
            }
            merged_variant = {**prev_variant, **new_variant}
            if merged_variant:
                payload["variant"] = merged_variant

        # TG-27 / TG-31: привязка локальных фото строго к одиночному экземпляру.
        # Отличаем обновление оригинала (удаление фото автором) от многострочной сводки и временного сбоя загрузки.
        cached_media = meta.get("cached_media")
        media_fetch_failed = bool(meta.get("media_fetch_failed"))
        post_has_media_urls = bool(observation.media_urls)
        offer_media: List[Dict[str, Any]] = []
        if not is_multiline_summary and isinstance(cached_media, list) and cached_media:
            offer_media = [m for m in cached_media if isinstance(m, dict) and m.get("url")]
        elif is_multiline_summary or media_fetch_failed or (not same_post and not is_classifieds):
            if existing is not None:
                prev_media = (existing.raw_payload or {}).get("media")
                if isinstance(prev_media, list) and prev_media:
                    offer_media = list(prev_media)
        elif not post_has_media_urls:
            # Автор удалил фото из того же объявления -> не оставляем старые кадры
            offer_media = []
        elif existing is not None:
            prev_media = (existing.raw_payload or {}).get("media")
            if isinstance(prev_media, list) and prev_media:
                offer_media = list(prev_media)

        offer_image_url: Optional[str] = None
        if offer_media:
            payload["media"] = offer_media
            offer_image_url = str(offer_media[0].get("url") or "") or None
        elif (is_multiline_summary or media_fetch_failed) and existing is not None and existing.image_url:
            offer_image_url = existing.image_url

        # TG-31: при смене модели в редактируемом объявлении cls: перепривязываем offer и историю к новой карточке
        target_product_id = (
            existing.product_id
            if (existing and cand_instance_id.startswith("post:"))
            else product.id
        )
        if existing and cand_instance_id.startswith("cls:") and existing.product_id != product.id:
            self.offers.rebind_offer_product(existing.id, product.id)

        # TG-03 / TG-06: если позиция помечена как «ПРОДАНО» (OUT_OF_STOCK), деактивируем предложение в каталоге,
        # сохраняя запись и историю цен.
        is_sold_out = (availability == Availability.OUT_OF_STOCK)
        offer_warranty = (
            (str(extra_meta.get("warranty_note") or "")[:120] or None)
            if is_classifieds
            else (str(extra_meta.get("warranty_note") or "")[:120] or (existing.warranty if existing else None))
        )
        offer = Offer(
            id=existing.id if existing else f"off_soc_{uuid.uuid4().hex[:12]}",
            product_id=target_product_id,
            seller_id=seller_id,
            channel_id=channel_id,
            external_sku=external_sku,
            url=url,
            image_url=offer_image_url,
            price=price,
            old_price=old_price,
            condition=condition,
            availability=availability,
            city=city,
            warranty=offer_warranty,
            published_at=observation.published_at,
            observed_at=observed_at,
            expires_at=expires_at,
            is_active=(not is_sold_out),
            raw_payload=payload,
        )
        saved = self.offers.save_or_update(offer)
        # TG-31: OfferRepository.save_or_update использует COALESCE для image_url/warranty,
        # поэтому при явном удалении фото или гарантии в том же объявлении очищаем поля явно.
        if (
            existing is not None
            and offer_image_url is None
            and existing.image_url
            and not post_has_media_urls
            and not is_multiline_summary
            and not media_fetch_failed
        ):
            self.offers.execute("UPDATE offers SET image_url = NULL WHERE id = ?", (saved.id,))
            saved.image_url = None
        if existing is not None and is_classifieds and offer_warranty is None and existing.warranty:
            self.offers.execute("UPDATE offers SET warranty = NULL WHERE id = ?", (saved.id,))
            saved.warranty = None
        if record_history:
            self.offers.add_price_observation(saved.id, price, old_price, observed_at)
        self.offers.execute("DELETE FROM social_offer_titles WHERE offer_id = ?", (saved.id,))
        for title in titles:
            self.offers.execute(
                "INSERT OR REPLACE INTO social_offer_titles (offer_id, title_hash, title, pack) VALUES (?, ?, ?, ?)",
                (saved.id, hashlib.sha256(title.strip().encode("utf-8")).hexdigest(), title.strip(), pack),
            )
        return saved

    @classmethod
    def _is_older(cls, post_time: str, post_id: str, existing: Offer, existing_post: str,
                  platform: Optional[str] = None) -> bool:
        """Старше ли пост текущего предложения.

        При равном времени у Telegram порядок задаёт номер поста (FA69R-05). У непрозрачных ID новизна
        неизвестна: сравнение только делает итог независимым от порядка обработки.
        """
        incoming = _parse_iso_utc(post_time) or _EPOCH
        current = _parse_iso_utc(existing.published_at or existing.observed_at) or _EPOCH
        if incoming != current:
            return incoming < current
        if platform == "telegram" and post_id.isdigit() and existing_post.isdigit():
            return int(post_id) < int(existing_post)
        return post_id < existing_post

    def process_observation_sync(
        self,
        observation: ContentObservation,
    ) -> List[Offer]:
        """Синхронная обработка наблюдения (текстовый парсинг + OCR разметка)."""
        text_candidates = SocialContentExtractor.extract_candidates(observation)
        meta = observation.raw_metadata or {}

        # Если есть OCR разметка — добавляем vision кандидатов
        if meta.get("vision_items") or meta.get("ocr_text") or meta.get("image_text"):
            vc_list = VisionExtractionEngine.extract_from_observation(observation)
            extra = [vc.to_offer_candidate(expires_at=observation.expires_at) for vc in vc_list]
            text_candidates = merge_offer_candidates(text_candidates, [c for c in extra if c])

        return self.process_candidates(observation, text_candidates)

    async def process_observation_async(
        self,
        observation: ContentObservation,
        *,
        config: Optional[Dict[str, Any]] = None,
        media_report: Optional[MediaReport] = None,
    ) -> List[Offer]:
        """Асинхронная обработка наблюдения с гибридным ИИ-fallback по тексту и Vision по изображениям (IG-20)."""
        meta = observation.raw_metadata or {}
        if meta.get("reply_to_post_id"):
            from domain.instagram_price_parser import is_sold_status_text
            if is_sold_status_text(observation.text or ""):
                return self.process_candidates(observation, [])

        # TG-29: для режима classifieds используем ТОЛЬКО общую безопасную ветку барахолки
        # (правила -> при неоднозначности ИИ) и НИКОГДА не проваливаемся в InstagramPriceParser/Vision
        # для терминально отклонённых постов (#куплю, подписки, услуги, обмен).
        if str(meta.get("platform") or "").lower() == "telegram" and str(meta.get("source_mode") or "store").strip().lower() == "classifieds":
            candidates = await SocialContentExtractor.extract_classifieds_candidates_async(
                observation,
                use_ai=True,
                config=config,
            )
            return self.process_candidates(observation, candidates)

        # 1. Детерминированные текстовые кандидаты (< 1 мс)
        candidates = list(SocialContentExtractor.extract_candidates(observation))

        # 1б. IG-20 / IG-24: для Instagram/Telegram вызываем гибридный ИИ-fallback
        # как при пустом разборе, так и при ЧАСТИЧНОМ разборе (когда остались неразобранные
        # коммерческие строки), объединяя подтверждённые результаты без дублей.
        meta = observation.raw_metadata or {}
        platform = str(meta.get("platform") or "").lower()
        if platform in ("instagram", "telegram") and (observation.text or "").strip():
            from domain.instagram_price_parser import (
                InstagramPriceParser,
                _has_unparsed_commercial_lines,
                parse_with_ai_router_async,
            )
            source_city = str(meta.get("source_city") or "").strip()
            default_city = SocialContentExtractor._detect_city(observation.text)
            if default_city == "Все" and source_city:
                default_city = source_city
            default_cond = SocialContentExtractor._detect_condition(observation.text)
            rule_items = InstagramPriceParser.parse(
                observation.text, default_city=default_city, default_condition=default_cond
            )
            need_ai = (not candidates) or _has_unparsed_commercial_lines(observation.text, rule_items)
            if need_ai:
                ai_res = await parse_with_ai_router_async(
                    observation.text,
                    default_city=default_city,
                    default_condition=default_cond,
                    allow_ai=True,
                    config=config,
                )
                if ai_res.get("rejected"):
                    meta["ai_rejected"] = ai_res["rejected"]
                    observation.raw_metadata = meta
                ai_cands: List[ExtractedOfferCandidate] = []
                for it in ai_res.get("items") or []:
                    ai_cands.append(
                        ExtractedOfferCandidate(
                            raw_title=it.title,
                            price=it.price,
                            old_price=it.old_price,
                            condition=it.condition,
                            city=it.city,
                            availability=it.availability,
                            confidence=it.confidence,
                            expires_at=observation.expires_at,
                            raw_snippet=it.raw_line,
                            variant_key=it.variant_key(),
                            model_header=it.model_header or None,
                            storage=it.storage,
                            ram=it.ram,
                            sim_config=it.sim_config,
                            color=it.color,
                            region_or_kit=it.region_or_kit,
                        )
                    )
                if ai_cands:
                    candidates = merge_offer_candidates(candidates, ai_cands)

        # 2. Мультимодальные Vision кандидаты (из картинки / постера / сторис)
        vision_candidates = await VisionExtractionEngine.extract_from_observation_async(
            observation,
            config=config,
            media_report=media_report,
        )

        extra = [vc.to_offer_candidate(expires_at=observation.expires_at) for vc in vision_candidates]
        candidates = merge_offer_candidates(candidates, [c for c in extra if c])

        return self.process_candidates(observation, candidates)
