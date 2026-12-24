"""Коннекторы Telegram и Instagram (S2-E06, KZ Price Hunter 2.0).

Слой отвечает только за получение и детерминированный разбор публичного контента:
Telegram — публичная веб-превью канала (t.me/s/<handle>), Instagram — Graph API
с бизнес-токеном. Сохранение наблюдений и извлечение предложений — отдельный сервис
social_ingest.py; здесь нет обращений к БД.

Правила этапа:
- контент соцсетей — последний по предпочтению источник каталога (после feed/YML/
  структурированного сайта), поэтому ошибка источника не должна ронять остальные;
- доступ только публичный: никаких логинов, паролей и обхода авторизации;
- токен Instagram берётся из окружения и никогда не попадает в тексты ошибок/логи;
- один пост = один наблюдение с детерминированным id: повторный сбор обновляет
  запись, а не плодит дубликаты.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

from html_soup import make_soup
from domain.models import utc_now_iso
from domain.social_content import ContentObservation, ContentType


class SocialPlatform:
    TELEGRAM = "telegram"
    INSTAGRAM = "instagram"
    ALL = {TELEGRAM, INSTAGRAM}


class ConnectorError(Exception):
    """Базовая ошибка коннектора: источник недоступен или ответ не разобран."""


class ConnectorUnavailable(ConnectorError):
    """Источник закрыт/не найден/нет доступа: повторять немедленно бессмысленно."""


class ConnectorRateLimited(ConnectorError):
    """Источник ответил 429/cooldown: нужно подождать retry_after секунд."""

    def __init__(self, message: str, retry_after: Optional[float] = None):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class FetchedPost:
    """Один пост/сторис, полученный коннектором до сохранения в БД."""

    post_id: str
    text: str = ""
    media_urls: List[str] = field(default_factory=list)
    published_at: Optional[str] = None
    content_type: str = ContentType.POST
    platform: str = ""
    channel_handle: str = ""
    post_url: Optional[str] = None
    reply_to_post_id: Optional[str] = None
    reply_to_text: str = ""
    inline_post_links: Dict[int, str] = field(default_factory=dict)


@dataclass
class SocialSource:
    """Настроенный источник контента: канал Telegram или профиль Instagram."""

    id: str
    platform: str
    handle: str
    url: str = ""
    seller_id: str = ""
    channel_id: str = ""
    city: str = ""
    full_summary_enabled: bool = False
    enabled: bool = True
    last_fetch_at: Optional[str] = None
    last_status: str = "PENDING"
    last_error: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "platform": self.platform,
            "handle": self.handle,
            "url": self.url,
            "seller_id": self.seller_id,
            "channel_id": self.channel_id,
            "city": self.city,
            "full_summary_enabled": bool(self.full_summary_enabled),
            "enabled": self.enabled,
            "last_fetch_at": self.last_fetch_at,
            "last_status": self.last_status,
            "last_error": self.last_error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_row(cls, row: Any) -> "SocialSource":
        row_get = row.get if hasattr(row, "get") else (lambda k, d=None: row[k] if k in row.keys() else d)
        return cls(
            id=row["id"],
            platform=row["platform"],
            handle=row["handle"],
            url=row_get("url") or "",
            seller_id=row_get("seller_id") or "",
            channel_id=row_get("channel_id") or "",
            city=row_get("city") or "",
            full_summary_enabled=bool(row_get("full_summary_enabled", 0)),
            enabled=bool(row_get("enabled", 1)),
            last_fetch_at=row_get("last_fetch_at"),
            last_status=row_get("last_status") or "PENDING",
            last_error=row_get("last_error") or "",
            created_at=row_get("created_at") or utc_now_iso(),
            updated_at=row_get("updated_at") or utc_now_iso(),
        )


def source_id(platform: str, handle: str) -> str:
    """Детерминированный id источника: повторное добавление того же канала не создаёт дубль."""
    digest = hashlib.sha1(f"{platform}|{handle}".encode("utf-8")).hexdigest()[:12]
    return f"src_{platform[:2]}_{digest}"


def observation_id(platform: str, handle: str, post_id: str) -> str:
    """Детерминированный id наблюдения: повторный сбор обновляет пост, а не дублирует его."""
    digest = hashlib.sha1(f"{platform}|{handle}|{post_id}".encode("utf-8")).hexdigest()[:16]
    return f"cobs_{platform[:2]}_{digest}"


def normalize_handle(platform: str, raw: str) -> str:
    """Приводит @handle, URL или числовой Instagram ID к стабильному виду."""
    value = (raw or "").strip()
    if not value:
        raise ValueError("пустой handle источника")
    if "://" in value or value.startswith("t.me/") or value.startswith("www."):
        parsed = urlparse(value if "://" in value else f"https://{value}")
        path = [part for part in parsed.path.split("/") if part and part != "s"]
        value = path[-1] if path else parsed.netloc.split(".")[0]
    value = value.lstrip("@").strip().lower()
    if platform == SocialPlatform.TELEGRAM:
        if not re.fullmatch(r"[a-z0-9_]{2,64}", value):
            raise ValueError(f"некорректный Telegram handle: {raw!r}")
        return value
    if platform == SocialPlatform.INSTAGRAM:
        if not re.fullmatch(r"[a-z0-9._]{2,64}", value):
            raise ValueError(f"некорректный Instagram handle: {raw!r}")
        return value
    raise ValueError(f"неизвестная платформа: {platform!r}")


def telegram_url(handle: str, before: Optional[int] = None) -> str:
    """Публичная веб-превью канала: работает без авторизации и показывает последние посты."""
    suffix = f"?before={int(before)}" if before else ""
    return f"https://t.me/s/{handle}{suffix}"


DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9",
}


def _response_status(response: Any) -> int:
    status = getattr(response, "status_code", None)
    if status is None:
        status = getattr(response, "status", 200)
    return int(status)


def _response_text(response: Any) -> str:
    text = getattr(response, "text", "")
    if callable(text):
        text = text()
    return text or ""


def _retry_after(response: Any) -> Optional[float]:
    headers = getattr(response, "headers", None) or {}
    try:
        return float(headers.get("Retry-After") or headers.get("retry-after"))
    except (TypeError, ValueError):
        return None


def _normalize_timestamp(value: Any) -> Optional[str]:
    """ISO-время из Graph API («+0000», «Z») — к виду, который понимает fromisoformat."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})([+-])(\d{2})(\d{2})", text)
    if match:
        return f"{match.group(1)}{match.group(2)}{match.group(3)}:{match.group(4)}"
    return text


class TelegramChannelConnector:
    """Публичный веб-превью канала Telegram: посты, фото, время публикации."""

    platform = SocialPlatform.TELEGRAM

    def __init__(self, http_get: Optional[Callable[..., Any]] = None):
        self._http_get = http_get

    def _get(self, url: str, **kwargs: Any) -> Any:
        if self._http_get is None:
            from scrapers import http as requests
            return requests.get(url, **kwargs)
        return self._http_get(url, **kwargs)

    def fetch(self, handle: str, before: Optional[int] = None) -> List[FetchedPost]:
        handle = normalize_handle(self.platform, handle)
        response = self._get(telegram_url(handle, before), headers=DEFAULT_HEADERS, timeout=20)
        status = _response_status(response)
        if status == 429:
            raise ConnectorRateLimited("Telegram: слишком много запросов", _retry_after(response))
        if status in (401, 403, 404):
            raise ConnectorUnavailable(f"Telegram: канал недоступен (HTTP {status})")
        if status >= 400:
            raise ConnectorUnavailable(f"Telegram: ошибка источника (HTTP {status})")
        return self.parse_posts(_response_text(response), handle)

    @staticmethod
    def _extract_channel_post_id(href: str, handle: str) -> Optional[str]:
        """Извлекает post_id из ссылки https://t.me/<handle>/<post_id> того же канала."""
        if not href:
            return None
        m = re.search(r"(?:https?://)?(?:t\.me|telegram\.me)/(?:s/)?([A-Za-z0-9_]+)/(\d+)(?:[/?#]|$)", href.strip())
        if not m:
            m = re.match(r"^/([A-Za-z0-9_]+)/(\d+)(?:[/?#]|$)", href.strip())
        if not m:
            return None
        link_handle, linked_id = m.group(1), m.group(2)
        if handle and link_handle.lower() != handle.lower():
            return None
        return linked_id

    @classmethod
    def _extract_inline_post_links(cls, text_node: Any, handle: str) -> Dict[int, str]:
        """TG-07: возвращает карту {line_idx: linked_post_id} для ссылок на посты канала внутри текста."""
        if text_node is None:
            return {}
        anchors = text_node.select("a[href]")
        if not anchors:
            return {}
        has_channel_link = any(cls._extract_channel_post_id(a.get("href") or "", handle) for a in anchors)
        if not has_channel_link:
            return {}
        clone = make_soup(str(text_node))
        for a in clone.select("a[href]"):
            linked_id = cls._extract_channel_post_id(a.get("href") or "", handle)
            if linked_id:
                a.string = f"{a.get_text(' ', strip=True)} __TGPOST_{linked_id}__"
        links: Dict[int, str] = {}
        for idx, line in enumerate(clone.get_text("\n").strip().splitlines()):
            m = re.search(r"__TGPOST_(\d+)__", line)
            if m:
                links[idx] = m.group(1)
        return links

    def parse_posts(self, html: str, handle: str) -> List[FetchedPost]:
        """Разбор страницы t.me/s/<handle>. Пустая страница — пустой список, не ошибка."""
        soup = make_soup(html or "")
        posts: List[FetchedPost] = []
        seen = set()
        for node in soup.select("div.tgme_widget_message"):
            data_post = node.get("data-post") or ""
            if "/" not in data_post:
                continue
            post_id = data_post.split("/", 1)[1].strip()
            if not post_id or post_id in seen:
                continue

            # TG-06: отличаем цитируемое объявление (.tgme_widget_message_reply) от основного текста сообщения.
            reply_node = node.select_one("a.tgme_widget_message_reply, .tgme_widget_message_reply")
            reply_to_post_id = (
                self._extract_channel_post_id(reply_node.get("href") or "", handle)
                if reply_node is not None else None
            )
            reply_to_text = reply_node.get_text(" ", strip=True)[:300] if reply_node is not None else ""

            text_node = node.select_one(".tgme_widget_message_text.js-message_text")
            if text_node is None:
                for cand_node in node.select(".tgme_widget_message_text"):
                    if cand_node.find_parent(class_="tgme_widget_message_reply") is None:
                        text_node = cand_node
                        break
            text = text_node.get_text("\n").strip() if text_node else ""
            inline_post_links = self._extract_inline_post_links(text_node, handle)

            media_urls: List[str] = []
            for photo in node.select(".tgme_widget_message_photo_wrap"):
                if photo.find_parent(class_="tgme_widget_message_reply") is not None:
                    continue
                match = re.search(r"url\((?:'|\")?(.*?)(?:'|\")?\)", photo.get("style") or "")
                if match:
                    media_urls.append(match.group(1).strip())
            for video in node.select(".tgme_widget_message_video_player video"):
                if video.find_parent(class_="tgme_widget_message_reply") is not None:
                    continue
                if video.get("src"):
                    media_urls.append(video["src"])
            if not text and not media_urls:
                continue  # служебное сообщение (подписка, закрепление, без контента)
            time_node = node.select_one("time[datetime]")
            seen.add(post_id)
            posts.append(FetchedPost(
                post_id=post_id,
                text=text,
                media_urls=media_urls,
                published_at=_normalize_timestamp(time_node.get("datetime")) if time_node else None,
                content_type=ContentType.POST,
                platform=self.platform,
                channel_handle=handle,
                post_url=f"https://t.me/{handle}/{post_id}",
                reply_to_post_id=reply_to_post_id,
                reply_to_text=reply_to_text,
                inline_post_links=inline_post_links,
            ))
        return posts

    def check_access(self, handle: str) -> Dict[str, Any]:
        """TG-01: Проверяет доступность публичного Telegram-канала через https://t.me/s/<handle>."""
        try:
            normalized = normalize_handle(self.platform, handle)
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "handle": str(handle or "")}
        url = f"https://t.me/s/{normalized}"
        try:
            posts = self.fetch(normalized)
        except ConnectorRateLimited as exc:
            return {"ok": False, "handle": normalized, "url": url, "error": f"Ограничение запросов: {exc}"}
        except ConnectorUnavailable as exc:
            return {"ok": False, "handle": normalized, "url": url, "error": str(exc)}
        except Exception as exc:
            return {"ok": False, "handle": normalized, "url": url, "error": f"Ошибка чтения: {type(exc).__name__}"}
        latest = posts[-1] if posts else None
        return {
            "ok": True,
            "handle": normalized,
            "url": url,
            "posts_sample": len(posts),
            "latest_post_id": latest.post_id if latest else None,
            "latest_post_at": latest.published_at if latest else None,
            "latest_preview": (latest.text[:240] if latest and latest.text else ""),
        }


class InstagramConnector:
    """Instagram Graph API: медиа/сторис своего бизнес-аккаунта или Business Discovery по @username.

    Поддерживает два официальных режима Graph API (без cookies и обхода авторизации):
    1. Числовой Business ID — прямой запрос `/{user_id}/media` и `/{user_id}/stories`.
    2. `@username` стороннего публичного Business/Creator аккаунта — Business Discovery
       через `INSTAGRAM_OWN_BUSINESS_ID` (`/{own_id}?fields=business_discovery.username(...)`).
    Без токена коннектор явно сообщает «нет доступа», а не изображает пустой каталог.
    """

    platform = SocialPlatform.INSTAGRAM

    def __init__(self, http_get: Optional[Callable[..., Any]] = None,
                 access_token: Optional[str] = None,
                 own_business_id: Optional[str] = None,
                 base_url: str = "https://graph.facebook.com/v23.0"):
        self._http_get = http_get
        self._access_token = access_token
        self._own_business_id = own_business_id
        self.base_url = base_url

    @property
    def access_token(self) -> str:
        return self._access_token if self._access_token is not None else os.environ.get(
            "INSTAGRAM_ACCESS_TOKEN", "")

    @property
    def own_business_id(self) -> str:
        return self._own_business_id if self._own_business_id is not None else os.environ.get(
            "INSTAGRAM_OWN_BUSINESS_ID", "").strip()

    def _get(self, url: str, **kwargs: Any) -> Any:
        if self._http_get is None:
            from scrapers import http as requests
            return requests.get(url, **kwargs)
        return self._http_get(url, **kwargs)

    def fetch(self, handle: str, limit: int = 25) -> List[FetchedPost]:
        return self.fetch_media(handle, limit=limit)

    def fetch_media(self, handle: str, limit: int = 25) -> List[FetchedPost]:
        norm = normalize_handle(self.platform, handle)
        if not norm.isdigit() and self.own_business_id:
            return self.fetch_business_discovery(norm, limit=limit)
        return self._fetch_edge(norm, "media", ContentType.POST, limit)

    def fetch_stories(self, handle: str, limit: int = 25) -> List[FetchedPost]:
        return self._fetch_edge(handle, "stories", ContentType.STORY, limit)

    def fetch_business_discovery(self, username: str, limit: int = 25) -> List[FetchedPost]:
        """Официальный Meta Graph API Business Discovery для стороннего Business/Creator аккаунта."""
        if not self.access_token:
            raise ConnectorUnavailable("Instagram: не задан INSTAGRAM_ACCESS_TOKEN")
        if not self.own_business_id or not self.own_business_id.isdigit():
            raise ConnectorUnavailable("Instagram: не задан числовой INSTAGRAM_OWN_BUSINESS_ID")
        target = normalize_handle(self.platform, username)
        fields = (
            f"business_discovery.username({target})"
            f"{{id,username,name,media.limit({int(limit)})"
            f"{{id,caption,media_type,media_url,permalink,timestamp,children{{id,media_type,media_url}}}}}}"
        )
        url = f"{self.base_url}/{self.own_business_id}?fields={fields}&access_token={self.access_token}"
        response = self._get(url, headers=DEFAULT_HEADERS, timeout=20)
        status = _response_status(response)
        if status == 429:
            raise ConnectorRateLimited("Instagram: лимит Graph API Business Discovery", _retry_after(response))
        if status in (400, 401, 403, 404):
            raise ConnectorUnavailable(
                f"Instagram: аккаунт @{target} недоступен через Business Discovery (HTTP {status}; "
                "аккаунт должен быть публичным Business/Creator)"
            )
        if status >= 400:
            raise ConnectorUnavailable(f"Instagram: ошибка Business Discovery (HTTP {status})")
        payload_text = _response_text(response)
        try:
            payload = json.loads(payload_text) if payload_text else {}
        except json.JSONDecodeError as exc:
            raise ConnectorUnavailable("Instagram: ответ Business Discovery не является JSON") from exc
        bd = payload.get("business_discovery") if isinstance(payload, dict) else None
        if not isinstance(bd, dict):
            raise ConnectorUnavailable(f"Instagram: профиль @{target} не найден в ответе Business Discovery")
        media_block = bd.get("media") if isinstance(bd.get("media"), dict) else {}
        return self.parse_media(media_block, target, content_type=ContentType.POST)

    def check_access(self, handle: str) -> Dict[str, Any]:
        """Проверяет доступность Instagram-источника без записи в БД и без утечки токена."""
        try:
            norm = normalize_handle(self.platform, handle)
        except ValueError as exc:
            return {"ok": False, "mode": "invalid_handle", "handle": handle, "error": str(exc)}
        if not self.access_token:
            return {
                "ok": False,
                "mode": "unconfigured",
                "handle": norm,
                "error": "Не задан INSTAGRAM_ACCESS_TOKEN (работает ручной импорт прайса/скриншота)",
            }
        mode = "direct_id" if norm.isdigit() else ("business_discovery" if self.own_business_id else "missing_own_id")
        try:
            posts = self.fetch_media(norm, limit=5)
            return {
                "ok": True,
                "mode": mode,
                "handle": norm,
                "posts_sample": len(posts),
                "error": "",
            }
        except (ConnectorUnavailable, ConnectorRateLimited) as exc:
            return {"ok": False, "mode": mode, "handle": norm, "posts_sample": 0, "error": str(exc)}

    def _fetch_edge(self, handle: str, edge: str, content_type: str, limit: int) -> List[FetchedPost]:
        if not self.access_token:
            raise ConnectorUnavailable("Instagram: не задан INSTAGRAM_ACCESS_TOKEN")
        user_id = normalize_handle(self.platform, handle)
        if not user_id.isdigit():
            raise ConnectorUnavailable(
                "Instagram: нужен числовой Business ID аккаунта или INSTAGRAM_OWN_BUSINESS_ID для Business Discovery")
        fields = "id,caption,media_url,media_type,timestamp,permalink,children{id,media_type,media_url}"
        url = (f"{self.base_url}/{user_id}/{edge}"
               f"?fields={fields}&limit={int(limit)}&access_token={self.access_token}")
        response = self._get(url, headers=DEFAULT_HEADERS, timeout=20)
        status = _response_status(response)
        if status == 429:
            raise ConnectorRateLimited("Instagram: лимит Graph API", _retry_after(response))
        if status in (400, 401, 403, 404):
            raise ConnectorUnavailable(f"Instagram: нет доступа к {edge} (HTTP {status})")
        if status >= 400:
            raise ConnectorUnavailable(f"Instagram: ошибка источника (HTTP {status})")
        payload_text = _response_text(response)
        try:
            payload = json.loads(payload_text) if payload_text else {}
        except json.JSONDecodeError as exc:
            raise ConnectorUnavailable("Instagram: ответ не является JSON") from exc
        return self.parse_media(payload, user_id, content_type=content_type)

    def parse_media(self, payload: Any, handle: str,
                    content_type: str = ContentType.POST) -> List[FetchedPost]:
        """Разбор ответа Graph API (data: []), в том числе карусели и сторис."""
        items = payload.get("data") if isinstance(payload, dict) else payload
        posts: List[FetchedPost] = []
        seen = set()
        for item in items or []:
            if not isinstance(item, dict):
                continue
            post_id = str(item.get("id") or "").strip()
            if not post_id or post_id in seen:
                continue
            text = (item.get("caption") or "").strip()
            media_urls: List[str] = []
            if item.get("media_url"):
                media_urls.append(item["media_url"])
            children = item.get("children")
            if isinstance(children, dict):
                for child in children.get("data") or []:
                    if isinstance(child, dict) and child.get("media_url"):
                        media_urls.append(child["media_url"])
            if not text and not media_urls:
                continue
            seen.add(post_id)
            posts.append(FetchedPost(
                post_id=post_id,
                text=text,
                media_urls=media_urls,
                published_at=_normalize_timestamp(item.get("timestamp")),
                content_type=content_type,
                platform=self.platform,
                channel_handle=handle,
                post_url=item.get("permalink"),
            ))
        return posts


def build_connector(platform: str, http_get: Optional[Callable[..., Any]] = None):
    """Создаёт коннектор по платформе источника."""
    if platform == SocialPlatform.TELEGRAM:
        return TelegramChannelConnector(http_get=http_get)
    if platform == SocialPlatform.INSTAGRAM:
        return InstagramConnector(http_get=http_get)
    raise ValueError(f"неизвестная платформа: {platform!r}")


def posts_to_observations(
    posts: List[FetchedPost],
    source: SocialSource,
    observed_at: Optional[str] = None,
) -> List[ContentObservation]:
    """Превращает посты коннектора в ContentObservation с детерминированными id и content_hash."""
    from datetime import datetime, timedelta, timezone
    from domain.instagram_price_parser import compute_post_content_hash

    now = observed_at or utc_now_iso()
    observations: List[ContentObservation] = []
    for post in posts:
        platform = post.platform or source.platform
        handle = post.channel_handle or source.handle
        hash_text = post.text or ""
        if post.reply_to_post_id:
            hash_text = f"reply:{post.reply_to_post_id}\n{hash_text}"
        content_hash = compute_post_content_hash(
            hash_text,
            post.media_urls,
            inline_post_links=post.inline_post_links,
        )
        # Для постов Instagram с известной датой публикации задаём автоматический TTL (7 дней),
        # чтобы устаревшие прайсы не висели вечно (IG-04).
        expires_at = None
        if platform == SocialPlatform.INSTAGRAM and post.content_type == ContentType.POST and post.published_at:
            try:
                pub_dt = datetime.fromisoformat(post.published_at)
                if pub_dt.tzinfo is None:
                    pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                expires_at = (pub_dt + timedelta(days=7)).isoformat()
            except ValueError:
                expires_at = None
        observations.append(ContentObservation(
            id=observation_id(platform, handle, post.post_id),
            seller_id=source.seller_id,
            channel_id=source.channel_id,
            content_type=post.content_type,
            post_id=post.post_id,
            text=post.text,
            media_urls=list(post.media_urls),
            published_at=post.published_at,
            observed_at=now,
            expires_at=expires_at,
            raw_metadata={
                "platform": platform,
                "handle": handle,
                "post_url": post.post_url or (f"https://t.me/{handle}/{post.post_id}"
                                              if platform == SocialPlatform.TELEGRAM else ""),
                "source_id": source.id,
                "source_city": (source.city or "").strip(),
                "source_full_summary_enabled": bool(source.full_summary_enabled),
                "content_hash": content_hash,
                **({"reply_to_post_id": post.reply_to_post_id} if post.reply_to_post_id else {}),
                **({"reply_to_text": post.reply_to_text} if post.reply_to_text else {}),
                **({"inline_post_links": {str(k): v for k, v in post.inline_post_links.items()}}
                   if post.inline_post_links else {}),
            },
        ))
    return observations
