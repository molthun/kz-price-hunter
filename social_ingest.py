"""Сбор контента из соцсетей и превращение его в наблюдения (S2-E06).

Один источник — один проход: получить посты коннектором, сохранить ContentObservation
(S2-E08), извлечь кандидатов-предложения. Ошибки источника не бросаются наружу:
они фиксируются в social_sources.last_status и возвращаются в IngestResult, чтобы
сбой одного канала не останавливал сбор остальных и не выглядел «пустым каталогом».
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from domain.social_media import MediaReport
from domain.social_connector import (
    ConnectorRateLimited,
    ConnectorUnavailable,
    SocialSource,
    build_connector,
    posts_to_observations,
)
from repositories.content_repo import ContentObservationRepository
from repositories.social_source_repo import SocialSourceRepository

logger = logging.getLogger("kz_price_hunter.social_ingest")


class IngestStatus:
    OK = "OK"
    EMPTY = "EMPTY"
    RATE_LIMITED = "RATE_LIMITED"
    ERROR = "ERROR"
    DISABLED = "DISABLED"
    ALL = {OK, EMPTY, RATE_LIMITED, ERROR, DISABLED}


@dataclass
class IngestResult:
    source_id: str
    platform: str
    handle: str
    status: str
    posts: int = 0
    observations: int = 0
    unchanged: int = 0
    updated: int = 0
    candidates: int = 0
    offers: int = 0
    sold_events: int = 0
    active_offers: int = 0
    rejected: int = 0
    rejection_reasons: Optional[Dict[str, int]] = None
    error: str = ""
    # Сбой фото не отменяет успешный текстовый сбор, но виден отдельно (FA69-02)
    media_attempted: int = 0
    media_fetched: int = 0
    media_failed: int = 0
    model_failed: int = 0
    media_error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "platform": self.platform,
            "handle": self.handle,
            "status": self.status,
            "posts": self.posts,
            "observations": self.observations,
            "unchanged": self.unchanged,
            "updated": self.updated,
            "candidates": self.candidates,
            "offers": self.offers,
            "sold_events": self.sold_events,
            "active_offers": self.active_offers,
            "rejected": self.rejected,
            "rejection_reasons": dict(self.rejection_reasons or {}),
            "error": self.error,
            "media_attempted": self.media_attempted,
            "media_fetched": self.media_fetched,
            "media_failed": self.media_failed,
            "model_failed": self.model_failed,
            "media_error": self.media_error,
        }


def _ingest_error_text(exc: BaseException) -> str:
    """Текст ошибки без секретов: только тип и короткое сообщение коннектора."""
    if isinstance(exc, ConnectorRateLimited):
        return f"RATE_LIMITED: {exc}"
    if isinstance(exc, ConnectorUnavailable):
        return f"UNAVAILABLE: {exc}"
    return f"ERROR: {type(exc).__name__}"


def _backfill_missing_offer_media(
    conn: Any,
    observation: Any,
    media_store: Any,
    media_report: MediaReport,
    media_fetcher: Optional[Any] = None,
    now_iso: Optional[str] = None,
) -> int:
    """TG-30: идемпотентная медиа-догрузка для уже импортированных постов (4mobile из v7.0.8,
    временные 503/timeout, частичные альбомы, удалённые локальные файлы).

    НЕ меняет price, old_price, observed_at, expires_at, offer.id, external_sku и историю цен!
    При полном наличии всех локальных файлов выполняет 0 скачиваний.
    """
    import json as _json
    from datetime import datetime, timedelta, timezone
    from domain.models import utc_now_iso
    from domain.social_media import MAX_IMAGES_PER_OFFER

    urls = list(getattr(observation, "media_urls", None) or [])[:MAX_IMAGES_PER_OFFER]
    if not urls or media_store is None:
        return 0
    channel_id = str(getattr(observation, "channel_id", "") or "")
    post_id = str(getattr(observation, "post_id", "") or "")
    if not channel_id or not post_id:
        return 0

    meta = getattr(observation, "raw_metadata", None) or {}
    orig_ns = str(meta.get("original_namespace") or meta.get("handle") or "").strip().lower()
    orig_pid = str(meta.get("original_post_id") or "").strip()
    inst_post = f"post:{post_id}"
    cls_prefix = f"cls:{orig_ns}:{orig_pid}:%" if (orig_ns and orig_pid) else ""

    if cls_prefix:
        rows = conn.execute(
            """
            SELECT id, image_url, raw_payload_json FROM offers
            WHERE channel_id = ? AND is_active = 1
              AND (
                COALESCE(json_extract(raw_payload_json, '$.source_post_id'), '') = ?
                OR COALESCE(json_extract(raw_payload_json, '$.variant.instance_id'), '') = ?
                OR LOWER(COALESCE(json_extract(raw_payload_json, '$.variant_key'), '')) LIKE ?
              )
            """,
            (channel_id, post_id, inst_post, cls_prefix),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT id, image_url, raw_payload_json FROM offers
            WHERE channel_id = ? AND is_active = 1
              AND (
                COALESCE(json_extract(raw_payload_json, '$.source_post_id'), '') = ?
                OR COALESCE(json_extract(raw_payload_json, '$.variant.instance_id'), '') = ?
              )
            """,
            (channel_id, post_id, inst_post),
        ).fetchall()

    # Только одиночный экземпляр (многострочные сводки не получают общую картинку)
    if len(rows) != 1:
        return 0

    row = rows[0]
    oid = row[0]
    raw_pl = row[2]
    try:
        payload = _json.loads(raw_pl) if isinstance(raw_pl, str) and raw_pl.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        payload = {}

    now_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00")) if now_iso else datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)

    # Проверяем существующие валидные локальные файлы на диске
    existing_media = payload.get("media") if isinstance(payload.get("media"), list) else []
    valid_existing = []
    for m in existing_media:
        if not isinstance(m, dict) or not m.get("url"):
            continue
        fname = str(m["url"]).rsplit("/", 1)[-1]
        if media_store.resolve_local_file(fname) is not None:
            valid_existing.append(m)

    if len(valid_existing) >= len(urls):
        return 0  # Все фото уже на диске -> 0 скачиваний

    # Проверяем backoff перед повторной попыткой
    next_retry_str = str(payload.get("media_next_retry_at") or "").strip()
    if next_retry_str:
        try:
            retry_dt = datetime.fromisoformat(next_retry_str.replace("Z", "+00:00"))
            if retry_dt.tzinfo is None:
                retry_dt = retry_dt.replace(tzinfo=timezone.utc)
            if now_dt < retry_dt:
                return 0
        except ValueError:
            pass

    before_failed = media_report.fetch_failed
    cached = media_store.cache_urls_sync(urls, media_report=media_report, fetcher=media_fetcher)
    merged: List[Dict[str, str]] = []
    seen_h = set()
    for item in [*valid_existing, *cached]:
        h = item.get("hash") or item.get("url")
        if h and h not in seen_h:
            seen_h.add(h)
            merged.append(item)

    if len(merged) >= len(urls):
        payload.pop("media_retry_count", None)
        payload.pop("media_next_retry_at", None)
    elif media_report.fetch_failed > before_failed:
        retries = int(payload.get("media_retry_count") or 0) + 1
        backoff_min = min(5 * (2 ** (retries - 1)), 240)
        payload["media_retry_count"] = retries
        payload["media_next_retry_at"] = (now_dt + timedelta(minutes=backoff_min)).isoformat()

    if merged:
        payload["media"] = merged
        new_img = str(merged[0].get("url") or "") or None
        conn.execute(
            "UPDATE offers SET image_url = ?, raw_payload_json = ? WHERE id = ?",
            (new_img, _json.dumps(payload, ensure_ascii=False), oid),
        )
        conn.commit()
        return len(cached)
    elif media_report.fetch_failed > before_failed:
        conn.execute(
            "UPDATE offers SET raw_payload_json = ? WHERE id = ?",
            (_json.dumps(payload, ensure_ascii=False), oid),
        )
        conn.commit()
    return 0


def ingest_source(source: SocialSource,
                  connector: Optional[Any] = None,
                  conn: Optional[Any] = None,
                  now_iso: Optional[str] = None,
                  *,
                  cache_media: bool = True,
                  media_store: Optional[Any] = None,
                  media_fetcher: Optional[Any] = None,
                  use_ai: bool = True,
                  ai_config: Optional[Dict[str, Any]] = None) -> IngestResult:
    """Один проход по источнику. Не бросает исключений коннектора — только фиксирует статус.

    События прохода несут source_id и seller_id источника (S2-E24, V07)."""
    from telemetry import correlation_context
    with correlation_context(source_id=source.id, seller_id=getattr(source, "seller_id", None) or None):
        extra: Dict[str, Any] = {}
        if not cache_media:
            extra["cache_media"] = False
        if media_store is not None:
            extra["media_store"] = media_store
        if media_fetcher is not None:
            extra["media_fetcher"] = media_fetcher
        if not use_ai:
            extra["use_ai"] = False
        if ai_config is not None:
            extra["ai_config"] = ai_config
        return _ingest_source(
            source,
            connector=connector,
            conn=conn,
            now_iso=now_iso,
            **extra,
        )


def _ingest_source(source: SocialSource,
                   connector: Optional[Any] = None,
                   conn: Optional[Any] = None,
                   now_iso: Optional[str] = None,
                   *,
                   cache_media: bool = True,
                   media_store: Optional[Any] = None,
                   media_fetcher: Optional[Any] = None,
                   use_ai: bool = True,
                   ai_config: Optional[Dict[str, Any]] = None) -> IngestResult:
    result = IngestResult(
        source_id=source.id, platform=source.platform, handle=source.handle,
        status=IngestStatus.ERROR)
    if not source.enabled:
        result.status = IngestStatus.DISABLED
        return result

    owns_connection = conn is None
    if owns_connection:
        from database import get_connection
        conn = get_connection()
    try:
        sources = SocialSourceRepository(conn)
        observations_repo = ContentObservationRepository(conn)
        active_connector = connector or build_connector(source.platform)

        max_pages = max(1, min(int(getattr(source, "max_pages", 1) or 1), 5))
        if max_pages > 1 and source.platform == "telegram":
            try:
                posts = active_connector.fetch(source.handle, max_pages=max_pages)
            except TypeError:
                posts = active_connector.fetch(source.handle)
        else:
            posts = active_connector.fetch(source.handle)
        result.posts = len(posts)
        observations = posts_to_observations(posts, source, observed_at=now_iso)
        # TG-06 / TG-07: обрабатываем посты в хронологическом порядке (от старых к новым),
        # чтобы исходные объявления, ежедневные сводки и уведомления «ПРОДАНО» шли последовательно.
        observations.sort(
            key=lambda obs: (
                obs.published_at or "",
                int(obs.post_id) if str(obs.post_id or "").isdigit() else 0,
                str(obs.post_id or ""),
            )
        )

        from domain.social_pipeline import SocialOfferPipeline
        from domain.social_media import TelegramMediaStore
        pipeline = SocialOfferPipeline(conn)
        active_media_store = media_store or (TelegramMediaStore() if cache_media else None)
        media_report = MediaReport()
        candidate_count = 0
        offer_count = 0
        sold_event_count = 0
        unchanged_count = 0
        updated_count = 0
        rejected_count = 0
        rejection_reasons: Dict[str, int] = {}
        for observation in observations:
            # IG-03/IG-04: повторное чтение неизменённого поста с тем же content_hash
            # НЕ продлевает observed_at и expires_at и не дублирует импорт.
            new_hash = str((observation.raw_metadata or {}).get("content_hash") or "").strip()
            existing = observations_repo.get_by_id(observation.id)
            if existing is not None and new_hash:
                prev_hash = str((existing.raw_metadata or {}).get("content_hash") or "").strip()
                if prev_hash and prev_hash == new_hash:
                    # TG-30: даже при неизменённом тексте/хеше выполняем идемпотентную догрузку
                    # отсутствующих/неполных фото (миграция 4mobile из v7.0.8, retry после 503/timeout).
                    if cache_media and active_media_store is not None and source.platform == "telegram" and observation.media_urls:
                        _backfill_missing_offer_media(
                            conn, observation, active_media_store, media_report,
                            media_fetcher=media_fetcher, now_iso=now_iso,
                        )
                    unchanged_count += 1
                    continue
                updated_count += 1
            # TG-29: штатный сбор в режиме classifieds использует единую ветку с ИИ-фолбэком
            if source.platform == "telegram" and str(getattr(source, "source_mode", "store") or "store").lower() == "classifieds":
                from domain.social_content import SocialContentExtractor
                candidates = SocialContentExtractor.extract_classifieds_candidates(
                    observation, use_ai=use_ai, config=ai_config
                )
            else:
                candidates = observations_repo.extract_candidates(observation)
            # TG-24: учёт отклонённых постов барахолки
            rej = (observation.raw_metadata or {}).get("classifieds_rejection")
            if isinstance(rej, dict) and rej.get("reason"):
                rejected_count += 1
                rc = str(rej["reason"])
                rejection_reasons[rc] = rejection_reasons.get(rc, 0) + 1
            # TG-27: безопасное кеширование фото одиночных Telegram-постов (сбой медиа не блокирует текст)
            if (
                cache_media
                and active_media_store is not None
                and source.platform == "telegram"
                and observation.media_urls
                and len(candidates) == 1
            ):
                before_f = media_report.fetch_failed
                cached_media = active_media_store.cache_urls_sync(
                    observation.media_urls,
                    media_report=media_report,
                    fetcher=media_fetcher,
                )
                obs_meta = dict(observation.raw_metadata or {})
                if cached_media:
                    obs_meta["cached_media"] = cached_media
                if media_report.fetch_failed > before_f:
                    obs_meta["media_fetch_failed"] = True
                observation.raw_metadata = obs_meta
            observations_repo.save_observation(observation)
            candidate_count += len(candidates)
            created_offers = pipeline.process_candidates(observation, candidates)
            conn.commit()
            if (observation.raw_metadata or {}).get("sold_event_handled"):
                sold_event_count += 1
            else:
                offer_count += len(created_offers)
        result.observations = len(observations) - unchanged_count
        result.unchanged = unchanged_count
        result.updated = updated_count
        result.candidates = candidate_count
        result.offers = offer_count
        result.sold_events = sold_event_count
        result.rejected = rejected_count
        result.rejection_reasons = rejection_reasons
        result.media_attempted = media_report.attempted
        result.media_fetched = media_report.fetched
        result.media_failed = media_report.fetch_failed
        result.media_error = media_report.summary()
        if source.channel_id:
            try:
                row = conn.execute(
                    "SELECT COUNT(*) FROM offers WHERE channel_id = ? AND is_active = 1",
                    (source.channel_id,),
                ).fetchone()
                result.active_offers = int(row[0] or 0) if row else 0
            except Exception:
                result.active_offers = 0

        if not posts:
            result.status = IngestStatus.EMPTY
            sources.mark_fetch(source.id, IngestStatus.EMPTY, at=now_iso)
        else:
            result.status = IngestStatus.OK
            sources.mark_fetch(source.id, IngestStatus.OK, at=now_iso)
        return result
    except ConnectorRateLimited as exc:
        result.status = IngestStatus.RATE_LIMITED
        result.error = str(exc)
        SocialSourceRepository(conn).mark_fetch(source.id, IngestStatus.RATE_LIMITED,
                                                result.error, at=now_iso)
        return result
    except ConnectorUnavailable as exc:
        result.status = IngestStatus.ERROR
        result.error = str(exc)
        SocialSourceRepository(conn).mark_fetch(source.id, IngestStatus.ERROR,
                                                result.error, at=now_iso)
        return result
    except Exception as exc:  # источник не должен ронять сбор остальных
        logger.warning("social ingest %s/%s failed: %s", source.platform, source.handle,
                       type(exc).__name__)
        result.status = IngestStatus.ERROR
        result.error = _ingest_error_text(exc)
        try:
            SocialSourceRepository(conn).mark_fetch(source.id, IngestStatus.ERROR,
                                                    result.error, at=now_iso)
        except Exception:
            pass
        return result
    finally:
        if owns_connection:
            conn.close()


async def ingest_source_async(source: SocialSource,
                              connector: Optional[Any] = None,
                              conn: Optional[Any] = None,
                              now_iso: Optional[str] = None,
                              with_vision: bool = True) -> IngestResult:
    """Асинхронный проход по источнику с поддержкой мультимодального Vision по фото."""
    from telemetry import correlation_context
    with correlation_context(source_id=source.id, seller_id=getattr(source, "seller_id", None) or None):
        result = IngestResult(
            source_id=source.id, platform=source.platform, handle=source.handle,
            status=IngestStatus.ERROR)
        if not source.enabled:
            result.status = IngestStatus.DISABLED
            return result

        owns_connection = conn is None
        if owns_connection:
            from database import get_connection
            conn = get_connection()
        try:
            sources = SocialSourceRepository(conn)
            observations_repo = ContentObservationRepository(conn)
            active_connector = connector or build_connector(source.platform)

            posts = await asyncio.to_thread(active_connector.fetch, source.handle)
            result.posts = len(posts)
            observations = posts_to_observations(posts, source, observed_at=now_iso)

            from domain.social_pipeline import SocialOfferPipeline
            pipeline = SocialOfferPipeline(conn)
            candidate_count = 0
            offer_count = 0
            media_report = MediaReport()
            for observation in observations:
                observations_repo.save_observation(observation)
                if with_vision:
                    created_offers = await pipeline.process_observation_async(
                        observation, media_report=media_report)
                else:
                    candidates = observations_repo.extract_candidates(observation)
                    created_offers = pipeline.process_candidates(observation, candidates)
                # Запись не держится открытой, пока следующий пост ждёт ответа модели
                conn.commit()
                offer_count += len(created_offers)
                candidate_count += len(created_offers)

            result.observations = len(observations)
            result.candidates = candidate_count
            result.offers = offer_count
            result.media_attempted = media_report.attempted
            result.media_fetched = media_report.fetched
            result.media_failed = media_report.fetch_failed
            result.model_failed = media_report.model_errors
            result.media_error = media_report.summary()

            if not posts:
                result.status = IngestStatus.EMPTY
                sources.mark_fetch(source.id, IngestStatus.EMPTY, at=now_iso)
            else:
                result.status = IngestStatus.OK
                sources.mark_fetch(source.id, IngestStatus.OK, result.media_error, at=now_iso)
            return result
        except ConnectorRateLimited as exc:
            result.status = IngestStatus.RATE_LIMITED
            result.error = str(exc)
            SocialSourceRepository(conn).mark_fetch(source.id, IngestStatus.RATE_LIMITED,
                                                    result.error, at=now_iso)
            return result
        except ConnectorUnavailable as exc:
            result.status = IngestStatus.ERROR
            result.error = str(exc)
            SocialSourceRepository(conn).mark_fetch(source.id, IngestStatus.ERROR,
                                                    result.error, at=now_iso)
            return result
        except Exception as exc:
            logger.warning("social ingest async %s/%s failed: %s", source.platform, source.handle,
                           type(exc).__name__)
            result.status = IngestStatus.ERROR
            result.error = _ingest_error_text(exc)
            try:
                SocialSourceRepository(conn).mark_fetch(source.id, IngestStatus.ERROR,
                                                        result.error, at=now_iso)
            except Exception:
                pass
            return result
        finally:
            if owns_connection:
                conn.close()


def _source_is_due(source: SocialSource, interval_hours: float, now_dt) -> bool:
    """True, если источник ещё не собирался или с последнего сбора прошло >= interval_hours."""
    if not source.last_fetch_at:
        return True
    try:
        from datetime import datetime, timedelta, timezone
        prev = datetime.fromisoformat(source.last_fetch_at)
        if prev.tzinfo is None:
            prev = prev.replace(tzinfo=timezone.utc)
        else:
            prev = prev.astimezone(timezone.utc)
        return (now_dt - prev) >= timedelta(hours=max(0.1, float(interval_hours)))
    except ValueError:
        return True


async def ingest_due_sources(
    limit: int = 5,
    with_vision: bool = False,
    interval_hours: float = 6.0,
    platform: Optional[str] = None,
) -> List[IngestResult]:
    """Последовательно обходит включённые источники, у которых наступило расписание (по умолчанию 6 ч)."""
    from datetime import datetime, timezone
    from database import get_connection
    from domain.social_connector import SocialPlatform
    now_dt = datetime.now(timezone.utc)
    conn = get_connection()
    try:
        all_enabled = SocialSourceRepository(conn).list_sources(enabled_only=True)
    finally:
        conn.close()

    due = [
        src for src in all_enabled
        if src.platform != SocialPlatform.INSTAGRAM
        and (not platform or src.platform == platform)
        and _source_is_due(src, interval_hours, now_dt)
    ][:max(1, int(limit))]

    results: List[IngestResult] = []
    for source in due:
        if with_vision:
            result = await ingest_source_async(source, with_vision=True)
        else:
            result = await asyncio.to_thread(ingest_source, source)
        results.append(result)
        # Пауза между источниками: не создаём очередь запросов к одной платформе.
        await asyncio.sleep(1.0)
    return results
