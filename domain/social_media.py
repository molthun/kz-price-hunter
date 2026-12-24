"""Контролируемая загрузка фотографий постов перед Vision (FA69-02).

Адрес приходит из чужого контента, поэтому каждый шаг проверяется: схема и порт, публичность адреса
в момент соединения (DNS-ответ проверяет сам резолвер, повторный DNS-запрос его не обойдёт), каждое
перенаправление, тип и размер ответа, настоящее содержимое файла. Перед моделью картинка уменьшается.

В журнал и отчёт попадает только код ошибки: ссылки CDN содержат подписи доступа.
"""

from __future__ import annotations

import asyncio
import io
import ipaddress
import socket
import ssl
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlsplit

import aiohttp
import certifi
from aiohttp.abc import AbstractResolver
from aiohttp.resolver import DefaultResolver

MAX_IMAGES_PER_POST = 3
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
MAX_IMAGE_SIDE = 1600
MAX_REDIRECTS = 3
FETCH_TIMEOUT_SEC = 15
ALLOWED_SCHEMES = {"https"}
ALLOWED_PORTS = {443}
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}


class MediaError(Exception):
    """Фото не получено; code — короткий код без адреса."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class FetchedImage:
    data: bytes
    mime_type: str = "image/jpeg"


@dataclass
class MediaReport:
    """Итог обработки фото за проход; отделён от статуса текстового сбора."""

    attempted: int = 0
    fetched: int = 0
    fetch_failed: int = 0
    model_errors: int = 0
    codes: Counter = field(default_factory=Counter)

    def failed(self, code: str) -> None:
        self.fetch_failed += 1
        self.codes[code] += 1

    def model_failed(self, code: str) -> None:
        self.model_errors += 1
        self.codes[f"model:{code}"] += 1

    def summary(self) -> str:
        if not self.codes:
            return ""
        details = ", ".join(f"{code}×{count}" for code, count in sorted(self.codes.items()))
        return f"MEDIA: фото {self.fetched}/{self.attempted}, ошибки: {details}"


def ip_allowed(host: str) -> bool:
    """Только публичные адреса: внутренняя сеть, localhost и метаданные облака недоступны по ссылке из поста."""
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return address.is_global and not address.is_multicast


class PublicOnlyResolver(AbstractResolver):
    """Проверяет адреса в момент соединения: один непубличный адрес в ответе отменяет всё соединение."""

    def __init__(self) -> None:
        self._resolver = DefaultResolver()

    async def resolve(self, host: str, port: int = 0, family: int = socket.AF_INET) -> List[Dict[str, Any]]:
        answers = await self._resolver.resolve(host, port, family)
        if not answers or not all(ip_allowed(a["host"]) for a in answers):
            raise OSError("media_private_address")
        return answers

    async def close(self) -> None:
        await self._resolver.close()


def check_url(url: str) -> None:
    try:
        parts = urlsplit(str(url))
        port = parts.port
    except ValueError:
        raise MediaError("bad_url") from None
    if parts.scheme.lower() not in ALLOWED_SCHEMES or not parts.hostname:
        raise MediaError("bad_url")
    if parts.username or parts.password:
        raise MediaError("bad_url")
    if port is not None and port not in ALLOWED_PORTS:
        raise MediaError("bad_port")
    try:
        ipaddress.ip_address(parts.hostname)
    except ValueError:
        return                                      # имя проверит резолвер при соединении
    if not ip_allowed(parts.hostname):
        raise MediaError("private_address")


def prepare_image(raw: bytes) -> FetchedImage:
    """Проверяет настоящий формат и размер изображения, уменьшает его и пересохраняет в JPEG."""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ALLOWED_FORMATS:
                raise MediaError("unsupported_format")
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise MediaError("too_many_pixels")
            image.load()
            image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            out = io.BytesIO()
            image.convert("RGB").save(out, format="JPEG", quality=85)
            return FetchedImage(out.getvalue())
    except MediaError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise MediaError("bad_image") from None


async def _download(url: str) -> bytes:
    connector = aiohttp.TCPConnector(resolver=PublicOnlyResolver(),
                                     ssl=ssl.create_default_context(cafile=certifi.where()))
    timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT_SEC)
    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            check_url(current)
            async with session.get(current, allow_redirects=False) as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.headers.get("Location")
                    if not location:
                        raise MediaError("bad_redirect")
                    current = urljoin(current, location)
                    continue
                if response.status != 200:
                    raise MediaError(f"http_{response.status}")
                content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if content_type not in ALLOWED_CONTENT_TYPES:
                    raise MediaError("unsupported_format")
                if (response.content_length or 0) > MAX_IMAGE_BYTES:
                    raise MediaError("too_large")
                body = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    body.extend(chunk)
                    if len(body) > MAX_IMAGE_BYTES:
                        raise MediaError("too_large")
                return bytes(body)
        raise MediaError("too_many_redirects")


async def fetch_image(url: str) -> FetchedImage:
    """Скачивает и готовит фото для модели. Любой сбой — MediaError с кодом, без адреса."""
    try:
        raw = await _download(url)
    except MediaError:
        raise
    except asyncio.TimeoutError:
        raise MediaError("timeout") from None
    except (aiohttp.ClientError, OSError):
        raise MediaError("network") from None
    return await asyncio.to_thread(prepare_image, raw)


# ---------------------------------------------------------------------------
# TG-27: Универсальный безопасный кеш фотографий Telegram (SSRF + дедуп + лимиты)
# ---------------------------------------------------------------------------

import hashlib
import os
import re
from pathlib import Path

TELEGRAM_CDN_SUFFIXES = (".telesco.pe", ".cdn-telegram.org")
MAX_IMAGES_PER_OFFER = 8
THUMB_IMAGE_SIDE = 480
DEFAULT_MEDIA_BUDGET_BYTES = 512 * 1024 * 1024  # 512 MiB
_SAFE_MEDIA_FILENAME_RE = re.compile(r"^[0-9a-f]{64}(?:_thumb)?\.jpg$")


def check_telegram_media_url(url: str) -> None:
    """TG-27 SSRF-проверка: только разрешённые HTTPS-хосты Telegram CDN без приватных IP."""
    check_url(url)
    parts = urlsplit(str(url))
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not any(host.endswith(suf) for suf in TELEGRAM_CDN_SUFFIXES):
        raise MediaError("disallowed_host")


async def _download_telegram_media(url: str) -> bytes:
    """Скачивает фото с Telegram CDN с проверкой каждого редиректа по allowlist и PublicOnlyResolver."""
    connector = aiohttp.TCPConnector(
        resolver=PublicOnlyResolver(),
        ssl=ssl.create_default_context(cafile=certifi.where()),
    )
    timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT_SEC)
    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            check_telegram_media_url(current)
            async with session.get(current, allow_redirects=False) as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.headers.get("Location")
                    if not location:
                        raise MediaError("bad_redirect")
                    current = urljoin(current, location)
                    continue
                if response.status == 429:
                    raise MediaError("http_429")
                if response.status != 200:
                    raise MediaError(f"http_{response.status}")
                content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if content_type not in ALLOWED_CONTENT_TYPES:
                    raise MediaError("unsupported_format")
                if (response.content_length or 0) > MAX_IMAGE_BYTES:
                    raise MediaError("too_large")
                body = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    body.extend(chunk)
                    if len(body) > MAX_IMAGE_BYTES:
                        raise MediaError("too_large")
                return bytes(body)
        raise MediaError("too_many_redirects")


def prepare_image_and_thumb(raw: bytes) -> tuple[bytes, bytes]:
    """Проверяет содержимое изображения через PIL и возвращает (full_jpeg, thumb_jpeg)."""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ALLOWED_FORMATS:
                raise MediaError("unsupported_format")
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise MediaError("too_many_pixels")
            image.load()
            rgb = image.convert("RGB")
            full_img = rgb.copy()
            full_img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            full_out = io.BytesIO()
            full_img.save(full_out, format="JPEG", quality=85)

            thumb_img = rgb.copy()
            thumb_img.thumbnail((THUMB_IMAGE_SIDE, THUMB_IMAGE_SIDE))
            thumb_out = io.BytesIO()
            thumb_img.save(thumb_out, format="JPEG", quality=80)
            return full_out.getvalue(), thumb_out.getvalue()
    except MediaError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise MediaError("bad_image") from None


class TelegramMediaStore:
    """Локальный persistent-кеш фотографий Telegram с дедупликацией по SHA-256 и бюджетом диска."""

    def __init__(self, root_dir: Optional[str] = None, budget_bytes: Optional[int] = None):
        if root_dir:
            self.root = Path(root_dir)
        else:
            data_dir = os.environ.get("DATA_DIR", "data")
            self.root = Path(data_dir) / "media" / "telegram"
        if budget_bytes is not None:
            self.budget_bytes = int(budget_bytes)
        else:
            try:
                mb = int(os.environ.get("TELEGRAM_MEDIA_MAX_MB", "512"))
            except ValueError:
                mb = 512
            self.budget_bytes = max(1, mb) * 1024 * 1024

    def _paths_for_hash(self, digest: str) -> tuple[Path, Path]:
        sub = self.root / digest[:2]
        return sub / f"{digest}.jpg", sub / f"{digest}_thumb.jpg"

    def cache_stats(self) -> Dict[str, Any]:
        if not self.root.exists():
            return {"files": 0, "unique_hashes": 0, "total_bytes": 0, "budget_bytes": self.budget_bytes}
        files = 0
        total_bytes = 0
        hashes = set()
        for p in self.root.rglob("*.jpg"):
            if not p.is_file():
                continue
            files += 1
            try:
                total_bytes += p.stat().st_size
            except OSError:
                pass
            name = p.name
            if name.endswith("_thumb.jpg"):
                hashes.add(name[:-10])
            elif name.endswith(".jpg"):
                hashes.add(name[:-4])
        return {
            "files": files,
            "unique_hashes": len(hashes),
            "total_bytes": total_bytes,
            "budget_bytes": self.budget_bytes,
        }

    def _lock_path(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root / ".media.lock"

    def _with_lock(self, fn):
        import fcntl
        lock_file = self._lock_path()
        with open(lock_file, "a+") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                return fn()
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def store_bytes(self, raw: bytes) -> Dict[str, str]:
        """Валидирует, перекодирует и сохраняет изображение (дедуп по SHA-256, защита от гонок с cleanup)."""
        full_bytes, thumb_bytes = prepare_image_and_thumb(raw)
        digest = hashlib.sha256(full_bytes).hexdigest()
        full_path, thumb_path = self._paths_for_hash(digest)

        def _write():
            if not full_path.exists() or not thumb_path.exists():
                stats = self.cache_stats()
                needed = len(full_bytes) + len(thumb_bytes)
                if stats["total_bytes"] + needed > self.budget_bytes:
                    raise MediaError("disk_budget_exceeded")
                full_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_full = full_path.with_suffix(".tmp")
                tmp_thumb = thumb_path.with_suffix(".tmp")
                tmp_full.write_bytes(full_bytes)
                tmp_thumb.write_bytes(thumb_bytes)
                tmp_full.replace(full_path)
                tmp_thumb.replace(thumb_path)

        self._with_lock(_write)
        return {
            "hash": digest,
            "url": f"/api/media/telegram/{digest}.jpg",
            "thumb_url": f"/api/media/telegram/{digest}_thumb.jpg",
        }

    def resolve_local_file(self, filename: str) -> Optional[Path]:
        """Безопасно разрешает имя файла кеша (без произвольного URL-прокси и path traversal)."""
        name = str(filename or "").strip()
        if not _SAFE_MEDIA_FILENAME_RE.fullmatch(name):
            return None
        digest = name[:64]
        target = (self.root / digest[:2] / name).resolve()
        try:
            target.relative_to(self.root.resolve())
        except ValueError:
            return None
        return target if target.is_file() else None

    async def cache_urls_async(
        self,
        urls: List[str],
        *,
        media_report: Optional[MediaReport] = None,
        fetcher: Optional[Any] = None,
        max_images: int = MAX_IMAGES_PER_OFFER,
    ) -> List[Dict[str, str]]:
        """Загружает и кеширует список фото поста; сбой медиа не бросает исключение наружу."""
        cached: List[Dict[str, str]] = []
        seen_hashes = set()
        limit = max(1, min(int(max_images or MAX_IMAGES_PER_OFFER), MAX_IMAGES_PER_OFFER))
        for raw_url in (urls or [])[:limit]:
            if media_report is not None:
                media_report.attempted += 1
            try:
                if fetcher is not None:
                    res = fetcher(raw_url)
                    raw_bytes = await res if asyncio.iscoroutine(res) else res
                else:
                    raw_bytes = await _download_telegram_media(raw_url)
                item = await asyncio.to_thread(self.store_bytes, raw_bytes)
                if item["hash"] not in seen_hashes:
                    seen_hashes.add(item["hash"])
                    cached.append(item)
                if media_report is not None:
                    media_report.fetched += 1
            except MediaError as exc:
                if media_report is not None:
                    media_report.failed(exc.code)
            except asyncio.TimeoutError:
                if media_report is not None:
                    media_report.failed("timeout")
            except Exception:
                if media_report is not None:
                    media_report.failed("network")
        return cached

    def cache_urls_sync(
        self,
        urls: List[str],
        *,
        media_report: Optional[MediaReport] = None,
        fetcher: Optional[Any] = None,
        max_images: int = MAX_IMAGES_PER_OFFER,
    ) -> List[Dict[str, str]]:
        """Синхронная обёртка для вызова из sync-пайплайна сбора."""
        if not urls:
            return []
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(
                self.cache_urls_async(urls, media_report=media_report, fetcher=fetcher, max_images=max_images)
            )
        # Если уже внутри event loop — запускаем в отдельном потоке с собственным loop
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(
                lambda: asyncio.run(
                    self.cache_urls_async(urls, media_report=media_report, fetcher=fetcher, max_images=max_images)
                )
            ).result()

    def cleanup_orphans(self, conn: Any, *, dry_run: bool = False) -> int:
        """Безопасная уборка непривязанных к предложениям медиафайлов под эксклюзивной блокировкой."""
        if not self.root.exists():
            return 0

        def _do_cleanup() -> int:
            referenced = set()
            rows = conn.execute(
                "SELECT image_url, raw_payload_json FROM offers WHERE image_url LIKE '/api/media/telegram/%' OR raw_payload_json LIKE '%/api/media/telegram/%'"
            ).fetchall()
            hash_re = re.compile(r"/api/media/telegram/([0-9a-f]{64})(?:_thumb)?\.jpg")
            for r in rows:
                for col in (r[0], r[1]):
                    if col:
                        for m in hash_re.finditer(str(col)):
                            referenced.add(m.group(1))
            removed = 0
            for p in list(self.root.rglob("*.jpg")):
                if not p.is_file():
                    continue
                digest = p.name[:64]
                if digest not in referenced:
                    if not dry_run:
                        try:
                            p.unlink()
                            removed += 1
                        except OSError:
                            pass
                    else:
                        removed += 1
            return removed

        return self._with_lock(_do_cleanup)
