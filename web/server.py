from __future__ import annotations
import asyncio
import contextvars
import functools
import concurrent.futures
import gzip
import weakref
import json
import base64
import re
import os
import socket
import uuid
from typing import Dict, Any, List, Optional, Tuple, Set
import datetime
import time
from pathlib import Path
from aiohttp import web
from security_logging import redact_secrets

from config import (
    load_settings,
    save_settings,
    get_scan_interval_seconds,
    get_bot_token,
    get_candidate_settings,
    legacy_user_settings,
    validate_user_settings,
    ADMIN_TELEGRAM_IDS,
    DEV_ADMIN_ID,
    ALLOW_DEV_LOGIN,
    SHOP_KEYS,
    CITIES_KZ,
    DNS_CATEGORIES,
    SHOPKZ_CATEGORIES,
    TECHNODOM_CATEGORIES,
    FORCECOM_CATEGORIES,
    SULPAK_CATEGORIES,
    MECHTA_CATEGORIES,
    ALSER_CATEGORIES,
    EVRIKA_CATEGORIES,
    MOON_CATEGORIES,
    KASPI_CATEGORIES,
    FOURMOBILE_CATEGORIES,
    FLIP_CATEGORIES,
    HALYK_CATEGORIES,
    TGRAD_CATEGORIES,
    ANTS_CATEGORIES,
    ITMAG_CATEGORIES,
    ISPACE_CATEGORIES,
    FORTE_CATEGORIES,
    VKUSMART_CATEGORIES,
    TWELVE_MONTHS_CATEGORIES,
    ZETA_CATEGORIES,
    KOMFORT_CATEGORIES,
    LEMANA_PRO_CATEGORIES,
    ARBUZ_CATEGORIES,
    MASTEROK_CATEGORIES,
    MAGNUM_CATEGORIES,
    INTERTOP_CATEGORIES,
    KARI_CATEGORIES,
    MARWIN_CATEGORIES,
    ITEKA_CATEGORIES,
    MEBEL_CATEGORIES,
    DETMIR_CATEGORIES,
    ASKONA_CATEGORIES,
    ZOOMARKET_CATEGORIES,
    PLANETA_CATEGORIES,
    KIMEX_CATEGORIES,
    EUROPHARMA_CATEGORIES,
    FRENCH_HOUSE_CATEGORIES,
    PULSER_CATEGORIES,
    ALSTYLE_CATEGORIES,
    OLX_CATEGORIES,
    KASPI_OBYAV_CATEGORIES,
    BREEZY_CATEGORIES,
    MASTER_CATEGORIES,
    get_wave_plan,
    get_wave_interval_seconds,
    CYCLE_BUDGET_HOURS,
    DEFAULT_HOT_CATEGORIES
)
from version import get_version_info
from database import (
    init_db,
    reconcile_source,
    get_source_baseline,
    record_source_scan,
    notifications_muted,
    acquire_scheduler_lease,
    release_scheduler_lease,
    get_metadata,
    set_metadata,
    notification_stats,
    get_stats,
    get_alerts,
    dismiss_alert,
    get_products_list,
    get_products_count,
    get_product_by_id,
    was_alert_sent_recently,
    record_alert,
    record_shop_scan_start,
    record_shop_scan_result,
    get_stale_shops,
    get_shops_scan_report,
    upsert_telegram_user,
    save_user_settings,
    replace_user_settings,
    list_users,
    get_user,
    set_user_blocked,
    create_session,
    delete_session,
    create_bot_auth_token,
    claim_bot_auth_token
)
from detector import check_anomaly, check_market_arbitrage
from offer_identity import assign_offer_ids
from scrapers.flip import FlipScraper
from scrapers.halyk import HalykScraper
from scrapers.tgrad import TgradScraper
from scrapers.ants import AntsScraper
from scrapers.itmag import ItmagScraper
from scrapers.ispace import ISpaceScraper
from scrapers.dns import DNSScraper
from scrapers.shopkz import ShopKzScraper
from scrapers.technodom import TechnodomScraper
from scrapers.forcecom import ForcecomScraper
from scrapers.sulpak import SulpakScraper
from scrapers.mechta import MechtaScraper
from scrapers.alser import AlserScraper
from scrapers.evrika import EvrikaScraper
from scrapers.moon import MoonScraper
from scrapers.kaspi import KaspiScraper
from scrapers.fourmobile import FourMobileScraper
from scrapers.fortemarket import ForteMarketScraper
from scrapers.vkusmart import VkusmartScraper
from scrapers.twelve_months import TwelveMonthsScraper
from scrapers.zeta import ZetaScraper
from scrapers.komfort import KomfortScraper
from scrapers.lemanapro import LemanaProScraper
from scrapers.arbuz import ArbuzScraper
from scrapers.masterok import MasterOkScraper
from scrapers.magnum import MagnumScraper
from scrapers.intertop import IntertopScraper
from scrapers.kari import KariScraper
from scrapers.marwin import MarwinScraper
from scrapers.iteka import ITekaScraper
from scrapers.mebel import MebelScraper
from scrapers.detmir import DetmirScraper
from scrapers.askona import AskonaScraper
from scrapers.zoomarket import ZooMarketScraper
from scrapers.planeta import PlanetaScraper
from scrapers.kimex import KimexScraper
from scrapers.europharma import EuropharmaScraper
from scrapers.french_house import FrenchHouseScraper
from scrapers.pulser import PulserScraper
from scrapers.alstyle import AlStyleScraper
from scrapers.olx import OlxScraper
from scrapers.kaspi_obyav import KaspiObyavScraper
from scrapers.breezy import BreezyScraper
from search_engine import get_best_price_summary
import ai_service
import data_quality
from config import get_ai_config, MAINTENANCE_DEV_MODE
from notifier import prepare_deliveries, notification_worker, telegram_api
from log_manager import install_log_interceptor, log_buffer
from auth import (
    SESSION_COOKIE,
    auth_middleware,
    require_login,
    require_admin,
    is_admin,
    is_confirmed_user,
    access_state,
    user_settings_for,
    verify_telegram_auth,
    verify_telegram_webapp_data,
    set_session_cookie,
    clear_session_cookie,
    dev_login_allowed,
    browser_read_action_allowed,
    client_ip,
    get_bot_username,
    RateLimiter
)

# Инициализируем перехватчик консольного вывода для веб-логов
install_log_interceptor()

from bounded_cache import BoundedTTLCache

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "web" / "templates"

# Ниже этого размера gzip-обёртка только добавляет заголовки и не экономит трафик.
GZIP_MIN_BYTES = 1024

# Глобальное состояние сканирования
scan_state = {
    "is_running": False,
    "current_shop": "",
    "current_category": "",
    "current_step": 0,
    "total_steps": 0,
    "progress_pct": 0,
    "total_scanned": 0,
    "anomalies_found": 0,
    "last_completed": None,
    "error": None,
    "scan_type": "manual",  # "manual", "auto", "category"
    "target_categories": None,
    "wave_info": None,
    # S2-E15/E17: последний план Adaptive Scheduler 2.0 (shadow по умолчанию)
    "adaptive_plan": None,
}

# Состояние ротации волн
wave_state = {
    "current_wave_index": 0,
    "current_cycle": 1,
    "last_wave_categories": [],
    "next_wave_categories": [],
    "cycle_budget_hours": CYCLE_BUDGET_HOURS,
}

# Прямой опрос магазинов создает нагрузку на их сайты — ограничиваем частоту
live_search_limiter = RateLimiter(max_calls=10, period=600)   # на пользователя
search_limiter = RateLimiter(max_calls=60, period=60)         # на IP
consultant_limiter = RateLimiter(max_calls=10, period=60)
telegram_test_limiter = RateLimiter(max_calls=3, period=60)
auth_limiter = RateLimiter(max_calls=20, period=600)          # на IP

routes = web.RouteTableDef()

def _int_param(request, name, default, minimum=0, maximum=None):
    try:
        value = int(request.query.get(name, default))
    except (TypeError, ValueError):
        value = default
    value = max(minimum, value)
    return min(value, maximum) if maximum is not None else value

def _public_user(user):
    if not user:
        return None
    photo = user.get("photo_url")
    if not photo and user.get("username"):
        photo = f"https://t.me/i/userpic/320/{user['username']}.jpg"
    return {
        "id": user["id"],
        "username": user.get("username"),
        "first_name": user.get("first_name"),
        "last_name": user.get("last_name"),
        "photo_url": photo,
        "is_admin": is_admin(user),
        "is_confirmed": is_confirmed_user(user),
        "bot_blocked": bool(user.get("bot_blocked") or user.get("bot_blocked_at")),
    }

_HTML_TEMPLATE_CACHE: Dict[str, Tuple[int, bytes]] = {}
_SPLIT_SHELL_CACHE: Dict[str, Any] = {}
_SITEMAP_CACHE: Dict[str, Tuple[float, str]] = {}
_FAVICON_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    b'<rect width="64" height="64" rx="14" fill="#0f172a"/>'
    b'<circle cx="32" cy="32" r="20" fill="none" stroke="#3b82f6" stroke-width="5"/>'
    b'<circle cx="32" cy="32" r="10" fill="none" stroke="#60a5fa" stroke-width="4"/>'
    b'<circle cx="32" cy="32" r="4" fill="#f59e0b"/>'
    b'</svg>'
)
_MANIFEST_JSON = json.dumps({
    "name": "KZ Price Hunter — Поиск лучших цен в Казахстане",
    "short_name": "Price Hunter",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#0f172a",
    "theme_color": "#0f172a",
    "lang": "ru",
    "icons": [
        {"src": "/favicon.ico", "sizes": "any", "type": "image/svg+xml"}
    ],
}, ensure_ascii=False).encode("utf-8")
_NOT_FOUND_HTML = (
    "<!DOCTYPE html><html lang=\"ru\"><head><meta charset=\"UTF-8\">"
    "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
    "<meta name=\"theme-color\" content=\"#0f172a\">"
    "<title>404 — Страница не найдена · KZ Price Hunter</title>"
    "<style>body{margin:0;font-family:system-ui,-apple-system,sans-serif;background:#0f172a;color:#e2e8f0;"
    "display:flex;align-items:center;justify-content:center;min-height:100vh;padding:20px;box-sizing:border-box}"
    ".box{max-width:480px;width:100%;background:#1e293b;border:1px solid #334155;border-radius:16px;padding:32px;text-align:center}"
    "h1{margin:0 0 12px;font-size:1.6rem}p{color:#94a3b8;line-height:1.5;margin:0 0 20px}"
    "form{display:flex;gap:8px;margin-bottom:20px}input{flex:1;padding:10px 14px;border-radius:10px;border:1px solid #475569;"
    "background:#0f172a;color:#f8fafc;font-size:1rem}button{padding:10px 18px;border-radius:10px;border:none;background:#2563eb;"
    "color:#fff;font-weight:600;cursor:pointer}.links{display:flex;gap:14px;justify-content:center;flex-wrap:wrap}"
    "a{color:#60a5fa;text-decoration:none;font-size:.95rem}a:hover{text-decoration:underline}</style></head>"
    "<body><main class=\"box\"><h1>404 — Страница не найдена</h1>"
    "<p>Похоже, эта ссылка устарела или была введена с ошибкой. Попробуйте найти товар через поиск:</p>"
    "<form action=\"/search\" method=\"get\"><input type=\"search\" name=\"q\" placeholder=\"Например, iPhone 16 или MacBook Air\" required>"
    "<button type=\"submit\">Найти</button></form>"
    "<div class=\"links\"><a href=\"/\">Главная</a><a href=\"/deals\">Скидки</a>"
    "<a href=\"/partner\">Кабинет магазина</a><a href=\"/privacy\">Конфиденциальность</a></div></main></body></html>"
)


def _get_split_search_first() -> Dict[str, Any]:
    """Извлекает монолитные <style> (~163 КБ) и главный <script> (~417 КБ) из search_first.html
    в хэшируемые ассеты /static/app.<hash>.css и /static/app.<hash>.js с immutable-кэшем (P2-11),
    сохраняя исходный search_first.html на диске для всех существующих тестов."""
    import hashlib
    path = TEMPLATES_DIR / "search_first.html"
    mtime_ns = path.stat().st_mtime_ns
    if _SPLIT_SHELL_CACHE.get("mtime_ns") == mtime_ns:
        return _SPLIT_SHELL_CACHE

    raw_html = path.read_text(encoding="utf-8")
    css_bytes = b""
    js_bytes = b""
    css_hash = ""
    js_hash = ""
    shell = raw_html

    # 1. Вырезаем единственный крупный блок <style>...</style> (> 10 КБ)
    m_css = re.search(r"<style>(.*?)</style>", shell, re.S)
    if m_css and len(m_css.group(1)) > 10000:
        css_bytes = m_css.group(1).encode("utf-8")
        css_hash = hashlib.sha256(css_bytes).hexdigest()[:12]
        shell = (
            shell[:m_css.start()]
            + f'<link rel="stylesheet" href="/assets/app.{css_hash}.css">'
            + shell[m_css.end():]
        )

    # 2. Вырезаем последний крупный блок <script>...</script> (> 50 КБ)
    matches = list(re.finditer(r"<script>(.*?)</script>", shell, re.S))
    if matches:
        m_js = max(matches, key=lambda m: len(m.group(1)))
        if len(m_js.group(1)) > 50000:
            js_bytes = m_js.group(1).encode("utf-8")
            js_hash = hashlib.sha256(js_bytes).hexdigest()[:12]
            shell = (
                shell[:m_js.start()]
                + f'<script src="/assets/app.{js_hash}.js"></script>'
                + shell[m_js.end():]
            )

    _SPLIT_SHELL_CACHE.clear()
    _SPLIT_SHELL_CACHE.update({
        "mtime_ns": mtime_ns,
        "shell_str": shell,
        "shell_bytes": shell.encode("utf-8"),
        "css_hash": css_hash,
        "css_bytes": css_bytes,
        "js_hash": js_hash,
        "js_bytes": js_bytes,
    })
    return _SPLIT_SHELL_CACHE


@routes.get("/assets/app.{asset_hash}.css")
async def split_app_css_handler(request):
    bundle = _get_split_search_first()
    if not bundle.get("css_bytes") or request.match_info.get("asset_hash") != bundle.get("css_hash"):
        raise web.HTTPNotFound()
    return web.Response(
        body=bundle["css_bytes"],
        content_type="text/css",
        charset="utf-8",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@routes.get("/assets/app.{asset_hash}.js")
async def split_app_js_handler(request):
    bundle = _get_split_search_first()
    if not bundle.get("js_bytes") or request.match_info.get("asset_hash") != bundle.get("js_hash"):
        raise web.HTTPNotFound()
    return web.Response(
        body=bundle["js_bytes"],
        content_type="application/javascript",
        charset="utf-8",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


def _html_template_response(filename: str, cache_control: str = "public, max-age=300, must-revalidate") -> web.Response:
    """Читает HTML-шаблон с кэшированием по mtime и отдаёт web.Response (сжимается gzip_middleware)."""
    if filename == "search_first.html":
        bundle = _get_split_search_first()
        return web.Response(
            body=bundle["shell_bytes"],
            content_type="text/html",
            charset="utf-8",
            headers={"Cache-Control": cache_control},
        )
    path = TEMPLATES_DIR / filename
    st = path.stat()
    mtime_ns = st.st_mtime_ns
    cached = _HTML_TEMPLATE_CACHE.get(filename)
    if cached and cached[0] == mtime_ns:
        body = cached[1]
    else:
        body = path.read_bytes()
        _HTML_TEMPLATE_CACHE[filename] = (mtime_ns, body)
    return web.Response(
        body=body,
        content_type="text/html",
        charset="utf-8",
        headers={"Cache-Control": cache_control},
    )


def _public_base_url(request: web.Request) -> str:
    host = (request.headers.get("X-Forwarded-Host") or request.host or "shop.bogdanets.kz").split(",")[0].strip()
    proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "http").split(",")[0].strip()
    if host.endswith(".kz") or host.endswith(".ru"):
        proto = "https"
    return f"{proto}://{host}"


@routes.get("/robots.txt")
async def robots_txt_handler(request):
    base = _public_base_url(request)
    txt = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /admin\n"
        "Disallow: /api/\n"
        f"Sitemap: {base}/sitemap.xml\n"
    )
    return web.Response(text=txt, content_type="text/plain", charset="utf-8", headers={"Cache-Control": "public, max-age=3600"})


@routes.get("/sitemap.xml")
async def sitemap_xml_handler(request):
    from xml.sax.saxutils import escape as _xml_escape
    base = _public_base_url(request)
    now_ts = time.monotonic()
    cached = _SITEMAP_CACHE.get(base)
    if cached and (now_ts - cached[0]) < 600:
        return web.Response(text=cached[1], content_type="application/xml", charset="utf-8", headers={"Cache-Control": "public, max-age=600"})

    def _build_sitemap() -> str:
        from database import get_connection
        urls = [
            (f"{base}/", None, "daily", "1.0"),
            (f"{base}/deals", None, "hourly", "0.9"),
            (f"{base}/partner", None, "weekly", "0.6"),
            (f"{base}/privacy", None, "monthly", "0.3"),
        ]
        conn = get_connection()
        try:
            for (cid,) in conn.execute("SELECT id FROM categories WHERE is_active = 1 ORDER BY search_priority DESC LIMIT 120").fetchall():
                urls.append((f"{base}/search?cat={cid}", None, "daily", "0.8"))
            for pid, upd in conn.execute(
                """SELECT p.id, MAX(o.updated_at) AS upd
                   FROM canonical_products p
                   JOIN offers o ON o.product_id = p.id AND o.is_active = 1
                   GROUP BY p.id
                   ORDER BY COUNT(DISTINCT o.seller_id) DESC, upd DESC
                   LIMIT 200"""
            ).fetchall():
                lastmod = str(upd)[:10] if upd else None
                urls.append((f"{base}/product/{pid}", lastmod, "daily", "0.7"))
        finally:
            conn.close()
        parts = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        for loc, lastmod, freq, prio in urls:
            lm = f"<lastmod>{_xml_escape(lastmod)}</lastmod>" if lastmod else ""
            parts.append(f"<url><loc>{_xml_escape(loc)}</loc>{lm}<changefreq>{freq}</changefreq><priority>{prio}</priority></url>")
        parts.append("</urlset>")
        return "\n".join(parts)

    xml_text = await run_db(_build_sitemap)
    _SITEMAP_CACHE[base] = (now_ts, xml_text)
    return web.Response(text=xml_text, content_type="application/xml", charset="utf-8", headers={"Cache-Control": "public, max-age=600"})


@routes.get("/favicon.ico")
async def favicon_handler(request):
    return web.Response(body=_FAVICON_SVG, content_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


@routes.get("/manifest.json")
async def manifest_handler(request):
    return web.Response(body=_MANIFEST_JSON, content_type="application/manifest+json", charset="utf-8", headers={"Cache-Control": "public, max-age=86400"})


@routes.get("/")
async def index_handler(request):
    """Покупательская главная страница Search-first (единый интерфейс, legacy отключён)."""
    return _html_template_response("search_first.html")

@routes.get("/dashboard")
async def dashboard_handler(request):
    """Старая панель /dashboard выведена из эксплуатации: редирект в /admin (админ) или /."""
    if is_admin(request.get("user")):
        raise web.HTTPFound("/admin")
    raise web.HTTPFound("/")

@routes.get("/admin")
async def admin_page_handler(request):
    """Страница администрирования сервиса: только для админов, остальных возвращает на сайт."""
    if not is_admin(request.get("user")):
        raise web.HTTPFound("/")
    return _html_template_response("admin.html", cache_control="no-store")


@routes.get("/partner")
async def partner_page_handler(request):
    """Кабинет магазина (/partner): управление присутствием в каталоге, opt-out и загрузка прайсов."""
    return _html_template_response("partner.html")

@routes.get("/search")
async def search_page_handler(request):
    """Страница поисковой выдачи с фильтрами и пагинацией (KZPH-G3-01)."""
    return _html_template_response("search_first.html")

@routes.get("/offer/{offer_id}")
async def offer_page_handler(request):
    return _html_template_response("search_first.html")

@routes.get("/product/{product_id}")
async def product_page_handler(request):
    """Каноническая страница товара с серверным SSR/prerender (title, OG, canonical, JSON-LD Product, H1) — P2-12."""
    import html as _html
    pid = (request.match_info.get("product_id") or "").strip()
    if not pid or len(pid) > 128:
        return _html_template_response("search_first.html")

    def _fetch_ssr_product(product_id: str) -> Optional[Dict[str, Any]]:
        from database import get_connection
        conn = get_connection()
        try:
            row = conn.execute(
                """SELECT p.id, p.title, p.brand, p.category, p.image_url, p.description,
                          MIN(o.price) AS min_price, MAX(o.price) AS max_price,
                          COUNT(DISTINCT o.id) AS offers_count,
                          MAX(o.image_url) AS offer_image
                   FROM canonical_products p
                   LEFT JOIN offers o ON o.product_id = p.id AND o.is_active = 1 AND o.price > 0
                   WHERE p.id = ?
                   GROUP BY p.id""",
                (product_id,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    prod = await run_db(_fetch_ssr_product, pid)
    if not prod:
        return _html_template_response("search_first.html")

    bundle = _get_split_search_first()
    shell = bundle["shell_str"]
    base = _public_base_url(request)
    url = f"{base}/product/{pid}"
    title = str(prod.get("title") or "Товар").strip()
    min_price = prod.get("min_price")
    max_price = prod.get("max_price") or min_price
    offers_cnt = int(prod.get("offers_count") or 0)
    price_str = f"{int(round(float(min_price))):,}".replace(",", " ") if min_price else ""
    page_title = f"{title} — купить от {price_str} ₸ · KZ Price Hunter" if price_str else f"{title} · KZ Price Hunter"
    desc_raw = (prod.get("description") or "").strip()
    if desc_raw:
        meta_desc = desc_raw[:160]
    elif price_str:
        meta_desc = f"{title} — сравнение цен в {max(1, offers_cnt)} магазинах Казахстана, от {price_str} ₸."
    else:
        meta_desc = f"{title} — сравнение цен и предложений магазинов Казахстана."
    img = (prod.get("image_url") or prod.get("offer_image") or f"{base}/favicon.ico").strip()

    esc_title = _html.escape(title, quote=True)
    esc_page_title = _html.escape(page_title, quote=True)
    esc_desc = _html.escape(meta_desc, quote=True)
    esc_url = _html.escape(url, quote=True)
    esc_img = _html.escape(img, quote=True)

    ld_obj: Dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": title,
        "url": url,
        "image": img,
        "description": meta_desc,
    }
    if prod.get("brand"):
        ld_obj["brand"] = {"@type": "Brand", "name": str(prod["brand"])}
    if prod.get("category"):
        ld_obj["category"] = str(prod["category"])
    if min_price:
        ld_obj["offers"] = {
            "@type": "AggregateOffer",
            "lowPrice": int(round(float(min_price))),
            "highPrice": int(round(float(max_price))),
            "offerCount": max(1, offers_cnt),
            "priceCurrency": "KZT",
            "availability": "https://schema.org/InStock",
        }
    ld_json = json.dumps(ld_obj, ensure_ascii=False).replace("</", "<\\/")

    shell = re.sub(r"<title>.*?</title>", f"<title>{esc_page_title}</title>", shell, count=1, flags=re.S)
    shell = re.sub(r'<meta name="description" content="[^"]*">', f'<meta name="description" content="{esc_desc}">', shell, count=1)
    shell = re.sub(r'<link rel="canonical" href="[^"]*">', f'<link rel="canonical" href="{esc_url}">', shell, count=1)
    shell = re.sub(r'<meta property="og:type" content="[^"]*">', '<meta property="og:type" content="product">', shell, count=1)
    shell = re.sub(r'<meta property="og:title" content="[^"]*">', f'<meta property="og:title" content="{esc_page_title}">', shell, count=1)
    shell = re.sub(r'<meta property="og:description" content="[^"]*">', f'<meta property="og:description" content="{esc_desc}">', shell, count=1)
    shell = re.sub(r'<meta property="og:url" content="[^"]*">', f'<meta property="og:url" content="{esc_url}">', shell, count=1)
    shell = re.sub(r'<meta property="og:image" content="[^"]*">', f'<meta property="og:image" content="{esc_img}">', shell, count=1)
    shell = re.sub(
        r'<script type="application/ld\+json">.*?</script>',
        f'<script type="application/ld+json">{ld_json}</script>',
        shell,
        count=1,
        flags=re.S,
    )
    shell = shell.replace(
        '<h1 class="hero-title">Найдите лучшие цены на товары в Казахстане</h1>',
        f'<h1 class="hero-title">{esc_title}</h1>',
        1,
    )
    return web.Response(
        text=shell,
        content_type="text/html",
        charset="utf-8",
        headers={"Cache-Control": "public, max-age=300, must-revalidate"},
    )

@routes.get("/deals")
@routes.get("/deals-v1")
@routes.get("/deals-v2")
@routes.get("/deals-v3")
@routes.get("/deals/v1")
@routes.get("/deals/v2")
@routes.get("/deals/v3")
async def deals_page_handler(request):
    """Полноэкранная вертикальная лента скидок в стиле Reels (KZPH-G4-01)."""
    return _html_template_response("search_first.html")

@routes.get("/favorites")
async def favorites_page_handler(request):
    """Страница сохранённых товаров и скидок (KZPH-G5-01)."""
    return _html_template_response("search_first.html")

@routes.get("/profile")
async def profile_page_handler(request):
    """Страница профиля пользователя, наблюдений и настроек (KZPH-G5-03)."""
    return _html_template_response("search_first.html")

@routes.get("/privacy")
async def privacy_handler(request):
    return _html_template_response("privacy.html")

# Выделенный пул потоков для коротких DB/API операций, изолированный от тяжелого сетевого IO скраперов (B01)
_db_executor = concurrent.futures.ThreadPoolExecutor(max_workers=16, thread_name_prefix="kzph-db")

async def run_db(func, *args):
    """Выполняет операцию с SQLite в выделенном пуле потоков базы данных, не блокируя event loop.

    run_in_executor, в отличие от asyncio.to_thread, контекст не переносит: без copy_context
    события из пула теряли request_id/scan_id/source_id своего запроса (V07)."""
    loop = asyncio.get_running_loop()
    ctx = contextvars.copy_context()
    return await loop.run_in_executor(_db_executor, functools.partial(ctx.run, func, *args))

# Свой маленький пул для проверки готовности: пока потоки kzph-db ждут блокировку записи
# (busy_timeout 15 с), лёгкое чтение health стояло за ними в очереди и не укладывалось
# в 1,5 с — прод отвечал 503 «db unready» при живой базе (6.5.1).
_health_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="kzph-health")

async def run_health(func, *args):
    """Выполняет проверку готовности в отдельном пуле, не зависящем от очереди записей."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_health_executor, functools.partial(func, *args))

def _health_queue_stats_sync():
    import database
    return database.spool_stats()

@routes.get("/api/version")
async def version_handler(request):
    return web.json_response(get_version_info())

@routes.get("/api/changelog")
async def changelog_handler(request):
    """История версий для окна на сайте — разделы «Для пользователей» из CHANGELOG.md."""
    import release_notes
    try:
        limit = min(50, max(1, int(request.query.get("limit", 30))))
    except ValueError:
        limit = 30
    return web.json_response({"current": get_version_info()["version"],
                              "releases": release_notes.releases(limit)})

@routes.get("/api/live")
async def live_handler(request):
    """Liveness probe: контейнер жив и сервер aiohttp мгновенно отвечает на TCP/HTTP."""
    return web.json_response({"status": "live"})

def _check_db_readiness_sync() -> bool:
    """Проверяет фактическую готовность БД: файл существует, не пуст, содержит таблицы приложения."""
    try:
        import sqlite3
        from database import DB_PATH
        if not DB_PATH.exists() or DB_PATH.stat().st_size == 0:
            return False
        uri = f"file:{DB_PATH.resolve()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=1.0)
        try:
            has_products = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='products'").fetchone()
            if not has_products:
                return False
            has_schema = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_metadata'").fetchone()
            if not has_schema:
                return False
            ver_row = conn.execute("SELECT value FROM schema_metadata WHERE name='schema_version'").fetchone()
            if not ver_row or int(ver_row[0]) < 1:
                return False
            return True
        finally:
            conn.close()
    except Exception:
        return False

@routes.get("/api/health")
@routes.get("/api/readiness")
async def health_handler(request):
    """Readiness probe: база, воркер записи и нерешённые отказы очереди (B07, R06).

    ok — готов; degraded (HTTP 200) — обслуживает, но есть незаписанные задачи (dead_letter,
    rejected), которые требуют решения администратора; unavailable (503) — база не готова,
    воркер не работает или состояние очереди не прочитать.
    """
    from queue_service import product_queue
    try:
        ok = await asyncio.wait_for(run_health(_check_db_readiness_sync), timeout=1.5)
        worker_ok = product_queue.is_worker_running
        try:
            stats = await asyncio.wait_for(run_health(_health_queue_stats_sync), timeout=1.5)
        except Exception:
            stats = None
        if not (ok and worker_ok and stats is not None):
            status_str, status_code = "unavailable", 503
        elif stats["dead_letter"] or stats["rejected"]:
            status_str, status_code = "degraded", 200
        else:
            status_str, status_code = "ok", 200
        return web.json_response({
            "status": status_str,
            "db": "ok" if ok else "unready",
            "queue": "ok" if stats is not None else "unreadable",
            "queue_size": (stats["pending"] + stats["processing"]) if stats else None,
            "dead_letters": stats["dead_letter"] if stats else None,
            "rejected": stats["rejected"] if stats else None,
            "redis_active": product_queue.is_redis_active(),
            "worker_running": worker_ok,
        }, status=status_code)
    except Exception as e:
        return web.json_response({"status": "degraded", "error": type(e).__name__}, status=503)

def _diag_allowed(request) -> bool:
    """Диагностика открыта администратору по сессии и по токену — для агента или curl."""
    import hmac
    from config import DIAG_TOKEN
    from auth import is_admin
    user = request.get("user")
    if user and is_admin(user):
        return True
    token = request.headers.get("X-Diag-Token", "")
    # Сравниваем байты: compare_digest на строках требует только ASCII и падает,
    # если в токене оказалась кириллица или любой другой символ вне ASCII.
    return bool(DIAG_TOKEN) and hmac.compare_digest(token.encode("utf-8"), DIAG_TOKEN.encode("utf-8"))


async def _measure_loop_lag_ms(samples: int = 5, pause: float = 0.05) -> float:
    """Насколько цикл событий опаздывает против собственного сна. Берём худшую из попыток:
    именно редкие длинные простои и видны людям как «страница висит»."""
    loop = asyncio.get_running_loop()
    worst = 0.0
    for _ in range(samples):
        started = loop.time()
        await asyncio.sleep(pause)
        worst = max(worst, (loop.time() - started - pause) * 1000)
    return max(0.0, worst)


async def _collect_diagnostics() -> dict:
    import diagnostics
    import database
    from config import worker_thread_count
    from queue_service import product_queue
    from version import get_version_info

    lag = await _measure_loop_lag_ms()
    try:
        stats = await product_queue.stats()
        queue_info = {"size": stats["pending"] + stats["processing"],
                      "failures": stats["dead_letter"] + stats["rejected"]}
    except Exception as e:
        queue_info = {"size": None, "failures": None, "error": type(e).__name__}
    queue_info.update(redis_active=product_queue.is_redis_active(),
                      worker_running=product_queue.is_worker_running)
    scan_info = {k: scan_state.get(k) for k in
                 ("is_running", "current_shop", "current_category", "progress_pct", "total_scanned")}
    return await asyncio.to_thread(
        diagnostics.collect,
        version_info=get_version_info(),
        connect=database.get_connection,
        db_path=database.DB_PATH,
        queue=queue_info,
        scan=scan_info,
        thread_pool_size=worker_thread_count(),
        event_loop_lag_ms=lag,
    )


@routes.get("/api/diag")
async def diagnostics_json_handler(request):
    """Снимок состояния для агента: машиночитаемый, начинается с ключа problems."""
    if not _diag_allowed(request):
        raise web.HTTPNotFound()
    snapshot = await _collect_diagnostics()
    return web.json_response(snapshot, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/diag")
async def diagnostics_page_handler(request):
    """Тот же снимок страницей. Собирается на сервере: ни внешних файлов, ни скриптов,
    чтобы открывалась и тогда, когда остальное приложение уже не в порядке."""
    if not _diag_allowed(request):
        raise web.HTTPNotFound()
    import diagnostics
    snapshot = await _collect_diagnostics()
    return web.Response(text=diagnostics.render_html(snapshot), content_type="text/html",
                        headers={"X-Robots-Tag": "noindex, nofollow"})


@routes.get("/api/cities")
async def cities_handler(request):
    return web.json_response(CITIES_KZ)

POPULAR_CATEGORIES = [
    {"id": "Смартфоны", "name": "Смартфоны", "icon": "📱"},
    {"id": "Ноутбуки", "name": "Ноутбуки", "icon": "💻"},
    {"id": "Видеокарты", "name": "Видеокарты", "icon": "🎮"},
    {"id": "Мониторы", "name": "Мониторы", "icon": "🖥"},
    {"id": "Наушники", "name": "Наушники", "icon": "🎧"},
    {"id": "Планшеты", "name": "Планшеты", "icon": "📲"},
    {"id": "Телевизоры", "name": "Телевизоры", "icon": "📺"},
    {"id": "Игровые приставки", "name": "Игровые приставки", "icon": "🕹"},
    {"id": "Процессоры", "name": "Процессоры", "icon": "⚙️"},
    {"id": "Материнские платы", "name": "Материнские платы", "icon": "🔌"},
    {"id": "SSD", "name": "SSD накопители", "icon": "💾"},
    {"id": "Корпуса", "name": "Корпуса ПК", "icon": "🗄"},
    {"id": "Блоки питания", "name": "Блоки питания", "icon": "🔋"},
    {"id": "Клавиатуры", "name": "Клавиатуры", "icon": "⌨️"},
    {"id": "Мыши", "name": "Мыши", "icon": "🖱"},
    {"id": "Смарт-часы", "name": "Смарт-часы", "icon": "⌚️"},
    {"id": "Пылесосы", "name": "Пылесосы", "icon": "🧹"},
    {"id": "Стиральные машины", "name": "Стиральные машины", "icon": "🧺"},
    {"id": "Холодильники", "name": "Холодильники", "icon": "❄️"},
    {"id": "Кондиционеры", "name": "Кондиционеры", "icon": "🌬"},
]

@routes.get("/api/categories")
async def categories_handler(request):
    """Список популярных категорий (обратная совместимость)."""
    try:
        from database import get_connection
        from repositories.category_repo import CategoryRepository
        conn = get_connection()
        try:
            repo = CategoryRepository(conn)
            cats = repo.list_all(active_only=True)
            if cats:
                # Берем до 20 категорий с наивысшим приоритетом
                top = cats[:20]
                return web.json_response([{"id": c.name, "name": c.name, "icon": c.icon} for c in top])
        finally:
            conn.close()
    except Exception:
        pass
    return web.json_response(POPULAR_CATEGORIES)


@routes.get("/api/v2/categories")
async def categories_v2_handler(request):
    """Иерархическое дерево мастер-таксономии категорий 2.0 (S2-E17)."""
    tree_mode = request.query.get("tree", "true").lower() in ("true", "1", "yes")
    city = request.query.get("city")

    def _load():
        from database import get_connection
        from repositories.category_repo import CategoryRepository
        from repositories.search_repo import SearchRepository
        conn = get_connection()
        try:
            repo = CategoryRepository(conn)
            repo.seed_defaults_if_empty()
            mapper = repo.get_mapper()
            counts = SearchRepository(conn).count_cards_by_category(city)
            if tree_mode:
                tree = mapper.build_tree()

                def _attach_counts(node):
                    c_self = counts.get(node["id"], 0)
                    c_children = 0
                    for ch in node.get("children", []):
                        c_children += _attach_counts(ch)
                    total = c_self + c_children
                    node["product_count"] = total
                    return total

                for root in tree:
                    _attach_counts(root)
                return {"ok": True, "categories": tree}
            else:
                flat = []
                for c in repo.list_all(active_only=True):
                    d = c.to_dict()
                    d["product_count"] = counts.get(c.id, 0)
                    flat.append(d)
                return {"ok": True, "categories": flat}
        finally:
            conn.close()

    try:
        data = await asyncio.to_thread(_load)
        return web.json_response(data)
    except Exception as e:
        print(f"[API categories v2] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка получения категорий"}, status=500)


@routes.get("/api/v2/categories/{id_or_slug}")
async def get_category_v2_handler(request):
    """Детальная информация о категории, атрибуты и навигационная цепочка (S2-E17)."""
    cat_id = request.match_info.get("id_or_slug", "").strip()
    if not cat_id:
        return web.json_response({"ok": False, "error": "ID категории обязателен"}, status=400)

    def _load():
        from database import get_connection
        from repositories.category_repo import CategoryRepository
        conn = get_connection()
        try:
            repo = CategoryRepository(conn)
            cat = repo.get_by_id(cat_id)
            mapper = repo.get_mapper()
            if not cat:
                cat = mapper.map_category(cat_id)
            if not cat:
                return None
            breadcrumbs = mapper.get_breadcrumbs(cat.id)
            children = [c.to_dict() for c in repo.list_children(cat.id)]
            return {
                "ok": True,
                "category": cat.to_dict(),
                "breadcrumbs": breadcrumbs,
                "children": children,
            }
        finally:
            conn.close()

    try:
        data = await asyncio.to_thread(_load)
        if not data:
            return web.json_response({"ok": False, "error": "Категория не найдена"}, status=404)
        return web.json_response(data)
    except Exception as e:
        print(f"[API category details v2] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка получения категории"}, status=500)

@routes.get("/api/stats")
async def stats_handler(request):
    city = request.query.get("city") or None
    cache = getattr(getattr(request, "app", None), "get", lambda *_: None)("stats_cache")
    user = request.get("user")
    cache_key = (str(user["id"]) if user else "guest", city or "Все")
    cached = cache.get(cache_key) if cache is not None else None
    if cached is not None:
        stats = dict(cached)
    else:
        stats = await run_db(get_stats, user_settings_for(request), city)
        if cache is not None:
            cache[cache_key] = dict(stats)
    stats["scan_state"] = scan_state
    settings = load_settings()
    try:
        w_idx = await run_db(get_metadata, "wave_index", wave_state["current_wave_index"])
        w_cyc = await run_db(get_metadata, "wave_cycle", wave_state.get("current_cycle", 1))
        wave_state["current_wave_index"] = int(w_idx)
        wave_state["current_cycle"] = int(w_cyc)
    except (TypeError, ValueError):
        pass

    plan = get_wave_plan(
        enabled_categories=settings.get("enabled_categories"),
        hot_categories=settings.get("hot_categories", DEFAULT_HOT_CATEGORIES),
        wave_index=wave_state["current_wave_index"],
        wave_size=settings.get("wave_size", 2)
    )
    wave_interval_sec = get_wave_interval_seconds(settings, plan["total_waves"])
    stats["wave_info"] = {
        "wave_mode": settings.get("wave_mode", "rolling"),
        "current_cycle": wave_state.get("current_cycle", 1),
        "wave_index": plan["wave_index"],
        "total_waves": plan["total_waves"],
        "cycle_budget_hours": CYCLE_BUDGET_HOURS,
        "wave_interval_minutes": wave_interval_sec // 60,
        "hot_categories": [MASTER_CATEGORIES[c]["name"] for c in plan["hot_categories"] if c in MASTER_CATEGORIES],
        "wave_categories": [MASTER_CATEGORIES[c]["name"] for c in plan["wave_categories"] if c in MASTER_CATEGORIES],
        "next_wave_categories": [MASTER_CATEGORIES[c]["name"] for c in plan["next_wave_categories"] if c in MASTER_CATEGORIES],
    }
    return web.json_response(stats)

@routes.get("/api/alerts")
async def alerts_handler(request):
    city = request.query.get("city", None)
    alert_type = request.query.get("type", None)
    limit = _int_param(request, "limit", 150, minimum=1, maximum=500)
    alerts = get_alerts(limit=limit, city=city, alert_type=alert_type, user_settings=user_settings_for(request))
    return web.json_response(alerts)

def _parse_deals_sizes_query(request) -> Optional[List[str]]:
    raw = request.query.get("sizes")
    if raw is None:
        raw = request.query.get("size")
    if raw is None or not str(raw).strip():
        return None
    return [part.strip() for part in str(raw).split(",") if part.strip()]


def _parse_deals_profile_sizes_query(request) -> Optional[Dict[str, str]]:
    """Размеры профиля по видам (DS-01): shoe_size, clothing_size, kids_height."""
    keys = {"shoe_size": "shoe", "clothing_size": "clothing", "kids_height": "kids_height"}
    if not any(k in request.query for k in keys):
        return None
    return {dst: str(request.query.get(src) or "").strip()[:24] for src, dst in keys.items()}


@routes.get("/api/deals")
async def deals_handler(request):
    shop = request.query.get("shop", None)
    city = request.query.get("city", None)
    category = request.query.get("category", None)
    search = request.query.get("search", None)
    deal_type = request.query.get("type", "all")
    sort_by = request.query.get("sort", "discount_desc")
    limit = _int_param(request, "limit", 50, minimum=1, maximum=300)
    offset = _int_param(request, "offset", 0, minimum=0, maximum=10000)
    sizes_filter = _parse_deals_sizes_query(request)
    profile_sizes = _parse_deals_profile_sizes_query(request)

    deals_cache = getattr(getattr(request, "app", None), "get", lambda *_: None)("deals_cache")
    if not isinstance(deals_cache, BoundedTTLCache):
        deals_cache = None
    cache_key = (
        shop, city, category, search, deal_type, sort_by, limit, offset,
        tuple(sizes_filter or ()),
        tuple(sorted((profile_sizes or {}).items())) if isinstance(profile_sizes, dict) else None,
    )
    if deals_cache is not None:
        cached = deals_cache.get(cache_key)
        if cached is not None:
            return web.json_response(cached)

    from database import get_store_deals
    data = await asyncio.to_thread(
        get_store_deals,
        shop=shop,
        city=city,
        category=category,
        search=search,
        deal_type=deal_type,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
        sizes=sizes_filter,
        profile_sizes=profile_sizes,
    )
    if deals_cache is not None and isinstance(data, dict):
        deals_cache[cache_key] = data
    return web.json_response(data)

@routes.post("/api/alerts/dismiss")
@require_admin
async def dismiss_alert_handler(request):
    try:
        data = await request.json()
        alert_id = int(data.get("id", 0))
    except Exception:
        return web.json_response({"error": "Некорректный JSON или ID"}, status=400)

    if alert_id <= 0:
        return web.json_response({"error": "ID должен быть положительным числом"}, status=400)

    dismiss_alert(alert_id)
    _invalidate_stats_caches()
    return web.json_response({"status": "ok", "dismissed_id": alert_id})

@routes.delete("/api/alerts/{id}")
@require_admin
async def delete_alert_handler(request):
    try:
        alert_id = int(request.match_info["id"])
    except (KeyError, ValueError):
        return web.json_response({"error": "Некорректный ID"}, status=400)

    dismiss_alert(alert_id)
    _invalidate_stats_caches()
    return web.json_response({"status": "ok", "dismissed_id": alert_id})

@routes.get("/api/products")
async def products_handler(request):
    shop = request.query.get("shop", None)
    city = request.query.get("city", None)
    search = request.query.get("search", None)
    limit = _int_param(request, "limit", 50, minimum=1, maximum=200)
    offset = _int_param(request, "offset", 0)

    products = get_products_list(shop=shop, city=city, search=search, limit=limit, offset=offset)
    total = get_products_count(shop=shop, city=city, search=search)

    return web.json_response({
        "products": products,
        "total": total,
        "limit": limit,
        "offset": offset
    })

async def fetch_product_description_live(prod: Dict[str, Any]) -> str:
    """Описание со страницы магазина: белый список доменов, проверка редиректов, лимиты (product_details)."""
    from product_details import get_description
    return await get_description(prod)

@routes.get("/api/products/{id}")
async def product_detail_handler(request):
    pid = request.match_info.get("id")
    if not pid:
        return web.json_response({"error": "Product ID is required"}, status=400)
    prod = get_product_by_id(pid)
    if not prod:
        return web.json_response({"error": "Product not found"}, status=404)
    data_quality.annotate(prod)

    # Если описания нет в базе, подтягиваем его вживую со страницы магазина и кэшируем в БД
    if not prod.get("description") and prod.get("url"):
        fetched_desc = await fetch_product_description_live(prod)
        if fetched_desc:
            prod["description"] = fetched_desc
            from database import get_connection

            def _save_description():
                with get_connection() as conn:
                    conn.execute("UPDATE products SET description = ? WHERE id = ?", (fetched_desc, pid))
                    conn.commit()
            try:
                await asyncio.to_thread(_save_description)
            except Exception as e:
                print(f"[Details] Описание не сохранено: {type(e).__name__}")

    from database import get_price_observations
    prod["price_history"] = await asyncio.to_thread(get_price_observations, pid, 50)
    return web.json_response(prod)

@routes.get("/api/ai/status")
async def ai_status_handler(request):
    creds = get_ai_config()
    provider = "gemini" if creds["gemini_api_key"] else ("openai" if creds["openai_api_key"] else None)
    return web.json_response({
        "status": "ok",
        "configured": bool(creds.get("has_ai")),
        "available": bool(provider and creds["ai_search_enabled"]),
        "provider": provider,
        "enabled": creds["ai_search_enabled"],
        "has_gemini": bool(creds["gemini_api_key"]),
        "has_openai": bool(creds["openai_api_key"])
    })

@routes.post("/api/ai/consultant")
@require_login
async def ai_consultant_handler(request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Некорректный JSON в теле запроса"}, status=400)

    if not isinstance(data, dict):
        return web.json_response({"error": "Ожидается объект JSON"}, status=400)
    message = str(data.get("message") or "").strip()
    history = data.get("history") or []
    city = str(data.get("city") or "Все").strip()

    if (len(message) > 4000 or not isinstance(history, list) or len(history) > 8
            or any(not isinstance(t, dict) or t.get("role") not in ("user", "model", "assistant")
                   or not isinstance(t.get("content"), str) for t in history)):
        return web.json_response({"error": "Слишком длинное сообщение или некорректная история"}, status=400)
    # Длинные прошлые ответы не ломают диалог: реплики обрезаются, а не отклоняют запрос
    history = ai_service.normalize_history(history)
    wait = consultant_limiter.retry_after(str(request["user"]["id"]))
    if wait:
        return web.json_response({"error": "Слишком много запросов. Попробуйте позже."}, status=429,
                                 headers={"Retry-After": str(int(wait) + 1)})
    if not message:
        return web.json_response({"error": "Поле message обязательно"}, status=400)

    try:
        response = await ai_service.ask_ai_consultant(message=message, history=history, city=city)
        if isinstance(response, dict) and "status" not in response:
            response["status"] = "ok"
        return web.json_response(response)
    except Exception as e:
        print(f"[AI] Ошибка консультанта: {type(e).__name__}")
        return web.json_response({
            "error": "Ошибка обработки запроса AI-консультанта",
            "answer": "Произошла ошибка при обращении к AI-консультанту. Пожалуйста, попробуйте еще раз через несколько секунд.",
            "products": []
        }, status=500)


@routes.post("/api/v2/ai/assistant")
async def ai_search_assistant_v2_handler(request):
    """
    Интеллектуальный помощник поиска Search Platform 2.0 (S2-E22).
    Трансформирует сложные запросы на естественном языке в структурированные фильтры,
    ищет через SearchCore 2.0 и генерирует обоснованный ответ эксперта.
    """
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Некорректный JSON в теле запроса"}, status=400)

    if not isinstance(data, dict):
        return web.json_response({"ok": False, "error": "Ожидается объект JSON"}, status=400)

    message = str(data.get("message") or "").strip()
    if not message:
        return web.json_response({"ok": False, "error": "Поле message обязательно"}, status=400)
    if len(message) > 4000:
        return web.json_response({"ok": False, "error": "Сообщение слишком длинное (максимум 4000 символов)"}, status=400)

    # Валидация истории диалога (до 10 последних сообщений, текст до 2000 символов)
    raw_history = data.get("history")
    history_cleaned: List[Dict[str, str]] = []
    if isinstance(raw_history, list):
        for item in raw_history[-10:]:
            if isinstance(item, dict) and "role" in item and "content" in item:
                history_cleaned.append({
                    "role": str(item["role"])[:20],
                    "content": str(item["content"])[:2000],
                })

    city = str(data.get("city") or "Все").strip()

    # Rate limiting
    user = request.get("user")
    limit_key = str(user["id"]) if user else f"ip:{client_ip(request)}"
    wait = consultant_limiter.retry_after(limit_key)
    if wait:
        return web.json_response({"ok": False, "error": "Слишком много запросов. Попробуйте позже."},
                                 status=429, headers={"Retry-After": str(int(wait) + 1)})

    limit = _int_param(request, "limit", 20, minimum=1, maximum=50)

    def _run_assistant():
        from database import get_connection
        from repositories.search_repo import SearchRepository
        from domain.search_core import SearchCore
        from domain.search_assistant import SearchAssistant

        conn = get_connection()
        try:
            repo = SearchRepository(conn)
            core = SearchCore(repo)
            assistant = SearchAssistant(core)
            res = assistant.ask(
                query=message,
                city=city if city not in ("Все", "Казахстан") else None,
                limit=limit,
                history=history_cleaned,
            )
            return res
        finally:
            conn.close()

    try:
        res = await asyncio.to_thread(_run_assistant)
        resp_dict = res.to_dict()
        resp_dict["ok"] = True
        return web.json_response(resp_dict)
    except Exception as e:
        print(f"[API assistant v2] Ошибка: {e}")
        return web.json_response({
            "ok": False,
            "error": "Ошибка обработки запроса AI-ассистента",
            "answer": "Произошла ошибка при обращении к поисковому ассистенту. Попробуйте повторить запрос позже.",
            "products": []
        }, status=500)

@routes.get("/api/models/compare")
async def compare_model_offers_handler(request):
    """Сравнение цен на каноническую модель между всеми подключенными магазинами."""
    key = request.query.get("canonical_key", "").strip().lower()
    title = request.query.get("title", "").strip()
    city = request.query.get("city", "Все").strip()

    if not key and title:
        from model_matching import extract_canonical_key
        key = extract_canonical_key(title) or ""

    if not key:
        return web.json_response({"status": "error", "message": "Параметр canonical_key или title обязателен"}, status=400)

    from database import get_connection, active_product_clause
    with get_connection() as conn:
        city_clause = "AND (city = ? OR city = 'Все' OR city IS NULL)" if city != "Все" else ""
        params = [key, city] if city != "Все" else [key]
        rows = conn.execute(f"""
            SELECT id, shop, title, current_price, old_price_on_site, url, image_url, city, canonical_key, updated_at
            FROM products
            WHERE canonical_key = ? {city_clause} AND current_price > 0 AND """ + active_product_clause() + """
            ORDER BY current_price ASC
        """, params).fetchall()

    from model_matching import same_model
    reference = title or (rows[0]["title"] if rows else "")
    items = [data_quality.annotate(dict(r)) for r in rows if same_model(reference, r["title"])]
    # Сравнение цен — только по неустаревшим предложениям (P02); устаревшие остаются в списке с бейджем
    priced = [it for it in items if it["freshness"] != data_quality.STALE]
    min_p = priced[0]["current_price"] if priced else 0
    max_p = priced[-1]["current_price"] if priced else 0
    diff = max_p - min_p if len(priced) > 1 else 0
    diff_pct = round((diff / max_p) * 100, 1) if max_p > 0 else 0

    return web.json_response({
        "status": "ok",
        "canonical_key": key,
        "total_offers": len(items),
        "min_price": min_p,
        "max_price": max_p,
        "arbitrage_savings": diff,
        "arbitrage_pct": diff_pct,
        "offers": items
    })

@routes.get("/api/best-price")
async def best_price_handler(request):
    query = request.query.get("q", "").strip()
    live = request.query.get("live", "false").lower() in ("true", "1", "yes")
    shop = request.query.get("shop", None)
    city = request.query.get("city", None)
    category = request.query.get("category", None)
    user = request.get("user")

    # AI-поиск
    ai_param = request.query.get("ai", "auto").lower()
    # AI-разбор расходует квоту владельца, поэтому доступен только вошедшим пользователям
    use_ai = bool(user) and (ai_param in ("1", "true", "yes") or (ai_param == "auto" and ai_service.should_use_ai_parsing(query)))

    # Расширенные гибкие фильтры
    min_price_param = request.query.get("min_price", None)
    min_price = int(min_price_param) if min_price_param and min_price_param.isdigit() else None

    max_price_param = request.query.get("max_price", None)
    max_price = int(max_price_param) if max_price_param and max_price_param.isdigit() else None

    exclude_acc_param = request.query.get("exclude_acc", "1")
    exclude_accessories = exclude_acc_param in ("1", "true", "yes")

    only_discount_param = request.query.get("only_discount", "0")
    only_discount = only_discount_param in ("1", "true", "yes")

    match_mode = request.query.get("mode", "AND").upper()
    sort_by = request.query.get("sort", "price_asc")

    neg_param = request.query.get("neg", "").strip()
    negative_keywords = [k.strip() for k in neg_param.split(",") if k.strip()] if neg_param else None

    if not query:
        return web.json_response({
            "query": "",
            "total_found": 0,
            "best_deal": None,
            "price_stats": None,
            "store_comparison": [],
            "items": []
        })

    if live and not user:
        return web.json_response({"error": "Прямой опрос магазинов доступен после входа через Telegram"}, status=401)
    if (live or use_ai) and not browser_read_action_allowed(request):
        return web.json_response({"error": "Запустите обновление или AI-поиск со страницы сайта"}, status=403)

    wait = search_limiter.retry_after(f"ip:{client_ip(request)}")
    if wait:
        return web.json_response({"error": f"Слишком много запросов, повторите через {int(wait) + 1} сек"}, status=429)

    if live:
        wait = live_search_limiter.retry_after(f"user:{user['id']}")
        if wait:
            return web.json_response({"error": f"Лимит прямого опроса магазинов исчерпан, повторите через {int(wait // 60) + 1} мин"}, status=429)

    v2_flag = request.query.get("v2", "").lower() in ("1", "true", "yes")
    if v2_flag:
        from database import get_connection
        from domain.search_core import SearchCore
        from repositories.search_repo import SearchRepository
        conn = get_connection()
        try:
            core = SearchCore(SearchRepository(conn))
            cond_param = request.query.get("condition")
            cat_param = category if category and category != "Все" else None
            brand_param = request.query.get("brand")
            resp = core.search(
                query=query,
                city=city,
                condition=cond_param,
                channel_type=request.query.get("channel_type"),
                category=cat_param,
                brand=brand_param,
                min_price=float(min_price) if min_price is not None else None,
                max_price=float(max_price) if max_price is not None else None,
                sort_by=sort_by,
                limit=_int_param(request, "limit", 50, minimum=1, maximum=100),
            )
            # Фильтры, которых Search Core 2.0 пока не умеет. Молча игнорировать заданный
            # пользователем фильтр нельзя: человек видит поле, задаёт его и получает выдачу так,
            # будто не задавал. Пока нет паритета — честно называем, что не применили (K3).
            unsupported = [name for name, applied in (
                ("только со скидкой", bool(only_discount)),
                ("без аксессуаров", not exclude_accessories),
                ("минус-слова", bool(negative_keywords)),
                ("режим поиска", match_mode not in ("", "AND")),
                ("живой опрос магазинов", bool(live)),
            ) if applied]

            # Filter by shop if specified (C-E16-04)
            if shop and shop != "Все":
                filtered_items = []
                for it in resp.items:
                    it_offers = [o for o in it.offers if (o.channel_name or "").lower() == shop.lower() or (o.seller_name or "").lower() == shop.lower()]
                    if it_offers:
                        it.offers = it_offers
                        filtered_items.append(it)
                resp.items = filtered_items
                resp.total_products = len(filtered_items)
                resp.total_offers = sum(len(it.offers) for it in filtered_items)
            try:
                from repositories.search_analytics_repo import SearchAnalyticsRepository
                from domain.search_analytics import SearchEvent
                import search_analytics as sa
                resolved_city = sa.canonical_city(city or getattr(resp.parsed_query, "detected_city", None))
                SearchAnalyticsRepository(conn).record_event(
                    SearchEvent(
                        query=query,
                        city=resolved_city,
                        condition=resp.parsed_query.condition,
                        channel_type=resp.parsed_query.channel_type,
                        outcome=resp.outcome,
                        total_products=resp.total_products,
                        total_offers=resp.total_offers,
                        latency_ms=resp.latency_ms,
                    )
                )
            except Exception as ex:
                print(f"[Analytics] Failed to record search event: {ex}")

            resp_dict = resp.to_dict()
            resp_dict["v2"] = True

            all_offers = []
            for item in resp.items:
                for off in item.offers:
                    all_offers.append((item.product, off))

            if all_offers:
                valid_offers = [o for p, o in all_offers if o.price and o.price > 0 and o.is_purchasable]

                if valid_offers:
                    valid_offers.sort(key=lambda o: o.price)
                    top_offer = valid_offers[0]
                    top_prod = next((p for p, o in all_offers if o.id == top_offer.id), None)
                    prices = [o.price for o in valid_offers]
                    min_p = min(prices)
                    max_p = max(prices)
                    avg_p = sum(prices) / len(prices)

                    shop_name = top_offer.channel_name or top_offer.seller_name
                    prod_title = (top_prod.title if top_prod else None) or top_offer.seller_name
                    resp_dict["best_deal"] = {
                        "title": prod_title,
                        "shop": shop_name,
                        "price": top_offer.price,
                        "url": top_offer.url,
                        "image_url": top_offer.image_url or (top_prod.image_url if top_prod else None),
                        "source": "catalog_v2",
                        "savings_vs_max": round(max_p - min_p, 2),
                        "savings_pct": round(((max_p - min_p) / max_p * 100), 1) if max_p > 0 else 0,
                    }
                    resp_dict["price_stats"] = {
                        "min_price": min_p,
                        "max_price": max_p,
                        "avg_price": avg_p,
                        "total_offers": len(valid_offers),
                    }
                    store_map = {}
                    for p, off in all_offers:
                        if not off.is_purchasable:
                            continue
                        s_name = off.channel_name or off.seller_name
                        if not s_name or not off.price or off.price <= 0:
                            continue
                        if s_name not in store_map or off.price < store_map[s_name]["min_price"]:
                            store_map[s_name] = {
                                "shop": s_name,
                                "min_price": off.price,
                                "diff_from_best": round(off.price - min_p, 2),
                                "title": getattr(p, "title", "") or getattr(p, "canonical_name", ""),
                                "url": off.url,
                            }
                    resp_dict["store_comparison"] = sorted(store_map.values(), key=lambda s: s["min_price"])
                    resp_dict["all_stale"] = False
                else:
                    resp_dict["best_deal"] = None
                    resp_dict["price_stats"] = None
                    resp_dict["store_comparison"] = []
                    resp_dict["all_stale"] = any(getattr(o, "freshness", "fresh") == "stale" or getattr(o, "is_stale", False) or not o.is_purchasable for p, o in all_offers)
            else:
                resp_dict["best_deal"] = None
                resp_dict["price_stats"] = None
                resp_dict["store_comparison"] = []
                resp_dict["all_stale"] = False

            # Фильтры, которые пользователь задал, а Search Core 2.0 пока не применяет.
            # Молчать о них нельзя: человек видит поле, заполняет его и получает выдачу так,
            # будто не заполнял (K3). Интерфейс показывает это списком под результатами.
            resp_dict["unsupported_filters"] = unsupported

            return web.json_response(resp_dict)
        except Exception as e:
            print(f"[API best-price v2] Ошибка: {e}")
            return web.json_response({"error": "Ошибка поиска v2, попробуйте позже"}, status=500)
        finally:
            conn.close()

    # Интеллектуальный разбор запроса через AI
    ai_meta = None
    search_query = query
    if use_ai and query:
        try:
            ai_meta = await ai_service.parse_natural_query(query, current_city=city or "Все")
            if ai_meta:
                if ai_meta.get("clean_query"):
                    search_query = ai_meta["clean_query"]
                if (not category or category == "Все") and ai_meta.get("category"):
                    category = ai_meta["category"]
                if min_price is None and ai_meta.get("min_price"):
                    min_price = ai_meta["min_price"]
                if max_price is None and ai_meta.get("max_price"):
                    max_price = ai_meta["max_price"]
                if not only_discount and ai_meta.get("only_discount"):
                    only_discount = True
                if not negative_keywords and ai_meta.get("negative_keywords"):
                    negative_keywords = ai_meta["negative_keywords"]
                if sort_by == "price_asc" and ai_meta.get("sort"):
                    sort_by = ai_meta["sort"]
        except Exception as e:
            print(f"[AI BestPrice] Ошибка парсинга запроса: {e}")

    # Разбор по правилам без AI: гости, AI выключен или не ответил. Фраза «ноутбук для игр до 400к»
    # иначе ищется целиком и ничего не находит. При ai=0 (явно выключено) запрос не трогаем.
    prefer_keywords = product_nouns = None
    if ai_meta is None and query and ai_param != "0":
        from query_parser import parse_query_rules
        rules_meta = parse_query_rules(query)
        if rules_meta:
            ai_meta = rules_meta
            search_query = rules_meta["clean_query"]
            if min_price is None and rules_meta.get("min_price"):
                min_price = rules_meta["min_price"]
            if max_price is None and rules_meta.get("max_price"):
                max_price = rules_meta["max_price"]
            if not only_discount and rules_meta.get("only_discount"):
                only_discount = True
            prefer_keywords = rules_meta.get("prefer_keywords") or None
            product_nouns = rules_meta.get("product_nouns") or None

    try:
        data = await get_best_price_summary(
            query=search_query,
            live=live,
            user_search=True,     # обращение человека: одна запись в аналитике спроса (P06)
            shop=shop,
            city=city,
            category=category,
            only_discount=only_discount,
            min_price=min_price,
            max_price=max_price,
            exclude_accessories=exclude_accessories,
            match_mode=match_mode,
            sort_by=sort_by,
            negative_keywords=negative_keywords,
            junk_keywords=user_settings_for(request).get("junk_keywords", []),
            prefer_keywords=prefer_keywords,
            product_nouns=product_nouns
        )
        data["original_query"] = query
        data["ai_meta"] = ai_meta
        return web.json_response(data)
    except Exception as e:
        print(f"[API best-price] Ошибка: {e}")
        return web.json_response({"error": "Ошибка поиска, попробуйте позже"}, status=500)


async def _apply_barcode_matches(data: dict, query: str, resolved: dict) -> None:
    """A02/B01: бейдж и автопривязка штрихкода только для однозначного варианта.

    - Уже привязанные карточки получают бейдж.
    - Однозначность определяется по всему каталогу (`find_exact_catalog_matches`), а не по
      текущей странице: результат не зависит от limit, страницы, города и сортировки.
    - Новая связь пишется, только если у кода нет связей и в каталоге ровно одна карточка
      совпадает с распознанным названием по словам и количествам с единицами; проверка
      «нет связей» повторяется в транзакции записи.
    - Иначе ничего не записывается, а совпадающие или похожие карточки — кандидаты.
    """
    from domain import barcode_resolver
    code = barcode_resolver.normalize_barcode(query) or query
    title = resolved.get("title") or ""
    data["resolved_from_barcode"] = code
    data["resolved_product_title"] = title
    items_list = [it for it in (data.get("items") or [])
                  if isinstance(it, dict) and isinstance(it.get("product"), dict) and it["product"].get("id")]
    by_id = {it["product"]["id"]: it for it in items_list}

    linked_ids = set(await asyncio.to_thread(barcode_resolver.get_barcode_product_ids, code))
    exact, complete = await asyncio.to_thread(barcode_resolver.find_exact_catalog_matches, title, 20, True)

    match = "linked" if linked_ids else "none"
    # C01: запись только если просмотрена вся выборка каталога и вариант в ней один
    if not linked_ids and complete and len(exact) == 1:
        try:
            ok = await asyncio.to_thread(barcode_resolver.link_barcode_to_products, exact[0]["id"], code,
                                         "search_match", None, True)
        except barcode_resolver.BarcodeConflict:
            ok = False
        if ok:
            linked_ids = {exact[0]["id"]}
            match = "auto_linked"
        else:
            linked_ids = set(await asyncio.to_thread(barcode_resolver.get_barcode_product_ids, code))
            match = "linked" if linked_ids else "none"
    for pid in linked_ids:
        it = by_id.get(pid)
        if not it:
            continue
        prod = it["product"]
        prod["barcode"] = code
        attrs = prod.setdefault("attributes", {})
        if isinstance(attrs, dict):
            attrs["barcode"] = code
        it["barcode"] = code
    if match == "none":
        if exact:
            cands = exact[:5]
        else:
            cands = [{"id": it["product"]["id"], "title": it["product"].get("title") or ""}
                     for it in items_list if barcode_resolver.is_loose_candidate(title, it["product"].get("title") or "")][:5]
        if cands:
            match = "ambiguous"
            data["barcode_candidates"] = [{"id": c["id"], "title": c.get("title") or ""} for c in cands]
    data["barcode_match"] = match


@routes.get("/api/v2/search")
async def search_v2_handler(request):
    """Единый поиск Search Core 2.0 с агрегацией по продавцам, каналам, пагинацией и фасетами (S2-E11, KZPH-G1-01)."""
    query = request.query.get("q", "").strip()
    if len(query) > 300:
        return web.json_response({'error': 'Запрос слишком длинный (до 300 символов)'}, status=400)
    try:
        attributes = json.loads(request.query.get('attributes', '{}'))
        if not isinstance(attributes, dict) or len(attributes) > 12:
            raise ValueError()
        import re as _re
        if any(not _re.fullmatch(r'[a-z][a-z0-9_]{0,39}', str(k)) or
               not isinstance(v, str) or len(v) > 80 for k,v in attributes.items()):
            raise ValueError()
    except (ValueError, TypeError):
        return web.json_response({'error': 'Некорректные характеристики'}, status=400)
    city = request.query.get("city")
    condition = request.query.get("condition")
    channel_type = request.query.get("channel_type")
    seller_type = request.query.get("seller_type")
    seller_id = request.query.get("seller") or request.query.get("seller_id")
    category = request.query.get("category") or request.query.get("cat") or None
    brand = request.query.get("brand") or None
    model = request.query.get("model") or None
    kind = request.query.get("kind") or request.query.get("item_kind") or None
    delivery = request.query.get("delivery")
    installment = request.query.get("installment") in ("1", "true", "yes") if "installment" in request.query else None
    gift = True if request.query.get("gift") in ("1", "true", "yes") else None
    in_stock = request.query.get("in_stock") in ("1", "true", "yes") if "in_stock" in request.query else None

    min_price = None
    if "min_price" in request.query:
        try:
            min_price = float(request.query["min_price"])
        except (ValueError, TypeError):
            pass

    max_price = None
    if "max_price" in request.query:
        try:
            max_price = float(request.query["max_price"])
        except (ValueError, TypeError):
            pass

    sort_by = request.query.get("sort", "relevance")
    limit = _int_param(request, "limit", 50, minimum=1, maximum=100)
    page = _int_param(request, "page", 1, minimum=1)
    offset = None
    if "offset" in request.query:
        try:
            offset = max(0, int(request.query["offset"]))
        except (ValueError, TypeError):
            offset = None

    phase = (request.query.get("phase") or "").strip().lower()
    preview_token = (request.query.get("preview_token") or "").strip()
    preview_sig = json.dumps(
        [
            query, city, condition, channel_type, seller_type, seller_id,
            category, brand, model, kind, delivery, installment, gift, in_stock,
            min_price, max_price, sort_by, limit, page, offset, attributes,
        ],
        ensure_ascii=False, sort_keys=True,
    )
    import local_search
    req_ip = client_ip(request)
    browse_cache = getattr(getattr(request, "app", None), "get", lambda *_: None)("search_browse_cache")
    if not isinstance(browse_cache, BoundedTTLCache):
        browse_cache = None
    if phase != "final" and browse_cache is not None:
        cached_browse = browse_cache.get(preview_sig)
        if cached_browse is not None:
            return web.json_response(cached_browse, status=200)
    continuation = None
    if phase == "final" and preview_token:
        continuation = local_search.consume_preview_continuation(preview_token, req_ip, preview_sig)
        if continuation is None:
            return web.json_response({"error": "Этот поиск уже завершён или устарел. Повторите поиск."}, status=409)
    else:
        wait = search_limiter.retry_after(f"ip:{req_ip}")
        if wait:
            return web.json_response({"error": f"Слишком много запросов, повторите через {int(wait) + 1} сек"}, status=429)

    try:
        # Автоматический резолвинг штрихкодов товаров (EAN-13, EAN-8, UPC-A, GTIN-14)
        from domain import barcode_resolver
        resolved_barcode_info = None
        search_query = query
        if query and barcode_resolver.is_valid_barcode(query):
            resolved_barcode_info = await barcode_resolver.resolve_barcode(query)
            if resolved_barcode_info and resolved_barcode_info.get("title"):
                search_query = resolved_barcode_info["title"]

        arguments = dict(
            query=search_query,
            city=city,
            condition=condition,
            channel_type=channel_type,
            seller_type=seller_type,
            seller_id=seller_id,
            installment=installment, gift=gift,
            in_stock=in_stock,
            delivery=delivery,
            min_price=min_price,
            max_price=max_price,
            sort_by=sort_by,
            limit=limit,
            page=page,
            offset=offset,
            category=category,
            brand=brand,
            model=model,
            kind=kind,
            attributes=attributes,
        )
        if local_search.enabled():
            from database import get_connection
            cat_ctx_cache = getattr(getattr(request, "app", None), "get", lambda *_: None)("catalog_context_cache")
            if not isinstance(cat_ctx_cache, BoundedTTLCache):
                cat_ctx_cache = None
            categories = cat_ctx_cache.get("default") if cat_ctx_cache is not None else None
            if categories is None:
                def _context():
                    conn = get_connection()
                    try:
                        return local_search.catalog_context(conn)
                    finally:
                        conn.close()
                categories = await asyncio.to_thread(_context)
                if cat_ctx_cache is not None:
                    cat_ctx_cache["default"] = categories
            # Толкование раскладки выбирается один раз по буквальным совпадениям каталога (LS-01)
            corrected = await asyncio.to_thread(local_search.choose_layout_query, arguments, attributes)
            if phase == "preview" and search_query and not resolved_barcode_info:
                peeked, is_ready = local_search.peek_understanding(
                    search_query, categories, corrected_query=corrected, start_background=True
                )
                understanding = dict(peeked)
                understanding['corrected_query'] = corrected
                data = await asyncio.to_thread(
                    local_search.search_sync, arguments, understanding, attributes, not is_ready
                )
                if not is_ready:
                    bg_task, bg_key = local_search.get_preview_task_and_key(
                        search_query, categories, corrected_query=corrected
                    )
                    data['preview_token'] = local_search.register_preview_continuation(
                        req_ip, preview_sig, bg_task, bg_key
                    )
                return web.json_response(data, status=500 if data.get('outcome') == 'ERROR' else 200)
            understanding = dict(await local_search.understand(
                search_query,
                categories,
                corrected_query=corrected,
                consume_preview=(phase == "final"),
                preview_task=(continuation.get('task') if continuation else None),
            ))
            understanding['corrected_query'] = corrected
            data = await asyncio.to_thread(local_search.search_sync, arguments, understanding, attributes)
            # Если по штрихкоду с исходной категорией ничего не найдено - снимаем категорийный фильтр
            if resolved_barcode_info and (not data.get("items") or len(data.get("items")) == 0):
                fallback_u = dict(understanding)
                fallback_u["plan"] = dict(understanding.get("plan", {}))
                fallback_u["plan"]["category_id"] = None
                fallback_u["plan"]["category_name"] = None
                fallback_data = await asyncio.to_thread(local_search.search_sync, arguments, fallback_u, attributes)
                if fallback_data.get("items") and len(fallback_data.get("items")) > 0:
                    data = fallback_data

            if resolved_barcode_info:
                await _apply_barcode_matches(data, query, resolved_barcode_info)
            status_code = 500 if data.get('outcome') == 'ERROR' else 200
            if status_code == 200 and browse_cache is not None:
                browse_cache[preview_sig] = data
            return web.json_response(data, status=status_code)
        resp = await asyncio.to_thread(_run_search_v2_sync, **arguments)
        data = resp.to_dict()
        data['search_phase'] = 'final'
        data['ai_pending'] = False
        data['recovery_actions'] = list(getattr(resp, 'recovery_actions', []) or [])
        cat_act = getattr(resp, '_empty_category_action', None)
        if cat_act:
            data.setdefault('search_help', {})['category_action'] = cat_act
        if resolved_barcode_info:
            await _apply_barcode_matches(data, query, resolved_barcode_info)
        status_code = 500 if getattr(resp, "outcome", None) == "ERROR" else 200
        if status_code == 200 and browse_cache is not None:
            browse_cache[preview_sig] = data
        return web.json_response(data, status=status_code)
    except Exception as e:
        print(f"[API search v2] Ошибка: {e}")
        return web.json_response({"error": "Ошибка поиска v2, попробуйте позже"}, status=500)


@routes.get("/api/v2/web-search")
async def web_search_handler(request):
    """Живой веб-поиск по магазинам Казахстана через локальный узел SearXNG (KZPH-SearXNG)."""
    query = request.query.get("q", "").strip()
    if not query:
        return web.json_response({"ok": True, "query": "", "total": 0, "results": []})
    if len(query) > 200:
        return web.json_response({"error": "Запрос слишком длинный (до 200 символов)"}, status=400)

    city = request.query.get("city", "").strip() or None
    mode = request.query.get("mode", "kz_shops").strip()
    if mode not in ("kz_shops", "kz_general", "all"):
        mode = "kz_shops"

    limit = _int_param(request, "limit", 10, minimum=1, maximum=30)

    try:
        import domain.web_search as ws
        data = await ws.search_web(query, city=city, mode=mode, limit=limit)
        return web.json_response(data, status=200 if data.get("ok", True) else 503)
    except Exception as e:
        print(f"[API web-search] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка веб-поиска", "results": []}, status=500)



@routes.get('/api/admin/classification')
@require_admin
async def classification_list_handler(request):
    import product_classification as pc
    import config as cfg_module
    import product_verify,catalog_ai_sort
    from database import get_connection
    from repositories.classification_repo import ClassificationRepository
    state=request.query.get('status','review')
    if state not in ('review','queued','checking','done','manual','all'):
        return web.json_response({'error':'Неизвестный список'},status=400)
    query=request.query.get('q','').strip()[:200]
    offset=_int_param(request,'offset',0,minimum=0,maximum=1000000)
    def load(conn):
        result=ClassificationRepository(conn).listing(state,query,offset)
        result['categories']=pc.context(conn)
        cfg=cfg_module.get_ai_config()
        result['worker']={'enabled':pc.enabled() and catalog_ai_sort.enabled(),'pause':product_verify.verification_pause_reason(cfg)}
        return result
    return web.json_response(await pc.db(get_connection,load))


@routes.get('/api/admin/classification/{id}')
@require_admin
async def classification_detail_handler(request):
    import product_classification as pc
    from database import get_connection
    from repositories.classification_repo import ClassificationRepository
    try:
        return web.json_response(await pc.db(get_connection,lambda c: ClassificationRepository(c).detail(request.match_info['id'])))
    except ValueError as exc:
        return web.json_response({'error':str(exc)},status=404)


@routes.post('/api/admin/classification/requeue')
@require_admin
async def classification_requeue_handler(request):
    """Ставит спорные (review) или все незакреплённые товары в начало очереди переразбора новым ИИ."""
    import time
    from database import get_connection
    try:
        body = await request.json() if request.can_read_body else {}
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}
    scope = str(body.get('scope') or 'review').strip()
    statuses = ('review', 'done') if scope == 'all_unlocked' else ('review',)

    def _requeue():
        conn = get_connection()
        try:
            conn.execute('BEGIN IMMEDIATE')
            now = time.time()
            ph = ','.join('?' for _ in statuses)
            cur = conn.execute(
                f"""
                UPDATE classification_jobs
                SET status='queued', generation=generation+1, forced=1, priority=100,
                    failures=0, next_attempt=0, lease_until=0,
                    message='Повторная проверка новым ИИ (с интернет-поиском)', updated_at=?
                WHERE status IN ({ph})
                  AND product_id NOT IN (SELECT product_id FROM product_category_tags WHERE locked=1)
                """,
                (now, *statuses),
            )
            requeued = cur.rowcount
            conn.commit()
            return {'ok': True, 'requeued': requeued, 'scope': scope}
        finally:
            conn.close()

    return web.json_response(await asyncio.to_thread(_requeue))


@routes.post('/api/admin/classification/{id}')
@require_admin
async def classification_action_handler(request):
    import product_classification as pc
    import config as cfg_module
    from database import get_connection
    from repositories.classification_repo import ClassificationRepository,Conflict
    try:
        body=await request.json()
        allowed={'action','category_id','new_category','note','generation','source_hash','edit_token'}
        if not isinstance(body,dict) or set(body)-allowed:
            raise ValueError('Этот инструмент меняет только классификационную метку')
        if type(body.get('generation')) is not int or body['generation']<0 or not isinstance(body.get('source_hash'),str) or len(body['source_hash'])!=64 or not isinstance(body.get('edit_token'),str) or len(body['edit_token'])!=64:
            raise ValueError('Обновите карточку перед действием')
        def act(conn):
            version=pc.policy(pc.context(conn),cfg_module.get_ai_config().get('local_model') or '')
            return ClassificationRepository(conn).act(request.match_info['id'],body,version)
        return web.json_response({'ok':True,'item':await pc.db(get_connection,act)})
    except Conflict as exc:
        return web.json_response({'error':str(exc)},status=409)
    except (ValueError,TypeError) as exc:
        return web.json_response({'error':str(exc)},status=400)


@routes.get('/api/admin/catalog-expansions')
@require_admin
async def catalog_expansions_handler(request):
    from database import get_connection
    from repositories.catalog_expansion_repo import CatalogExpansionRepository
    def _load():
        conn = get_connection()
        try:
            return CatalogExpansionRepository(conn).list()
        finally:
            conn.close()
    return web.json_response({'items': await asyncio.to_thread(_load)})


@routes.delete('/api/admin/catalog-expansions/{id}')
@require_admin
async def delete_catalog_expansion_handler(request):
    from database import get_connection
    from repositories.catalog_expansion_repo import CatalogExpansionRepository
    def remove():
        conn=get_connection()
        try:return CatalogExpansionRepository(conn).delete(request.match_info['id'])
        finally:conn.close()
    removed=await asyncio.to_thread(remove)
    return web.json_response({'ok':removed},status=200 if removed else 404)


@routes.post('/api/admin/catalog-expansions/{id}/review')
@require_admin
async def review_catalog_expansion_handler(request):
    try:
        body = await request.json()
        if not isinstance(body, dict) or body.get('decision') not in ('approve', 'reject'):
            raise ValueError('Выберите действие')
        from database import get_connection
        from repositories.catalog_expansion_repo import CatalogExpansionRepository
        def _review():
            conn = get_connection()
            try:
                return CatalogExpansionRepository(conn).review(request.match_info['id'], body['decision'] == 'approve')
            finally:
                conn.close()
        reviewed_item = await asyncio.to_thread(_review)
        if body.get('decision') == 'approve':
            asyncio.create_task(_poll_pending_demand_queries(max_queries=1))
        return web.json_response({'ok': True, 'item': reviewed_item})
    except (ValueError, TypeError) as exc:
        return web.json_response({'ok': False, 'error': str(exc)}, status=400)


def _run_search_v2_sync(
    query,
    city,
    condition,
    channel_type,
    seller_type,
    min_price,
    max_price,
    sort_by,
    limit,
    category=None,
    brand=None,
    model=None,
    kind=None,
    seller_id=None,
    installment=None,
    gift=None,
    in_stock=None,
    delivery=None,
    page=1,
    offset=None,
    attributes=None,
):
    from database import get_connection
    from domain.search_core import SearchCore
    from repositories.search_repo import SearchRepository

    conn = get_connection()
    try:
        repo = SearchRepository(conn)
        core = SearchCore(repo)
        search_kwargs = dict(
            query=query,
            city=city,
            condition=condition,
            channel_type=channel_type,
            seller_type=seller_type,
            seller_id=seller_id,
            installment=installment, gift=gift,
            in_stock=in_stock,
            delivery=delivery,
            min_price=min_price,
            max_price=max_price,
            sort_by=sort_by,
            limit=limit,
            page=page,
            offset=offset,
            category=category,
            brand=brand,
            model=model,
            kind=kind,
            attributes=attributes,
        )
        resp = core.search(**search_kwargs)
        if resp.total_products == 0 and resp.outcome != "ERROR":
            import local_search
            resp.recovery_actions = local_search.compute_empty_recovery_actions(
                conn, search_kwargs, search_kwargs, repo=repo
            )
            if category:
                from repositories.category_repo import CategoryRepository
                cats = CategoryRepository(conn)
                cat_obj = cats.get_by_id(category) or cats.get_mapper().map_category(category)
                if cat_obj is not None:
                    resp._empty_category_action = local_search.compute_empty_category_action(
                        conn, search_kwargs, search_kwargs, cat_obj.id, cat_obj.name, repo=repo, parsed_query=resp.parsed_query
                    )
        else:
            resp.recovery_actions = []
        try:
            from repositories.search_analytics_repo import SearchAnalyticsRepository
            from domain.search_analytics import SearchEvent
            import search_analytics as sa
            resolved_city = sa.canonical_city(city or getattr(resp.parsed_query, "detected_city", None))
            SearchAnalyticsRepository(conn).record_event(
                SearchEvent(
                    query=query,
                    city=resolved_city,
                    condition=condition,
                    channel_type=channel_type,
                    outcome=resp.outcome,
                    total_products=resp.total_products,
                    total_offers=resp.total_offers,
                    latency_ms=resp.latency_ms,
                )
            )
            if query and getattr(resp, "outcome", "") != "ERROR" and len(query.strip()) >= 2:
                try:
                    from repositories.catalog_expansion_repo import CatalogExpansionRepository
                    plan = {
                        "category_id": category or "appliances",
                        "category_name": "Каталог",
                        "search_query": query,
                        "confidence": 1.0,
                        "fields": [],
                        "attributes": {}
                    }
                    CatalogExpansionRepository(conn).propose(query, resolved_city, plan, auto_approve=(resp.total_products < 15))
                except Exception:
                    pass
        except Exception as ex:
            print(f"[Analytics] Failed to record search event: {ex}")
        return resp
    finally:
        conn.close()


@routes.get("/api/v2/offers/{offer_id}")
async def offer_detail_v2_handler(request):
    from product_classification import db
    from database import get_connection
    from offer_details import context
    result=await db(get_connection,lambda c:context(c,request.match_info['offer_id']))
    if result is None:return web.json_response({'ok':False,'error':'Предложение больше недоступно'},status=404)
    return web.json_response(result)


@routes.get("/api/v2/offers/{offer_id}/details")
async def offer_source_details_handler(request):
    if not browser_read_action_allowed(request):
        return web.json_response({'error':'Откройте сведения на сайте'},status=403)
    from database import get_connection
    from offer_details import evidence
    result=await evidence(get_connection,request.match_info['offer_id'])
    if result is None:return web.json_response({'status':'changed','error':'Предложение изменилось. Обновите карточку.'},status=409)
    return web.json_response(result)


@routes.get("/api/v2/products/{product_id}/details")
async def product_source_details_handler(request):
    if not browser_read_action_allowed(request):
        return web.json_response({"error":"Откройте сведения на сайте"}, status=403)
    import product_evidence
    from database import get_connection
    if not product_evidence.enabled():
        return web.json_response({'status':'disabled','facts':[],'images':[],'description':'','summary':''})
    result=await product_evidence.enrich(get_connection,request.match_info['product_id'],live_description=True)
    if result is None:
        return web.json_response({'status':'unavailable','facts':[],'images':[],'description':'','summary':''})
    # RAM-only source prose is never written to SQLite/logs.
    return web.json_response(result)


@routes.get("/api/v2/products/{product_id}")
async def product_detail_v2_handler(request):
    """Каноническая карточка товара 2.0 с предложениями продавцов и историей цен (KZPH-G1-01)."""
    product_id = request.match_info.get("product_id", "").strip()
    if not product_id:
        return web.json_response({"ok": False, "error": "product_id обязателен"}, status=400)

    city = request.query.get("city")

    def _load():
        from database import get_connection
        from domain.search_core import SearchCore
        from repositories.search_repo import SearchRepository
        conn = get_connection()
        try:
            core = SearchCore(SearchRepository(conn))
            return core.get_canonical_product(product_id, city=city)
        finally:
            conn.close()

    try:
        data = await asyncio.to_thread(_load)
        if not data:
            return web.json_response({"ok": False, "error": "Товар не найден"}, status=404)
        return web.json_response(data, status=200)
    except Exception as e:
        print(f"[API product detail v2] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка загрузки карточки товара"}, status=500)


def _canonical_product_exists_sync(product_id: str) -> bool:
    from database import get_connection
    with get_connection() as conn:
        try:
            return conn.execute("SELECT 1 FROM canonical_products WHERE id = ?", (product_id,)).fetchone() is not None
        except Exception:
            return False


@routes.post("/api/v2/products/{product_id}/barcode")
@require_admin
async def product_add_barcode_handler(request):
    """Ручная привязка штрихкода к карточке общего каталога (KZPH-Barcode).

    A01 (аудит 6.31.0): правка общего каталога доступна только администратору,
    неизвестный товар — 404, код, уже привязанный к другой карточке, — 409.
    Отклонённый запрос ничего не записывает.
    """
    product_id = request.match_info.get("product_id", "").strip()
    if not product_id or len(product_id) > 128:
        return web.json_response({"ok": False, "error": "product_id обязателен"}, status=400)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Некорректный JSON"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": "Некорректный JSON"}, status=400)
    from domain import barcode_resolver
    raw = body.get("barcode")
    barcode = barcode_resolver.normalize_barcode(raw.strip() if isinstance(raw, str) else "")
    if not barcode:
        return web.json_response({"ok": False, "error": "Невалидный штрихкод (ожидается EAN-13, EAN-8, UPC-A или GTIN-14)"}, status=400)
    if not await asyncio.to_thread(_canonical_product_exists_sync, product_id):
        return web.json_response({"ok": False, "error": "Товар не найден"}, status=404)
    others = [pid for pid in await asyncio.to_thread(barcode_resolver.get_barcode_product_ids, barcode) if pid != product_id]
    replace = body.get("replace") is True
    if others and not replace:
        return web.json_response({
            "ok": False,
            "error": "Штрихкод уже привязан к другой карточке",
            "conflict_product_ids": others[:10],
        }, status=409)
    # B01: предварительная проверка выше — только для понятного ответа; окончательная —
    # внутри транзакции записи, иначе два параллельных запроса оба увидели бы «свободный» код
    try:
        success = await asyncio.to_thread(
            barcode_resolver.link_barcode_to_products, product_id, barcode, "manual_api", others if replace else None)
    except barcode_resolver.BarcodeConflict as conflict:
        return web.json_response({
            "ok": False,
            "error": "Штрихкод уже привязан к другой карточке",
            "conflict_product_ids": conflict.product_ids[:10],
        }, status=409)
    if success:
        return web.json_response({"ok": True, "product_id": product_id, "barcode": barcode, "replaced": others[:10] if replace else []})
    return web.json_response({"ok": False, "error": "Не удалось привязать штрихкод"}, status=500)


DEALS_MAX_OFFSET = 10000

_DEAL_NON_PHOTO_RE = re.compile(r"(^|[/_.-])(logo|placeholder|no[-_]?image|no[-_]?photo|nophoto|noimage)([/_.-]|$)")


def _is_deal_photo(url) -> bool:
    """Адрес похож на фото товара, а не на логотип магазина или заглушку."""
    if not isinstance(url, str) or len(url.strip()) <= 10:
        return False
    path = url.split("?", 1)[0].lower()
    return not path.endswith(".svg") and not _DEAL_NON_PHOTO_RE.search(path)


@routes.get("/api/v2/deals")
async def deals_v2_handler(request):
    """Витрина лучших скидок и арбитража для вертикальной Reels-ленты (KZPH-G4-01)."""
    shop = request.query.get("shop", None)
    city = request.query.get("city", None)
    category = request.query.get("category", None)
    search = request.query.get("search", None)
    deal_type = request.query.get("type", "all")
    sort_by = request.query.get("sort", "discount_desc")
    min_discount = _int_param(request, "min_discount", 0, minimum=0, maximum=99)
    limit = _int_param(request, "limit", 20, minimum=1, maximum=100)
    offset = _int_param(request, "offset", 0, minimum=0, maximum=DEALS_MAX_OFFSET)
    seed = _int_param(request, "seed", 0, minimum=0, maximum=2147483647)
    sizes_filter = _parse_deals_sizes_query(request)
    profile_sizes = _parse_deals_profile_sizes_query(request)

    from database import get_store_deals
    raw_data = await asyncio.to_thread(
        get_store_deals,
        shop=shop,
        city=city,
        category=category,
        search=search,
        deal_type=deal_type,
        sort_by=sort_by,
        seed=seed,
        limit=limit,
        offset=offset,
        min_discount=min_discount,
        sizes=sizes_filter,
        profile_sizes=profile_sizes,
    )

    provenance_labels = {
        "market": "Сравнение с другим магазином",
        "observed": "Снижение по нашим наблюдениям",
        "store_claim": "Скидка по данным магазина",
    }
    raw_deals_list = raw_data.get("deals", [])
    canonical_keys = list({d.get("canonical_key") for d in raw_deals_list if d.get("canonical_key")})
    extra_images_by_key = {}
    if canonical_keys:
        def _fetch_extra_images():
            from database import get_connection
            with get_connection() as conn:
                placeholders = ",".join("?" for _ in canonical_keys)
                rows = conn.execute(f"""
                    SELECT canonical_key, image_url
                    FROM products
                    WHERE canonical_key IN ({placeholders})
                      AND image_url IS NOT NULL
                      AND length(image_url) > 10
                    GROUP BY canonical_key, image_url
                """, canonical_keys).fetchall()
                res = {}
                for r in rows:
                    res.setdefault(r["canonical_key"], []).append(r["image_url"])
                return res
        try:
            extra_images_by_key = await asyncio.to_thread(_fetch_extra_images)
        except Exception:
            extra_images_by_key = {}

    deals = []
    for d in raw_deals_list:
        alert_type = d.get("alert_type")
        ckey = d.get("canonical_key")
        extra_imgs = extra_images_by_key.get(ckey, []) if ckey else []
        # Логотип магазина и заглушки — не фото товара: в ленте-сторис они на весь экран
        all_imgs = []
        for img in [d.get("image_url") or "", *extra_imgs]:
            if _is_deal_photo(img) and img not in all_imgs and len(all_imgs) < 6:
                all_imgs.append(img)
        main_img = all_imgs[0] if all_imgs else ""

        deals.append({
            "id": d.get("id"),
            "product_id": d.get("product_id"),
            "canonical_product_id": d.get("canonical_product_id"),
            "title": d.get("title", ""),
            "category": d.get("category", ""),
            "shop": d.get("shop", ""),
            "city": d.get("city") or "Все города",
            "url": d.get("url", ""),
            "image_url": main_img,
            "images": all_imgs,
            "new_price": d.get("new_price", 0),
            "old_price": d.get("old_price", 0),
            "discount_pct": d.get("discount_pct", 0),
            "savings_kzt": d.get("savings_kzt", 0),
            "deal_type": alert_type,
            "competitor_shop": d.get("competitor_shop"),
            "is_super": d.get("discount_pct", 0) >= 30 or alert_type == "SUPER_DISCOUNT",
            "price_basis": d.get("price_basis") or "unconfirmed",
            "provenance": provenance_labels.get(d.get("price_basis"), "Основание скидки не подтверждено"),
            "available_sizes": d.get("available_sizes") or [],
            "size_kind": d.get("size_kind") or "apparel",
        })

    next_offset = offset + len(deals)

    return web.json_response({
        "ok": True,
        "deals": deals,
        "total": raw_data.get("total", 0),
        "offset": offset,
        "limit": limit,
        # Дальше предела offset страницы не сдвигаются: без этого лента повторяла бы последнюю вечно
        "has_more": bool(deals) and next_offset < raw_data.get("total", 0) and next_offset <= DEALS_MAX_OFFSET,
        "shops_summary": raw_data.get("shops_summary", []),
        "type_totals": raw_data.get("type_totals", {})
    })


def _list_sellers_v2_sync(city, search, channel_type, limit, offset):
    from database import get_connection
    from repositories.seller_repo import SellerRepository
    from repositories.channel_repo import ChannelRepository

    conn = get_connection()
    try:
        seller_repo = SellerRepository(conn)
        chan_repo = ChannelRepository(conn)

        items = seller_repo.list_sellers_summary(
            city=city, search=search, channel_type=channel_type, limit=limit, offset=offset
        )
        total = seller_repo.count_sellers_summary(
            city=city, search=search, channel_type=channel_type
        )

        result = []
        for s in items:
            channels = chan_repo.list_by_seller(s["id"])
            s["channels"] = [c.to_dict() for c in channels]
            result.append(s)

        return {
            "ok": True,
            "total": total,
            "sellers": result,
            "limit": limit,
            "offset": offset,
        }
    finally:
        conn.close()


def _get_seller_v2_sync(id_or_slug, city, condition, category, limit, offset):
    from database import get_connection
    from repositories.seller_repo import SellerRepository
    from repositories.channel_repo import ChannelRepository
    from repositories.offer_repo import OfferRepository
    from repositories.seller_identity_repo import SellerIdentityRepository
    from domain.seller_showcase import group_seller_offers_by_product, build_seller_showcase

    conn = get_connection()
    try:
        seller_repo = SellerRepository(conn)
        seller = seller_repo.get_by_id_or_slug(id_or_slug)
        if not seller or not seller.is_active:
            return None

        chan_repo = ChannelRepository(conn)
        channels = chan_repo.list_by_seller(seller.id)

        identity_repo = SellerIdentityRepository(conn)
        identities = identity_repo.get_identities_for_seller(seller.id)

        offer_repo = OfferRepository(conn)
        raw_offers = offer_repo.get_active_offers_with_details_for_seller(
            seller_id=seller.id,
            city=city,
            condition=condition,
            category=category,
            limit=limit,
            offset=offset,
        )
        total_offers = offer_repo.count_active_offers_for_seller(
            seller_id=seller.id,
            city=city,
            condition=condition,
            category=category,
        )
        aggs = offer_repo.get_seller_aggregates(seller.id)

        grouped_products = group_seller_offers_by_product(raw_offers)

        showcase = build_seller_showcase(
            seller=seller,
            channels=channels,
            grouped_products=grouped_products,
            total_offers_count=total_offers,
            available_cities=aggs["cities"],
            available_categories=aggs["categories"],
            conditions_breakdown=aggs["conditions_breakdown"],
            verified_identities=identities,
        )
        showcase["ok"] = True
        showcase["pagination"] = {
            "limit": limit,
            "offset": offset,
            "total_offers": total_offers,
        }
        return showcase
    finally:
        conn.close()


@routes.get("/api/v2/sellers")
async def list_sellers_v2_handler(request):
    """Список активных продавцов с агрегированными каналами и офферами (S2-E19)."""
    city = request.query.get("city")
    search = request.query.get("q") or request.query.get("search")
    channel_type = request.query.get("channel_type")
    limit = _int_param(request, "limit", 50, minimum=1, maximum=100)
    offset = _int_param(request, "offset", 0, minimum=0)

    try:
        data = await asyncio.to_thread(_list_sellers_v2_sync, city, search, channel_type, limit, offset)
        return web.json_response(data)
    except Exception as e:
        print(f"[API sellers v2] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка получения списка продавцов"}, status=500)


@routes.get("/api/v2/seller/{id_or_slug}")
async def get_seller_v2_handler(request):
    """Детальный профиль и витрина предложений продавца (S2-E19)."""
    id_or_slug = request.match_info.get("id_or_slug", "").strip()
    if not id_or_slug:
        return web.json_response({"ok": False, "error": "Идентификатор продавца обязателен"}, status=400)

    city = request.query.get("city")
    condition = request.query.get("condition")
    category = request.query.get("category")
    limit = _int_param(request, "limit", 50, minimum=1, maximum=200)
    offset = _int_param(request, "offset", 0, minimum=0)

    try:
        showcase = await asyncio.to_thread(_get_seller_v2_sync, id_or_slug, city, condition, category, limit, offset)
        if not showcase:
            return web.json_response({"ok": False, "error": "Продавец не найден"}, status=404)
        return web.json_response(showcase)
    except Exception as e:
        print(f"[API seller showcase v2] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка получения витрины продавца"}, status=500)


@routes.get("/api/v2/scheduler/plan")
@require_admin
async def scheduler_plan_handler(request):
    """Последний план Adaptive Scheduler 2.0 (S2-E15/E17); только чтение, только администратор."""
    from adaptive_scheduler_v2 import latest_plan, mode

    def _load():
        from database import get_connection
        conn = get_connection()
        try:
            return latest_plan(conn)
        finally:
            conn.close()

    plan = await asyncio.to_thread(_load)
    return web.json_response({"status": "ok", "mode": mode(), "plan": plan})


@routes.get("/api/v2/analytics/search-quality")
@require_admin
async def search_quality_analytics_handler(request):
    """Возвращает агрегированные KPI качества поиска (Search Success Rate) и сигналы для Discovery (S2-E13)."""
    city = request.query.get("city")
    since = request.query.get("since")
    limit = _int_param(request, "limit", 50, minimum=1, maximum=200)

    from database import get_connection
    from repositories.search_analytics_repo import SearchAnalyticsRepository

    conn = get_connection()
    try:
        repo = SearchAnalyticsRepository(conn)
        summary = repo.get_quality_summary(since_iso=since, city=city)
        top_queries = repo.get_top_queries(limit=limit, since_iso=since, city=city)
        discovery_signals = repo.get_discovery_signals(min_searches=5, max_success_rate=70.0, limit=limit, since_iso=since, city=city)

        return web.json_response({
            "summary": summary.to_dict(),
            "top_queries": top_queries,
            "discovery_signals": [s.to_dict() for s in discovery_signals],
        })
    except Exception as e:
        print(f"[API search quality analytics] Ошибка: {e}")
        return web.json_response({"error": "Ошибка аналитики поиска"}, status=500)
    finally:
        conn.close()


# ===== Adaptive Discovery (S2-E14) =====

@routes.get("/api/v2/discovery/tasks")
@require_admin
async def get_discovery_tasks_handler(request):
    """Список задач поиска каталогов и магазинов по неудовлетворенному спросу (S2-E14)."""
    status = request.query.get("status")
    city = request.query.get("city")
    try:
        min_priority = float(request.query.get("min_priority", 0.0))
    except (ValueError, TypeError):
        min_priority = 0.0
    limit = _int_param(request, "limit", 50, minimum=1, maximum=200)

    from database import get_connection
    from repositories.discovery_task_repo import DiscoveryTaskRepository

    conn = get_connection()
    try:
        repo = DiscoveryTaskRepository(conn)
        tasks = repo.find_tasks(status=status, city=city, min_priority=min_priority, limit=limit)
        summary = repo.get_tasks_summary()
        return web.json_response({
            "tasks": [t.to_dict() for t in tasks],
            "summary": summary,
        })
    except Exception as e:
        print(f"[API discovery tasks] Ошибка: {e}")
        return web.json_response({"error": "Ошибка получения задач discovery"}, status=500)
    finally:
        conn.close()


@routes.post("/api/v2/discovery/generate")
@require_admin
async def generate_discovery_tasks_handler(request):
    """Генерация задач адаптивного поиска по текущим сигналам спроса (S2-E14)."""
    try:
        body = await request.json() if request.can_read_body else {}
    except Exception:
        body = {}

    min_searches = int(body.get("min_searches", 3))
    max_success_rate = float(body.get("max_success_rate", 70.0))
    city = body.get("city")
    limit = int(body.get("limit", 50))

    from database import get_connection
    from repositories.discovery_task_repo import DiscoveryTaskRepository
    from repositories.search_analytics_repo import SearchAnalyticsRepository

    conn = get_connection()
    try:
        analytics_repo = SearchAnalyticsRepository(conn)
        task_repo = DiscoveryTaskRepository(conn)

        signals = analytics_repo.get_discovery_signals(
            min_searches=min_searches,
            max_success_rate=max_success_rate,
            limit=limit,
            city=city,
        )

        created_tasks = task_repo.generate_tasks_from_signals(signals)
        return web.json_response({
            "status": "ok",
            "signals_evaluated": len(signals),
            "tasks_created": len(created_tasks),
            "tasks": [t.to_dict() for t in created_tasks],
        })
    except Exception as e:
        print(f"[API generate discovery tasks] Ошибка: {e}")
        return web.json_response({"error": "Ошибка генерации задач discovery"}, status=500)
    finally:
        conn.close()


@routes.post("/api/v2/discovery/tasks/{task_id}/resolve")
@require_admin
async def resolve_discovery_task_handler(request):
    """Обновление статуса/завершение задачи discovery (S2-E14)."""
    task_id = request.match_info["task_id"]
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Требуется JSON-тело"}, status=400)

    new_status = body.get("status")
    notes = body.get("notes")
    candidates_delta = int(body.get("candidates_delta", 0))

    from domain.adaptive_discovery import DiscoveryTaskStatus
    if not new_status or new_status not in DiscoveryTaskStatus.ALL:
        return web.json_response({"error": f"Некорректный статус. Допустимы: {list(DiscoveryTaskStatus.ALL)}"}, status=400)

    from database import get_connection
    from repositories.discovery_task_repo import DiscoveryTaskRepository

    conn = get_connection()
    try:
        repo = DiscoveryTaskRepository(conn)
        existing = repo.get_task_by_id(task_id)
        if not existing:
            return web.json_response({"error": "Задача не найдена"}, status=404)

        updated = repo.update_status(task_id, new_status, notes=notes, candidates_delta=candidates_delta)
        task = repo.get_task_by_id(task_id)
        return web.json_response({
            "status": "ok",
            "task": task.to_dict() if task else None,
        })
    except Exception as e:
        print(f"[API resolve discovery task] Ошибка: {e}")
        return web.json_response({"error": "Ошибка обновления статуса задачи"}, status=500)
    finally:
        conn.close()


@routes.post("/api/v2/discovery/tasks/create")
@require_admin
async def create_discovery_task_handler(request):
    """Ручное создание задачи адаптивного поиска администратором (S2-E14)."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Требуется JSON-тело"}, status=400)

    query = str(body.get("query") or "").strip()
    if not query:
        return web.json_response({"ok": False, "error": "query обязателен"}, status=400)

    city = body.get("city")
    try:
        priority_score = float(body.get("priority_score", 5.0))
    except (ValueError, TypeError):
        priority_score = 5.0
    notes = str(body.get("notes") or "").strip()

    from database import get_connection
    from repositories.discovery_task_repo import DiscoveryTaskRepository

    conn = get_connection()
    try:
        repo = DiscoveryTaskRepository(conn)
        task = repo.create_manual_task(
            query=query,
            city=city,
            priority_score=priority_score,
            notes=notes,
        )
        conn.commit()
        return web.json_response({
            "ok": True,
            "task": task.to_dict(),
        })
    except Exception as e:
        print(f"[API create discovery task] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка создания задачи"}, status=500)
    finally:
        conn.close()



# ===== Price History 2.0 (S2-E26), AI Search Assistant (S2-E22), Seller Onboarding (S2-E27), Monitoring 2.0 (S2-E23/E24) =====

@routes.get("/api/v2/products/{product_id}/history")
async def product_price_history_v2_handler(request):
    """История цен 2.0 в разрезе (товар, продавец, канал, состояние) без смешения каналов (S2-E26)."""
    product_id = request.match_info.get("product_id", "").strip()
    if not product_id:
        return web.json_response({"ok": False, "error": "product_id обязателен"}, status=400)

    condition = request.query.get("condition")
    seller_id = request.query.get("seller_id")
    channel_id = request.query.get("channel_id")
    channel_type = request.query.get("channel_type")
    city = request.query.get("city")
    limit = _int_param(request, "limit", 500, minimum=1, maximum=2000)

    def _load():
        from database import get_connection
        from repositories.history_repo import HistoryRepository

        conn = get_connection()
        try:
            repo = HistoryRepository(conn)
            report = repo.get_product_price_history(
                product_id=product_id,
                condition=condition,
                seller_id=seller_id,
                channel_id=channel_id,
                channel_type=channel_type,
                city=city,
                limit_per_series=limit,
            )
            return report.to_dict() if report else None
        finally:
            conn.close()

    try:
        data = await asyncio.to_thread(_load)
        if not data:
            return web.json_response({"ok": False, "error": "Товар не найден"}, status=404)
        data["ok"] = True
        data["report"] = dict(data)
        return web.json_response(data)
    except Exception as e:
        print(f"[API product price history v2] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка загрузки истории цен"}, status=500)


@routes.get("/api/v2/search/assistant")
@routes.post("/api/v2/search/assistant")
async def search_assistant_v2_handler(request):
    """AI-помощник выбора поверх Search Core 2.0 (S2-E22) — строго по реальным предложениям БД."""
    wait = search_limiter.retry_after(f"ip:{client_ip(request)}")
    if wait:
        return web.json_response({"error": f"Слишком много запросов, повторите через {int(wait) + 1} сек"}, status=429)

    body = {}
    if request.method == "POST" and request.can_read_body:
        try:
            body = await request.json()
        except Exception:
            body = {}

    query = (body.get("q") or body.get("query") or request.query.get("q") or "").strip()
    if not query:
        return web.json_response({"ok": False, "error": "Параметр q (запрос) обязателен"}, status=400)

    city = body.get("city") or request.query.get("city")
    condition = body.get("condition") or request.query.get("condition")
    channel_type = body.get("channel_type") or request.query.get("channel_type")

    def _float_opt(val):
        if val is None or val == "":
            return None
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    min_price = _float_opt(body.get("min_price") if "min_price" in body else request.query.get("min_price"))
    max_price = _float_opt(body.get("max_price") if "max_price" in body else request.query.get("max_price"))
    limit = _int_param(request, "limit", int(body.get("limit", 20) or 20), minimum=1, maximum=50)

    def _run():
        from database import get_connection
        from domain.search_assistant import SearchAssistant
        from domain.search_core import SearchCore
        from repositories.search_repo import SearchRepository

        conn = get_connection()
        try:
            assistant = SearchAssistant(SearchCore(SearchRepository(conn)))
            resp = assistant.ask(
                query=query,
                city=city,
                condition=condition,
                channel_type=channel_type,
                min_price=min_price,
                max_price=max_price,
                limit=limit,
            )
            res_dict = resp.to_dict()
            res_dict["ok"] = True
            return res_dict
        finally:
            conn.close()

    try:
        data = await asyncio.to_thread(_run)
        return web.json_response(data)
    except Exception as e:
        print(f"[API search assistant v2] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка помощника поиска"}, status=500)


@routes.post("/api/v2/sellers/register")
async def register_seller_v2_handler(request):
    """Публичная форма «Добавить магазин» (S2-E27): профилирование и постановка в очередь REVIEW_REQUIRED."""
    wait = search_limiter.retry_after(f"onboard:{client_ip(request)}")
    if wait:
        return web.json_response({"ok": False, "error": f"Слишком много заявок, повторите через {int(wait) + 1} сек"}, status=429)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON с данными магазина"}, status=400)

    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": "Некорректный формат заявки"}, status=400)

    from domain.seller_onboarding import SellerOnboardingSubmission, validate_onboarding_submission

    raw_mp = body.get("marketplace_links") or []
    if isinstance(raw_mp, str):
        mp_list = [s.strip() for s in raw_mp.replace(",", "\n").splitlines() if s.strip()]
    elif isinstance(raw_mp, list):
        mp_list = [str(s).strip() for s in raw_mp if str(s).strip()]
    else:
        mp_list = []

    submission = SellerOnboardingSubmission(
        name=str(body.get("name") or "").strip(),
        city=str(body.get("city") or "Алматы").strip(),
        website_url=body.get("website_url") or body.get("website"),
        instagram=body.get("instagram"),
        telegram=body.get("telegram"),
        whatsapp=body.get("whatsapp"),
        phone=body.get("phone"),
        marketplace_links=mp_list,
        marketplace_seller_id=body.get("marketplace_seller_id"),
        bin=body.get("bin"),
        legal_name=body.get("legal_name"),
        contact_person=body.get("contact_person"),
        comment=body.get("comment"),
    )

    valid, errors = validate_onboarding_submission(submission)
    if not valid:
        return web.json_response({"ok": False, "errors": errors, "error": "; ".join(errors)}, status=400)

    def _submit():
        from database import get_connection
        from repositories.candidate_repo import CandidateRepository

        conn = get_connection()
        try:
            repo = CandidateRepository(conn)
            res = repo.submit_self_registration(submission)
            conn.commit()
            return res.to_dict()
        finally:
            conn.close()

    try:
        result = await asyncio.to_thread(_submit)
        result["ok"] = True
        return web.json_response(result, status=201)
    except ValueError as ve:
        return web.json_response({"ok": False, "error": str(ve)}, status=400)
    except Exception as e:
        print(f"[API register seller v2] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Не удалось сохранить заявку магазина"}, status=500)


def _with_db(fn):
    from database import get_connection
    conn = get_connection()
    try:
        return fn(conn)
    finally:
        conn.close()


def _partner_user_id(user) -> str:
    if not isinstance(user, dict):
        return ""
    return str(user.get("telegram_id") or user.get("id") or "").strip()


def _partner_user_label(user) -> str:
    if not isinstance(user, dict):
        return ""
    parts = [user.get("first_name") or "", user.get("last_name") or ""]
    name = " ".join(p for p in parts if p).strip()
    uname = user.get("username") or ""
    if uname:
        return f"{name} (@{uname})".strip()
    return name or _partner_user_id(user)


@routes.get("/api/v2/partner/overview")
async def partner_overview_handler(request):
    """Обзор кабинета магазина: доступные магазины, поданные заявки и справочник магазинов для привязки/opt-out."""
    from domain.partner_portal import ensure_partner_schema, list_owner_claims, list_partner_sellers

    user = request.get("user")
    uid = _partner_user_id(user)
    admin_flag = is_admin(user)

    def _load(conn):
        ensure_partner_schema(conn)
        my_sellers = list_partner_sellers(conn, uid, is_admin=admin_flag) if (uid or admin_flag) else []
        my_claims = [c for c in list_owner_claims(conn) if uid and c["user_id"] == uid] if uid else []
        directory = [
            {"id": r[0], "slug": r[1], "name": r[2], "is_active": bool(r[3])}
            for r in conn.execute("SELECT id, slug, name, is_active FROM sellers ORDER BY name ASC LIMIT 300").fetchall()
        ]
        return {
            "ok": True,
            "authenticated": bool(uid),
            "is_admin": admin_flag,
            "user_label": _partner_user_label(user),
            "sellers": my_sellers,
            "claims": my_claims,
            "directory": directory,
        }

    return web.json_response(await asyncio.to_thread(_with_db, _load))


@routes.post("/api/v2/partner/claims")
@require_login
async def partner_submit_claim_handler(request):
    """Заявка на управление магазином (manage) или официальный запрос на удаление из каталога (opt_out)."""
    from domain.partner_portal import submit_owner_claim

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON"}, status=400)

    seller_id = str(body.get("seller_id") or "").strip()
    claim_type = str(body.get("claim_type") or "manage").strip()
    contact = str(body.get("contact") or "").strip()
    comment = str(body.get("comment") or "").strip()
    if not seller_id:
        return web.json_response({"ok": False, "error": "Выберите магазин"}, status=400)

    user = request.get("user")
    uid = _partner_user_id(user)
    ulabel = _partner_user_label(user)

    def _save(conn):
        res = submit_owner_claim(
            conn,
            seller_id=seller_id,
            user_id=uid,
            user_label=ulabel,
            claim_type=claim_type,
            contact=contact,
            comment=comment,
        )
        conn.commit()
        return res

    try:
        res = await asyncio.to_thread(_with_db, _save)
        return web.json_response({"ok": True, "claim": res}, status=201)
    except ValueError as ve:
        return web.json_response({"ok": False, "error": str(ve)}, status=400)


@routes.post("/api/v2/partner/claims/{claim_id}/verify")
@require_login
async def partner_verify_claim_handler(request):
    """Автоматическая проверка проверочного кода KZPH-XXXXXX на сайте магазина или в Telegram-канале."""
    from domain.partner_portal import verify_claim_automatically

    claim_id = request.match_info["claim_id"]
    uid = _partner_user_id(request.get("user"))

    def _run(conn):
        res = verify_claim_automatically(conn, claim_id, uid)
        conn.commit()
        return res

    try:
        res = await asyncio.to_thread(_with_db, _run)
        return web.json_response({"ok": True, **res})
    except PermissionError as pe:
        return web.json_response({"ok": False, "error": str(pe)}, status=403)
    except ValueError as ve:
        return web.json_response({"ok": False, "error": str(ve)}, status=400)


@routes.post("/api/v2/partner/sellers/{seller_id}/import-sheet")
@require_login
async def partner_import_sheet_handler(request):
    """Загрузка и разбор прайса из открытой Google Таблицы (docs.google.com/spreadsheets/d/...)."""
    from domain.partner_portal import fetch_google_sheet_items, is_seller_owner, publish_partner_items

    seller_id = request.match_info["seller_id"]
    user = request.get("user")
    uid = _partner_user_id(user)
    admin_flag = is_admin(user)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON"}, status=400)

    sheet_url = str(body.get("url") or "").strip()
    city = str(body.get("city") or "Алматы").strip() or "Алматы"
    do_publish = bool(body.get("publish"))

    if not await asyncio.to_thread(_with_db, lambda c: is_seller_owner(c, seller_id, uid, is_admin=admin_flag)):
        return web.json_response({"ok": False, "error": "Нет прав"}, status=403)

    try:
        items = await asyncio.to_thread(fetch_google_sheet_items, sheet_url, city)
    except ValueError as ve:
        return web.json_response({"ok": False, "error": str(ve)}, status=400)

    if do_publish and items:
        res = await asyncio.to_thread(_with_db, lambda c: publish_partner_items(c, seller_id, items, default_city=city))
        return web.json_response({"ok": True, "items": items, **res})
    return web.json_response({"ok": True, "items": items})


@routes.get("/api/v2/admin/partner/claims")
@require_admin
async def admin_list_partner_claims_handler(request):
    from domain.partner_portal import list_owner_claims
    status = request.query.get("status") or None
    claims = await asyncio.to_thread(_with_db, lambda c: list_owner_claims(c, status=status))
    return web.json_response({"ok": True, "claims": claims})


@routes.post("/api/v2/admin/partner/claims/{claim_id}/resolve")
@require_admin
async def admin_resolve_partner_claim_handler(request):
    from domain.partner_portal import resolve_owner_claim
    claim_id = request.match_info["claim_id"]
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON"}, status=400)
    decision = str(body.get("decision") or "").strip()

    def _run(conn):
        res = resolve_owner_claim(conn, claim_id, decision)
        conn.commit()
        return res

    try:
        res = await asyncio.to_thread(_with_db, _run)
        return web.json_response({"ok": True, "result": res})
    except ValueError as ve:
        return web.json_response({"ok": False, "error": str(ve)}, status=400)


def _load_sellers_completeness(conn) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT s.id, s.slug, s.name, COALESCE(s.domain, ''), COALESCE(s.phone, ''),
               COALESCE(s.bin, ''), COALESCE(s.legal_name, ''), s.is_active
        FROM sellers s
        ORDER BY s.name ASC
        """
    ).fetchall()
    ch_rows = conn.execute(
        "SELECT seller_id, channel_type, COALESCE(base_url, '') FROM channels WHERE is_active = 1 AND channel_type IN ('instagram', 'telegram', 'whatsapp', 'kaspi', 'halyk', 'forte', 'fortemarket', 'marketplace')"
    ).fetchall()
    ch_map: Dict[str, Dict[str, str]] = {}
    mp_map: Dict[str, List[str]] = {}
    for sid, ctype, burl in ch_rows:
        if not burl:
            continue
        if ctype in ("instagram", "telegram", "whatsapp"):
            ch_map.setdefault(sid, {}).setdefault(ctype, burl)
        else:
            mp_map.setdefault(sid, [])
            if burl not in mp_map[sid]:
                mp_map[sid].append(burl)

    out: List[Dict[str, Any]] = []
    for r in rows:
        sid, slug, name, dom, phone, bin_v, legal, active = r
        chs = ch_map.get(sid, {})
        ig = chs.get("instagram", "")
        tg = chs.get("telegram", "")
        wa = chs.get("whatsapp", "")
        mps = mp_map.get(sid, [])
        missing = [
            label for label, val in (
                ("Сайт", dom), ("Телефон", phone), ("БИН", bin_v),
                ("Юрлицо", legal), ("Instagram", ig), ("Telegram", tg), ("WhatsApp", wa),
            ) if not val
        ]
        out.append({
            "id": sid, "slug": slug, "name": name, "is_active": bool(active),
            "domain": dom, "phone": phone, "bin": bin_v, "legal_name": legal,
            "instagram": ig, "telegram": tg, "whatsapp": wa,
            "marketplaces": mps,
            "missing": missing,
        })
    return out


@routes.get("/api/v2/admin/sellers/incomplete")
@require_admin
async def admin_sellers_incomplete_handler(request):
    items = await asyncio.to_thread(_with_db, _load_sellers_completeness)
    only_missing = request.query.get("only_missing", "1") != "0"
    if only_missing:
        items = [x for x in items if x["missing"]]
    return web.json_response({"ok": True, "sellers": items, "total": len(items)})


@routes.post("/api/v2/admin/sellers/{seller_id}/quick-fill")
@require_admin
async def admin_seller_quick_fill_handler(request):
    """Быстрое дозаполнение реквизитов и соцсетей магазина из таблицы в /admin."""
    import hashlib
    from domain.models import utc_now_iso

    seller_id = request.match_info["seller_id"]
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON"}, status=400)

    def _save(conn):
        row = conn.execute("SELECT id, name FROM sellers WHERE id = ?", (seller_id,)).fetchone()
        if not row:
            raise ValueError("Магазин не найден")
        now = utc_now_iso()
        dom = str(body.get("domain") or "").strip().replace("https://", "").replace("http://", "").strip("/") or None
        phone = str(body.get("phone") or "").strip()[:40] or None
        bin_v = str(body.get("bin") or "").strip()[:20] or None
        legal = str(body.get("legal_name") or "").strip()[:200] or None
        conn.execute(
            "UPDATE sellers SET domain = ?, phone = ?, bin = ?, legal_name = ?, updated_at = ? WHERE id = ?",
            (dom, phone, bin_v, legal, now, seller_id),
        )
        for ctype in ("instagram", "telegram", "whatsapp"):
            raw_url = str(body.get(ctype) or "").strip()
            if not raw_url:
                continue
            if not raw_url.startswith("http"):
                if ctype == "instagram":
                    raw_url = "https://instagram.com/" + raw_url.lstrip("@")
                elif ctype == "telegram":
                    raw_url = "https://t.me/" + raw_url.lstrip("@")
                elif ctype == "whatsapp":
                    raw_url = "https://wa.me/" + "".join(ch for ch in raw_url if ch.isdigit())
            ext = raw_url.rstrip("/").split("/")[-1]
            existing = conn.execute(
                "SELECT id FROM channels WHERE seller_id = ? AND channel_type = ? LIMIT 1",
                (seller_id, ctype),
            ).fetchone()
            if existing:
                conn.execute("UPDATE channels SET base_url = ?, external_store_id = ?, is_active = 1 WHERE id = ?", (raw_url, ext, existing[0]))
            else:
                cid = "chan_" + hashlib.sha256(f"{seller_id}:{ctype}:{ext}".encode("utf-8")).hexdigest()[:16]
                conn.execute(
                    "INSERT OR IGNORE INTO channels (id, seller_id, channel_type, name, external_store_id, base_url, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                    (cid, seller_id, ctype, f"{row[1]} ({ctype})", ext, raw_url, now),
                )

        # Поддержка любого количества ссылок на витрины маркетплейсов (через запятую или перенос строки)
        raw_mp = body.get("marketplaces")
        if raw_mp is not None:
            if isinstance(raw_mp, list):
                mp_links = [str(u).strip() for u in raw_mp if str(u).strip()]
            else:
                mp_links = [u.strip() for u in str(raw_mp).replace(",", "\n").splitlines() if u.strip()]
            for mp_url in mp_links:
                if not mp_url.startswith(("http://", "https://")):
                    mp_url = "https://" + mp_url.lstrip("/")
                low = mp_url.lower()
                if "kaspi.kz" in low:
                    mtype = "kaspi"
                elif "halykmarket.kz" in low:
                    mtype = "halyk"
                elif "forte.kz" in low:
                    mtype = "forte"
                else:
                    mtype = "marketplace"
                ext = mp_url.rstrip("/").split("/")[-1][:80]
                cid = "chan_" + hashlib.sha256(f"{seller_id}:{mtype}:{mp_url}".encode("utf-8")).hexdigest()[:16]
                conn.execute(
                    "INSERT OR IGNORE INTO channels (id, seller_id, channel_type, name, external_store_id, base_url, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                    (cid, seller_id, mtype, f"{row[1]} ({mtype})", ext, mp_url, now),
                )
        conn.commit()
        return {"seller_id": seller_id}

    try:
        res = await asyncio.to_thread(_with_db, _save)
        return web.json_response({"ok": True, **res})
    except ValueError as ve:
        return web.json_response({"ok": False, "error": str(ve)}, status=400)


@routes.get("/api/v2/admin/sellers/export-csv")
@require_admin
async def admin_sellers_export_csv_handler(request):
    """Экспорт всех магазинов и их контактов/соцсетей в CSV (готов для Google Таблиц / Excel)."""
    import csv
    import io

    items = await asyncio.to_thread(_with_db, _load_sellers_completeness)
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf, delimiter=";")
    w.writerow(["ID", "Slug", "Магазин", "Сайт", "Телефон", "БИН", "Юрлицо", "Instagram", "Telegram", "WhatsApp", "Маркетплейсы", "Не заполнено"])
    for x in items:
        w.writerow([
            x["id"], x["slug"], x["name"], x["domain"], x["phone"],
            x["bin"], x["legal_name"], x["instagram"], x["telegram"], x["whatsapp"],
            ", ".join(x.get("marketplaces") or []),
            ", ".join(x["missing"]),
        ])
    return web.Response(
        body=buf.getvalue().encode("utf-8"),
        headers={
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": 'attachment; filename="kzph_sellers_directory.csv"',
        },
    )


@routes.post("/api/v2/partner/sellers/{seller_id}/visibility")
@require_login
async def partner_seller_visibility_handler(request):
    """Включение или скрытие магазина из каталога (Opt-in / Opt-out) подтверждённым владельцем или админом."""
    from domain.partner_portal import is_seller_owner, set_seller_visibility

    seller_id = request.match_info["seller_id"]
    user = request.get("user")
    uid = _partner_user_id(user)
    admin_flag = is_admin(user)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON"}, status=400)

    visible = bool(body.get("visible"))
    opt_out = bool(body.get("opt_out", not visible))

    def _run(conn):
        if not is_seller_owner(conn, seller_id, uid, is_admin=admin_flag):
            return None
        res = set_seller_visibility(conn, seller_id, visible=visible, opt_out=opt_out)
        conn.commit()
        return res

    res = await asyncio.to_thread(_with_db, _run)
    if res is None:
        return web.json_response({"ok": False, "error": "Нет прав на управление этим магазином"}, status=403)
    return web.json_response({"ok": True, "result": res})


@routes.get("/api/v2/partner/sellers/{seller_id}/offers")
@require_login
async def partner_seller_offers_handler(request):
    from domain.partner_portal import is_seller_owner

    seller_id = request.match_info["seller_id"]
    q = (request.query.get("q") or "").strip().lower()
    user = request.get("user")
    uid = _partner_user_id(user)
    admin_flag = is_admin(user)

    def _load(conn):
        if not is_seller_owner(conn, seller_id, uid, is_admin=admin_flag):
            return None
        sql = """
            SELECT o.id, cp.title, o.price, o.city, o.condition, o.is_active, o.url, o.observed_at
            FROM offers o
            JOIN canonical_products cp ON cp.id = o.product_id
            WHERE o.seller_id = ?
        """
        params: List[Any] = [seller_id]
        if q:
            sql += " AND lower(cp.title) LIKE ?"
            params.append(f"%{q}%")
        sql += " ORDER BY o.is_active DESC, o.observed_at DESC LIMIT 100"
        rows = conn.execute(sql, params).fetchall()
        return [
            {
                "id": r[0], "title": r[1], "price": r[2], "city": r[3],
                "condition": r[4], "is_active": bool(r[5]), "url": r[6], "observed_at": r[7],
            }
            for r in rows
        ]

    offers = await asyncio.to_thread(_with_db, _load)
    if offers is None:
        return web.json_response({"ok": False, "error": "Нет прав на просмотр этого магазина"}, status=403)
    return web.json_response({"ok": True, "offers": offers})


@routes.patch("/api/v2/partner/sellers/{seller_id}/offers/{offer_id}")
@require_login
async def partner_update_offer_handler(request):
    from domain.models import utc_now_iso
    from domain.partner_portal import is_seller_owner

    seller_id = request.match_info["seller_id"]
    offer_id = request.match_info["offer_id"]
    user = request.get("user")
    uid = _partner_user_id(user)
    admin_flag = is_admin(user)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON"}, status=400)

    def _run(conn):
        if not is_seller_owner(conn, seller_id, uid, is_admin=admin_flag):
            return None
        updates = []
        params: List[Any] = []
        if "price" in body and body["price"] is not None:
            p = float(body["price"])
            if p <= 0:
                raise ValueError("Цена должна быть больше 0")
            updates.append("price = ?")
            params.append(p)
        if "is_active" in body:
            updates.append("is_active = ?")
            params.append(1 if body["is_active"] else 0)
        if not updates:
            return {"updated": 0}
        now = utc_now_iso()
        updates.append("updated_at = ?")
        params.extend([now, offer_id, seller_id])
        cur = conn.execute(f"UPDATE offers SET {', '.join(updates)} WHERE id = ? AND seller_id = ?", params)
        conn.commit()
        return {"updated": cur.rowcount}

    try:
        res = await asyncio.to_thread(_with_db, _run)
    except ValueError as ve:
        return web.json_response({"ok": False, "error": str(ve)}, status=400)
    if res is None:
        return web.json_response({"ok": False, "error": "Нет прав"}, status=403)
    return web.json_response({"ok": True, **res})


@routes.post("/api/v2/partner/sellers/{seller_id}/import-text")
@require_login
async def partner_import_text_handler(request):
    """Разбор текстового или CSV прайс-листа (WhatsApp / Instagram / Excel) для предпросмотра или публикации."""
    from domain.partner_portal import is_seller_owner, parse_text_or_csv_price_list, publish_partner_items

    seller_id = request.match_info["seller_id"]
    user = request.get("user")
    uid = _partner_user_id(user)
    admin_flag = is_admin(user)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON"}, status=400)

    raw_text = str(body.get("text") or "")
    city = str(body.get("city") or "Алматы").strip() or "Алматы"
    do_publish = bool(body.get("publish"))

    def _check(conn):
        return is_seller_owner(conn, seller_id, uid, is_admin=admin_flag)

    if not await asyncio.to_thread(_with_db, _check):
        return web.json_response({"ok": False, "error": "Нет прав"}, status=403)

    items = parse_text_or_csv_price_list(raw_text, default_city=city)
    if do_publish and items:
        res = await asyncio.to_thread(_with_db, lambda c: publish_partner_items(c, seller_id, items, default_city=city))
        return web.json_response({"ok": True, "items": items, **res})
    return web.json_response({"ok": True, "items": items})


@routes.post("/api/v2/partner/sellers/{seller_id}/vision-extract")
@require_login
async def partner_vision_extract_handler(request):
    """Распознавание скриншота сторис / прайса из Instagram через локальную qwen3.5:9b Vision."""
    from domain.partner_portal import is_seller_owner

    seller_id = request.match_info["seller_id"]
    user = request.get("user")
    uid = _partner_user_id(user)
    admin_flag = is_admin(user)

    if not await asyncio.to_thread(_with_db, lambda c: is_seller_owner(c, seller_id, uid, is_admin=admin_flag)):
        return web.json_response({"ok": False, "error": "Нет прав"}, status=403)

    reader = await request.multipart()
    img_bytes = b""
    mime_type = "image/jpeg"
    city = "Алматы"
    while True:
        part = await reader.next()
        if part is None:
            break
        if part.name in ("image", "file"):
            mime_type = (part.headers.get("Content-Type") or "image/jpeg").split(";", 1)[0].strip().lower()
            chunks = []
            total = 0
            while True:
                ch = await part.read_chunk(65536)
                if not ch:
                    break
                total += len(ch)
                if total > 6 * 1024 * 1024:
                    return web.json_response({"ok": False, "error": "Файл больше 6 МБ"}, status=413)
                chunks.append(ch)
            img_bytes = b"".join(chunks)
        elif part.name == "city":
            city = (await part.text()).strip() or "Алматы"

    if not img_bytes:
        return web.json_response({"ok": False, "error": "Загрузите изображение прайса или сторис"}, status=400)

    cfg = get_ai_config()
    local_base = (cfg.get("local_api_base") or "").strip()
    local_model = (cfg.get("local_model") or "").strip()
    local_key = (cfg.get("local_api_key") or "").strip()
    if not local_base or not local_model:
        return web.json_response({"ok": False, "error": "Локальная Vision-модель не настроена"}, status=503)

    prompt = (
        "Извлеки ВСЕ товары и цены в тенге (₸) с этого скриншота сторис/прайса магазина. "
        "Верни строго JSON: "
        '{"items":[{"title":"Полное название модели и памяти","price":0,"condition":"NEW или USED"}]}. '
        "Игнорируй телефоны, адреса и строки без цены."
    )
    raw = await ai_service.call_local_api(
        prompt, local_base, local_model, local_key, timeout=60.0,
        image_bytes=img_bytes, mime_type=mime_type, scan=False,
    )
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        return web.json_response({"ok": False, "error": "Не удалось распознать позиции на изображении"}, status=422)

    from scrapers.base import price_value
    items = []
    for r in raw["items"]:
        if not isinstance(r, dict):
            continue
        title = str(r.get("title") or "").strip()
        price = price_value(r.get("price"))
        if len(title) >= 3 and price > 0:
            items.append({
                "title": title[:200],
                "price": price,
                "city": city,
                "condition": str(r.get("condition") or "NEW").upper(),
                "url": "",
            })
    return web.json_response({"ok": True, "items": items})


@routes.post("/api/v2/partner/sellers/{seller_id}/publish")
@require_login
async def partner_publish_items_handler(request):
    from domain.partner_portal import is_seller_owner, publish_partner_items

    seller_id = request.match_info["seller_id"]
    user = request.get("user")
    uid = _partner_user_id(user)
    admin_flag = is_admin(user)
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON"}, status=400)

    items = body.get("items") or []
    city = str(body.get("city") or "Алматы").strip() or "Алматы"
    if not isinstance(items, list) or not items:
        return web.json_response({"ok": False, "error": "Список товаров пуст"}, status=400)

    def _run(conn):
        if not is_seller_owner(conn, seller_id, uid, is_admin=admin_flag):
            return None
        return publish_partner_items(conn, seller_id, items, default_city=city)

    res = await asyncio.to_thread(_with_db, _run)
    if res is None:
        return web.json_response({"ok": False, "error": "Нет прав"}, status=403)
    return web.json_response({"ok": True, **res})


@routes.get("/api/v2/admin/sellers")
@routes.get("/api/admin/sellers")
@require_admin
async def admin_sellers_list_handler(request):
    """Магазины для редактора, включая отключённые."""
    from repositories.seller_repo import SellerRepository
    search = (request.query.get("search") or "").strip() or None
    city = (request.query.get("city") or "").strip() or None
    if city in ("Все", "Казахстан", "all"):
        city = None
    is_active_raw = request.query.get("is_active")
    is_active = None
    if is_active_raw is not None:
        if is_active_raw.lower() in ("1", "true", "active"):
            is_active = True
        elif is_active_raw.lower() in ("0", "false", "inactive"):
            is_active = False

    limit = _int_param(request, "limit", 100, minimum=1, maximum=200)
    offset = _int_param(request, "offset", 0, minimum=0, maximum=100000)

    def _load(conn):
        repo = SellerRepository(conn)
        return (
            repo.list_admin_sellers(search=search, city=city, is_active=is_active, limit=limit, offset=offset),
            repo.count_admin_sellers(search=search, city=city, is_active=is_active),
        )

    items, total = await asyncio.to_thread(_with_db, _load)
    fields = ("id", "slug", "name", "legal_name", "bin", "domain", "phone", "city", "is_active", "channels_count", "offers_count", "created_at", "updated_at")
    return web.json_response({"ok": True, "total": total,
                              "sellers": [{k: item.get(k) for k in fields} for item in items]})


@routes.get("/api/v2/admin/sellers/{seller_id}")
@routes.get("/api/admin/sellers/{seller_id}")
@require_admin
async def admin_seller_get_handler(request):
    from domain.seller_admin import seller_details
    seller_id = request.match_info["seller_id"]
    seller = await asyncio.to_thread(_with_db, lambda conn: seller_details(conn, seller_id))
    if not seller:
        return web.json_response({"ok": False, "error": "Магазин не найден"}, status=404)
    return web.json_response({"ok": True, "seller": seller})


async def _save_seller_response(request, seller_id):
    from domain.seller_admin import SellerFormError, save_seller
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": "Ожидается JSON с данными магазина"}, status=400)
    try:
        seller = await asyncio.to_thread(_with_db, lambda conn: save_seller(conn, seller_id, body))
    except SellerFormError as e:
        return web.json_response({"ok": False, "errors": e.errors, "error": str(e)}, status=400)
    if not seller:
        return web.json_response({"ok": False, "error": "Магазин не найден"}, status=404)
    return web.json_response({"ok": True, "seller": seller}, status=200 if seller_id else 201)


@routes.post("/api/v2/admin/sellers")
@routes.post("/api/admin/sellers")
@require_admin
async def admin_seller_create_handler(request):
    """Новый магазин от администратора. Сканирование и склейку не запускает."""
    return await _save_seller_response(request, None)


@routes.put("/api/v2/admin/sellers/{seller_id}")
@routes.patch("/api/v2/admin/sellers/{seller_id}")
@routes.put("/api/admin/sellers/{seller_id}")
@routes.patch("/api/admin/sellers/{seller_id}")
@require_admin
async def admin_seller_update_handler(request):
    """Правка магазина. Сканирование и склейку не запускает."""
    return await _save_seller_response(request, request.match_info["seller_id"])


@routes.post("/api/v2/admin/sellers/{seller_id}/channels")
@require_admin
async def admin_seller_create_channel_handler(request):
    """Добавление канала к магазину."""
    seller_id = request.match_info["seller_id"]
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON"}, status=400)

    channel_type = str(body.get("channel_type") or "website").strip().lower()
    name = str(body.get("name") or "").strip()
    base_url = str(body.get("base_url") or "").strip() or None
    external_store_id = str(body.get("external_store_id") or "").strip() or None
    if not name:
        name = f"Канал {channel_type}"

    def _create(conn):
        from repositories.seller_repo import SellerRepository
        from repositories.channel_repo import ChannelRepository
        if not SellerRepository(conn).get_by_id(seller_id):
            return None
        repo = ChannelRepository(conn)
        channel = repo.get_or_create(
            seller_id=seller_id,
            channel_type=channel_type,
            name=name,
            external_store_id=external_store_id,
            base_url=base_url,
        )
        channel.is_active = bool(body.get("is_active", True))
        channel.name = name
        channel.base_url = base_url
        repo.save_or_update(channel)
        conn.commit()
        return channel.to_dict()

    res = await asyncio.to_thread(_with_db, _create)
    if not res:
        return web.json_response({"ok": False, "error": "Магазин не найден"}, status=404)
    return web.json_response({"ok": True, "channel": res}, status=201)


@routes.patch("/api/v2/admin/sellers/{seller_id}/channels/{channel_id}")
@require_admin
async def admin_seller_update_channel_handler(request):
    """Обновление параметров канала."""
    seller_id = request.match_info["seller_id"]
    channel_id = request.match_info["channel_id"]
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON"}, status=400)

    def _update(conn):
        from repositories.channel_repo import ChannelRepository
        repo = ChannelRepository(conn)
        ch = repo.get_by_id(channel_id)
        if not ch or ch.seller_id != seller_id:
            return None
        updated = repo.update_channel(channel_id, body)
        conn.commit()
        return updated.to_dict() if updated else None

    res = await asyncio.to_thread(_with_db, _update)
    if not res:
        return web.json_response({"ok": False, "error": "Канал не найден"}, status=404)
    return web.json_response({"ok": True, "channel": res})


@routes.delete("/api/v2/admin/sellers/{seller_id}/channels/{channel_id}")
@require_admin
async def admin_seller_delete_channel_handler(request):
    """Мягкое отключение канала."""
    seller_id = request.match_info["seller_id"]
    channel_id = request.match_info["channel_id"]

    def _delete(conn):
        from repositories.channel_repo import ChannelRepository
        repo = ChannelRepository(conn)
        ch = repo.get_by_id(channel_id)
        if not ch or ch.seller_id != seller_id:
            return False
        res = repo.delete_channel(channel_id)
        conn.commit()
        return res

    res = await asyncio.to_thread(_with_db, _delete)
    if not res:
        return web.json_response({"ok": False, "error": "Канал не найден"}, status=404)
    return web.json_response({"ok": True, "deleted": True})


@routes.post("/api/v2/admin/sellers/{seller_id}/channels/{channel_id}/fetch")
@require_admin
async def admin_seller_channel_fetch_now_handler(request):
    """Инициирует разовый сбор соцсети для канала (Instagram / Telegram)."""
    channel_id = request.match_info["channel_id"]

    def _fetch(conn):
        from repositories.social_source_repo import SocialSourceRepository
        repo = SocialSourceRepository(conn)
        soc = repo.get_by_channel_id(channel_id)
        if not soc:
            return {"ok": False, "error": "Источник соцсети для канала не найден"}
        soc.last_status = "queued"
        repo.save_source(soc)
        conn.commit()
        return {"ok": True, "message": f"Сбор для {soc.platform}:{soc.handle} поставлен в очередь"}

    res = await asyncio.to_thread(_with_db, _fetch)
    return web.json_response(res, status=200 if res.get("ok") else 400)


@routes.get("/api/media/telegram/{filename}")
async def telegram_media_file_handler(request):
    """TG-27: безопасная выдача локально закешированных фото Telegram (без произвольного URL-прокси)."""
    filename = request.match_info.get("filename", "")
    from domain.social_media import TelegramMediaStore
    path = TelegramMediaStore().resolve_local_file(filename)
    if path is None:
        return web.json_response({"ok": False, "error": "Фото не найдено"}, status=404)
    return web.FileResponse(
        path,
        headers={
            "Content-Type": "image/jpeg",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "public, max-age=604800, immutable",
        },
    )


@routes.post("/api/v2/admin/telegram/check")
@require_admin
async def admin_telegram_check_handler(request):
    """TG-05: проверяет доступность публичного Telegram-канала без записи в БД."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Некорректный JSON"}, status=400)
    handle = str((body or {}).get("handle") or "").strip()
    if not handle:
        return web.json_response({"ok": False, "error": "Укажите @handle или ссылку на Telegram-канал"}, status=400)
    from domain.social_connector import TelegramChannelConnector
    res = await asyncio.to_thread(TelegramChannelConnector().check_access, handle)
    return web.json_response(res)


@routes.post("/api/v2/admin/telegram/preview")
@routes.post("/api/v2/admin/price-preview")
@require_admin
async def admin_telegram_preview_handler(request):
    """TG-05: предпросмотр разбора прайса Telegram (или произвольного прайса) без записи в БД."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Некорректный JSON"}, status=400)
    text = str((body or {}).get("text") or (body or {}).get("caption") or "").strip()
    handle = str((body or {}).get("handle") or "").strip()
    city = str((body or {}).get("city") or "Все").strip() or "Все"
    source_mode = str((body or {}).get("source_mode") or "store").strip().lower()
    use_ai = bool((body or {}).get("use_ai", False))
    loaded_from_channel = False
    chosen_links = None
    chosen_media_count = 0
    chosen_post_id = ""
    chosen_post_url = ""

    if not text and handle:
        from domain.social_connector import TelegramChannelConnector
        from domain.instagram_price_parser import is_sold_status_text
        posts = await asyncio.to_thread(TelegramChannelConnector().fetch, handle)
        if not posts:
            return web.json_response(
                {"ok": False, "error": f"В канале @{handle.lstrip('@')} не найдено публичных постов"},
                status=404,
            )
        # Предпочитаем самый свежий пост с прайсом (пропускаем reply-уведомления «ПРОДАНО»)
        chosen = None
        for p in reversed(posts):
            pt = (p.text or "").strip()
            if not pt or (p.reply_to_post_id and is_sold_status_text(pt)):
                continue
            if any(tok in pt.lower() for tok in ("₸", "тг", "000", "цена")):
                chosen = p
                break
        if chosen is None:
            for p in reversed(posts):
                pt = (p.text or "").strip()
                if pt and not (p.reply_to_post_id and is_sold_status_text(pt)):
                    chosen = p
                    break
        if chosen is None:
            return web.json_response(
                {"ok": False, "error": f"В последних постах @{handle.lstrip('@')} нет текста с прайсом"},
                status=404,
            )
        text = (chosen.text or "").strip()
        chosen_links = chosen.inline_post_links or None
        chosen_media_count = len(chosen.media_urls or [])
        chosen_post_id = str(chosen.post_id or "")
        chosen_post_url = str(chosen.post_url or "")
        loaded_from_channel = True

    if not text:
        return web.json_response({"ok": False, "error": "Вставьте текст публикации или укажите канал"}, status=400)
    if len(text) > 20000:
        return web.json_response({"ok": False, "error": "Текст слишком длинный (до 20 000 символов)"}, status=400)

    from domain.instagram_price_parser import (
        InstagramPriceParser,
        compute_post_content_hash,
        parse_with_ai_router_async,
    )
    if source_mode == "classifieds":
        from domain.telegram_classifieds_parser import TelegramClassifiedsParser
        if use_ai:
            cls_res = await TelegramClassifiedsParser.parse_with_ai_fallback(
                text,
                post_id=chosen_post_id,
                channel_handle=handle.lstrip("@"),
                channel_post_url=chosen_post_url,
            )
        else:
            cls_res = await asyncio.to_thread(
                TelegramClassifiedsParser.parse,
                text,
                post_id=chosen_post_id,
                channel_handle=handle.lstrip("@"),
                channel_post_url=chosen_post_url,
            )
        rejected_list = []
        if cls_res.rejection is not None:
            rejected_list.append({
                "post_id": cls_res.rejection.post_id,
                "reason": cls_res.rejection.reason,
                "title": cls_res.rejection.title_preview,
                "original_url": cls_res.rejection.original_url,
            })
        payload = {
            "ok": True,
            "source_mode": "classifieds",
            "count": len(cls_res.items),
            "content_hash": compute_post_content_hash(text),
            "source": "ai" if any(it.ai_assisted for it in cls_res.items) else "deterministic",
            "ai_used": any(it.ai_assisted for it in cls_res.items),
            "media_count": chosen_media_count,
            "original_url": cls_res.original_url,
            "topic": cls_res.topic,
            "rejected_count": len(rejected_list),
            "rejected": rejected_list,
            "items": [
                {
                    "title": it.title,
                    "price": it.price,
                    "city": it.city,
                    "condition": it.condition,
                    "unit": it.unit,
                    "quantity": it.quantity,
                    "is_bundle": it.is_bundle,
                    "needs_moderation": it.needs_moderation,
                    "moderation_reason": it.moderation_reason,
                }
                for it in cls_res.items
            ],
        }
        if loaded_from_channel:
            payload["raw_text"] = text
        return web.json_response(payload)
    if use_ai:
        res = await parse_with_ai_router_async(text, default_city=city, allow_ai=True)
        items = res["items"]
        payload = {
            "ok": True,
            "count": len(items),
            "content_hash": compute_post_content_hash(text),
            "source": res["source"],
            "ai_used": res["ai_used"],
            "provider": res["provider"],
            "model": res["model"],
            "latency_ms": res["latency_ms"],
            "rules_count": res.get("rules_count", len(items)),
            "ai_added_count": res.get("ai_added_count", 0),
            "partial_parse": res.get("partial_parse", False),
            "rejected_count": res.get("rejected_count", 0),
            "rejected": res.get("rejected", []),
            "items": [it.to_dict() for it in items],
        }
        if loaded_from_channel:
            payload["raw_text"] = text
        return web.json_response(payload)

    items = await asyncio.to_thread(
        InstagramPriceParser.parse, text, default_city=city, line_post_links=chosen_links
    )
    payload = {
        "ok": True,
        "count": len(items),
        "content_hash": compute_post_content_hash(text),
        "source": "deterministic",
        "ai_used": False,
        "provider": None,
        "model": None,
        "rules_count": len(items),
        "ai_added_count": 0,
        "partial_parse": False,
        "rejected_count": 0,
        "rejected": [],
        "items": [it.to_dict() for it in items],
    }
    if loaded_from_channel:
        payload["raw_text"] = text
    return web.json_response(payload)


@routes.get("/api/v2/admin/telegram/sources")
@require_admin
async def admin_telegram_sources_handler(request):
    """TG-05: список Telegram-источников с геопривязкой, статистикой и списком продавцов."""
    def _list(conn):
        from repositories.social_source_repo import SocialSourceRepository
        from domain.social_connector import SocialPlatform
        all_sources = SocialSourceRepository(conn).list_sources(enabled_only=False)
        tg_sources = [s for s in all_sources if s.platform == SocialPlatform.TELEGRAM]

        sellers_rows = conn.execute(
            "SELECT id, name FROM sellers WHERE is_active = 1 ORDER BY name COLLATE NOCASE"
        ).fetchall()
        seller_names = {r["id"]: r["name"] for r in sellers_rows}
        sellers = [{"id": r["id"], "name": r["name"]} for r in sellers_rows]

        offer_counts = {}
        for r in conn.execute(
            "SELECT channel_id, COUNT(*) AS cnt FROM offers WHERE is_active = 1 GROUP BY channel_id"
        ).fetchall():
            offer_counts[r["channel_id"]] = int(r["cnt"] or 0)

        # TG-11: количество и перечень неподтверждённых предложений («Уточнить наличие») по каналам
        unconfirmed_by_ch = {}
        for r in conn.execute(
            """
            SELECT o.id, o.channel_id, o.price, o.url, o.raw_payload_json, cp.title AS product_title
            FROM offers o
            LEFT JOIN canonical_products cp ON cp.id = o.product_id
            WHERE o.is_active = 1
              AND LOWER(COALESCE(o.availability, '')) != 'out_of_stock'
              AND (
                COALESCE(json_extract(o.raw_payload_json, '$.availability_check_status'), '') IN ('unconfirmed', 'needs_verification')
                OR COALESCE(json_extract(o.raw_payload_json, '$.needs_availability_check'), 0) = 1
              )
            ORDER BY o.updated_at DESC
            """
        ).fetchall():
            ch_id = r["channel_id"]
            try:
                rp = json.loads(r["raw_payload_json"] or "{}")
            except Exception:
                rp = {}
            unconfirmed_by_ch.setdefault(ch_id, []).append({
                "id": r["id"],
                "title": rp.get("variant_title") or r["product_title"] or "Товар",
                "price": float(r["price"] or 0),
                "url": r["url"] or "",
                "status": rp.get("availability_check_status") or "unconfirmed",
                "missing_count": int(rp.get("missing_from_summaries_count") or 0),
                "missing_post_ids": list(rp.get("missing_from_summary_post_ids") or []),
            })

        enriched = []
        for s in tg_sources:
            d = s.to_dict()
            d["seller_name"] = seller_names.get(s.seller_id, s.seller_id or "—")
            d["active_offers"] = offer_counts.get(s.channel_id, 0)
            unc_list = unconfirmed_by_ch.get(s.channel_id, [])
            d["unconfirmed_offers_count"] = len(unc_list)
            d["unconfirmed_offers"] = unc_list[:50]
            enriched.append(d)
        return {"sources": enriched, "sellers": sellers}

    data = await asyncio.to_thread(_with_db, _list)
    from domain.social_media import TelegramMediaStore
    media_cache = await asyncio.to_thread(TelegramMediaStore().cache_stats)
    return web.json_response({
        "ok": True,
        "default_interval_hours": 6,
        "sources": data["sources"],
        "sellers": data["sellers"],
        "media_cache": media_cache,
    })


@routes.post("/api/v2/admin/telegram/sources")
@require_admin
async def admin_telegram_source_add_handler(request):
    """TG-05: подключение нового Telegram-канала к существующему продавцу с указанием города."""
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Некорректный JSON"}, status=400)
    raw_handle = str((body or {}).get("handle") or "").strip()
    seller_id = str((body or {}).get("seller_id") or "").strip()
    seller_name = str((body or {}).get("seller_name") or "").strip()
    city = str((body or {}).get("city") or "").strip()
    source_mode = str((body or {}).get("source_mode") or "store").strip().lower()
    if source_mode not in ("store", "classifieds"):
        source_mode = "store"
    max_pages = max(1, min(int((body or {}).get("max_pages") or (3 if source_mode == "classifieds" else 1)), 5))
    enabled = bool((body or {}).get("enabled", False if source_mode == "classifieds" else True))

    from domain.social_connector import SocialPlatform, normalize_handle
    try:
        handle = normalize_handle(SocialPlatform.TELEGRAM, raw_handle)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)
    if not seller_id and not (source_mode == "classifieds" and seller_name):
        return web.json_response({"ok": False, "error": "Выберите магазин (продавца) или укажите название площадки барахолки"}, status=400)

    def _create(conn):
        from repositories.social_source_repo import SocialSourceRepository
        from repositories.seller_repo import SellerRepository
        from repositories.channel_repo import ChannelRepository
        from domain.models import Channel, ChannelType, Seller

        seller_repo = SellerRepository(conn)
        if seller_id:
            seller = seller_repo.get_by_id(seller_id)
            if not seller:
                return None, "Продавец не найден"
            eff_seller_id = seller.id
        else:
            # TG-33: идемпотентное создание единой площадки агрегатора для режима барахолки
            slug = re.sub(r"[^a-z0-9]+", "-", handle.lower()).strip("-")[:32] or "classifieds"
            eff_seller_id = f"seller_cls_{slug}"
            seller = seller_repo.get_by_id(eff_seller_id)
            if not seller:
                seller = Seller(
                    id=eff_seller_id,
                    slug=f"cls-{slug}",
                    name=seller_name[:80],
                    domain=f"t.me/{handle}",
                    is_active=True,
                    metadata={"type": "classifieds_aggregator", "handle": handle},
                )
                seller_repo.save_or_update(seller)

        # Ищем существующий Telegram-канал этого handle у этого продавца или создаём новый канал
        channel_url = f"https://t.me/{handle}"
        existing_ch = conn.execute(
            "SELECT id FROM channels WHERE seller_id = ? AND (LOWER(base_url) = LOWER(?) OR LOWER(external_store_id) = LOWER(?))",
            (eff_seller_id, channel_url, handle),
        ).fetchone()
        if existing_ch:
            channel_id = existing_ch["id"]
        else:
            slug = re.sub(r"[^a-z0-9]+", "_", (seller.slug or eff_seller_id).lower()).strip("_")[:24] or "seller"
            h_slug = re.sub(r"[^a-z0-9]+", "_", handle.lower()).strip("_")[:24]
            channel_id = f"chan_{slug}_telegram_{h_slug}"
            ch = Channel(
                id=channel_id,
                seller_id=eff_seller_id,
                channel_type=ChannelType.TELEGRAM,
                name=f"{seller.name} Telegram (@{handle})",
                external_store_id=handle,
                base_url=channel_url,
                is_active=True,
                metadata={"city": city} if (city and source_mode != "classifieds") else {"source_mode": source_mode},
            )
            ChannelRepository(conn).save_or_update(ch)

        src = SocialSourceRepository(conn).add_source(
            platform=SocialPlatform.TELEGRAM,
            handle=handle,
            seller_id=eff_seller_id,
            channel_id=channel_id,
            city="" if source_mode == "classifieds" else city,
            enabled=enabled,
            source_mode=source_mode,
            per_post_city=(source_mode == "classifieds"),
            max_pages=max_pages,
        )
        return src.to_dict(), None

    src_dict, err = await asyncio.to_thread(_with_db, _create)
    if err:
        return web.json_response({"ok": False, "error": err}, status=404)
    return web.json_response({"ok": True, "source": src_dict})


@routes.post("/api/v2/admin/telegram/media/cleanup")
@require_admin
async def admin_telegram_media_cleanup_handler(request):
    """TG-33: регламентная уборка непривязанных локальных фото Telegram (dry_run по умолчанию)."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    dry_run = bool((body or {}).get("dry_run", True))

    def _run(conn):
        from domain.social_media import TelegramMediaStore
        store = TelegramMediaStore()
        before = store.cache_stats()
        removed = store.cleanup_orphans(conn, dry_run=dry_run)
        after = store.cache_stats()
        return {"ok": True, "dry_run": dry_run, "orphan_files": removed, "before": before, "after": after}

    res = await asyncio.to_thread(_with_db, _run)
    return web.json_response(res)


@routes.post("/api/v2/admin/telegram/sources/{source_id}/toggle")
@require_admin
async def admin_telegram_source_toggle_handler(request):
    """TG-05: независимое включение/отключение Telegram-источника."""
    sid = request.match_info["source_id"]
    try:
        body = await request.json()
    except Exception:
        body = {}
    enabled = bool((body or {}).get("enabled", False))

    def _toggle(conn):
        from repositories.social_source_repo import SocialSourceRepository
        updated = SocialSourceRepository(conn).set_enabled(sid, enabled)
        return updated.to_dict() if updated else None

    src = await asyncio.to_thread(_with_db, _toggle)
    if not src:
        return web.json_response({"ok": False, "error": "Источник не найден"}, status=404)
    return web.json_response({"ok": True, "source": src})


@routes.post("/api/v2/admin/telegram/sources/{source_id}/city")
@require_admin
async def admin_telegram_source_city_handler(request):
    """TG-05: обновление города привязки Telegram-источника."""
    sid = request.match_info["source_id"]
    try:
        body = await request.json()
    except Exception:
        body = {}
    city = str((body or {}).get("city") or "").strip()

    def _set_city(conn):
        from repositories.social_source_repo import SocialSourceRepository
        updated = SocialSourceRepository(conn).set_city(sid, city)
        return updated.to_dict() if updated else None

    src = await asyncio.to_thread(_with_db, _set_city)
    if not src:
        return web.json_response({"ok": False, "error": "Источник не найден"}, status=404)
    return web.json_response({"ok": True, "source": src})


@routes.post("/api/v2/admin/telegram/sources/{source_id}/full-summary")
@require_admin
async def admin_telegram_source_full_summary_handler(request):
    """TG-11: явная настройка источника — публикует ли канал полные ежедневные сводки наличия."""
    sid = request.match_info["source_id"]
    try:
        body = await request.json()
    except Exception:
        body = {}
    enabled = bool((body or {}).get("full_summary_enabled", False))

    def _set_fs(conn):
        from repositories.social_source_repo import SocialSourceRepository
        updated = SocialSourceRepository(conn).set_full_summary_enabled(sid, enabled)
        return updated.to_dict() if updated else None

    src = await asyncio.to_thread(_with_db, _set_fs)
    if not src:
        return web.json_response({"ok": False, "error": "Источник не найден"}, status=404)
    return web.json_response({"ok": True, "source": src})


@routes.post("/api/v2/admin/telegram/sources/{source_id}/fetch")
@require_admin
async def admin_telegram_source_fetch_handler(request):
    """TG-05: ручной запуск разового сбора выбранного Telegram-источника."""
    sid = request.match_info["source_id"]

    def _run_one(conn):
        from repositories.social_source_repo import SocialSourceRepository
        import social_ingest
        src = SocialSourceRepository(conn).get_by_id(sid)
        if not src:
            return None
        return social_ingest.ingest_source(src, conn=conn).to_dict()

    res = await asyncio.to_thread(_with_db, _run_one)
    if res is None:
        return web.json_response({"ok": False, "error": "Источник не найден"}, status=404)
    return web.json_response({"ok": res.get("status") in ("OK", "EMPTY"), "result": res})


@routes.get("/api/v2/admin/source-norm/recommendations")
@routes.get("/api/admin/source-norm/recommendations")
@require_admin
async def admin_source_norm_recommendations_handler(request):
    """DQ-01: список источников с активной рекомендацией новой нормы объёма."""
    import database
    items = await asyncio.to_thread(database.list_source_norm_recommendations)
    return web.json_response({"ok": True, "items": items})


@routes.post("/api/v2/admin/source-norm/confirm")
@routes.post("/api/admin/source-norm/confirm")
@require_admin
async def admin_source_norm_confirm_handler(request):
    """DQ-01: администратор подтверждает рекомендованную норму источника (устойчивая серия полных обходов).
    Без подтверждения рекомендация не снимает товары; после него полный обход по норме может снимать."""
    import database
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Некорректный JSON"}, status=400)
    shop_key = str((data or {}).get("shop_key") or "").strip()
    source_url = str((data or {}).get("source_url") or "").strip()
    if not shop_key or not source_url:
        return web.json_response({"error": "Нужны shop_key и source_url"}, status=400)
    user = request.get("user") or {}
    record = await asyncio.to_thread(database.confirm_source_norm, shop_key, source_url, str(user.get("id") or ""))
    if not record:
        return web.json_response({"error": "Для источника нет рекомендованной нормы: нужна устойчивая серия "
                                           "из последних полных обходов без ошибок"}, status=409)
    return web.json_response({"status": "ok", "shop_key": shop_key, "source_url": source_url, "norm": record})


@routes.post("/api/v2/admin/sellers/{seller_id}/vision-extract")
@routes.post("/api/admin/sellers/{seller_id}/vision-extract")
@require_admin
async def admin_seller_vision_extract_handler(request):
    """Распознаёт прайс-лист/скриншот и/или текст описания/комментариев продавца (предпросмотр, без записи в БД)."""
    import base64 as _b64
    from domain.seller_admin import seller_details
    from domain.seller_vision_upload import (
        MAX_CAPTION_TEXT_CHARS,
        MAX_VISION_UPLOAD_BYTES,
        VisionUploadError,
        extract_seller_price_payload,
    )

    seller_id = request.match_info["seller_id"]
    seller = await asyncio.to_thread(_with_db, lambda conn: seller_details(conn, seller_id))
    if not seller:
        return web.json_response({"ok": False, "error": "Магазин не найден"}, status=404)

    image_bytes = b""
    caption_parts = []
    city = str(seller.get("city") or "Алматы")
    content_type = (request.content_type or "").lower()

    if content_type.startswith("multipart/"):
        try:
            reader = await request.multipart()
            while True:
                part = await reader.next()
                if part is None:
                    break
                if part.name == "image":
                    buf = bytearray()
                    while True:
                        chunk = await part.read_chunk(65536)
                        if not chunk:
                            break
                        buf.extend(chunk)
                        if len(buf) > MAX_VISION_UPLOAD_BYTES:
                            return web.json_response(
                                {"ok": False, "error": "Размер изображения превышает 10 МБ."},
                                status=413,
                            )
                    image_bytes = bytes(buf)
                elif part.name in ("caption_text", "comments_text"):
                    txt = (await part.text()).strip()
                    if txt:
                        caption_parts.append(txt[:MAX_CAPTION_TEXT_CHARS])
                elif part.name == "city":
                    raw_city = (await part.text()).strip()
                    if raw_city:
                        city = raw_city[:80]
        except Exception:
            return web.json_response({"ok": False, "error": "Не удалось прочитать данные прайса."}, status=400)
    else:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "Ожидается multipart/form-data или JSON."}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"ok": False, "error": "Ожидается JSON-объект."}, status=400)
        b64_raw = str(body.get("image_base64") or "").strip()
        if "," in b64_raw and b64_raw.lower().startswith("data:"):
            b64_raw = b64_raw.split(",", 1)[1]
        try:
            image_bytes = _b64.b64decode(b64_raw, validate=True) if b64_raw else b""
        except Exception:
            return web.json_response({"ok": False, "error": "Некорректные данные изображения (base64)."}, status=400)
        for field in ("caption_text", "comments_text"):
            txt = str(body.get(field) or "").strip()
            if txt:
                caption_parts.append(txt[:MAX_CAPTION_TEXT_CHARS])
        if body.get("city"):
            city = str(body.get("city")).strip()[:80] or city

    caption_text = "\n".join(caption_parts)[:MAX_CAPTION_TEXT_CHARS]
    try:
        result = await extract_seller_price_payload(
            image_bytes=image_bytes or None,
            caption_text=caption_text,
            default_city=city,
        )
    except VisionUploadError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)
    except Exception as exc:
        logger.warning("vision-extract failed for %s: %s", seller_id, type(exc).__name__)
        return web.json_response({"ok": False, "error": "Не удалось распознать данные прайса."}, status=500)

    return web.json_response({"ok": True, "seller_id": seller_id, **result})


@routes.post("/api/v2/admin/sellers/{seller_id}/vision-publish")
@routes.post("/api/admin/sellers/{seller_id}/vision-publish")
@require_admin
async def admin_seller_vision_publish_handler(request):
    """Публикует подтверждённые позиции из Vision-предпросмотра в предложения магазина."""
    from domain.seller_vision_upload import VisionUploadError, publish_seller_vision_items

    seller_id = request.match_info["seller_id"]
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Ожидается JSON с позициями прайса."}, status=400)
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        return web.json_response({"ok": False, "error": "Передайте список позиций items."}, status=400)

    def _publish(conn):
        return publish_seller_vision_items(
            conn,
            seller_id,
            body.get("items") or [],
            channel_id=str(body.get("channel_id") or "").strip() or None,
            city=str(body.get("city") or "").strip() or None,
            source_url=str(body.get("source_url") or "").strip() or None,
            expires_days=body.get("expires_days", 7),
        )

    try:
        res = await asyncio.to_thread(_with_db, _publish)
    except LookupError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=404)
    except VisionUploadError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)
    except Exception as exc:
        logger.warning("vision-publish failed for %s: %s", seller_id, type(exc).__name__)
        return web.json_response({"ok": False, "error": "Не удалось опубликовать позиции."}, status=500)

    return web.json_response({"ok": True, **res})


@routes.post("/api/v2/admin/channels/{channel_id}/sync")
@routes.post("/api/v2/admin/sellers/{seller_id}/channels/{channel_id}/sync")
@require_admin
async def admin_seller_channel_sync_showcase_handler(request):
    """Синхронизирует витрину продавца на маркетплейсе (Kaspi, Halyk, Forte)."""
    channel_id = request.match_info["channel_id"]
    from database import get_connection
    from domain.channel_sync import sync_channel_showcase

    def _sync():
        conn = get_connection()
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(sync_channel_showcase(conn, channel_id))
        finally:
            loop.close()
            conn.close()

    try:
        res = await asyncio.to_thread(_sync)
        return web.json_response(res, status=200 if res.get("ok") else 400)
    except Exception as e:
        print(f"[API channel sync] Ошибка: {e}")
        return web.json_response({"ok": False, "error": f"Ошибка синхронизации: {str(e)}"}, status=500)


@routes.get("/api/v2/admin/channels/schedule")
@require_admin
async def admin_channel_schedule_status_handler(request):
    """Возвращает статус автосинхронизации витрин маркетплейсов и расписание каналов."""
    from database import get_connection
    from domain.channel_scheduler import get_channel_sync_schedule, DEFAULT_SYNC_INTERVAL_HOURS

    settings = load_settings()
    enabled = settings.get("channel_auto_sync_enabled", True)
    interval_hours = settings.get("channel_sync_interval_hours", DEFAULT_SYNC_INTERVAL_HOURS)

    def _fetch():
        conn = get_connection()
        try:
            return get_channel_sync_schedule(conn, default_interval_hours=interval_hours)
        finally:
            conn.close()

    schedule = await asyncio.to_thread(_fetch)
    due_count = sum(1 for ch in schedule if ch.get("is_due"))

    return web.json_response({
        "ok": True,
        "enabled": enabled,
        "interval_hours": interval_hours,
        "due_count": due_count,
        "total_channels": len(schedule),
        "schedule": schedule,
    })


@routes.post("/api/v2/admin/channels/schedule")
@require_admin
async def admin_channel_schedule_update_handler(request):
    """Обновляет параметры автосинхронизации витрин (включение/отключение, интервал)."""
    from domain.channel_scheduler import ALLOWED_INTERVAL_HOURS, DEFAULT_SYNC_INTERVAL_HOURS

    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Некорректный JSON"}, status=400)

    settings = load_settings()

    if "enabled" in data:
        settings["channel_auto_sync_enabled"] = bool(data["enabled"])

    if "interval_hours" in data:
        try:
            ival = int(data["interval_hours"])
            if ival in ALLOWED_INTERVAL_HOURS:
                settings["channel_sync_interval_hours"] = ival
        except (ValueError, TypeError):
            pass

    save_settings(settings)
    return web.json_response({
        "ok": True,
        "enabled": settings.get("channel_auto_sync_enabled", True),
        "interval_hours": settings.get("channel_sync_interval_hours", DEFAULT_SYNC_INTERVAL_HOURS),
    })


@routes.post("/api/v2/admin/channels/sync-all-due")
@require_admin
async def admin_channel_sync_all_due_handler(request):
    """Запускает пакетную синхронизацию всех каналов, требующих обновления."""
    from database import get_connection
    from domain.channel_scheduler import run_channel_sync_batch, DEFAULT_SYNC_INTERVAL_HOURS

    settings = load_settings()
    interval_hours = settings.get("channel_sync_interval_hours", DEFAULT_SYNC_INTERVAL_HOURS)

    try:
        data = await request.json()
    except Exception:
        data = {}

    channel_ids = data.get("channel_ids") if isinstance(data.get("channel_ids"), list) else None

    res = await run_channel_sync_batch(
        conn_getter=get_connection,
        channel_ids=channel_ids,
        default_interval_hours=interval_hours,
        max_channels=10,
        max_pages=5,
        delay_between_channels=2.0,
    )
    return web.json_response(res, status=200 if res.get("ok") else 400)


@routes.get("/api/v2/admin/channels/{channel_id}/history")
@require_admin
async def admin_channel_history_handler(request):
    """История сбора цен, динамика и статистика витрины маркетплейса/канала."""
    channel_id = request.match_info["channel_id"].strip()
    from database import get_connection

    def _fetch():
        conn = get_connection()
        try:
            # 1. Данные канала и продавца
            c_row = conn.execute(
                """
                SELECT c.id, c.seller_id, s.name, c.channel_type, c.name,
                       c.external_store_id, c.base_url, c.metadata_json, c.is_active
                FROM channels c
                LEFT JOIN sellers s ON s.id = c.seller_id
                WHERE c.id = ?
                """,
                (channel_id,),
            ).fetchone()
            if not c_row:
                return None

            cid, sid, sname, ctype, cname, ext_id, base_url, meta_json, is_active = c_row
            meta = {}
            if meta_json:
                try:
                    meta = json.loads(meta_json)
                except Exception:
                    pass

            # 2. Общая статистика по предложениям и истории
            total_offers = conn.execute(
                "SELECT COUNT(*) FROM offers WHERE channel_id = ?",
                (channel_id,),
            ).fetchone()[0]

            total_points = conn.execute(
                """
                SELECT COUNT(*) FROM offer_price_history oph
                JOIN offers o ON o.id = oph.offer_id
                WHERE o.channel_id = ?
                """,
                (channel_id,),
            ).fetchone()[0]

            # 3. Изменения цен (где old_price != price)
            changes_rows = conn.execute(
                """
                SELECT oph.offer_id, o.product_id,
                       COALESCE(cp.title, o.external_sku, oph.offer_id) AS title,
                       oph.price, oph.old_price, oph.observed_at,
                       o.city, o.url, o.image_url
                FROM offer_price_history oph
                JOIN offers o ON o.id = oph.offer_id
                LEFT JOIN canonical_products cp ON cp.id = o.product_id
                WHERE o.channel_id = ?
                  AND oph.old_price IS NOT NULL
                  AND oph.old_price != oph.price
                ORDER BY oph.observed_at DESC
                LIMIT 50
                """,
                (channel_id,),
            ).fetchall()

            price_changes = []
            for r in changes_rows:
                price = float(r[3])
                old_p = float(r[4])
                diff = round(price - old_p, 2)
                diff_pct = round((diff / old_p) * 100, 1) if old_p > 0 else 0.0
                price_changes.append({
                    "offer_id": r[0],
                    "product_id": r[1],
                    "title": r[2],
                    "price": price,
                    "old_price": old_p,
                    "diff": diff,
                    "diff_pct": diff_pct,
                    "observed_at": r[5],
                    "city": r[6] or "Казахстан",
                    "url": r[7],
                    "image_url": r[8],
                })

            # 4. Свежие наблюдения цен (последние 50)
            recent_obs_rows = conn.execute(
                """
                SELECT oph.offer_id, o.product_id,
                       COALESCE(cp.title, o.external_sku, oph.offer_id) AS title,
                       oph.price, oph.old_price, oph.observed_at,
                       o.city, o.url
                FROM offer_price_history oph
                JOIN offers o ON o.id = oph.offer_id
                LEFT JOIN canonical_products cp ON cp.id = o.product_id
                WHERE o.channel_id = ?
                ORDER BY oph.observed_at DESC
                LIMIT 50
                """,
                (channel_id,),
            ).fetchall()

            recent_observations = []
            for r in recent_obs_rows:
                price = float(r[3])
                old_p = float(r[4]) if r[4] is not None else None
                diff = round(price - old_p, 2) if old_p is not None else None
                diff_pct = round((diff / old_p) * 100, 1) if old_p and old_p > 0 else None
                recent_observations.append({
                    "offer_id": r[0],
                    "product_id": r[1],
                    "title": r[2],
                    "price": price,
                    "old_price": old_p,
                    "diff": diff,
                    "diff_pct": diff_pct,
                    "observed_at": r[5],
                    "city": r[6] or "Казахстан",
                    "url": r[7],
                })

            return {
                "ok": True,
                "channel_id": cid,
                "channel_name": cname or cid,
                "seller_id": sid,
                "seller_name": sname or sid,
                "channel_type": ctype,
                "marketplace": meta.get("marketplace") or ctype,
                "external_store_id": ext_id,
                "base_url": base_url,
                "is_active": bool(is_active),
                "last_sync_at": meta.get("last_sync_at"),
                "sync_history": meta.get("sync_history", []),
                "stats": {
                    "total_offers": total_offers,
                    "total_points": total_points,
                    "total_changes": len(price_changes),
                },
                "price_changes": price_changes,
                "recent_observations": recent_observations,
            }
        finally:
            conn.close()

    try:
        data = await asyncio.to_thread(_fetch)
        if not data:
            return web.json_response({"ok": False, "error": f"Канал {channel_id} не найден"}, status=404)
        return web.json_response(data)
    except Exception as e:
        print(f"[API channel history] Ошибка: {e}")
        return web.json_response({"ok": False, "error": f"Ошибка загрузки истории канала: {str(e)}"}, status=500)


@routes.get("/api/v2/admin/onboarding")
@require_admin
async def admin_list_onboarding_handler(request):
    """Список заявок магазинов на подключение и кандидатов в очереди модерации (S2-E27)."""
    status = request.query.get("status")
    source_type = request.query.get("source_type")
    limit = _int_param(request, "limit", 50, minimum=1, maximum=200)

    def _load():
        from database import get_connection
        from domain.discovery import candidate_actions
        from repositories.candidate_repo import CandidateRepository

        conn = get_connection()
        try:
            repo = CandidateRepository(conn)
            candidates = repo.find_candidates(status=status, source_type=source_type, limit=limit)
            items = []
            for c in candidates:
                c_dict = c.to_dict()
                c_dict["actions"] = candidate_actions(c.status)
                profiles = repo.get_source_profiles_for_candidate(c.id)
                c_dict["profiles"] = [p.to_dict() for p in profiles]
                items.append(c_dict)
            return items
        finally:
            conn.close()

    try:
        items = await asyncio.to_thread(_load)
        return web.json_response({"ok": True, "candidates": items, "total": len(items)})
    except Exception as e:
        print(f"[API admin onboarding list] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка чтения очереди заявок"}, status=500)


@routes.post("/api/v2/admin/onboarding/{candidate_id}/decision")
@require_admin
async def admin_onboarding_decision_handler(request):
    """Одобрение или отклонение заявки магазина (REVIEW_REQUIRED -> APPROVED -> INDEXED, S2-E27)."""
    candidate_id = request.match_info.get("candidate_id", "").strip()
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Требуется JSON-тело"}, status=400)

    raw_dec = str(body.get("decision") or "APPROVED").strip().upper()
    if raw_dec in ("APPROVE", "APPROVED"):
        decision = "APPROVED"
    elif raw_dec in ("REJECT", "REJECTED"):
        decision = "REJECTED"
    else:
        return web.json_response({"ok": False, "error": "decision должен быть APPROVED или REJECTED"}, status=400)

    # Явное подтверждение модератором, что заявка — это уже известный продавец (V01)
    merge_seller_id = str(body.get("seller_id") or "").strip() or None

    user = request.get("user") or {}
    actor = str(user.get("username") or user.get("id") or "admin")

    def _decide():
        from database import get_connection
        from repositories.candidate_repo import CandidateRepository

        conn = get_connection()
        try:
            repo = CandidateRepository(conn)
            existing = repo.get_candidate_by_id(candidate_id)
            if not existing:
                return None, None
            seller = repo.approve_onboarding_candidate(candidate_id, decision=decision, actor=actor,
                                                       seller_id=merge_seller_id)
            updated_cand = repo.get_candidate_by_id(candidate_id)
            conn.commit()
            return (
                updated_cand.to_dict() if updated_cand else None,
                seller.to_dict() if seller else None,
            )
        finally:
            conn.close()

    try:
        cand_dict, seller_dict = await asyncio.to_thread(_decide)
        if cand_dict is None:
            return web.json_response({"ok": False, "error": "Заявка не найдена"}, status=404)
        return web.json_response({
            "ok": True,
            "decision": decision,
            "candidate": cand_dict,
            "seller": seller_dict,
        })
    except ValueError as ve:
        return web.json_response({"ok": False, "error": str(ve)}, status=400)
    except Exception as e:
        print(f"[API admin onboarding decision] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка применения решения по заявке"}, status=500)


@routes.get("/api/v2/admin/discovery/stats")
@require_admin
async def admin_discovery_stats_handler(request):
    """Сводная статистика воронки обнаружения продавцов и источников (S2-E05/E07)."""
    from database import get_connection
    from repositories.candidate_repo import CandidateRepository
    from repositories.discovery_task_repo import DiscoveryTaskRepository

    def _stats():
        conn = get_connection()
        try:
            cand_repo = CandidateRepository(conn)
            task_repo = DiscoveryTaskRepository(conn)
            c_stats = cand_repo.get_discovery_stats()
            t_stats = task_repo.get_tasks_summary()
            return {"candidates": c_stats, "tasks": t_stats}
        finally:
            conn.close()

    try:
        data = await asyncio.to_thread(_stats)
        return web.json_response({"ok": True, **data})
    except Exception as e:
        print(f"[API admin discovery stats] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка получения статистики discovery"}, status=500)


@routes.get("/api/v2/admin/discovery/candidates")
@require_admin
async def admin_list_discovery_candidates_handler(request):
    """Расширенный список кандидатов в продавцы с фильтрами, пагинацией и профилями (S2-E05)."""
    status = request.query.get("status")
    source_type = request.query.get("source_type")
    city = request.query.get("city")
    domain = request.query.get("domain")
    phone = request.query.get("phone")
    query = request.query.get("q")
    limit = _int_param(request, "limit", 50, minimum=1, maximum=200)
    offset = _int_param(request, "offset", 0, minimum=0)

    from domain.discovery import CandidateStatus, DiscoverySource
    if status and status not in CandidateStatus.ALL:
        return web.json_response({"ok": False, "error": f"Неизвестный статус: {status}"}, status=400)
    if source_type and source_type not in DiscoverySource.ALL:
        return web.json_response({"ok": False, "error": f"Неизвестный источник: {source_type}"}, status=400)

    def _load():
        from database import get_connection
        from domain.discovery import candidate_actions
        from repositories.candidate_repo import CandidateRepository

        conn = get_connection()
        try:
            repo = CandidateRepository(conn)
            candidates = repo.find_candidates(
                status=status,
                source_type=source_type,
                city=city,
                domain=domain,
                phone=phone,
                query=query,
                offset=offset,
                limit=limit,
            )
            total = repo.count_candidates(
                status=status,
                source_type=source_type,
                city=city,
                domain=domain,
                phone=phone,
                query=query,
            )
            items = []
            for c in candidates:
                c_dict = c.to_dict()
                c_dict["actions"] = candidate_actions(c.status)
                profiles = repo.get_source_profiles_for_candidate(c.id)
                c_dict["profiles"] = [p.to_dict() for p in profiles]
                items.append(c_dict)
            return items, total
        finally:
            conn.close()

    try:
        items, total = await asyncio.to_thread(_load)
        return web.json_response({
            "ok": True,
            "candidates": items,
            "total": total,
            "limit": limit,
            "offset": offset,
        })
    except Exception as e:
        print(f"[API admin discovery candidates] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка получения кандидатов"}, status=500)


@routes.post("/api/v2/admin/discovery/candidates/{candidate_id}/review")
@require_admin
async def admin_send_candidate_to_review_handler(request):
    """Передаёт кандидата без подтверждённого каталога на проверку: только так он доходит до одобрения."""
    candidate_id = request.match_info.get("candidate_id", "").strip()

    def _review():
        from database import get_connection
        from domain.discovery import CandidateStatus, candidate_actions
        from repositories.candidate_repo import CandidateRepository

        conn = get_connection()
        try:
            repo = CandidateRepository(conn)
            candidate = repo.get_candidate_by_id(candidate_id)
            if candidate is None:
                return None, "not_found"
            if not candidate_actions(candidate.status)["review"]:
                return None, f"Из статуса {candidate.status} на проверку не передать"
            repo.update_candidate_status(candidate_id, CandidateStatus.REVIEW_REQUIRED,
                                         notes="Передан на проверку оператором")
            conn.commit()
            return repo.get_candidate_by_id(candidate_id), None
        finally:
            conn.close()

    candidate, error = await asyncio.to_thread(_review)
    if error == "not_found":
        return web.json_response({"ok": False, "error": "Кандидат не найден"}, status=404)
    if error:
        return web.json_response({"ok": False, "error": error}, status=409)
    return web.json_response({"ok": True, "candidate": candidate.to_dict()})


@routes.post("/api/v2/admin/discovery/candidates/{candidate_id}/profile")
@require_admin
async def admin_profile_candidate_handler(request):
    """Запуск профилирования цифрового следа и сопоставления кандидата (S2-E07)."""
    candidate_id = request.match_info.get("candidate_id", "").strip()
    try:
        body = await request.json() if request.can_read_body else {}
    except Exception:
        body = {}

    hints = body.get("hints") if isinstance(body, dict) else None

    def _profile():
        from database import get_connection
        from repositories.candidate_repo import CandidateRepository

        conn = get_connection()
        try:
            repo = CandidateRepository(conn)
            cand = repo.profile_candidate(candidate_id, hints=hints)
            profiles = repo.get_source_profiles_for_candidate(candidate_id)
            conn.commit()
            return cand.to_dict(), [p.to_dict() for p in profiles]
        finally:
            conn.close()

    try:
        cand_dict, profiles_dict = await asyncio.to_thread(_profile)
        return web.json_response({
            "ok": True,
            "candidate": cand_dict,
            "profiles": profiles_dict,
        })
    except ValueError as ve:
        return web.json_response({"ok": False, "error": str(ve)}, status=404)
    except Exception as e:
        print(f"[API admin profile candidate] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка профилирования кандидата"}, status=500)


@routes.get("/api/v2/monitoring/overview")
@require_admin
async def monitoring_overview_v2_handler(request):
    """Четырёхуровневый центр мониторинга и наблюдаемости (Seller / Source / Channel / Offer, S2-E23/E24)."""
    def _build():
        from database import get_connection
        from domain.monitoring_v2 import build_monitoring_overview_v2

        conn = get_connection()
        try:
            overview = build_monitoring_overview_v2(conn)
            res = overview.to_dict()
            res["ok"] = True
            return res
        finally:
            conn.close()

    try:
        data = await asyncio.to_thread(_build)
        return web.json_response(data)
    except Exception as e:
        print(f"[API monitoring overview v2] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка построения сводки мониторинга 2.0"}, status=500)


@routes.post("/api/v2/admin/freshness/reap")
@require_admin
async def admin_freshness_reap_handler(request):
    """Периодический списатель (Reaper) устаревших офферов (S2-E25)."""
    payload = {}
    try:
        if request.can_read_body:
            payload = await request.json()
    except Exception:
        payload = {}

    raw_batch = payload.get("batch_size") or request.query.get("batch_size") or 500
    try:
        batch_size = max(1, min(int(raw_batch), 5000))
    except (TypeError, ValueError):
        batch_size = 500

    raw_dry = payload.get("dry_run", request.query.get("dry_run", False))
    dry_run = str(raw_dry).strip().lower() in ("1", "true", "yes")

    def _reap():
        from database import get_connection
        from domain.freshness_v2 import reap_expired_offers

        conn = get_connection()
        try:
            return reap_expired_offers(conn, batch_size=batch_size, dry_run=dry_run)
        finally:
            conn.close()

    try:
        result = await asyncio.to_thread(_reap)
        return web.json_response(result)
    except Exception as e:
        print(f"[API admin freshness reap] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка списания устаревших предложений"}, status=500)


@routes.get("/api/v2/admin/freshness/stats")
@require_admin
async def admin_freshness_stats_handler(request):
    """Сводная статистика свежести предложений и кандидатов к списанию (S2-E25)."""
    def _stats():
        from database import get_connection
        from domain.freshness_v2 import get_freshness_stats

        conn = get_connection()
        try:
            data = get_freshness_stats(conn)
            data["ok"] = True
            return data
        finally:
            conn.close()

    try:
        result = await asyncio.to_thread(_stats)
        return web.json_response(result)
    except Exception as e:
        print(f"[API admin freshness stats] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка получения статистики свежести"}, status=500)



@routes.get("/api/v2/admin/scale/summary")
@require_admin
async def admin_scale_summary_handler(request):
    """Сводка контрольных точек масштабирования и вердикт по хранилищу (S2-E30)."""
    def _get():
        from database import get_connection
        from domain.scale_bench import get_current_scale_status

        conn = get_connection()
        try:
            return get_current_scale_status(conn)
        finally:
            conn.close()

    try:
        data = await asyncio.to_thread(_get)
        data["ok"] = True
        return web.json_response(data)
    except Exception as e:
        print(f"[API admin scale summary] Ошибка: {e}")
        return web.json_response({"ok": False, "error": "Ошибка получения сводки масштабирования"}, status=500)



# ===== Авторизация =====

def _detect_city_from_headers(request: web.Request) -> Optional[str]:
    """Определяет город по заголовкам обратного прокси (Cloudflare/nginx GeoIP) без внешних клиентских запросов."""
    raw = (
        request.headers.get("CF-IPCity")
        or request.headers.get("X-Geo-City")
        or request.headers.get("X-City")
        or ""
    ).strip().lower()
    if not raw:
        return None
    for needle, kz_city in (
        ("astana", "Астана"), ("nur-sultan", "Астана"), ("астана", "Астана"),
        ("almat", "Алматы"), ("алматы", "Алматы"),
        ("shymk", "Шымкент"), ("шымкент", "Шымкент"),
        ("karagan", "Караганда"), ("караганд", "Караганда"),
        ("aktobe", "Актобе"), ("актобе", "Актобе"),
        ("pavlodar", "Павлодар"), ("павлодар", "Павлодар"),
        ("oskemen", "Усть-Каменогорск"), ("ust-kamenogorsk", "Усть-Каменогорск"),
    ):
        if needle in raw:
            return kz_city
    return None


@routes.get("/api/me")
async def me_handler(request):
    """Текущий пользователь (или гость), его личные настройки и параметры входа."""
    user = request.get("user")
    bot_username = await asyncio.to_thread(get_bot_username)
    detected_city = _detect_city_from_headers(request)
    # Сколько осталось гостю или вошедшему без подтверждения (6.36.0); у подтверждённых — без ограничений
    access = request.get("access") or access_state(user, None)
    if MAINTENANCE_DEV_MODE and not is_confirmed_user(user):
        return web.json_response({
            "user": _public_user(user), "maintenance_mode": True, "access": access,
            "auth": {"bot_username": bot_username, "dev_login": dev_login_allowed(request)},
        })
    if not access.get("allowed", True):
        # Время вышло: настройки и магазины не отдаём, только то, что нужно странице входа
        return web.json_response({
            "user": _public_user(user), "maintenance_mode": False, "access": access,
            "auth": {"bot_username": bot_username, "dev_login": dev_login_allowed(request)},
        })
    return web.json_response({
        "user": _public_user(user),
        "settings": user_settings_for(request),
        "detected_city": detected_city,
        "auth": {
            "bot_username": bot_username,
            "dev_login": dev_login_allowed(request),
        },
        "shops": SHOP_KEYS,
        "maintenance_mode": MAINTENANCE_DEV_MODE,
        "access": access,
    })

def _login_response(request, user):
    token = create_session(user["id"])
    response = web.json_response({"status": "ok", "user": _public_user(user)})
    set_session_cookie(response, request, token)
    print("[Auth] Пользователь вошёл в систему")
    return response

def _initial_settings_for(user_id):
    # Администраторы получают личные пороги из старого однопользовательского settings.json
    dev_admin = ALLOW_DEV_LOGIN and not ADMIN_TELEGRAM_IDS and int(user_id) == DEV_ADMIN_ID
    return legacy_user_settings() if int(user_id) in ADMIN_TELEGRAM_IDS or dev_admin else {}

@routes.post("/api/auth/telegram")
async def telegram_login_handler(request):
    if auth_limiter.retry_after(f"ip:{client_ip(request)}"):
        return web.json_response({"status": "error", "message": "Слишком много попыток входа, попробуйте позже"}, status=429)
    try:
        data = await request.json()
        tg = verify_telegram_auth(data, get_bot_token())
    except ValueError as e:
        return web.json_response({"status": "error", "message": redact_secrets(str(e))}, status=401)
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)

    existing = get_user(int(tg["id"]))
    if existing and existing["is_blocked"]:
        return web.json_response({"status": "error", "message": "Аккаунт заблокирован администратором"}, status=403)

    user = upsert_telegram_user(tg, initial_settings=None if existing else _initial_settings_for(tg["id"]))
    return _login_response(request, user)

@routes.post("/api/auth/telegram-webapp")
async def telegram_webapp_login_handler(request):
    if auth_limiter.retry_after(f"ip:{client_ip(request)}"):
        return web.json_response({"status": "error", "message": "Слишком много попыток входа, попробуйте позже"}, status=429)
    try:
        data = await request.json()
        init_data = data.get("init_data") or data.get("initData") or ""
        tg = verify_telegram_webapp_data(init_data, get_bot_token())
    except ValueError as e:
        return web.json_response({"status": "error", "message": redact_secrets(str(e))}, status=401)
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)

    existing = get_user(int(tg["id"]))
    if existing and existing["is_blocked"]:
        return web.json_response({"status": "error", "message": "Аккаунт заблокирован администратором"}, status=403)

    user = upsert_telegram_user(tg, initial_settings=None if existing else _initial_settings_for(tg["id"]))
    return _login_response(request, user)

@routes.post("/api/auth/dev-login")
async def dev_login_handler(request):
    if not dev_login_allowed(request):
        return web.Response(status=403)
    uid = DEV_ADMIN_ID
    existing = get_user(uid)
    if existing and existing.get("is_blocked"):
        return web.json_response({"status": "error", "message": "Локальная учётная запись заблокирована"}, status=403)
    user = upsert_telegram_user(
        {"id": uid, "username": "dev", "first_name": "Разработчик"},
        initial_settings=None if existing else {**_initial_settings_for(uid), "telegram_notify_enabled": False}
    )
    return _login_response(request, user)

@routes.post("/api/auth/bot-start")
async def bot_auth_start_handler(request):
    if auth_limiter.retry_after(f"ip:{client_ip(request)}"):
        return web.json_response({"status": "error", "message": "Слишком много запросов"}, status=429)
    bot_username = await asyncio.to_thread(get_bot_username)
    if not bot_username and get_bot_token():
        bot_username = "kzph_dev_bot"
    token = await asyncio.to_thread(create_bot_auth_token)
    bot_url = f"https://t.me/{bot_username}?start=login_{token}" if bot_username else None
    return web.json_response({
        "status": "ok",
        "token": token,
        "bot_username": bot_username,
        "bot_url": bot_url,
    })

@routes.get("/api/auth/bot-poll")
async def bot_auth_poll_handler(request):
    token = str(request.query.get("token") or "").strip()
    if not token or len(token) > 64:
        return web.json_response({"status": "error", "message": "Некорректный токен"}, status=400)
    user_id = await asyncio.to_thread(claim_bot_auth_token, token)
    if user_id is None:
        return web.json_response({"status": "pending"})
    if user_id == -1:
        return web.json_response({"status": "expired", "message": "Срок действия ссылки истёк"}, status=410)
    user = await asyncio.to_thread(get_user, user_id)
    if not user:
        return web.json_response({"status": "error", "message": "Пользователь не найден"}, status=404)
    if user.get("is_blocked"):
        return web.json_response({"status": "error", "message": "Аккаунт заблокирован администратором"}, status=403)
    return _login_response(request, user)

@routes.get("/api/auth/token-login")
async def token_login_handler(request):
    token = str(request.query.get("token") or "").strip()
    target = str(request.query.get("next") or "/profile").strip()
    if not target.startswith("/") or target.startswith("//"):
        target = "/profile"
    if not token or len(token) > 64:
        raise web.HTTPFound(target)
    user_id = await asyncio.to_thread(claim_bot_auth_token, token)
    if not user_id or user_id == -1:
        raise web.HTTPFound(target)
    user = await asyncio.to_thread(get_user, user_id)
    if not user or user.get("is_blocked"):
        raise web.HTTPFound(target)
    response = web.HTTPFound(target)
    session_id = await asyncio.to_thread(create_session, user["id"])
    set_session_cookie(response, request, session_id)
    return response

@routes.post("/api/auth/logout")
async def logout_handler(request):
    delete_session(request.cookies.get(SESSION_COOKIE))
    response = web.json_response({"status": "ok"})
    clear_session_cookie(response)
    return response

# ===== Мои данные: выгрузка и удаление аккаунта (M12) =====

@routes.get("/api/me/export")
@require_login
async def export_my_data_handler(request):
    from database import export_user_data
    data = await asyncio.to_thread(export_user_data, request["user"]["id"])
    if data is None:
        return web.json_response({"status": "error", "message": "Аккаунт не найден"}, status=404)
    response = web.json_response(data, dumps=lambda obj: json.dumps(obj, ensure_ascii=False, indent=2))
    response.headers["Content-Disposition"] = 'attachment; filename="kz-price-hunter-my-data.json"'
    return response


@routes.post("/api/me/delete")
@require_login
async def delete_my_account_handler(request):
    """Удаление аккаунта самим пользователем: нужно явное подтверждение в теле запроса."""
    try:
        confirmed = (await request.json()).get("confirm") is True
    except Exception:
        confirmed = False
    if not confirmed:
        return web.json_response({"status": "error", "message": "Нужно подтверждение удаления"}, status=400)
    from database import delete_user_account
    counts = await asyncio.to_thread(delete_user_account, request["user"]["id"])
    print("[Auth] Пользователь удалил свой аккаунт")
    response = web.json_response({"status": "ok", "deleted": counts})
    clear_session_cookie(response)
    return response

# ===== Личные настройки =====

@routes.post("/api/me/settings")
@require_login
async def save_my_settings_handler(request):
    try:
        data = await request.json()
        clean = validate_user_settings(data, (request["user"] or {}).get("settings"))
        if int(request["user"]["id"]) == DEV_ADMIN_ID:
            clean["telegram_notify_enabled"] = False
    except ValueError as e:
        return web.json_response({"status": "error", "message": redact_secrets(str(e))}, status=400)
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)
    saved = save_user_settings(request["user"]["id"], clean)
    _invalidate_stats_caches()
    return web.json_response({"status": "ok", "settings": saved})

@routes.get("/api/me/watches")
@require_login
async def my_watches_handler(request):
    """Мои наблюдения и последние срабатывания (P07). Чужие не видны: выборка всегда по своему id."""
    from database import list_watches, watch_events
    user_id = request["user"]["id"]
    watches, events = await asyncio.to_thread(
        lambda: (list_watches(user_id), watch_events(user_id, limit=30)))
    import watches as watch_rules
    return web.json_response({
        "status": "ok", "watches": watches, "events": events,
        "limits": {"max": watch_rules.MAX_WATCHES_PER_USER},
        "kinds": watch_rules.KINDS, "conditions": watch_rules.CONDITIONS, "labels": watch_rules.LABELS,
    }, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/me/watches")
@require_login
async def create_watch_handler(request):
    from database import create_watch
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)
    try:
        watch = await asyncio.to_thread(create_watch, request["user"]["id"], data)
    except ValueError as e:
        return web.json_response({"status": "error", "message": str(e)}, status=400)
    return web.json_response({"status": "ok", "watch": watch},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/me/watches/{watch_id}")
@require_login
async def update_watch_handler(request):
    from database import update_watch
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)
    try:
        watch = await asyncio.to_thread(update_watch, request["user"]["id"],
                                        int(request.match_info["watch_id"]), data)
    except (ValueError, TypeError) as e:
        return web.json_response({"status": "error", "message": str(e)}, status=400)
    if not watch:
        return web.json_response({"status": "error", "message": "Наблюдение не найдено"}, status=404)
    return web.json_response({"status": "ok", "watch": watch},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.delete("/api/me/watches/{watch_id}")
@require_login
async def delete_watch_handler(request):
    from database import delete_watch
    try:
        removed = await asyncio.to_thread(delete_watch, request["user"]["id"],
                                          int(request.match_info["watch_id"]))
    except (ValueError, TypeError):
        return web.json_response({"status": "error", "message": "Наблюдение не найдено"}, status=404)
    if not removed:
        return web.json_response({"status": "error", "message": "Наблюдение не найдено"}, status=404)
    return web.json_response({"status": "ok"})


# --- TG-09: Глубокие ссылки Telegram-бота ---

DEEP_LINK_MAX_TARGET = 300
DEEP_LINK_MAX_TITLE = 200
deep_link_limiter = RateLimiter(max_calls=30, period=60)  # на IP

@routes.get("/api/telegram/deep-link")
async def telegram_deep_link_handler(request):
    """TG-09: Генерация глубокой ссылки в Telegram-бот (t.me/<bot>?start=<param>)."""
    bot_username = await asyncio.to_thread(get_bot_username)
    if not bot_username:
        return web.json_response({"status": "error", "message": "Telegram-бот не настроен"}, status=503)

    action = request.query.get("action", "").strip()
    target = request.query.get("target", "").strip()
    title = request.query.get("title", "").strip()
    if not action or not target:
        return web.json_response({"status": "error", "message": "Не указаны action или target"}, status=400)
    # A07: ограничение размера полей и частоты; одинаковые ссылки переиспользуются в БД
    if len(target) > DEEP_LINK_MAX_TARGET or len(title) > DEEP_LINK_MAX_TITLE:
        return web.json_response({"status": "error", "message": "Слишком длинный запрос"}, status=400)
    wait = deep_link_limiter.retry_after(f"ip:{client_ip(request)}")
    if wait:
        return web.json_response({"status": "error", "message": f"Слишком много запросов, повторите через {int(wait) + 1} сек"}, status=429)

    payload = {"title": title} if title else {}
    if action == "watch_product":
        payload["product_id"] = target
    elif action in ("watch_search", "search"):
        payload["query"] = target
    else:
        return web.json_response({"status": "error", "message": f"Неизвестное действие: {action}"}, status=400)

    import telegram_bot
    param = await asyncio.to_thread(telegram_bot.encode_deep_link_param, action, payload)
    url = f"https://t.me/{bot_username}?start={param}"

    return web.json_response({
        "status": "ok",
        "bot_username": bot_username,
        "action": action,
        "param": param,
        "url": url,
    })


_SHARE_ID_RE = re.compile(r"^[A-Za-z0-9_:.@+\-]{1,128}$")  # ID предложений вида off_kaspi_1@astana
prepared_message_limiter = RateLimiter(max_calls=10, period=60)  # на пользователя


def _share_city(value) -> str:
    value = (value or "").strip()
    return value if value and value != "Все" else ""


def _product_start_param(product_id: str, city: str) -> str:
    """D02: параметр Mini App для карточки товара с её городом — pc_<код города>_<ID>.

    Город — тот, по которому собрана карточка («Все» → all). Если город не из справочника,
    параметра нет, и кнопка ведёт на страницу сайта с `?city=`, тоже сохраняющую регион.
    """
    from config import CITIES_KZ
    name = _share_city(city)
    if not name:
        code = "all"
    else:
        code = next((cid for cid, c in CITIES_KZ.items() if c.get("name") == name), "")
    if not code or "_" in code:
        return ""
    return f"pc_{code}_{product_id}"


def _trusted_share_card_sync(product_id: str, canonical_id: str, city: str = "", offer_id: str = "",
                             offer_selected: bool = False) -> dict:
    """A03/B02/C02: карточка шеринга строится только из данных каталога, не из тела запроса.

    - Страница конкретного предложения (`offer_selected`): в карточку идёт именно это
      предложение — его цена, регион и ссылка, независимо от общего города интерфейса.
      Если оно больше не доступно к покупке, карточки нет (404), а приложение делится
      ссылкой на открытую страницу.
    - Карточка товара: предложения, которые показывает карточка (`get_canonical_product_detail`
      с фильтром города), только доступные по `offer_purchasable`; подсказка `offer_id`
      используется, если она среди них, иначе берётся самое дешёвое.
    - Старый каталог (`products`): только свежая цена; регион — город самой записи.
    `compare_path` — страница сайта для кнопки «Сравнить цены».
    """
    from urllib.parse import quote, urlencode
    from database import get_connection, fresh_price_clause
    from domain.purchasability import offer_purchasable
    from repositories.search_repo import SearchRepository

    def offer_card(title, od, path, start_param=""):
        return {
            "title": title,
            "price": int(float(od.get("price") or 0)),
            "shop": od.get("seller_name") or "Магазин",
            "url": od.get("url") or "",
            "image_url": od.get("image_url") or "",
            "city": _share_city(od.get("city")),
            "compare_path": path,
            "start_param": start_param,
        }

    with get_connection() as conn:
        if canonical_id:
            repo = SearchRepository(conn)
            if offer_selected and offer_id:
                detail = repo.get_canonical_product_detail(canonical_id, city=None)
                if not detail or not detail.get("product"):
                    return {}
                od = next((o for o in detail.get("offers") or [] if str(o.get("id")) == offer_id), None)
                if not od or not offer_purchasable(od):
                    return {}
                encoded = base64.urlsafe_b64encode(offer_id.encode()).decode().rstrip("=")
                return offer_card(detail["product"].title, od, "/offer/" + quote(offer_id, safe=""),
                                  "o_" + encoded)
            detail = repo.get_canonical_product_detail(canonical_id, city=city or None)
            if detail and detail.get("product"):
                offers = [od for od in detail.get("offers") or [] if offer_purchasable(od)]
                chosen = next((od for od in offers if offer_id and str(od.get("id")) == offer_id), None)
                chosen = chosen or (offers[0] if offers else None)
                if not chosen:
                    return {}
                path = "/product/" + quote(str(detail["product"].id), safe="")
                if _share_city(city):
                    path += "?" + urlencode({"city": city})
                return offer_card(detail["product"].title, chosen, path,
                                  _product_start_param(str(detail["product"].id), city))
        if product_id:
            row = conn.execute(
                "SELECT title, current_price, shop, url, image_url, city FROM products WHERE id = ? AND "
                + fresh_price_clause() + " AND current_price > 0",
                (product_id,),
            ).fetchone()
            if row:
                return {
                    "title": row["title"],
                    "price": int(row["current_price"] or 0),
                    "shop": row["shop"] or "Магазин",
                    "url": row["url"] or "",
                    "image_url": row["image_url"] or "",
                    "city": _share_city(row["city"]),
                    "compare_path": "/search?" + urlencode({"q": row["title"]}),
                }
    return {}


@routes.post("/api/telegram/prepared-message")
async def telegram_prepared_message_handler(request):
    """TG-12: prepared_message_id (Bot API 8.0) для WebApp.shareMessage.

    A03 (аудит 6.31.0): получатель — только пользователь проверенной сессии или
    подписанного initData Mini App; `user_id` из тела игнорируется. Название, цена,
    магазин и ссылка берутся из каталога по ID товара, а не из запроса.
    """
    try:
        data = await request.json()
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}

    user = request.get("user")
    target_user_id = user["id"] if user and isinstance(user.get("id"), int) else None
    if target_user_id is None:
        init_data = data.get("init_data") or data.get("initData") or ""
        if isinstance(init_data, str) and init_data and len(init_data) <= 4096:
            try:
                tg = verify_telegram_webapp_data(init_data, get_bot_token())
                target_user_id = int(tg["id"])
            except (ValueError, TypeError, KeyError):
                target_user_id = None
    if not target_user_id:
        return web.json_response({"status": "error", "message": "Войдите через Telegram"}, status=401)
    # B03: та же проверка блокировки, что при входе, — и для сессии, и для подписанного initData
    account = await asyncio.to_thread(get_user, int(target_user_id))
    if account and account.get("is_blocked"):
        return web.json_response({"status": "error", "message": "Аккаунт заблокирован администратором"}, status=403)

    if prepared_message_limiter.retry_after(f"user:{target_user_id}"):
        return web.json_response({"status": "error", "message": "Слишком много запросов, попробуйте позже"}, status=429)

    product_id = data.get("product_id") or ""
    canonical_id = data.get("canonical_product_id") or ""
    offer_id = data.get("offer_id") or ""
    req_city = data.get("city") or ""
    offer_selected = data.get("offer_selected") is True
    if not isinstance(product_id, (str, int)) or not isinstance(canonical_id, str) \
            or not isinstance(offer_id, (str, int)) or not isinstance(req_city, str):
        return web.json_response({"status": "error", "message": "Некорректный ID товара"}, status=400)
    product_id = str(product_id).strip()
    canonical_id = canonical_id.strip()
    offer_id = str(offer_id).strip()
    req_city = req_city.strip()[:40]
    if offer_id and not _SHARE_ID_RE.match(offer_id):
        offer_id = ""  # необязательная подсказка: при странном ID берём самое дешёвое доступное
    if (not product_id and not canonical_id) or any(
        v and not _SHARE_ID_RE.match(v) for v in (product_id, canonical_id)
    ):
        return web.json_response({"status": "error", "message": "Укажите ID товара"}, status=400)

    card = await asyncio.to_thread(_trusted_share_card_sync, product_id, canonical_id, req_city, offer_id,
                                   offer_selected)
    if not card or not card.get("title"):
        return web.json_response({"status": "error", "message": "Товар не найден"}, status=404)
    url = card.get("url") or ""
    if not url.startswith(("https://", "http://")):
        url = ""
    image_url = card.get("image_url") or ""
    if not image_url.startswith("https://"):
        image_url = ""
    # C02: регион — город выбранного предложения или записи, а не общий город интерфейса
    city = card.get("city") or "Казахстан"

    from notifier import save_prepared_inline_message
    prep_id = await asyncio.to_thread(
        save_prepared_inline_message,
        int(target_user_id),
        str(card["title"])[:300],
        int(card.get("price") or 0),
        str(card.get("shop") or "Магазин")[:80],
        url,
        city,
        image_url,
        str(card.get("compare_path") or ""),
        str(card.get("start_param") or ""),
    )
    if not prep_id:
        return web.json_response({"status": "error", "message": "Не удалось подготовить сообщение"}, status=502)

    return web.json_response({"status": "ok", "prepared_message_id": prep_id})


# =====================================================================
# USER FAVORITES API (KZPH-G5-04)
# =====================================================================

@routes.get("/api/me/favorites")
@require_login
async def my_favorites_handler(request):
    """Избранные товары текущего пользователя с динамикой цен (KZPH-G5-04)."""
    from database import list_user_favorites
    user_id = request["user"]["id"]
    favs = await asyncio.to_thread(list_user_favorites, user_id)
    return web.json_response({
        "status": "ok",
        "favorites": favs,
        "count": len(favs),
        "price_drops_count": sum(1 for f in favs if f.get("has_price_drop")),
    }, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/me/favorites")
@require_login
async def save_favorite_handler(request):
    """Сохраняет товар в избранном или выполняет пакетное слияние при входе."""
    from database import save_user_favorite, sync_user_favorites_batch
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)

    user_id = request["user"]["id"]
    if isinstance(body, dict) and "items" in body:
        # Пакетное слияние (при логине гостя со списком из localStorage)
        items = body.get("items") or []
        favs = await asyncio.to_thread(sync_user_favorites_batch, user_id, items)
        return web.json_response({
            "status": "ok",
            "favorites": favs,
            "count": len(favs),
            "price_drops_count": sum(1 for f in favs if f.get("has_price_drop")),
        }, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))

    try:
        saved = await asyncio.to_thread(save_user_favorite, user_id, body)
    except ValueError as e:
        return web.json_response({"status": "error", "message": str(e)}, status=400)
    return web.json_response({"status": "ok", "favorite": saved})


@routes.delete("/api/me/favorites/{item_id}")
@require_login
async def delete_favorite_item_handler(request):
    """Удаляет товар из избранного пользователя."""
    from database import remove_user_favorite
    user_id = request["user"]["id"]
    item_id = request.match_info["item_id"]
    removed = await asyncio.to_thread(remove_user_favorite, user_id, item_id)
    return web.json_response({"status": "ok", "removed": removed})


@routes.delete("/api/me/favorites")
@require_login
async def clear_favorites_handler(request):
    """Очищает всё избранное пользователя."""
    from database import clear_user_favorites
    user_id = request["user"]["id"]
    count = await asyncio.to_thread(clear_user_favorites, user_id)
    return web.json_response({"status": "ok", "cleared_count": count})


@routes.post("/api/me/settings/reset")
@require_login
async def reset_my_settings_handler(request):
    """Личные настройки к значениям по умолчанию (P05); включённость Telegram-уведомлений сохраняется."""
    from config import USER_DEFAULTS, USER_RESET_KEEP
    user = request["user"]
    from config import merge_user_settings
    current = merge_user_settings(user.get("settings") or {})
    defaults = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                for k, v in USER_DEFAULTS.items()}
    defaults.update({k: current[k] for k in USER_RESET_KEEP})
    saved = await asyncio.to_thread(replace_user_settings, user["id"], defaults)
    _invalidate_stats_caches()
    return web.json_response({"status": "ok", "settings": saved})


@routes.post("/api/me/test-telegram")
@require_login
async def test_my_telegram_handler(request):
    user = request["user"]
    if int(user["id"]) <= 0:
        return web.json_response({"status": "error", "message": "Для уведомлений войдите через Telegram"}, status=400)
    retry = telegram_test_limiter.retry_after(str(user["id"]))
    if retry:
        return web.json_response({"status": "error", "message": "Подождите перед повторной проверкой"}, status=429, headers={"Retry-After": str(max(1, int(retry) + 1))})
    text = (
        "🎯 <b>KZ Price Hunter</b>\n\n"
        "✅ Уведомления настроены! Сюда будут приходить ценовые ошибки и скидки по вашим порогам."
    )
    try:
        res = await asyncio.to_thread(telegram_api, "sendMessage", {"chat_id": user["id"], "text": text, "parse_mode": "HTML"})
    except Exception as e:
        return web.json_response({"status": "error", "message": "Не удалось связаться с Telegram. Повторите позже."}, status=500)
    if res.status_code == 200:
        return web.json_response({"status": "ok", "message": "Тестовое сообщение отправлено в ваш Telegram"})
    if res.status_code == 403:
        return web.json_response({"status": "error", "message": "Бот не может написать вам: откройте бота в Telegram и нажмите «Start»"}, status=400)
    return web.json_response({"status": "error", "message": f"Telegram отклонил запрос (HTTP {res.status_code})"}, status=400)

# ===== Администрирование =====

@routes.get("/api/admin/config")
@require_admin
async def get_admin_config_handler(request):
    bot_username = await asyncio.to_thread(get_bot_username)
    settings = load_settings()
    settings_masked = dict(settings)
    if settings_masked.get("gemini_api_key"):
        k = settings_masked["gemini_api_key"]
        settings_masked["gemini_api_key"] = k[:4] + "..." + k[-4:] if len(k) > 8 else "***"
    if settings_masked.get("openai_api_key"):
        k = settings_masked["openai_api_key"]
        settings_masked["openai_api_key"] = k[:4] + "..." + k[-4:] if len(k) > 8 else "***"
    if settings_masked.get("local_api_key"):
        settings_masked["local_api_key"] = "***"
    return web.json_response({
        "settings": settings_masked,
        "bot": {"configured": bool(get_bot_token()), "username": bot_username},
        "ai": {k: v for k, v in get_ai_config().items()
               if k not in ("gemini_api_key", "openai_api_key", "local_api_key")}
    })

# Настройки со своей процедурой перехода: их нельзя менять общим сохранением, иначе шаг включения
# сменился бы без проверки перехода и без снимка «до», а автооткат остался бы без основания (M03).
GUARDED_SETTINGS = {
    "adaptive_scheduler_stage": "POST /api/admin/scheduler/rollout",
    "ai_matching_mode": "POST /api/admin/monitoring/matching/ai",
    # Меняется только вместе с переводом базы ключей (P17-C4): иначе старые и новые ключи перестанут совпадать
    "ai_key_standard": "перевод базы ключей (P17-C4)",
}


@routes.post("/api/admin/config")
@require_admin
async def post_admin_config_handler(request):
    try:
        data = await request.json()
        guarded = [k for k in GUARDED_SETTINGS if k in (data or {})]
        if guarded:
            where = ", ".join(f"«{k}» — {GUARDED_SETTINGS[k]}" for k in guarded)
            return web.json_response(
                {"status": "error",
                 "message": f"Эти настройки меняются своим переключателем: {where}"}, status=400)
        current = load_settings()
        for k in ("gemini_api_key", "openai_api_key", "local_api_key"):
            if k in data and ("..." in str(data[k]) or "***" in str(data[k])):
                data[k] = current.get(k, "")
        saved = save_settings(data)
        # Модель, отвергнутая по 404, исключается из ротации на сутки. Владелец правит ключ или
        # выбирает другую модель именно здесь — если не снять исключения, правка не подействует
        # до завтра, и это выглядело бы как «ничего не изменилось».
        if any(k.startswith(("gemini_", "openai_", "ai_")) for k in (data or {})):
            ai_service.clear_model_cooldowns()
        public_settings = dict(saved)
        for key in ("gemini_api_key", "openai_api_key", "local_api_key"):
            if public_settings.get(key):
                public_settings[key] = "***"
        return web.json_response({"status": "ok", "settings": public_settings})
    except ValueError as e:
        return web.json_response({"status": "error", "message": redact_secrets(str(e))}, status=400)
    except Exception as e:
        return web.json_response({"status": "error", "message": "Не удалось сохранить настройки"}, status=400)

@routes.get("/api/admin/users")
@require_admin
async def admin_users_handler(request):
    users = [{
        **_public_user(u),
        "is_blocked": u["is_blocked"],
        "bot_blocked": bool(u.get("bot_blocked")),   # TG-04: человек сам заблокировал бота
        "created_at": u["created_at"],
        "last_login_at": u["last_login_at"],
        "telegram_notify_enabled": bool(u["settings"].get("telegram_notify_enabled")),
        "is_approved": bool(u["settings"].get("is_approved")),
        "is_confirmed": is_confirmed_user(u),
    } for u in list_users()]
    return web.json_response(users)

@routes.post("/api/admin/users/{user_id}/block")
@require_admin
async def admin_block_user_handler(request):
    try:
        user_id = int(request.match_info["user_id"])
        blocked = bool((await request.json()).get("blocked"))
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)
    if user_id in ADMIN_TELEGRAM_IDS:
        return web.json_response({"status": "error", "message": "Администратора нельзя заблокировать"}, status=400)
    if not get_user(user_id):
        return web.json_response({"status": "error", "message": "Пользователь не найден"}, status=404)
    set_user_blocked(user_id, blocked)
    return web.json_response({"status": "ok"})

@routes.post("/api/admin/users/{user_id}/approve")
@require_admin
async def admin_approve_user_handler(request):
    """Подтверждение или отзыв доступа пользователя администратором (режим закрытой разработки)."""
    try:
        user_id = int(request.match_info["user_id"])
        data = await request.json()
        approved = bool(data.get("approved", True))
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)
    user = get_user(user_id)
    if not user:
        return web.json_response({"status": "error", "message": "Пользователь не найден"}, status=404)
    save_user_settings(user_id, {"is_approved": approved})
    return web.json_response({"status": "ok", "user_id": user_id, "is_approved": approved})


@routes.get("/api/admin/queue/failures")
@require_admin
async def admin_queue_failures_handler(request):
    """Незаписанные задачи очереди: магазин, обход, стадия, число попыток и последняя ошибка (R06)."""
    from database import spool_failures
    return web.json_response({"items": await run_db(spool_failures, 200)})


@routes.post("/api/admin/queue/failures")
@require_admin
async def admin_queue_resolve_handler(request):
    """Решение по отказам: {"action": "retry" | "archive", "task_ids": [...] или все}."""
    from database import spool_resolve_failures
    try:
        body = await request.json()
        action = body.get("action")
        task_ids = body.get("task_ids")
        if action not in ("retry", "archive") or (task_ids is not None and not isinstance(task_ids, list)):
            raise ValueError
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)
    count = await run_db(spool_resolve_failures, action, task_ids)
    if action == "retry" and count:
        from queue_service import product_queue
        product_queue.wake()
    return web.json_response({"status": "ok", "count": count})

async def _process_anomaly(p, anomaly, shop_name):
    """Записывает кандидата (с защитой от дублей) и рассылает его пользователям по их личным порогам."""
    if not anomaly:
        return False
    # Проверка дублей, запись алерта и подбор получателей — запросы к БД, выполняются вне event loop
    return await asyncio.to_thread(_process_anomaly_sync, p, anomaly, shop_name)


def _process_anomaly_sync(p, anomaly, shop_name):
    if not anomaly or was_alert_sent_recently(p["id"], p["price"]):
        return False

    alert_id = record_alert(
        product_id=p["id"],
        alert_type=anomaly["type"],
        old_price=anomaly["old_price"],
        new_price=anomaly["new_price"],
        discount_pct=anomaly["drop_pct"],
        savings_kzt=anomaly["savings"],
        shop=p.get("shop", shop_name),
        city=p.get("city", "Астана"),
        competitor_shop=anomaly.get("competitor_shop"),
        competitor_seen_at=anomaly.get("competitor_seen_at"),
        # После пересборки каталога первый цикл не рассылает уже известные скидки повторно
        deliveries=[] if notifications_muted() else prepare_deliveries(p, anomaly)
    )
    if not alert_id:
        return False  # дубль, записанный параллельно, или отбракованная цена
    scan_state["anomalies_found"] += 1
    try:
        from telemetry import telemetry, EVENT_ANOMALY_DETECTED, SEVERITY_INFO, COMPONENT_DETECTOR
        telemetry.record_event(
            EVENT_ANOMALY_DETECTED, SEVERITY_INFO, COMPONENT_DETECTOR,
            f"Алерт {anomaly['type']}: −{anomaly['drop_pct']}%", shop=p.get("shop", shop_name),
            data={"alert_id": alert_id, "product_id": str(p["id"]), "type": anomaly["type"],
                  "old_price": anomaly["old_price"], "new_price": anomaly["new_price"],
                  "drop_pct": anomaly["drop_pct"], "competitor_shop": anomaly.get("competitor_shop")},
            throttle_key="anomaly", throttle_per_minute=100)
    except Exception:
        pass
    return True

# Реестр магазинов: ключ настроек -> (класс парсера, категории, название)
SHOP_REGISTRY = {
    "shopkz": (ShopKzScraper, SHOPKZ_CATEGORIES, "Белый Ветер"),
    "mechta": (MechtaScraper, MECHTA_CATEGORIES, "Мечта"),
    "forcecom": (ForcecomScraper, FORCECOM_CATEGORIES, "Forcecom"),
    "sulpak": (SulpakScraper, SULPAK_CATEGORIES, "Sulpak"),
    "evrika": (EvrikaScraper, EVRIKA_CATEGORIES, "Эврика"),
    "moon": (MoonScraper, MOON_CATEGORIES, "Moon.kz"),
    "technodom": (TechnodomScraper, TECHNODOM_CATEGORIES, "Технодом"),
    "alser": (AlserScraper, ALSER_CATEGORIES, "Alser"),
    "fourmobile": (FourMobileScraper, FOURMOBILE_CATEGORIES, "4mobile"),
    "kaspi": (KaspiScraper, KASPI_CATEGORIES, "Kaspi Магазин"),
    "dns": (DNSScraper, DNS_CATEGORIES, "DNS Казахстан"),
    "flip": (FlipScraper, FLIP_CATEGORIES, "Flip.kz"),
    "halyk": (HalykScraper, HALYK_CATEGORIES, "Halyk Market"),
    "tgrad": (TgradScraper, TGRAD_CATEGORIES, "Tgrad"),
    "ants": (AntsScraper, ANTS_CATEGORIES, "ANTS"),
    "itmag": (ItmagScraper, ITMAG_CATEGORIES, "ITMag"),
    "ispace": (ISpaceScraper, ISPACE_CATEGORIES, "iSpace"),
    "fortemarket": (ForteMarketScraper, FORTE_CATEGORIES, "Forte Market"),
    "vkusmart": (VkusmartScraper, VKUSMART_CATEGORIES, "Вкусмарт"),
    "twelve_months": (TwelveMonthsScraper, TWELVE_MONTHS_CATEGORIES, "12 Месяцев"),
    "zeta": (ZetaScraper, ZETA_CATEGORIES, "Zeta"),
    "komfort": (KomfortScraper, KOMFORT_CATEGORIES, "Комфорт"),
    "lemanapro": (LemanaProScraper, LEMANA_PRO_CATEGORIES, "Лемана ПРО"),
    "arbuz": (ArbuzScraper, ARBUZ_CATEGORIES, "Arbuz"),
    "masterok": (MasterOkScraper, MASTEROK_CATEGORIES, "MasterOK"),
    "magnum": (MagnumScraper, MAGNUM_CATEGORIES, "Магнум"),
    "intertop": (IntertopScraper, INTERTOP_CATEGORIES, "Интертоп"),
    "kari": (KariScraper, KARI_CATEGORIES, "Kari"),
    "marwin": (MarwinScraper, MARWIN_CATEGORIES, "Меломан"),
    "iteka": (ITekaScraper, ITEKA_CATEGORIES, "i-Teka"),
    "mebel": (MebelScraper, MEBEL_CATEGORIES, "Mebel.kz"),
    "detmir": (DetmirScraper, DETMIR_CATEGORIES, "Детский мир"),
    "askona": (AskonaScraper, ASKONA_CATEGORIES, "Askona"),
    "zoomarket": (ZooMarketScraper, ZOOMARKET_CATEGORIES, "Зоомаркет"),
    "planeta": (PlanetaScraper, PLANETA_CATEGORIES, "Планета Электроники"),
    "kimex": (KimexScraper, KIMEX_CATEGORIES, "KIMEX"),
    "europharma": (EuropharmaScraper, EUROPHARMA_CATEGORIES, "Europharma"),
    "french_house": (FrenchHouseScraper, FRENCH_HOUSE_CATEGORIES, "Французский Дом"),
    "pulser": (PulserScraper, PULSER_CATEGORIES, "Pulser"),
    "alstyle": (AlStyleScraper, ALSTYLE_CATEGORIES, "Al-Style"),
    "olx": (OlxScraper, OLX_CATEGORIES, "OLX.kz"),
    "kaspi_obyav": (KaspiObyavScraper, KASPI_OBYAV_CATEGORIES, "Kaspi Объявления"),
    "breezy": (BreezyScraper, BREEZY_CATEGORIES, "Breezy.kz"),
}

# Сколько магазинов обходить одновременно (у каждого свой сайт, поэтому нагрузка не суммируется)
SHOP_CONCURRENCY = 4
# Сколько обход магазина ждёт записи своих задач очереди; писатель один на все магазины
QUEUE_DRAIN_TIMEOUT = 120.0

def enabled_shop_keys(settings=None):
    s = settings if settings is not None else load_settings()
    enabled = s.get("enabled_shops", {})
    return [key for key in SHOP_REGISTRY if enabled.get(key, True)]

async def _save_and_detect_direct(prods, shop_name, candidate_settings, shop_key=None):
    """Синхронно сохраняет товары категории одной транзакцией и записывает кандидатов в аномалии."""
    if not prods:
        return

    # Ключ магазина известен только здесь, в обходе. Модель 2.0 определяет продавца по нему,
    # а не по отображаемому имени: имя магазин может сменить, ключ реестра — нет.
    if shop_key:
        for item in prods:
            item.setdefault("shop_key", shop_key)

    from database import save_or_update_products_batch, get_price_history_batch

    # AI-нормализация не задерживает сохранение: товары без ключа от эвристики уходят
    # в фоновую очередь, ключи проставляются позже (см. ai_normalize_background_worker)
    queue_titles_for_ai(prods)

    # История цен читается ДО пакетной перезаписи, иначе прежняя цена будет потеряна
    history_map = await asyncio.to_thread(get_price_history_batch, [p["id"] for p in prods])
    await asyncio.to_thread(save_or_update_products_batch, prods)
    await _detect_after_save(prods, history_map, shop_name, candidate_settings)


async def _detect_after_save(prods, history_map, shop_name, candidate_settings, strict=False):
    """Производные эффекты записанной пачки: алерты, наблюдения, арбитраж, сводка цен.

    history_map — цены до записи. Повтор безопасен: алерт с той же ценой за сутки не дублируется,
    наблюдение помнит последнюю цену. strict — путь очереди: сбой наблюдений не глотается,
    а возвращает задачу на повтор этой стадии (R05).
    """
    changes = {"items": len(prods), "new": 0, "price_down": 0, "price_up": 0, "discount_candidates": 0,
               "alerts_recorded": 0, "arbitrage_candidates": 0}
    for p in prods:
        known = str(p["id"]) in history_map
        history = history_map.get(str(p["id"]), {"old_price": p["price"], "first_seen_price": p["price"]})
        if not known:
            changes["new"] += 1
        elif history["old_price"] > p["price"]:
            changes["price_down"] += 1
        elif history["old_price"] < p["price"]:
            changes["price_up"] += 1
        if history["old_price"] > p["price"] or history["first_seen_price"] > p["price"] or (p.get("old_price_on_site") or 0) > p["price"]:
            anomaly = check_anomaly(p, history, custom_settings=candidate_settings)
            changes["discount_candidates"] += bool(anomaly)
            changes["alerts_recorded"] += bool(await _process_anomaly(p, anomaly, shop_name))

    # Личные наблюдения (P07): проверяются только изменившиеся и новые предложения, отдельной задачей
    # вне event loop. Сбой наблюдений не должен ломать обход, поэтому ошибка только логируется.
    changed_ids = [str(p["id"]) for p in prods
                   if str(p["id"]) not in history_map
                   or history_map[str(p["id"])]["old_price"] != p["price"]
                   or not history_map[str(p["id"])].get("was_active", 1)]  # вернулся в продажу (G01)
    if changed_ids:
        try:
            from database import evaluate_watches, watched_offers, watch_refresh_pending, refresh_retired_watches
            # G04: если снятие ещё не применено к наблюдениям (задание отложено сбоем), сначала
            # применяется оно — иначе возврат прочли бы без промежуточного «нет в продаже»
            pending = await asyncio.to_thread(watch_refresh_pending, changed_ids)
            if pending:
                await asyncio.to_thread(refresh_retired_watches, pending)
            await asyncio.to_thread(lambda: evaluate_watches(watched_offers(changed_ids)))
        except Exception as e:
            print(f"[Watches] Ошибка проверки наблюдений: {type(e).__name__}")
            from telemetry import telemetry, COMPONENT_SYSTEM
            telemetry.record_system_error(COMPONENT_SYSTEM, "evaluate_watches", e)
            if strict:
                raise

    # Сравнение с рынком для всей пачки — одна задача вне event loop, а не переключение
    # потока на каждый товар (у Белого Ветра ~14 тыс. за обход) (M06)
    def _arbitrage_batch():
        found = []
        for p in prods:
            anomaly = check_market_arbitrage(p, custom_settings=candidate_settings)
            if anomaly:
                found.append((p, anomaly))
        return found

    arbitrage_ids = []
    for p, anomaly in await asyncio.to_thread(_arbitrage_batch):
        changes["arbitrage_candidates"] += 1
        recorded = bool(await _process_anomaly(p, anomaly, shop_name))
        changes["alerts_recorded"] += recorded
        if recorded:
            arbitrage_ids.append(str(p["id"]))

    # Наблюдения за разницей цен между магазинами (P07 V2) срабатывают на записанный алерт, поэтому
    # проверяются после него — до этого места находки ещё не существует.
    if arbitrage_ids:
        try:
            from database import evaluate_watches, watched_offers
            await asyncio.to_thread(lambda: evaluate_watches(watched_offers(arbitrage_ids)))
        except Exception as e:
            print(f"[Watches] Ошибка проверки наблюдений за арбитражем: {type(e).__name__}")
            from telemetry import telemetry, COMPONENT_SYSTEM
            telemetry.record_system_error(COMPONENT_SYSTEM, "evaluate_watches_arbitrage", e)
            if strict:
                raise
    _record_price_changes(shop_name, changes)


async def _save_and_detect(prods, shop_name, candidate_settings, shop_key=None, wait=False):
    """Сохраняет товары категории через очередь (Single DB-Writer) или напрямую при отсутствии воркера."""
    if not prods:
        return

    from queue_service import product_queue
    if product_queue.is_worker_running and not wait:
        admission = await product_queue.enqueue(prods, shop_name, candidate_settings, shop_key=shop_key)
        if not admission:
            raise RuntimeError(f"Пачка не принята очередью записи: {admission.reason}")
        return

    await _save_and_detect_direct(prods, shop_name, candidate_settings, shop_key=shop_key)


class ClaimLost(RuntimeError):
    """Захват задачи журнала перешёл к другому воркеру: этот воркер её больше не пишет."""


async def _execute_queue_item(item):
    """Выполняет задачу журнала (C01, C04, R03–R05).

    Обязательные эффекты — товары порциями, затем сверка источника и журнал обхода — пишутся
    транзакциями, каждая из которых сверяет токен захвата: потерявший захват воркер не запишет
    ничего. Записанные порции при повторе пропускаются, а производные эффекты считаются от цен,
    сохранённых до записи, поэтому повтор после частичного commit не теряет снижение цены.
    """
    from database import (SPOOL_CHUNK_SIZE, spool_apply_chunk, spool_finish_core, spool_history,
                          spool_retired, spool_superseded)

    task_id, token = item["task_id"], item["claim_token"]
    prods = item.get("prods") or []
    shop_name = item.get("shop_name", "Shop")
    candidate_settings = item.get("candidate_settings", {})
    shop_key = item.get("shop_key")
    if shop_key:
        for p in prods:
            p.setdefault("shop_key", shop_key)

    if item.get("stage", "core") == "core":
        if prods:
            queue_titles_for_ai(prods)
        done = int(item.get("core_done") or 0)
        # Порции — того размера, с которым задача принята: core_done считан в них (T01)
        size = int(item.get("chunk_size") or SPOOL_CHUNK_SIZE)
        for chunk_no, start in enumerate(range(0, len(prods), size)):
            if chunk_no < done:
                continue
            if not await run_db(spool_apply_chunk, task_id, token, chunk_no, prods[start:start + size]):
                raise ClaimLost(task_id)
            item["_last_renewed_at"] = time.monotonic()
            await asyncio.sleep(0.005)
        if not await run_db(spool_finish_core, task_id, token, [p["id"] for p in prods],
                            item.get("reconcile"), item.get("scan_log")):
            raise ClaimLost(task_id)
        item["_last_renewed_at"] = time.monotonic()

    if prods:
        # Товары, уже обновлённые более поздним обходом, не дают алертов и уведомлений по устаревшему
        # переходу цены (F01: повтор давнего отказа)
        superseded = set(await run_db(spool_superseded, task_id, [str(p["id"]) for p in prods]))
        current = [p for p in prods if str(p["id"]) not in superseded]
        if current:
            history_map = await run_db(spool_history, task_id)
            await _detect_after_save(current, history_map, shop_name, candidate_settings, strict=True)
    retired = await run_db(spool_retired, task_id)
    if retired:
        await _evaluate_retired_watches(retired, strict=True)
    return True


async def _evaluate_retired_watches(product_ids, strict=False):
    """G01: снятые сверкой товары проходят через наблюдения как недоступные.

    Событие при этом не создаётся (недоступное не срабатывает), но память наблюдения запоминает
    was_available = 0 — без этого возврат товара не дал бы «снова в продаже». Задание на это
    записано сверкой в watch_refresh и снимается только после успеха: при сбое его повторят
    повтор задачи очереди, суточное обслуживание или следующий старт (G03).
    """
    try:
        from database import refresh_retired_watches
        await asyncio.to_thread(refresh_retired_watches, list(product_ids))
    except Exception as e:
        print(f"[Watches] Ошибка проверки снятых товаров: {type(e).__name__}")
        from telemetry import telemetry, COMPONENT_SYSTEM
        telemetry.record_system_error(COMPONENT_SYSTEM, "evaluate_watches_retired", e)
        if strict:
            raise


async def _keep_queue_claim(queue, item):
    """Продлевает захват задачи, пока она выполняется; цикл событий занят — захват истечёт сам."""
    step = max(1.0, queue.claim_seconds / 3)
    while True:
        await asyncio.sleep(step)
        last_renewed = item.get("_last_renewed_at")
        if last_renewed is not None and (time.monotonic() - last_renewed) < step * 0.8:
            continue
        try:
            if not await queue.renew(item):
                print(f"[Queue Worker] Захват {item['task_id']} потерян — запись будет отклонена журналом")
                return
            item["_last_renewed_at"] = time.monotonic()
        except Exception as e:
            print(f"[Queue Worker] Захват не продлён: {type(e).__name__}")


async def single_db_writer_worker(app=None):
    """Единственный асинхронный воркер записи в SQLite.

    Захватывает задачи журнала и выполняет их; все обращения к базе — вне цикла событий (R01).
    """
    from queue_service import product_queue
    from telemetry import telemetry, COMPONENT_SYSTEM
    product_queue.is_worker_running = True
    print("[Queue] ⚡ Фоновый Single DB-Writer Worker запущен")
    try:
        while True:
            item = None
            try:
                item = await product_queue.dequeue(timeout=0.5)
                if not item:
                    continue
                item["_last_renewed_at"] = time.monotonic()
                keeper = asyncio.create_task(_keep_queue_claim(product_queue, item))
                try:
                    await _execute_queue_item(item)
                finally:
                    keeper.cancel()
                if not await product_queue.ack(item):
                    # Эффекты уже записаны под нашим токеном; новый владелец увидит записанные
                    # порции и повторит только идемпотентные производные эффекты
                    print(f"[Queue Worker] Подтверждение {item['task_id']} отклонено: захват уже не наш")
                    telemetry.record_system_error(COMPONENT_SYSTEM, "queue_ack", ClaimLost(item["task_id"]))
            except asyncio.CancelledError:
                if item:
                    # Мгновенно отпустить захват при штатной остановке; не успели — его освободит
                    # восстановление при следующем старте (владелец мёртв) или истечение срока
                    try:
                        await asyncio.wait_for(asyncio.shield(
                            product_queue.nack(item, error="Worker cancelled", max_retries=1_000_000)), 2.0)
                    except BaseException:
                        pass
                break
            except ClaimLost as e:
                print(f"[Queue Worker] Задача {e} отдана другому воркеру — запись прекращена")
                telemetry.record_system_error(COMPONENT_SYSTEM, "queue_claim_lost", e)
            except Exception as e:
                print(f"[Queue Worker] Ошибка при обработке очереди: {type(e).__name__}: {e}")
                telemetry.record_system_error(COMPONENT_SYSTEM, "single_db_writer_worker", e)
                if item:
                    try:
                        await product_queue.nack(item, error=f"{type(e).__name__}: {e}")
                    except Exception as nack_error:
                        # Захват не освобождён — задача вернётся в работу по истечении его срока
                        telemetry.record_system_error(COMPONENT_SYSTEM, "queue_nack", nack_error)
                await asyncio.sleep(0.5)
    finally:
        product_queue.is_worker_running = False
        print("[Queue] Single DB-Writer Worker остановлен")


def _record_price_changes(shop_name, changes) -> None:
    """Сводка цен и сопоставления по пачке категории (P01); scan_id/category — из контекста обхода.

    Отдельное событие на каждую смену цены не пишется: у крупных магазинов их тысячи за обход.
    """
    try:
        from telemetry import telemetry, EVENT_PRICE_CHANGED, SEVERITY_INFO, COMPONENT_DETECTOR
        telemetry.record_event(
            EVENT_PRICE_CHANGED, SEVERITY_INFO, COMPONENT_DETECTOR,
            f"[{shop_name}] цены: ↓{changes['price_down']} ↑{changes['price_up']} новых {changes['new']}, "
            f"алертов {changes['alerts_recorded']}",
            shop=shop_name, data=changes)
    except Exception:
        pass

# Очередь фоновой AI-нормализации: название -> ID товаров с этим названием
_ai_pending: Dict[str, set] = {}
AI_PENDING_MAX_TITLES = 20000
AI_PENDING_MAX_IDS_PER_TITLE = 200
AI_NORMALIZE_TITLES_PER_TICK = 200     # 10 вызовов AI по 20 названий
AI_NORMALIZE_INTERVAL_SECONDS = 30

def queue_titles_for_ai(prods) -> int:
    """Ставит в очередь товары, для которых эвристика не нашла канонический ключ."""
    from model_matching import extract_canonical_key
    added = 0
    for p in prods:
        title = (p.get("title") or "").strip()
        if not title or p.get("canonical_key") or extract_canonical_key(title):
            continue
        if title not in _ai_pending and len(_ai_pending) >= AI_PENDING_MAX_TITLES:
            continue
        ids = _ai_pending.setdefault(title, set())
        if len(ids) >= AI_PENDING_MAX_IDS_PER_TITLE:
            continue  # у одного названия может быть много предложений (города) — число id ограничено
        ids.add(str(p["id"]))
        added += 1
    return added

async def process_ai_pending(max_titles: int = AI_NORMALIZE_TITLES_PER_TICK) -> int:
    """Один проход фоновой нормализации. Возвращает число товаров, получивших ключ."""
    from database import update_products_canonical_keys
    batch = list(_ai_pending)[:max_titles]
    if not batch:
        return 0
    results = await ai_service.normalize_product_titles_batch(
        batch, for_scan=True, max_ai_calls=-(-len(batch) // 20))
    pairs = []
    for title in batch:
        if title not in results:
            continue  # AI не дошел до названия (лимит) — остается в очереди
        ids = _ai_pending.pop(title, set())
        if results[title]:
            pairs.extend((results[title], pid) for pid in ids)
    if pairs:
        await asyncio.to_thread(update_products_canonical_keys, pairs)
    return len(pairs)

async def ai_normalize_background_worker(app):
    """Фоновая AI-нормализация названий с отдельным урезанным бюджетом (не мешает пользователям)."""
    import environment
    while True:
        try:
            await asyncio.sleep(AI_NORMALIZE_INTERVAL_SECONDS)
            await asyncio.to_thread(environment.heartbeat, environment.AI_NORMALIZE,
                                    f"в очереди {len(_ai_pending)} названий")
            if _ai_pending:
                updated = await process_ai_pending()
                if updated:
                    print(f"[AI] Канонические ключи проставлены {updated} товарам, в очереди {len(_ai_pending)} названий")
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[AI] Ошибка фоновой нормализации: {type(e).__name__}")
            from telemetry import telemetry, COMPONENT_AI
            telemetry.record_system_error(COMPONENT_AI, "ai_normalize_worker", e)

async def disputed_pairs_background_worker(app):
    """Фоновая проверка спорных пар товаров через третий источник истины (P17-C7).

    Работает только при настроенном search_api_base (SearXNG).
    Пауза между запросами задается search_interval_seconds (по умолчанию 90 с),
    суточный лимит — search_daily_limit (по умолчанию 300).
    """
    import config as app_config
    import product_verify
    while True:
        try:
            # Значения — из get_ai_config: предел 0 означает «поиск запрещён», а не «по умолчанию 300» (P17C-03)
            cfg = app_config.get_ai_config()
            search_base = (cfg.get("search_api_base") or "").strip()
            interval = float(cfg.get("search_interval_seconds") or 90)
            daily_limit = int(cfg.get("search_daily_limit") or 0)
            model = cfg.get("local_model") or ""

            # Поиск не настроен, предел нулевой, AI выключен, «AI выкл» или игра — пары ждут в очереди (P17C-05)
            if not search_base or daily_limit <= 0 or product_verify.verification_pause_reason(cfg):
                await asyncio.sleep(30.0)
                continue

            ask = product_verify.make_local_ask(cfg)
            res = await product_verify.process_disputed_queue_tick(
                search_base=search_base,
                ask=ask,
                daily_limit=daily_limit,
                model=model,
                min_interval=interval,
            )
            if res and res.get("decision"):
                print(f"[Verify] Спорная пара {res.get('pair_hash')[:8]} обработана: {res.get('decision')}")
            # Пауза до следующей проверки очереди
            await asyncio.sleep(min(30.0, max(5.0, interval)))
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[Verify] Ошибка фоновой проверки спорных пар: {type(e).__name__}")
            await asyncio.sleep(30.0)


async def family_refresh_background_worker(app):
    """Держит семейства товаров свежими: выдача объединяет исполнения по ним."""
    from database import get_connection
    from domain.product_options import refresh_family_ids
    from catalog_classifier import CatalogClassifier
    from domain.feed_categories import apply_feed_categories, apply_section_categories
    from gift_bundles import merge_gift_titles

    classifier = CatalogClassifier()

    def _refresh(merge_gifts):
        if merge_gifts:
            merge_gift_titles()
        conn = get_connection()
        try:
            apply_feed_categories(conn)
            apply_section_categories(conn, classifier)
            return refresh_family_ids(conn)
        finally:
            conn.close()

    first_pass = True                               # перенос подарков не нагружает базу при запуске
    while True:
        try:
            changed = await asyncio.to_thread(_refresh, not first_pass)
            first_pass = False
            if changed:
                print(f"[Family] Обновлено семейств товаров: {changed}")
            await asyncio.sleep(600.0)
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[Family] Ошибка обновления семейств: {type(e).__name__}")
            await asyncio.sleep(600.0)


async def product_evidence_background_worker():
    from product_evidence import worker
    from database import get_connection
    await worker(get_connection)


async def category_ai_sort_background_worker(app):
    """Фоновая сортировка каталога локальной моделью; без CATALOG_AI_SORT_ENABLED=1 не работает."""
    import catalog_ai_sort
    import config as app_config
    import product_verify
    import product_classification
    from repositories.classification_repo import ClassificationRepository
    from catalog_classifier import CatalogClassifier
    from database import get_connection
    classifier = CatalogClassifier()
    next_check = 0.0
    while catalog_ai_sort.enabled():
        try:
            cfg = app_config.get_ai_config()
            if product_verify.verification_pause_reason(cfg):
                if product_classification.enabled():
                    await product_classification.db(get_connection,lambda c: ClassificationRepository(c).discover(product_classification.policy(product_classification.context(c),cfg.get('local_model') or '')))
                await asyncio.sleep(30.0)
                continue
            if not product_classification.enabled() and time.monotonic() >= next_check:
                next_check = time.monotonic() + 3600.0
                checked = await catalog_ai_sort.check_cheap_devices(
                    get_connection, product_verify.make_local_ask(cfg), classifier)
                if checked["moved"]:
                    print(f"[CatalogAI] Дешёвые товары проверены: {checked['asked']}, перенесено: {checked['moved']}")
            stats = await catalog_ai_sort.sort_tick(
                get_connection, product_verify.make_local_ask(cfg), cfg.get("local_model") or "", classifier)
            if stats["applied"]:
                label='Обновлено меток' if product_classification.enabled() else 'Перенесено товаров'
                print(f"[CatalogAI] {label}: {stats['applied']}")
            if stats["failed"] or not (stats["rule"] or stats["asked"]):
                await asyncio.sleep(60.0)
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[CatalogAI] Ошибка фоновой сортировки: {type(e).__name__}")
            await asyncio.sleep(60.0)


async def catalog_enrichment_background_worker(app):
    """Фоновое обогащение характеристик товаров каталога (правила + локальная модель).
    Работает небольшими пачками по 15 товаров с паузами, контролируя нагрузку на сервер.
    ИИ — только по настройкам приложения и через общую очередь к модели (A04); запрос к модели
    выполняется на основном цикле, а поток с базой ждёт его без открытой записи (A01).
    """
    from domain.catalog_enrichment_ai import ai_pause_reason, batch_enrich_catalog, thread_runner
    from database import get_connection
    import config as app_config

    # Пауза при старте приложения для стабилизации фоновых процессов
    await asyncio.sleep(45.0)
    run_ask = thread_runner(asyncio.get_running_loop())

    while True:
        try:
            cfg = app_config.get_ai_config()
            can_run_ai = ai_pause_reason(cfg) is None

            def _step():
                with get_connection() as conn:
                    return batch_enrich_catalog(
                        conn,
                        limit=15,
                        use_ai=can_run_ai,
                        pause_between_ai_calls=0.5,
                        force=False,
                        ai_config=cfg,
                        run_ask=run_ask,
                    )

            stats = await asyncio.to_thread(_step)
            if stats.get("enriched", 0) > 0:
                print(f"[CatalogEnrichmentAI] Обогащено товаров: {stats['enriched']}/{stats['processed']} (правила: {stats['by_rule']}, ИИ: {stats['by_ai']})")
            if stats.get("processed", 0) > 0:
                await asyncio.sleep(30.0)
            else:
                await asyncio.sleep(180.0)
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[CatalogEnrichmentAI] Ошибка фонового обогащения: {type(e).__name__}")
            await asyncio.sleep(120.0)


async def mpn_merge_background_worker(app):
    """Фоновая безопасная склейка одинаковых товаров разных магазинов по парт-номеру (MPN)."""
    from database import get_connection
    from domain.mpn_matcher import run_mpn_merge_pass

    await asyncio.sleep(90.0)
    while True:
        try:
            def _step():
                with get_connection() as conn:
                    return run_mpn_merge_pass(conn, apply=True, max_groups=500, batch_size=50)

            stats = await asyncio.to_thread(_step)
            if stats.get("groups_processed", 0) > 0:
                print(
                    f"[MPNMerge] Склеено групп: {stats['groups_processed']}/{stats['groups_found']} "
                    f"(перенесено предложений: {stats['offers_moved']})"
                )
                remaining = max(0, int(stats.get("groups_found", 0)) - int(stats.get("groups_processed", 0)))
                await asyncio.sleep(60.0 if remaining > 0 else 1800.0)
            else:
                await asyncio.sleep(1800.0)
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[MPNMerge] Ошибка фоновой склейки: {type(e).__name__}: {e}")
            await asyncio.sleep(300.0)


async def used_ai_background_worker(app):
    """Фоновая ИИ-идентификация Б/У объявлений: фильтр спама + Vision (qwen3.5:9b) + SearXNG + привязка к новым товарам."""
    from database import get_connection
    from domain.catalog_enrichment_ai import ai_pause_reason
    from domain.used_ai_identifier import process_used_batch
    import config as app_config

    await asyncio.sleep(120.0)
    while True:
        try:
            cfg = app_config.get_ai_config()
            can_run_ai = ai_pause_reason(cfg) is None
            stats = await process_used_batch(
                get_connection,
                limit=3 if can_run_ai else 25,
                use_ai=can_run_ai,
                use_web=True,
            )
            if stats.get("processed", 0) > 0:
                print(
                    f"[UsedAI] Проверено Б/У: {stats['processed']} "
                    f"(спам скрыт: {stats['hidden_spam']}, привязано к новым: {stats['linked_to_new']}, Vision: {stats['vision_calls']})"
                )
                await asyncio.sleep(45.0)
            else:
                await asyncio.sleep(600.0)
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[UsedAI] Ошибка фоновой проверки Б/У: {type(e).__name__}: {e}")
            await asyncio.sleep(180.0)


def get_categories_overview():
    """Возвращает информацию обо всех мастер-категориях: количество товаров в базе, статус волн, магазины."""
    from database import get_connection
    settings = load_settings()
    enabled_cats = settings.get("enabled_categories") or {k: True for k in MASTER_CATEGORIES}
    hot_cats = set(settings.get("hot_categories", DEFAULT_HOT_CATEGORIES))
    wave_mode = settings.get("wave_mode", "rolling")
    wave_size = settings.get("wave_size", 2)

    name_to_master = {}
    master_to_shops = {k: set() for k in MASTER_CATEGORIES}
    for shop_key, (cls, cats, shop_name) in SHOP_REGISTRY.items():
        for c in cats:
            m = c.get("master")
            if m and m in MASTER_CATEGORIES:
                name_to_master[c["name"]] = m
                master_to_shops[m].add(shop_name)
            elif m == "all":
                for mk in MASTER_CATEGORIES:
                    master_to_shops[mk].add(shop_name)

    def classify(c_name: str) -> str:
        if c_name in name_to_master:
            return name_to_master[c_name]
        cl = (c_name or "").lower()
        if "ноутбук" in cl: return "laptops"
        if "смартфон" in cl or "телефон" in cl or "iphone" in cl: return "smartphones"
        if "телевизор" in cl or "led" in cl or "oled" in cl: return "tvs"
        if "монитор" in cl or "моноблок" in cl: return "monitors"
        if any(k in cl for k in ["наушник", "гарнитур", "акустик", "колонк", "airpods"]): return "audio"
        if any(k in cl for k in ["видеокарт", "процессор", "материнск", "памят", "ssd", "hdd", "диск", "корпус", "блок питания", "охлажден"]): return "pc_components"
        if "планшет" in cl or "ipad" in cl or "час" in cl or "watch" in cl: return "tablets_watches"
        if any(k in cl for k in ["приставк", "консол", "ps5", "xbox"]): return "consoles"
        if any(k in cl for k in ["холодильник", "стиральн", "кондиционер", "посудомоечн", "вытяжк", "плит"]): return "appliances_large"
        if any(k in cl for k in ["пылесос", "утюг", "кофе", "микроволн", "мультиварк", "блендер", "фен", "бритв"]): return "appliances_small"
        if any(k in cl for k in ["принтер", "мфу", "роутер", "маршрутизатор"]): return "office_network"
        if "акци" in cl or "распродаж" in cl: return "actions"
        if any(k in cl for k in ["продукт", "бакале", "чай", "кофе", "сладост"]): return "grocery"
        if any(k in cl for k in ["бытов", "хими", "чистот", "стирк", "уборк", "гигиен", "хранен", "вешалк", "обувниц", "стеллаж"]): return "household"
        if any(k in cl for k in ["инструмент", "дрел", "перфорат", "шуруповерт", "пила", "сварк", "сантехник", "смесител", "строй", "стремянк", "отделочн", "садов", "электротовар"]): return "diy"
        return "other"

    counts = {k: 0 for k in MASTER_CATEGORIES}
    with get_connection() as conn:
        rows = conn.execute("SELECT category, count(*) FROM products WHERE is_active = 1 GROUP BY category").fetchall()
        for r in rows:
            m = classify(r[0] or "")
            if m in counts:
                counts[m] += r[1]

    try:
        wave_state["current_wave_index"] = int(get_metadata("wave_index", wave_state["current_wave_index"]))
        wave_state["current_cycle"] = int(get_metadata("wave_cycle", wave_state.get("current_cycle", 1)))
    except (TypeError, ValueError):
        pass

    plan = get_wave_plan(enabled_categories=enabled_cats, hot_categories=list(hot_cats), wave_index=wave_state["current_wave_index"], wave_size=wave_size)
    wave_interval_sec = get_wave_interval_seconds(settings, plan["total_waves"])
    plan["current_cycle"] = wave_state.get("current_cycle", 1)
    plan["wave_interval_minutes"] = wave_interval_sec // 60
    wave_state["current_cycle"] = wave_state.get("current_cycle", 1)
    wave_state["wave_interval_minutes"] = wave_interval_sec // 60

    categories_list = []
    for cat_id, meta in MASTER_CATEGORIES.items():
        is_enabled = bool(enabled_cats.get(cat_id, True))
        is_hot = cat_id in hot_cats
        is_in_wave = cat_id in plan.get("wave_categories", [])
        is_in_next_wave = cat_id in plan.get("next_wave_categories", [])
        categories_list.append({
            "id": cat_id,
            "name": meta["name"],
            "icon": meta["icon"],
            "description": meta["description"],
            "enabled": is_enabled,
            "is_hot": is_hot,
            "is_in_wave": is_in_wave,
            "is_in_next_wave": is_in_next_wave,
            "products_count": counts.get(cat_id, 0),
            "shops_count": len(master_to_shops.get(cat_id, set())),
        })

    from database import get_tracked_categories, get_hierarchical_categories
    tracked = get_tracked_categories(active_only=False, limit=100)
    tree = get_hierarchical_categories()

    return {
        "categories": categories_list,
        "wave_mode": wave_mode,
        "wave_size": wave_size,
        "wave_plan": plan,
        "wave_state": wave_state,
        "tracked_categories": tracked,
        "tree": tree,
    }

async def _scan_shop(key, candidate_settings, semaphore, target_categories=None, only_urls=None):
    """Обходит категории одного магазина (с фильтрацией по target_categories при наличии).

    only_urls — внеочередной добор (6.42.7): только эти источники магазина, без фильтра волны.
    """
    scraper_cls, all_categories, shop_name = SHOP_REGISTRY[key]
    if only_urls is not None:
        wanted = set(only_urls)
        categories = [cat for cat in all_categories if cat["url"] in wanted]
    elif target_categories is not None:
        categories = [cat for cat in all_categories if cat.get("master") == "all" or cat.get("master") in target_categories]
    else:
        categories = all_categories

    if not categories:
        return 0

    async with semaphore:
        scraper = scraper_cls()
        try:
            return await _scan_shop_categories(key, scraper, categories, shop_name, candidate_settings)
        finally:
            close = getattr(scraper, "close", None)
            if close:
                close()


async def _scan_shop_categories(key, scraper, categories, shop_name, candidate_settings):
    from telemetry import (
        telemetry, current_shop, current_category, current_http_trace, current_scan_id,
        EVENT_SCAN_CATEGORY, EVENT_SCAN_ERROR, SEVERITY_INFO, SEVERITY_WARNING, SEVERITY_ERROR, COMPONENT_SCRAPER
    )
    started = time.monotonic()
    collected = 0
    failed_categories = []
    accepted_tasks = []  # ID задач журнала этого обхода магазина — по ним барьер завершения (R06)
    limited = False
    await run_db(record_shop_scan_start, key)
    scan_state["current_shop"] = shop_name
    token_shop = current_shop.set(shop_name)
    # Источник данных обхода — магазин: его ключ связывает страницы, категории и итог (S2-E24, V07)
    from telemetry import current_source_id
    token_source = current_source_id.set(f"shop:{key}")

    try:
        for cat in categories:
            scan_state["current_category"] = cat["name"]
            token_cat = current_category.set(cat["name"])
            # Сводка HTTP страниц категории (коды, число запросов) попадает в событие итога категории (A05)
            http_trace = {}
            token_trace = current_http_trace.set(http_trace)
            cat_started = datetime.datetime.now(datetime.timezone.utc).isoformat()
            category_failure = {}
            try:
                import source_failure
                with source_failure.capture() as category_failure:
                    prods = await scraper.scrape(cat["name"], cat["url"], max_pages=cat.get("max_pages"))
                # Предложение = товар магазина + подтверждённый город (id вида kaspi_1@astana)
                assign_offer_ids(prods)
                error = getattr(prods, "error", None)
                failure = source_failure.result_failure(prods,category_failure)
                if error:
                    error = source_failure.describe(failure)
                complete = getattr(prods, "complete", False)
                if not prods and not complete:
                    failure = failure or source_failure.make("empty",phase="category")
                    error = error or source_failure.describe(failure)
                # Качество до снятия товаров (P02): «тихая поломка» с complete не снимает каталог и не обучает норму.
                # Метрики — по всей выдаче (дубли видны), дальше — только первая строка каждого id (C01)
                kind = "complete" if complete else "limited"
                metrics = data_quality.measure(prods)
                prods = data_quality.dedupe(prods)
                baseline = None if error else await asyncio.to_thread(get_source_baseline, key, cat["url"], kind)
                assessment = data_quality.assess(metrics, complete=complete, error=error, baseline=baseline)
                if assessment["quality"] == data_quality.DEGRADED:
                    error = "Качество: " + "; ".join(assessment["reasons"])
                scan_state["total_scanned"] += len(prods)
                collected += len(prods)
                _ensure_lease()  # результаты пишет только владелец аренды (R-H03)

                from queue_service import product_queue
                if product_queue.is_worker_running:
                    reconcile_data = {
                        "key": key,
                        "url": cat["url"],
                        "complete": assessment["may_retire"] and not error,
                    }
                    scan_log_data = {
                        "key": key,
                        "url": cat["url"],
                        "name": cat["name"],
                        "scan_id": current_scan_id.get(),
                        "cat_started": cat_started,
                        "kind": kind,
                        "assessment": assessment,
                        "metrics": metrics,
                    }
                    admission = await product_queue.enqueue(
                        prods,
                        shop_name,
                        candidate_settings,
                        shop_key=key,
                        reconcile=reconcile_data,
                        scan_log=scan_log_data,
                        lease_owner=SCHEDULER_OWNER,
                        scan_id=current_scan_id.get(),
                    )
                    if admission.reason == "fenced":
                        # Журнал проверил аренду в транзакции вставки: она уже не наша (R04)
                        _lease_state["lost"] = True
                        raise LeaseLost("аренда планировщика потеряна при постановке в очередь")
                    if admission:
                        accepted_tasks.append(admission.task_id)
                    else:
                        failed_categories.append(f"{cat['name']}: Сбой постановки в очередь записи ({admission.reason})")
                else:
                    await _save_and_detect_direct(prods, shop_name, candidate_settings, shop_key=key)
                    retired = await asyncio.to_thread(reconcile_source, key, cat["url"], prods,
                                                      assessment["may_retire"] and not error)
                    if retired:
                        await _evaluate_retired_watches(retired)
                    await asyncio.to_thread(record_source_scan, key, cat["url"], cat["name"], current_scan_id.get(),
                                            cat_started, kind, assessment, metrics)
                if error:
                    failed_categories.append(f"{cat['name']}: {error}")
                elif not complete:
                    limited = True

                telemetry.record_event(
                    event_type=EVENT_SCAN_CATEGORY,
                    severity=SEVERITY_WARNING if error else SEVERITY_INFO,
                    component=COMPONENT_SCRAPER,
                    message=f"[{shop_name}] Категория {cat['name']}: {len(prods)} товаров (complete={complete})",
                    shop=shop_name,
                    category=cat["name"],
                    data={"items_count": len(prods), "complete": complete, "error": error, "failure": failure, "http": http_trace,
                          "quality": {"quality": assessment["quality"], "reasons": assessment["reasons"],
                                      "warnings": assessment["warnings"], "baseline": assessment["baseline"],
                                      "basis": assessment["basis"], **metrics}}
                )
                await asyncio.sleep(0.5)
            except LeaseLost:
                raise
            except Exception as e:
                import source_failure
                failure = source_failure.classify(e,observed=category_failure)
                safe_error = source_failure.describe(failure)
                failed_categories.append(f"{cat['name']}: {safe_error}")
                print(f"[{shop_name}] Ошибка категории {cat['name']}: {safe_error}")
                try:
                    await asyncio.to_thread(
                        record_source_scan, key, cat["url"], cat["name"], current_scan_id.get(), cat_started, "limited",
                        data_quality.assess(data_quality.measure([]), complete=False, error=safe_error, baseline=None),
                        data_quality.measure([]))
                except Exception:
                    pass
                telemetry.record_event(
                    event_type=EVENT_SCAN_ERROR,
                    severity=SEVERITY_ERROR,
                    component=COMPONENT_SCRAPER,
                    message=f"[{shop_name}] Ошибка категории {cat['name']}: {safe_error}",
                    data={"error": safe_error, "failure": failure, "http": http_trace},
                )
            finally:
                current_http_trace.reset(token_trace)
                current_category.reset(token_cat)
                scan_state["current_step"] += 1
                scan_state["progress_pct"] = int((scan_state["current_step"] / max(1, scan_state["total_steps"])) * 100)
    finally:
        current_shop.reset(token_shop)
        current_source_id.reset(token_source)

    duration = time.monotonic() - started
    error = "; ".join(failed_categories[:3]) or None

    if accepted_tasks:
        from queue_service import product_queue
        # Барьер завершения (B06, C02, R06): итог магазина — только после подтверждения каждой
        # принятой задачи этого обхода; отказ, таймаут или нечитаемый журнал — не complete
        drained = await product_queue.wait_drained(accepted_tasks, timeout=QUEUE_DRAIN_TIMEOUT)
        if not drained:
            error = (error + "; " if error else "") + "Таймаут или сбой подтверждения записи очереди"

    status = ("partial" if collected else "failed") if error else "limited" if limited else "complete"
    await run_db(record_shop_scan_result, key, collected, duration, error, status)
    print(f"[{shop_name}] {status}: {collected} товаров за {duration:.0f}с")
    return collected

# Аренда планировщика продлевается во время обхода; упавший процесс теряет её через TTL
SCHEDULER_OWNER = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
SCHEDULER_LEASE_SECONDS = 180
SCHEDULER_LEASE_RENEW_SECONDS = 60

# Запущенные задачи обхода удерживаются, чтобы при остановке их отменить (не «висят» без владельца)
_scan_tasks: Set[asyncio.Task] = set()


def spawn_scan(*args, **kwargs) -> asyncio.Task:
    task = asyncio.create_task(_do_scan_task(*args, **kwargs))
    _scan_tasks.add(task)
    task.add_done_callback(_scan_tasks.discard)
    return task


class LeaseLost(RuntimeError):
    """Аренда планировщика перешла к другому процессу: этот обход больше не пишет результаты."""


# Состояние аренды текущего обхода (R-H03). Fencing записи — в журнале: аренда проверяется
# в транзакции приёма задачи, захват — в каждой транзакции её эффектов (R03, R04)
_lease_state = {"lost": False, "last_ok": 0.0}


def _ensure_lease() -> None:
    if _lease_state["lost"]:
        raise LeaseLost("аренда планировщика потеряна")


async def _keep_scheduler_lease(work: asyncio.Task):
    """Продлевает аренду; при отказе (аренда у другого) или долгой ошибке продления — останавливает обход."""
    while True:
        await asyncio.sleep(SCHEDULER_LEASE_RENEW_SECONDS)
        try:
            renewed = await run_db(acquire_scheduler_lease, SCHEDULER_OWNER, SCHEDULER_LEASE_SECONDS)
        except Exception as e:
            renewed = None
            print(f"[Scan] Аренда не продлена: {type(e).__name__}")
        now = time.monotonic()
        if renewed:
            _lease_state["last_ok"] = now
            continue
        if renewed is False or now - _lease_state["last_ok"] >= SCHEDULER_LEASE_SECONDS:
            _lease_state["lost"] = True
            print("[Scan] ⛔ Аренда планировщика потеряна — обход остановлен, результаты больше не записываются")
            work.cancel()
            return


async def _do_scan_task(shop_keys=None, target_categories=None, scan_type="manual", catchup_sources=None):
    global scan_state, wave_state
    # Проверка и установка флага до первого await — защита от параллельного запуска двух сканирований
    if scan_state["is_running"]:
        return
    scan_state["is_running"] = True
    # Один планировщик на базу: второй процесс (main.py рядом с gui.py, второй контейнер) не обходит.
    try:
        leased = await run_db(acquire_scheduler_lease, SCHEDULER_OWNER, SCHEDULER_LEASE_SECONDS)
    except Exception as e:
        leased = False
        print(f"[Scan] Аренда планировщика недоступна: {type(e).__name__}")
    if not leased:
        scan_state["is_running"] = False
        print("[Scan] Обход уже выполняет другой процесс (аренда планировщика) — пропуск")
        return
    _lease_state.update(lost=False, last_ok=time.monotonic())
    # Один scan_id связывает планировщик, страницы (HTTP) и итог обхода: create_task/to_thread
    # копируют контекст, поэтому значение видно во всех задачах обхода (P01)
    from telemetry import telemetry, current_scan_id, EVENT_SCAN_START, EVENT_SCAN_END, SEVERITY_INFO, SEVERITY_WARNING, SEVERITY_ERROR, COMPONENT_SCHEDULER
    scan_id = uuid.uuid4().hex[:16]
    scan_token = current_scan_id.set(scan_id)
    scan_started = time.monotonic()
    telemetry.record_event(EVENT_SCAN_START, SEVERITY_INFO, COMPONENT_SCHEDULER,
                           f"Старт обхода ({scan_type})",
                           data={"scan_type": scan_type, "shop_keys": list(shop_keys or []),
                                 "target_categories": sorted(target_categories or [])})
    # Вся работа — отдельная задача под одним try/finally: исключение в подготовке не оставит
    # флаг «идёт обход» и продление аренды; потеря аренды отменяет работу (R-H03)
    work = asyncio.create_task(_scan_task_body(shop_keys, target_categories, scan_type, catchup_sources))
    keeper = asyncio.create_task(_keep_scheduler_lease(work))
    # Исход обхода для телеметрии: отмена и потеря аренды не выдаются за успешное завершение (A04)
    outcome = "cancelled"
    try:
        await work
        outcome = "failed" if scan_state.get("error") else "completed"
    except asyncio.CancelledError:
        if not _lease_state["lost"]:
            raise  # остановка приложения
        outcome = "lease_lost"
        scan_state["error"] = "Обход остановлен: аренда планировщика перешла к другому процессу"
    except Exception as e:
        outcome = "failed"
        scan_state["error"] = f"Ошибка сканирования ({type(e).__name__})"
    finally:
        keeper.cancel()
        if not work.done():
            work.cancel()
        try:
            await run_db(release_scheduler_lease, SCHEDULER_OWNER)  # удаляет только свою аренду
        except Exception as e:
            print(f"[Scan] Аренда не освобождена: {type(e).__name__}")
        # Запись только в память и не бросает; сброс в БД делает фоновый поток, очистка ниже от него не зависит
        try:
            severity = {"completed": SEVERITY_INFO, "failed": SEVERITY_ERROR}.get(outcome, SEVERITY_WARNING)
            error = scan_state.get("error") if outcome != "cancelled" else None
            telemetry.record_event(EVENT_SCAN_END, severity, COMPONENT_SCHEDULER,
                                   f"Итог обхода ({scan_type}): {outcome}" + (f" — {error}" if error else ""),
                                   data={"scan_type": scan_type, "outcome": outcome,
                                         "total_scanned": scan_state.get("total_scanned", 0),
                                         "anomalies_found": scan_state.get("anomalies_found", 0),
                                         "error": error,
                                         "duration_sec": round(time.monotonic() - scan_started, 1)})
        except Exception:
            pass
        current_scan_id.reset(scan_token)
        await asyncio.sleep(1.0)
        scan_state["is_running"] = False
        scan_state["current_shop"] = ""
        scan_state["current_category"] = ""
        scan_state["scan_type"] = "manual"
        scan_state["target_categories"] = None
        _invalidate_stats_caches()


def _failed_shop_keys(keys) -> List[str]:
    from database import get_connection
    marks = ",".join("?" * len(keys))
    with get_connection() as conn:
        return [r[0] for r in conn.execute(
            f"SELECT shop_key FROM shop_scans WHERE shop_key IN ({marks}) AND status = 'failed'", list(keys))] if keys else []


def _record_wave_outcome(info, keys, failed) -> None:
    """Итог волны: круг засчитывается только если последняя волна прошла без упавших магазинов."""
    outcome = {**info, "finished_at": time.time(), "shops": len(keys), "failed_shops": failed}
    set_metadata("wave_last_result", json.dumps(outcome, ensure_ascii=False))
    if not info["is_last"]:
        return
    if failed:
        print(f"[Wave] Круг #{info['cycle']} не засчитан: последняя волна с ошибками у {len(failed)} магазинов ({', '.join(failed[:5])})")
        return
    next_cycle = info["cycle"] + 1
    wave_state["current_cycle"] = next_cycle
    set_metadata("wave_cycle", next_cycle)
    set_metadata("wave_last_cycle_completed_at", str(time.time()))
    print(f"[Wave] 🏁 Полный круг #{info['cycle']} завершён: все {info['total_waves']} волн выполнены. Старт круга #{next_cycle}")


async def _poll_pending_demand_queries(max_queries: int = 5):
    """Опрашивает поисковый спрос покупателей при каждом плановом обходе магазинов.
    Берёт топ запросов с высоким спросом, опрашивает ритейлеров (Kaspi, Mechta, ForteMarket, 4mobile),
    сохраняет новые товары в каталог и переводит статус в 'indexed'.
    """
    from database import get_connection
    from repositories.catalog_expansion_repo import CatalogExpansionRepository
    from search_engine import search_live_stores

    def _claim():
        conn = get_connection()
        try:
            repo = CatalogExpansionRepository(conn)
            return repo.claim_batch_for_crawl(limit=max_queries)
        finally:
            conn.close()

    tasks = await asyncio.to_thread(_claim)
    if not tasks:
        return

    print(f"[DemandPoll] 🚀 Опрос поискового спроса при обходе: {len(tasks)} запросов ({', '.join(t['query'] for t in tasks)})")
    for task in tasks:
        ident = task['id']
        query = task['query']
        city = task.get('city') or 'Астана'
        found_count = 0
        status = 'indexed'
        msg = ''
        try:
            # Опрос ритейлеров (Kaspi, 4mobile, ForteMarket) с сохранением в prices.db
            items = await asyncio.wait_for(
                search_live_stores(query, city=city if city != 'Все' else 'Астана'),
                timeout=45.0
            )
            found_count = len(items or [])
            if found_count > 0:
                msg = f"Опрошено при обходе: найдено {found_count} товаров в магазинах"
                status = 'indexed'
                print(f"[DemandPoll] ✅ Спрос «{query}» ({city}): добавлено {found_count} товаров в каталог")
                # Синхронизация атрибутов для свежих товаров
                try:
                    from domain.attribute_indexing import sync_all_source_attributes
                    def _sync():
                        conn = get_connection()
                        try:
                            sync_all_source_attributes(conn, limit=500)
                        finally:
                            conn.close()
                    await asyncio.to_thread(_sync)
                except Exception as ex_sync:
                    print(f"[DemandPoll] Предупреждение: синхронизация атрибутов не выполнена: {ex_sync}")
            else:
                msg = "Опрошено при обходе: подходящих товаров в подключенных магазинах не найдено"
                status = 'needs_source'
                print(f"[DemandPoll] ℹ️ Спрос «{query}» ({city}): магазины не вернули предложений")
        except asyncio.TimeoutError:
            status = 'failed'
            msg = "Таймаут опроса магазинов при обходе"
            print(f"[DemandPoll] ⚠️ Спрос «{query}»: таймаут опроса")
        except Exception as exc:
            status = 'failed'
            msg = f"Ошибка опроса: {type(exc).__name__}"
            print(f"[DemandPoll] ❌ Спрос «{query}»: {type(exc).__name__}")

        def _finish(s=status, cnt=found_count, m=msg, i=ident):
            conn = get_connection()
            try:
                repo = CatalogExpansionRepository(conn)
                repo.finish_crawl_poll(i, cnt, m, status=s)
            finally:
                conn.close()

        await asyncio.to_thread(_finish)


async def _scan_task_body(shop_keys, target_categories, scan_type, catchup_sources=None):
    scan_state["total_scanned"] = 0
    scan_state["anomalies_found"] = 0
    scan_state["current_step"] = 0
    scan_state["progress_pct"] = 0
    scan_state["error"] = None
    scan_state["scan_type"] = scan_type
    scan_state["target_categories"] = list(target_categories) if target_categories else None

    wave_plan_info = None
    settings = load_settings()
    candidate_settings = get_candidate_settings(settings)
    keys = list(dict.fromkeys(k for k in (shop_keys if shop_keys is not None else enabled_shop_keys(settings)) if k in SHOP_REGISTRY))

    if catchup_sources:
        # Внеочередной добор (6.42.7): только отставшие источники; ротация волн, номер круга и
        # таймер плановой волны не меняются
        keys = [k for k in keys if catchup_sources.get(k)]
    # Если плановый авто-запуск: рассчитываем волну категорий
    if scan_type == "auto" and target_categories is None and not catchup_sources:
        wave_mode = settings.get("wave_mode", "rolling")
        if wave_mode == "rolling":
            # Номер волны и круга хранятся в БД: перезапуск (выкат) не сбивает ротацию
            try:
                wave_state["current_wave_index"] = int(get_metadata("wave_index", wave_state["current_wave_index"]))
            except (TypeError, ValueError):
                pass
            try:
                wave_state["current_cycle"] = int(get_metadata("wave_cycle", wave_state.get("current_cycle", 1)))
            except (TypeError, ValueError):
                pass

            plan = get_wave_plan(
                enabled_categories=settings.get("enabled_categories"),
                hot_categories=settings.get("hot_categories", DEFAULT_HOT_CATEGORIES),
                wave_index=wave_state["current_wave_index"],
                wave_size=settings.get("wave_size", 2)
            )
            target_categories = plan["active_categories"]
            wave_state["last_wave_categories"] = plan["wave_categories"]
            wave_state["next_wave_categories"] = plan["next_wave_categories"]
            wave_interval_sec = get_wave_interval_seconds(settings, plan["total_waves"])

            current_idx = plan["wave_index"]
            next_idx = plan["next_wave_index"]
            is_circle_finished = plan["is_last_wave_of_cycle"]

            wave_state["current_wave_index"] = next_idx
            set_metadata("wave_index", next_idx)
            set_metadata("wave_last_run_at", str(time.time()))

            current_cycle_val = wave_state.get("current_cycle", 1)
            # Номер следующей волны сдвигается сразу (справедливая ротация даже после сбоя),
            # а «круг завершён» записывается только после успешного выполнения этой волны (R-M04)
            wave_plan_info = {"cycle": current_cycle_val, "wave_index": current_idx,
                              "total_waves": plan["total_waves"], "is_last": is_circle_finished}

            scan_state["wave_info"] = {
                "current_cycle": current_cycle_val,
                "wave_index": plan["wave_index"],
                "total_waves": plan["total_waves"],
                "cycle_budget_hours": CYCLE_BUDGET_HOURS,
                "wave_interval_minutes": wave_interval_sec // 60,
                "hot_categories": plan["hot_categories"],
                "wave_categories": plan["wave_categories"],
                "next_wave_categories": plan["next_wave_categories"],
                "is_last_wave": is_circle_finished
            }
            print(f"[Wave] 🌊 Круг #{current_cycle_val} | Волна #{plan['wave_index'] + 1}/{plan['total_waves']} (интервал: {wave_interval_sec // 60}м, лимит круга: 24ч): Hot={plan['hot_categories']}, Wave={plan['wave_categories']}")
            # Adaptive Scheduler 2.0 (S2-E15/E17): shadow по умолчанию записывает план и
            # не меняет волну; включённый режим добавляет не больше N категорий по спросу.
            try:
                from adaptive_scheduler_v2 import adapt_wave_plan
                adaptive = adapt_wave_plan(target_categories,
                                           enabled_categories=settings.get("enabled_categories"))
                scan_state["adaptive_plan"] = adaptive.get("summary") or {}
                extra_categories = adaptive.get("extra_categories") or []
                if extra_categories:
                    target_categories = list(dict.fromkeys(list(target_categories) + extra_categories))
                    names = [MASTER_CATEGORIES[key]["name"] for key in extra_categories
                             if key in MASTER_CATEGORIES]
                    print(f"[Adaptive2] Добавлены категории по спросу: {', '.join(names)}")
                elif (adaptive.get("summary") or {}).get("extra_categories"):
                    planned = adaptive["summary"]["extra_categories"]
                    names = [MASTER_CATEGORIES[key]["name"] for key in planned
                             if key in MASTER_CATEGORIES]
                    print(f"[Adaptive2] shadow-план (не применяется): {', '.join(names)}")
            except Exception as e:
                print(f"[Adaptive2] План не рассчитан: {type(e).__name__}")
        else:
            enabled_cats = settings.get("enabled_categories")
            if enabled_cats:
                target_categories = {k for k, v in enabled_cats.items() if v and k in MASTER_CATEGORIES}
            scan_state["wave_info"] = None
    elif scan_type == "category":
        cat_names = [MASTER_CATEGORIES[c]["name"] for c in target_categories if c in MASTER_CATEGORIES]
        print(f"[Scan] ⚡️ On-Demand сбор категории: {', '.join(cat_names) or target_categories}")

    # Подсчитываем точное количество шагов с учетом фильтрации категорий
    total_steps = 0
    for k in keys:
        all_cats = SHOP_REGISTRY[k][1]
        if catchup_sources:
            filtered = [c for c in all_cats if c["url"] in set(catchup_sources[k])]
        elif target_categories is not None:
            filtered = [c for c in all_cats if c.get("master") == "all" or c.get("master") in target_categories]
        else:
            filtered = all_cats
        total_steps += len(filtered)
    scan_state["total_steps"] = max(1, total_steps)

    cat_desc = (f" [добор: {total_steps} источников]" if catchup_sources
                else f" [{len(target_categories)} категорий]" if target_categories else "")
    print(f"[Scan] Старт обхода {len(keys)} магазинов{cat_desc}: {', '.join(SHOP_REGISTRY[k][2] for k in keys)}")

    try:
        semaphore = asyncio.Semaphore(SHOP_CONCURRENCY)
        results = await asyncio.gather(
            *[_scan_shop(k, candidate_settings, semaphore, target_categories=target_categories,
                         only_urls=(catchup_sources or {}).get(k) if catchup_sources else None) for k in keys],
            return_exceptions=True
        )
        for key, res in zip(keys, results):
            if isinstance(res, Exception):
                print(f"[Scan] Магазин {SHOP_REGISTRY[key][2]} упал: {res}")
                record_shop_scan_result(key, 0, 0, str(res))
                from telemetry import telemetry, EVENT_SCAN_ERROR, SEVERITY_ERROR, COMPONENT_SCRAPER
                telemetry.record_event(EVENT_SCAN_ERROR, SEVERITY_ERROR, COMPONENT_SCRAPER,
                                       f"Магазин упал: {type(res).__name__}", shop=SHOP_REGISTRY[key][2],
                                       data={"shop_key": key, "error": type(res).__name__})
        _ensure_lease()
        crashed = [k for k, res in zip(keys, results) if isinstance(res, BaseException)]
        failed = await asyncio.to_thread(_failed_shop_keys, keys)
        if wave_plan_info:
            await asyncio.to_thread(_record_wave_outcome, wave_plan_info, keys, sorted(set(crashed) | set(failed)))

        if not catchup_sources:
            # Дополнительный этап волны: фоновое обновление порции отслеживаемых категорий из поиска
            try:
                from database import get_due_tracked_categories, mark_tracked_category_scanned, get_tracked_categories_counts
                tracked_counts = await asyncio.to_thread(get_tracked_categories_counts)
                rolling_tracked_count = tracked_counts.get("rolling", 0)
                total_waves_count = max(1, scan_state.get("wave_info", {}).get("total_waves", 1) if scan_state.get("wave_info") else 1)
                tracked_rolling_batch_size = max(1, -(-rolling_tracked_count // total_waves_count)) if rolling_tracked_count > 0 else 3
                due_tracked = await asyncio.to_thread(get_due_tracked_categories, tracked_rolling_batch_size, True)
                if due_tracked:
                    print(f"[Wave] 🔍 Обновление {len(due_tracked)} категорий из поиска в текущей волне: {', '.join(c['name'] for c in due_tracked)}")
                    from search_engine import search_live_stores
                    for cat in due_tracked:
                        try:
                            await search_live_stores(cat["query"], city="Астана")
                            await asyncio.to_thread(mark_tracked_category_scanned, cat["id"])
                        except Exception as ex:
                            print(f"[Wave] Ошибка обновления категории {cat['name']}: {ex}")
            except Exception as e:
                print(f"[Wave] Ошибка обновления tracked categories: {e}")

            # Автоматический опрос поискового спроса покупателей при обходе (не теряя поиск)
            try:
                await _poll_pending_demand_queries(max_queries=5)
            except Exception as e:
                print(f"[DemandPoll] Ошибка опроса поискового спроса: {e}")

        # Сроки хранения: история цен — 180 дней, завершённые уведомления — 30 дней
        try:
            from database import prune_price_observations, prune_notification_outbox
            pruned = await asyncio.to_thread(prune_price_observations)
            pruned_outbox = await asyncio.to_thread(prune_notification_outbox)
            from database import (prune_source_scans, prune_search_analytics,
                                    prune_ai_usage, optimize_fts)
            await asyncio.to_thread(prune_source_scans)
            await asyncio.to_thread(prune_search_analytics)
            await asyncio.to_thread(prune_ai_usage)
            # Обслуживание FTS5 в том же ежедневном проходе (S2: лёгкая оптимизация вместо VACUUM)
            await asyncio.to_thread(optimize_fts)
            from database import prune_daily_reports, prune_matching_pairs
            await asyncio.to_thread(prune_daily_reports)
            await asyncio.to_thread(prune_matching_pairs)
            from database import prune_spool_archive, drain_watch_refresh
            await asyncio.to_thread(prune_spool_archive)
            await asyncio.to_thread(drain_watch_refresh)  # G03: несработавшие обновления памяти наблюдений
            # Спорные пары сопоставления разбирает модель — вне пути сравнения цен (P09, AI-часть)
            try:
                import catalog_ai
                await catalog_ai.resolve_pending()
            except Exception as e:
                print(f"[Matching] Разбор спорных пар не выполнен: {type(e).__name__}")
            # Самопроверка копий: раз в сутки развернуть свежую копию во временную базу (P15)
            from backup_health import verify_backups_if_due
            await asyncio.to_thread(verify_backups_if_due)
            # Признаки ухудшения после включения адаптивного порядка — откат сразу, без ожидания (P11)
            await asyncio.to_thread(check_adaptive_rollback)
            if pruned or pruned_outbox:
                print(f"[DB] Удалено старых наблюдений цен: {pruned}, записей уведомлений: {pruned_outbox}")
        except Exception as e:
            print(f"[DB] Ошибка очистки по срокам хранения: {type(e).__name__}")

        scan_state["progress_pct"] = 100
        scan_state["last_completed"] = datetime.datetime.now().strftime("%H:%M:%S")
        print(f"[Scan] Цикл завершен: {scan_state['total_scanned']} товаров, {scan_state['anomalies_found']} новых аномалий")
    except Exception as e:
        scan_state["error"] = f"Ошибка сканирования ({type(e).__name__})"

@routes.post("/api/scan/start")
@require_admin
async def start_scan_handler(request):
    if scan_state["is_running"]:
        return web.json_response({"status": "already_running"})

    shops = None
    if request.can_read_body:
        try:
            payload = await request.json()
            shops = payload.get("shops")
            if shops is not None and (not isinstance(shops, list) or not shops
                or any(not isinstance(k, str) or k not in SHOP_REGISTRY for k in shops)):
                raise ValueError("Некорректный список магазинов")
        except (ValueError, AttributeError, TypeError):
            return web.json_response({"message": "Укажите непустой список известных магазинов"}, status=400)

    spawn_scan(shops, scan_type="manual")
    return web.json_response({"status": "started"})

@routes.get("/api/admin/categories")
@require_admin
async def admin_categories_handler(request):
    """Справочник мастер-категорий со статистикой по базе, активным волнам и магазинам."""
    overview = await asyncio.to_thread(get_categories_overview)
    return web.json_response(overview)

@routes.post("/api/admin/categories")
@require_admin
async def admin_save_categories_handler(request):
    """Сохранение включенных категорий, hot-категорий и параметров волн."""
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError("Ожидается JSON объект")
        current = load_settings()
        updates = {}
        if "enabled_categories" in payload:
            if not isinstance(payload["enabled_categories"], dict):
                raise ValueError("enabled_categories должен быть объектом {category_id: bool}")
            updates["enabled_categories"] = {
                k: bool(v) for k, v in payload["enabled_categories"].items() if k in MASTER_CATEGORIES
            }
        if "hot_categories" in payload:
            if not isinstance(payload["hot_categories"], list):
                raise ValueError("hot_categories должен быть массивом")
            updates["hot_categories"] = [c for c in payload["hot_categories"] if c in MASTER_CATEGORIES]
        if "wave_mode" in payload:
            if payload["wave_mode"] not in ("rolling", "all"):
                raise ValueError("Некорректный wave_mode (допустимо: rolling, all)")
            updates["wave_mode"] = payload["wave_mode"]
        if "wave_size" in payload:
            updates["wave_size"] = max(1, min(int(payload["wave_size"]), len(MASTER_CATEGORIES)))

        saved = save_settings(updates)
        overview = await asyncio.to_thread(get_categories_overview)
        return web.json_response({"status": "ok", "settings": saved, "overview": overview})
    except ValueError as e:
        return web.json_response({"status": "error", "message": redact_secrets(str(e))}, status=400)
    except Exception as e:
        return web.json_response({"status": "error", "message": "Не удалось сохранить настройки"}, status=400)

@routes.post("/api/scan/category")
@require_admin
async def start_category_scan_handler(request):
    """On-Demand точечный запуск сканирования мастер-категории или отслеживаемой категории."""
    if scan_state["is_running"]:
        return web.json_response({"status": "already_running", "message": "Сканирование уже выполняется"}, status=409)

    category = None
    shops = None
    query_str = None
    cat_name = None
    if request.can_read_body:
        try:
            payload = await request.json()
            category = str(payload.get("category") or "").strip()
            shops = payload.get("shops")
            query_str = payload.get("query")
            cat_name = payload.get("name")
        except Exception:
            pass

    if not category:
        return web.json_response({"status": "error", "message": "Параметр category обязателен"}, status=400)

    # 1. Если это отслеживаемая категория (tracked:ID или tracked_ID)
    if category.startswith("tracked:") or category.startswith("tracked_"):
        raw_id = category.split(":", 1)[-1] if ":" in category else category.split("_", 1)[-1]
        try:
            cid = int(raw_id)
            from database import get_tracked_categories, mark_tracked_category_scanned
            cats = await asyncio.to_thread(get_tracked_categories, False, 200)
            target = next((c for c in cats if c["id"] == cid), None)
            if not target:
                return web.json_response({"status": "error", "message": "Отслеживаемая категория не найдена"}, status=404)

            from search_engine import search_live_stores
            found = await search_live_stores(target["query"], city="Астана")
            await asyncio.to_thread(mark_tracked_category_scanned, cid)
            return web.json_response({
                "status": "completed",
                "category": target["name"],
                "category_name": target["name"],
                "items_found": len(found)
            })
        except Exception as ex:
            return web.json_response({"status": "error", "message": f"Ошибка сбора: {ex}"}, status=400)

    # 2. Если это создание новой категории по запросу (create_query:...)
    if category.startswith("create_query:") or category.startswith("new:"):
        q = query_str or (category.split(":", 1)[1] if ":" in category else "")
        q = q.strip()
        if not q:
            return web.json_response({"status": "error", "message": "Запрос не может быть пустым"}, status=400)
        from database import save_tracked_category, mark_tracked_category_scanned
        from search_engine import determine_category_and_master, search_live_stores
        name = cat_name or q.capitalize()
        det_name, master_id = determine_category_and_master("", q)
        saved = await asyncio.to_thread(save_tracked_category, name, q, master_id)
        found = await search_live_stores(q, city="Астана")
        if saved and saved.get("id"):
            await asyncio.to_thread(mark_tracked_category_scanned, saved["id"])
        return web.json_response({
            "status": "completed",
            "category": name,
            "category_name": name,
            "items_found": len(found)
        })

    # 3. Стандартная мастер-категория (12 групп)
    if category not in MASTER_CATEGORIES:
        return web.json_response({"status": "error", "message": f"Укажите корректный category_id из списка {list(MASTER_CATEGORIES.keys())}"}, status=400)

    if shops is not None and (not isinstance(shops, list) or any(not isinstance(k, str) or k not in SHOP_REGISTRY for k in shops)):
        return web.json_response({"status": "error", "message": "Некорректный список магазинов"}, status=400)

    spawn_scan(shops, target_categories={category}, scan_type="category")
    return web.json_response({
        "status": "started",
        "category": category,
        "category_name": MASTER_CATEGORIES[category]["name"]
    })

@routes.get("/api/categories/tracked")
@require_admin
async def get_tracked_categories_handler(request):
    """Возвращает список отслеживаемых категорий из поисковых запросов."""
    from database import get_tracked_categories
    cats = await asyncio.to_thread(get_tracked_categories, False, 100)
    return web.json_response(cats)

@routes.post("/api/categories/tracked")
@require_admin
async def add_tracked_category_handler(request):
    """Ручное добавление категории/запроса в отслеживаемые волнами."""
    try:
        data = await request.json()
        name = (data.get("name") or "").strip()
        query = (data.get("query") or "").strip()
        master = data.get("master_category") or None
        if not name or not query:
            return web.json_response({"error": "Имя и поисковый запрос обязательны"}, status=400)
        from database import save_tracked_category
        res = await asyncio.to_thread(save_tracked_category, name, query, master)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"error": redact_secrets(str(e))}, status=400)

@routes.post("/api/categories/tracked/{id}/toggle")
@require_admin
async def toggle_tracked_category_handler(request):
    """Включение или выключение отслеживаемой категории из волн."""
    try:
        cid = int(request.match_info["id"])
        data = await request.json()
        is_active = bool(data.get("is_active", True))
        from database import toggle_tracked_category
        await asyncio.to_thread(toggle_tracked_category, cid, is_active)
        return web.json_response({"status": "ok", "id": cid, "is_active": is_active})
    except Exception as e:
        return web.json_response({"error": redact_secrets(str(e))}, status=400)

@routes.post("/api/categories/tracked/{id}/hot")
@require_admin
async def toggle_tracked_category_hot_handler(request):
    """«Горячая» отслеживаемая категория: обновляется в каждой волне (не больше limit-1 мест)."""
    try:
        cid = int(request.match_info["id"])
        is_hot = bool((await request.json()).get("is_hot", True))
    except Exception:
        return web.json_response({"error": "Некорректный запрос"}, status=400)
    from database import toggle_tracked_category_hot
    await asyncio.to_thread(toggle_tracked_category_hot, cid, is_hot)
    return web.json_response({"status": "ok", "id": cid, "is_hot": is_hot})

@routes.delete("/api/categories/tracked/{id}")
@require_admin
async def delete_tracked_category_handler(request):
    """Удаление категории из отслеживаемых."""
    try:
        cid = int(request.match_info["id"])
        from database import delete_tracked_category
        await asyncio.to_thread(delete_tracked_category, cid)
        return web.json_response({"status": "ok", "id": cid})
    except Exception as e:
        return web.json_response({"error": redact_secrets(str(e))}, status=400)

@routes.post("/api/categories/tracked/{id}/scan")
@require_admin
async def scan_single_tracked_category_handler(request):
    """Мгновенное обновление товаров конкретной отслеживаемой категории."""
    try:
        cid = int(request.match_info["id"])
        from database import get_tracked_categories, mark_tracked_category_scanned
        cats = await asyncio.to_thread(get_tracked_categories, False, 200)
        target = next((c for c in cats if c["id"] == cid), None)
        if not target:
            return web.json_response({"error": "Категория не найдена"}, status=404)
        from search_engine import search_live_stores
        found = await search_live_stores(target["query"], city="Астана")
        await asyncio.to_thread(mark_tracked_category_scanned, cid)
        return web.json_response({"status": "ok", "id": cid, "name": target["name"], "items_found": len(found)})
    except Exception as e:
        return web.json_response({"error": redact_secrets(str(e))}, status=400)

@routes.get("/api/admin/categories/tree")
@require_admin
async def admin_categories_tree_handler(request):
    """Иерархическое дерево родительских групп и дочерних категорий из поиска."""
    from database import get_hierarchical_categories
    tree = await asyncio.to_thread(get_hierarchical_categories)
    return web.json_response(tree)

@routes.post("/api/categories/tracked/{id}/parent")
@require_admin
async def set_category_parent_handler(request):
    """Перемещение категории в родительскую мастер-группу."""
    try:
        cid = int(request.match_info["id"])
        data = await request.json()
        master = data.get("master_category")
        from database import set_tracked_category_parent
        await asyncio.to_thread(set_tracked_category_parent, cid, master)
        return web.json_response({"status": "ok", "id": cid, "master_category": master})
    except Exception as e:
        return web.json_response({"error": redact_secrets(str(e))}, status=400)

@routes.post("/api/admin/categories/ai-classify")
@require_admin
async def admin_categories_ai_classify_handler(request):
    """Интеллектуальная AI-классификация неразобранных категорий каталога."""
    try:
        from database import get_hierarchical_categories, set_tracked_category_parent
        from ai_service import classify_categories_batch_ai

        tree = await asyncio.to_thread(get_hierarchical_categories)
        unassigned = tree.get("unassigned", [])
        if not unassigned:
            return web.json_response({"status": "ok", "message": "Нет неразобранных категорий", "count": 0, "assigned": []})

        assigned_map = await classify_categories_batch_ai(unassigned)
        updated = []
        for cid, master_id in assigned_map.items():
            if master_id:
                await asyncio.to_thread(set_tracked_category_parent, cid, master_id)
                updated.append({"id": cid, "master_category": master_id})

        return web.json_response({
            "status": "ok",
            "count": len(updated),
            "assigned": updated
        })
    except Exception as e:
        return web.json_response({"status": "error", "message": redact_secrets(str(e))}, status=500)

@routes.post("/api/admin/catalog/reset")
@require_admin
async def admin_catalog_reset_handler(request):
    """Безопасный сброс каталога с созданием резервной копии."""
    if scan_state["is_running"]:
        return web.json_response({"status": "error", "message": "Нельзя сбросить каталог во время активного сканирования"}, status=409)
    try:
        from scripts.reset_catalog import reset_catalog
        res = await asyncio.to_thread(reset_catalog, True)
        return web.json_response(res)
    except Exception as e:
        return web.json_response({"status": "error", "message": redact_secrets(str(e))}, status=500)

@routes.get("/api/admin/shops")
@require_admin
async def admin_shops_handler(request):
    """Состояние обхода по каждому магазину."""
    return web.json_response({
        "shops": [
            {**row, "name": SHOP_REGISTRY[row["shop_key"]][2], "categories": len(SHOP_REGISTRY[row["shop_key"]][1])}
            for row in get_shops_scan_report(list(SHOP_REGISTRY))
        ],
        "enabled": enabled_shop_keys(),
        "notifications": notification_stats(),
        "scan_state": scan_state,
    })

# ===== Monitoring Center V1 (P03): только чтение, только администратор =====

def _monitoring_registry():
    return {key: (SHOP_REGISTRY[key][2], len(SHOP_REGISTRY[key][1])) for key in SHOP_REGISTRY}


def _monitoring_active_sources():
    return {key: {cat['url'] for cat in value[1]} for key, value in SHOP_REGISTRY.items()}


@routes.get("/monitoring")
async def monitoring_page_handler(request):
    """Старая страница /monitoring выведена из эксплуатации: редирект в /admin#monitoringTool (админ) или /."""
    if is_admin(request.get("user")):
        raise web.HTTPFound("/admin#monitoringTool")
    raise web.HTTPFound("/")


@routes.get("/api/admin/monitoring")
@require_admin
async def monitoring_overview_handler(request):
    import monitoring
    settings = load_settings()
    data = await asyncio.to_thread(monitoring.overview, _monitoring_registry(), enabled_shop_keys(settings),
                                   dict(scan_state), get_wave_interval_seconds(settings),active_sources=_monitoring_active_sources())
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/shop/{key}")
@require_admin
async def monitoring_shop_handler(request):
    import monitoring
    key = request.match_info["key"]
    if key not in SHOP_REGISTRY:
        return web.json_response({"status": "error", "message": "Неизвестный магазин"}, status=404)
    _cls, categories, name = SHOP_REGISTRY[key]
    data = await asyncio.to_thread(monitoring.shop_detail, key, name, categories, key in enabled_shop_keys())
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/events")
@require_admin
async def monitoring_events_handler(request):
    import monitoring
    q = request.query
    try:
        limit = int(q.get("limit", 200))
    except ValueError:
        limit = 200
    rows = await asyncio.to_thread(monitoring.events, q.get("component") or None, q.get("severity") or None,
                                   q.get("type") or None, q.get("shop") or None, q.get("scan_id") or None,
                                   limit, q.get("before") or None)
    return web.json_response({"events": rows}, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/incidents")
@require_admin
async def monitoring_incidents_handler(request):
    import monitoring
    names = {name: key for key, (name, _n) in _monitoring_registry().items()}
    rows = await asyncio.to_thread(monitoring.incidents, monitoring.INCIDENT_WINDOW_DAYS, None, names)
    # Отдаётся ограниченное число (открытые первыми): страница не рендерит тысячи карточек
    return web.json_response({"incidents": rows[:monitoring.INCIDENTS_LIMIT], "total": len(rows),
                              "open_total": sum(1 for r in rows if r["open"])},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/backups")
@require_admin
async def monitoring_backups_handler(request):
    """Резервные копии, результат их настоящей проверки и сроки хранения (P15). Только чтение."""
    import monitoring
    data = await asyncio.to_thread(monitoring.backup_section)
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/notices")
@require_admin
async def monitoring_notices_handler(request):
    """Обращения магазинов к тем, кто их парсит (shop_notices.py). Только чтение."""
    import monitoring
    data = await asyncio.to_thread(monitoring.notices_section)
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/environment")
@require_admin
async def monitoring_environment_handler(request):
    """Фактическое окружение и пульс фоновых работников (P14). Только чтение."""
    import monitoring
    data = await asyncio.to_thread(monitoring.environment_section)
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


def check_adaptive_rollback():
    """Проверяет метрики пробных магазинов и возвращает прежний порядок при ухудшении (P11)."""
    try:
        import scheduler_rollout as rollout
        if rollout.stage_of() == rollout.OFF:
            return None
        from database import scheduler_candidates
        record = rollout.check_and_rollback(scheduler_candidates(days=7))
        if record:
            print(f"[AutoScan] ⏮ Адаптивный порядок выключен: {record['reason']}")
        return record
    except Exception as e:
        print(f"[AutoScan] Проверка отката не выполнена: {type(e).__name__}")
        return None


@routes.post("/api/admin/assistant")
@require_admin
async def admin_assistant_handler(request):
    """AI-помощник администратора (P12): только чтение, цифры из отчётов мониторинга."""
    import admin_assistant
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)
    question = str(data.get("question") or "").strip()
    if not question:
        return web.json_response({"status": "error", "message": "Задайте вопрос"}, status=400)
    try:
        days = max(1, min(90, int(data.get("days") or admin_assistant.DEFAULT_DAYS)))
    except (TypeError, ValueError):
        days = admin_assistant.DEFAULT_DAYS
    result = await admin_assistant.answer(question, days=days)
    return web.json_response({"status": "ok", **result},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/daily")
@require_admin
async def admin_daily_digest_handler(request):
    """Суточная сводка (P13): цифры из собственных данных, пересказ — отдельным запросом."""
    import daily_digest
    import database as db
    day = (request.query.get("day") or "").strip() or None
    tz = (request.query.get("tz") or daily_digest.DEFAULT_TZ).strip()
    refresh = request.query.get("refresh") == "1"
    if day:
        try:
            datetime.date.fromisoformat(day)
        except ValueError:
            return web.json_response({"status": "error", "message": "Дата в формате ГГГГ-ММ-ДД"}, status=400)
    try:
        report = await asyncio.to_thread(daily_digest.report, day, tz, refresh)
    except Exception as e:
        print(f"[Daily] Отчёт не собран: {type(e).__name__}")
        return web.json_response({"status": "error", "message": "Не удалось собрать сводку"}, status=500)
    days = await asyncio.to_thread(db.daily_reports, 14)
    view = await asyncio.to_thread(daily_digest.settings_view)
    people = await asyncio.to_thread(daily_digest.recipients)
    telegram = {**view, "recipients": len(people),
                "note": "Сводка уходит администраторам после указанного часа, один раз за сутки"
                        if view["enabled"] else "Отправка в Telegram выключена"}
    return web.json_response({"status": "ok", "report": report, "days": days, "telegram": telegram},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/admin/monitoring/daily/summary")
@require_admin
async def admin_daily_summary_handler(request):
    """Пересказ сводки словами. Число, которого нет в отчёте, отменяет пересказ целиком."""
    import daily_digest
    try:
        data = await request.json()
    except Exception:
        data = {}
    day = str(data.get("day") or "").strip() or None
    tz = str(data.get("tz") or daily_digest.DEFAULT_TZ).strip()
    report = await asyncio.to_thread(daily_digest.report, day, tz, False)
    result = await daily_digest.summarize(report)
    return web.json_response({"status": "ok", **result},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/admin/monitoring/daily/telegram")
@require_admin
async def admin_daily_telegram_handler(request):
    """Включение суточной сводки в Telegram (P13): отдельный выключатель, как и просил план."""
    import config
    import daily_digest
    try:
        data = await request.json()
    except Exception:
        data = {}
    payload = {}
    if "enabled" in data:
        payload["daily_digest_telegram_enabled"] = bool(data.get("enabled"))
    if "hour" in data:
        try:
            payload["daily_digest_hour"] = int(data.get("hour"))
        except (TypeError, ValueError):
            return web.json_response({"status": "error", "message": "Час — целое число от 0 до 23"},
                                     status=400)
    if not payload:
        return web.json_response({"status": "error", "message": "Нечего менять"}, status=400)
    try:
        await asyncio.to_thread(config.save_settings, payload)
    except ValueError as e:
        return web.json_response({"status": "error", "message": str(e)}, status=400)
    view = await asyncio.to_thread(daily_digest.settings_view)
    people = await asyncio.to_thread(daily_digest.recipients)
    return web.json_response({"status": "ok", "telegram": {**view, "recipients": len(people)}})


@routes.post("/api/admin/monitoring/daily/send-now")
@require_admin
async def admin_daily_send_now_handler(request):
    """Принудительная отправка суточной сводки текущему администратору (P13)."""
    import daily_digest
    import config
    user = request.get("user")
    user_id = user["id"] if user and user.get("id") else None
    if not user_id:
        admins = sorted(config.ADMIN_TELEGRAM_IDS)
        if not admins:
            return web.json_response({"status": "error", "message": "ADMIN_TELEGRAM_IDS не задан"}, status=400)
        user_id = admins[0]
    try:
        data = await request.json()
    except Exception:
        data = {}
    day = str(data.get("day") or "").strip() or None
    tz = str(data.get("tz") or "").strip() or None
    res = await daily_digest.async_send_digest_now(user_id, day=day, tz=tz)
    status = getattr(res, "status", "unknown")
    ok = bool(res) and status == "sent"
    return web.json_response({"status": "ok" if ok else "error", "delivery_status": status,
                              "recipient": user_id, "error": getattr(res, "error", None)})




@routes.get("/api/admin/scheduler/rollout")
@require_admin
async def scheduler_rollout_status_handler(request):
    """Состояние контролируемого включения планировщика (P11)."""
    import scheduler_rollout as rollout
    data = await asyncio.to_thread(rollout.status)
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/admin/scheduler/rollout")
@require_admin
async def scheduler_rollout_switch_handler(request):
    """Переключение шага включения. Вперёд — по одному шагу, назад и в «выключено» — всегда."""
    import scheduler_rollout as rollout
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"status": "error", "message": "Некорректный запрос"}, status=400)

    target = str(data.get("stage") or "").strip()
    if target not in rollout.STAGES:
        return web.json_response({"status": "error", "message": f"неизвестный шаг: {target}"}, status=400)

    def switch():
        from database import scheduler_candidates
        candidates = scheduler_candidates(days=7) if target != rollout.OFF else []
        return rollout.switch_stage(target, candidates)

    try:
        # Подготовка и активация — один путь: при отказе шаг не включается (M03)
        started = await asyncio.to_thread(switch)
    except rollout.StageRefused as e:
        return web.json_response({"status": "error", "message": str(e)}, status=400)
    except Exception as e:
        # Тип ошибки видно сразу в интерфейсе: «не удалось подготовить состояние» не говорит ничего
        # ни владельцу, ни тому, кто будет разбираться. Текст ошибки чистится от возможных секретов.
        print(f"[Rollout] Переход не выполнен: {type(e).__name__}: {e}")
        try:
            from telemetry import telemetry, COMPONENT_SCHEDULER
            telemetry.record_system_error(COMPONENT_SCHEDULER, "scheduler_rollout_switch", e)
        except Exception:
            pass
        detail = redact_secrets(f"{type(e).__name__}: {e}")[:200]
        return web.json_response({"status": "error",
                                  "message": f"Шаг не включён: {detail}"},
                                 status=500)
    status = await asyncio.to_thread(rollout.status)
    return web.json_response({"status": "ok", "switched": started, "state": status},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/scheduler")
@require_admin
async def monitoring_scheduler_handler(request):
    """Предложения теневого планировщика (P10). Только чтение: обходы отсюда не запускаются."""
    import monitoring
    try:
        days = max(1, min(90, int(request.query.get("days") or monitoring.SCHEDULER_SHADOW_DAYS)))
    except ValueError:
        days = monitoring.SCHEDULER_SHADOW_DAYS
    data = await asyncio.to_thread(monitoring.scheduler_suggestions, days)
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/matching")
@require_admin
async def monitoring_matching_handler(request):
    """Теневой отчёт сопоставления товаров (P09): фасовка, спорные случаи и примеры."""
    import monitoring
    try:
        days = max(1, min(90, int(request.query.get("days") or monitoring.MATCHING_SHADOW_DAYS)))
    except ValueError:
        days = monitoring.MATCHING_SHADOW_DAYS
    data = await asyncio.to_thread(monitoring.matching_quality, days)
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/normalize_shadow")
@require_admin
async def monitoring_normalize_shadow_handler(request):
    """Теневой отчёт нормализации товаров (P17-C5): совпадения ключей Gemini и локальной модели."""
    import monitoring
    try:
        days = max(1, min(90, int(request.query.get("days") or 7)))
    except ValueError:
        days = 7
    data = await asyncio.to_thread(monitoring.normalize_shadow_section, days)
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/matching/disputed")
@require_admin
async def admin_matching_disputed_handler(request):
    """Список спорных пар товаров для ручной модерации человеком."""
    import database
    status = request.query.get("status")
    search = request.query.get("search")
    try:
        limit = max(1, min(200, int(request.query.get("limit") or 50)))
    except ValueError:
        limit = 50
    try:
        offset = max(0, int(request.query.get("offset") or 0))
    except ValueError:
        offset = 0
    data = await asyncio.to_thread(database.get_disputed_product_pairs, status, search, limit, offset)
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/admin/matching/verdict")
@require_admin
async def admin_matching_verdict_handler(request):
    """Применение решения человека по спорной паре (same, different, skip)."""
    import database
    try:
        body = await request.json()
    except Exception:
        body = {}
    pair_hash = str(body.get("pair_hash") or "").strip()
    decision = str(body.get("decision") or "").strip()
    notes = str(body.get("notes") or body.get("reason") or "").strip()
    primary_side = str(body.get("primary_side") or "").strip().lower()

    if not pair_hash:
        return web.json_response({"status": "error", "message": "Параметр pair_hash обязателен"}, status=400)
    if decision not in ("same", "different", "skip", "skipped"):
        return web.json_response({"status": "error", "message": "Недопустимое решение (допустимо: same, different, skip)"}, status=400)
    if primary_side not in ("", "a", "b"):
        return web.json_response({"status": "error", "message": "Недопустимое значение primary_side (допустимо: a, b)"}, status=400)

    user = request.get("user") or {}
    reviewer = user.get("username") or user.get("first_name") or (f"user_{user.get('id')}" if user.get("id") else "admin")

    res = await asyncio.to_thread(
        database.resolve_disputed_pair_human,
        pair_hash,
        decision,
        reviewer,
        notes,
        primary_side or None,
    )
    if not res.get("ok"):
        return web.json_response({"status": "error", "message": res.get("error") or "Ошибка сохранения решения",
                                  "conflicts": res.get("conflicts") or []}, status=400)

    return web.json_response({"status": "ok", **res}, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/matching/catalog-search")
@require_admin
async def admin_matching_catalog_search_handler(request):
    """Поиск карточек каталога для ручной постановки пары дублей на сравнение."""
    import database
    q = str(request.query.get("q") or "").strip()
    try:
        limit = max(1, min(30, int(request.query.get("limit") or 15)))
    except ValueError:
        limit = 15
    items = await asyncio.to_thread(database.search_catalog_cards_for_matching, q, limit) if len(q) >= 2 else []
    return web.json_response({"status": "ok", "query": q, "items": items}, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/admin/matching/enqueue")
@require_admin
async def admin_matching_enqueue_handler(request):
    """Ручная постановка пары названий в очередь спорных товаров."""
    import database
    try:
        body = await request.json()
    except Exception:
        body = {}
    title_a = str(body.get("title_a") or "").strip()
    title_b = str(body.get("title_b") or "").strip()
    product_id_a = str(body.get("product_id_a") or "").strip() or None
    product_id_b = str(body.get("product_id_b") or "").strip() or None
    reason = str(body.get("reason") or "manual_request").strip()

    if not title_a or not title_b:
        return web.json_response({"status": "error", "message": "Требуются title_a и title_b"}, status=400)
    if product_id_a and product_id_b:
        if product_id_a == product_id_b:
            return web.json_response({"status": "error", "message": "Выбрана одна и та же карточка"}, status=400)
    elif title_a == title_b:
        return web.json_response({"status": "error", "message": "Названия товаров совпадают"}, status=400)

    ok = await asyncio.to_thread(
        database.enqueue_disputed_pair,
        title_a,
        title_b,
        reason,
        True,
        product_id_a,
        product_id_b,
    )
    ph = database.disputed_pair_hash(title_a, title_b, product_id_a, product_id_b)
    return web.json_response({"status": "ok" if ok else "ignored", "enqueued": ok, "pair_hash": ph})


@routes.get("/api/admin/matching/stats")
@require_admin
async def admin_matching_stats_handler(request):
    """Сводка по очереди спорных товаров и ручным вердиктам."""
    import database
    stats = await asyncio.to_thread(database.get_disputed_pairs_stats)
    return web.json_response({"status": "ok", "stats": stats})


@routes.post("/api/admin/matching/scan_conflicts")
@require_admin
async def admin_matching_scan_conflicts_handler(request):
    """Поиск потенциальных конфликтов среди склеенных товаров в каталоге."""
    import database
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        limit = max(1, min(200, int(body.get("limit") or request.query.get("limit") or 50)))
    except ValueError:
        limit = 50
    res = await asyncio.to_thread(database.find_and_enqueue_conflicting_canonical_keys, limit)
    return web.json_response({"status": "ok", **res}, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/matching/search")
@require_admin
async def admin_matching_search_handler(request):
    """Справка из поиска (кэш базы или живой SearXNG) и вердикт AI для спорной пары."""
    import database
    import config as app_config
    import product_verify

    pair_hash = (request.query.get("pair_hash") or "").strip()
    title_a = (request.query.get("title_a") or "").strip()
    title_b = (request.query.get("title_b") or "").strip()
    fetch_live = request.query.get("fetch_live") in ("1", "true", "yes")

    if pair_hash and (not title_a or not title_b):
        with database.get_connection() as conn:
            row = conn.execute("SELECT title_a, title_b FROM disputed_product_pairs WHERE pair_hash = ?", (pair_hash,)).fetchone()
            if row:
                title_a, title_b = row[0], row[1]

    if not title_a or not title_b:
        return web.json_response({"status": "error", "message": "Не указаны pair_hash или title_a и title_b"}, status=400)

    ph = pair_hash or database.pair_hash(title_a, title_b)
    verdict = await asyncio.to_thread(database.get_pair_verdict, ph)
    cached_info = await asyncio.to_thread(database.get_web_search_for_pair, title_a, title_b)

    queries = cached_info.get("queries") or []
    results = cached_info.get("results") or {}

    if fetch_live and queries:
        cfg = app_config.get_ai_config()
        search_base = (cfg.get("search_api_base") or "").strip()
        daily_limit = int(cfg.get("search_daily_limit") or 0)
        interval = float(cfg.get("search_interval_seconds") or 90)

        if search_base and daily_limit > 0:
            for q in queries:
                if q not in results:
                    if not await asyncio.to_thread(database.reserve_web_search, q, daily_limit):
                        break
                    found = await product_verify.searxng_search(search_base, q, min_interval=interval)
                    if found:
                        await asyncio.to_thread(database.save_web_search, q, found)
                        results[q] = found

    return web.json_response({
        "status": "ok",
        "pair_hash": ph,
        "title_a": title_a,
        "title_b": title_b,
        "queries": queries,
        "results": results,
        "verdict": verdict,
    }, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


_AI_MODELS_CACHE: Dict[str, Any] = {"at": 0.0, "data": None}
AI_MODELS_CACHE_SECONDS = 300


@routes.get("/api/admin/ai/models")
@require_admin
async def admin_ai_models_handler(request):
    """Список моделей от самих провайдеров: имена меняются, зашивать их в код нельзя.

    Наружу уходят только имена моделей — ключи остаются на сервере. Ответ ненадолго кэшируется,
    чтобы открытие настроек не дёргало провайдеров на каждый клик.
    """
    import ai_service
    import time as _time
    fresh = request.query.get("refresh") == "1"
    if not fresh and _AI_MODELS_CACHE["data"] and \
            _time.time() - _AI_MODELS_CACHE["at"] < AI_MODELS_CACHE_SECONDS:
        return web.json_response({"status": "ok", "cached": True, **_AI_MODELS_CACHE["data"]})

    cfg = get_ai_config()
    gemini, openai = await asyncio.gather(
        ai_service.list_gemini_models(cfg.get("gemini_api_key") or ""),
        ai_service.list_openai_models(cfg.get("openai_api_key") or "", cfg.get("openai_api_base") or ""),
    )
    data = {"gemini": gemini, "openai": openai,
            "current": {"gemini": cfg.get("gemini_model"), "openai": cfg.get("openai_model")},
            "prices": load_settings().get("ai_model_prices") or {},
            "note": "Список приходит от провайдера по вашему ключу. Цены провайдеры не отдают — "
                    "их вы задаёте сами, в долларах за миллион токенов."}
    _AI_MODELS_CACHE.update({"at": _time.time(), "data": data})
    return web.json_response({"status": "ok", "cached": False, **data},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


service_monitor_ai_limiter = RateLimiter(max_calls=6, period=60)


def _service_monitor_arguments():
    from queue_service import product_queue
    from telemetry import telemetry
    settings = load_settings()
    thread = getattr(telemetry, '_thread', None)
    runtime = {'worker_running': product_queue.is_worker_running,
               'telemetry_flusher_alive': bool(thread and thread.is_alive())}
    return (_monitoring_registry(), enabled_shop_keys(settings), dict(scan_state),
            get_wave_interval_seconds(settings), runtime, _monitoring_active_sources())


@routes.get('/api/admin/service-overview')
@require_admin
async def service_overview_handler(request):
    import service_monitor
    data = await asyncio.to_thread(service_monitor.snapshot, *_service_monitor_arguments())
    return web.json_response(data)


@routes.post('/api/admin/service-overview/explain')
@require_admin
async def service_overview_explain_handler(request):
    import service_monitor
    if service_monitor_ai_limiter.retry_after('service-overview'):
        return web.json_response({'error': 'Подождите минуту перед повторным разбором.'}, status=429)
    data = await asyncio.to_thread(service_monitor.snapshot, *_service_monitor_arguments())
    diagnosis = await service_monitor.explain(data)
    return web.json_response({'snapshot': data, 'diagnosis': diagnosis})


telegram_admin_check_limiter = RateLimiter(max_calls=3, period=60)
telegram_admin_ai_limiter = RateLimiter(max_calls=6, period=60)


@routes.get('/api/admin/settings/telegram')
@require_admin
async def telegram_admin_handler(request):
    import telegram_admin
    return web.json_response(await asyncio.to_thread(telegram_admin.snapshot))


@routes.post('/api/admin/settings/telegram')
@require_admin
async def save_telegram_admin_handler(request):
    import telegram_admin, config
    try:
        await asyncio.to_thread(telegram_admin.save, await request.json())
        return web.json_response(await asyncio.to_thread(telegram_admin.snapshot))
    except config.TelegramSettingsConflict as error:
        return web.json_response({'error': str(error)}, status=409)
    except (ValueError, TypeError) as error:
        return web.json_response({'error': str(error)}, status=400)


@routes.post('/api/admin/settings/telegram/check')
@require_admin
async def check_telegram_admin_handler(request):
    import telegram_admin
    retry = telegram_admin_check_limiter.retry_after('telegram-admin')
    if retry:
        return web.json_response({'error': 'Подождите минуту перед повторной проверкой.'}, status=429)
    return web.json_response(await asyncio.to_thread(telegram_admin.check_connection))


@routes.post('/api/admin/settings/telegram/explain')
@require_admin
async def explain_telegram_admin_handler(request):
    import telegram_admin
    retry = telegram_admin_ai_limiter.retry_after('telegram-admin')
    if retry:
        return web.json_response({'error': 'Подождите минуту перед повторным разбором.'}, status=429)
    data = await asyncio.to_thread(telegram_admin.snapshot)
    return web.json_response(await telegram_admin.explain(data))


@routes.get('/api/admin/settings/scanning')
@require_admin
async def scan_settings_handler(request):
    import scan_settings
    result=await asyncio.to_thread(scan_settings.view)
    result['runtime']=scan_settings.runtime(scan_state)
    return web.json_response(result)


@routes.post('/api/admin/settings/scanning')
@require_admin
async def save_scan_settings_handler(request):
    import scan_settings,config
    try:
        body=await request.json()
        result=await asyncio.to_thread(scan_settings.save,body)
        result['runtime']=scan_settings.runtime(scan_state)
        return web.json_response(result)
    except config.ScanSettingsConflict as error:
        return web.json_response({'error':str(error)},status=409)
    except (ValueError,TypeError) as error:
        return web.json_response({'error':str(error)},status=400)


@routes.get('/api/admin/settings/local-ai')
@require_admin
async def local_connection_settings_handler(request):
    import local_ai_settings,local_ai
    result=await asyncio.to_thread(local_ai_settings.view)
    result['runtime']=await asyncio.to_thread(local_ai.status)
    return web.json_response(result)


@routes.post('/api/admin/settings/local-ai')
@require_admin
async def save_local_connection_handler(request):
    import local_ai_settings,config
    try:
        body=await request.json()
        return web.json_response(await asyncio.to_thread(local_ai_settings.save,body))
    except config.LocalSettingsConflict as error:
        return web.json_response({'error':str(error)},status=409)
    except (ValueError,TypeError):
        return web.json_response({'error':'Проверьте адрес, модель и действие с ключом. Изменения не сохранены.'},status=400)


@routes.post('/api/admin/settings/local-ai/check')
@require_admin
async def check_local_connection_handler(request):
    import local_ai_settings,ai_service,local_ai,config
    try:
        body=await request.json()
        base,model,key=await asyncio.to_thread(local_ai_settings.for_check,body)
    except config.LocalSettingsConflict as error:
        return web.json_response({'error':str(error)},status=409)
    except (ValueError,TypeError):
        return web.json_response({'error':'Для проверки укажите корректные адрес, модель и действие с ключом.'},status=400)
    check=local_ai_settings.public_check(await ai_service.check_local_model(base,model,key),key)
    return web.json_response({'check':check,'runtime':await asyncio.to_thread(local_ai.status)})


@routes.get("/api/admin/settings/ai")
@require_admin
async def admin_ai_settings_get_handler(request):
    """Безопасное чтение настроек провайдера и облачных моделей ИИ для новой админки (/admin#systemTool)."""
    import config
    def _load():
        s = config.load_settings()
        return {
            "ai_search_enabled": bool(s.get("ai_search_enabled", True)),
            "ai_provider": s.get("ai_provider", "auto"),
            "local_normalize_enabled": bool(s.get("local_normalize_enabled", False)),
            "gemini_model_mode": s.get("gemini_model_mode", "auto"),
            "gemini_model": s.get("gemini_model", "gemini-3.5-flash-lite"),
            "openai_model_mode": s.get("openai_model_mode", "auto"),
            "openai_model": s.get("openai_model", "gpt-4o-mini"),
            "openai_api_base": s.get("openai_api_base", ""),
            "gemini_key_set": bool((s.get("gemini_api_key") or "").strip()),
            "openai_key_set": bool((s.get("openai_api_key") or "").strip()),
        }
    return web.json_response(await asyncio.to_thread(_load))


@routes.post("/api/admin/settings/ai")
@require_admin
async def admin_ai_settings_post_handler(request):
    """Сохранение настроек провайдера и облачных моделей ИИ из новой админки (/admin#systemTool)."""
    import config
    try:
        body = await request.json()
        if not isinstance(body, dict):
            return web.json_response({"error": "Неверный формат запроса"}, status=400)
    except Exception:
        return web.json_response({"error": "Неверный JSON"}, status=400)

    def _save():
        cur = config.load_settings()
        provider = str(body.get("ai_provider", cur.get("ai_provider", "auto"))).strip()
        if provider not in ("auto", "local", "gemini", "openai"):
            raise ValueError("Неизвестный провайдер ИИ")
        updates = {
            "ai_search_enabled": bool(body.get("ai_search_enabled", cur.get("ai_search_enabled", True))),
            "ai_provider": provider,
            "local_normalize_enabled": bool(body.get("local_normalize_enabled", cur.get("local_normalize_enabled", False))),
            "gemini_model_mode": "manual" if body.get("gemini_model_mode") == "manual" else "auto",
            "openai_model_mode": "manual" if body.get("openai_model_mode") == "manual" else "auto",
            "gemini_model": str(body.get("gemini_model", cur.get("gemini_model", "gemini-3.5-flash-lite"))).strip()[:150],
            "openai_model": str(body.get("openai_model", cur.get("openai_model", "gpt-4o-mini"))).strip()[:150],
            "openai_api_base": str(body.get("openai_api_base", cur.get("openai_api_base", ""))).strip()[:300],
        }
        if body.get("clear_gemini_key"):
            updates["gemini_api_key"] = ""
        elif isinstance(body.get("gemini_api_key"), str) and body["gemini_api_key"].strip():
            updates["gemini_api_key"] = body["gemini_api_key"].strip()
        if body.get("clear_openai_key"):
            updates["openai_api_key"] = ""
        elif isinstance(body.get("openai_api_key"), str) and body["openai_api_key"].strip():
            updates["openai_api_key"] = body["openai_api_key"].strip()

        merged = {**cur, **updates}
        config.save_settings(merged)
        fresh = config.load_settings()
        return {
            "ok": True,
            "ai_search_enabled": bool(fresh.get("ai_search_enabled", True)),
            "ai_provider": fresh.get("ai_provider", "auto"),
            "local_normalize_enabled": bool(fresh.get("local_normalize_enabled", False)),
            "gemini_model_mode": fresh.get("gemini_model_mode", "auto"),
            "gemini_model": fresh.get("gemini_model", "gemini-3.5-flash-lite"),
            "openai_model_mode": fresh.get("openai_model_mode", "auto"),
            "openai_model": fresh.get("openai_model", "gpt-4o-mini"),
            "openai_api_base": fresh.get("openai_api_base", ""),
            "gemini_key_set": bool((fresh.get("gemini_api_key") or "").strip()),
            "openai_key_set": bool((fresh.get("openai_api_key") or "").strip()),
        }

    try:
        return web.json_response(await asyncio.to_thread(_save))
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)


@routes.get("/api/admin/ai/local/status")
@require_admin
async def admin_local_ai_status_handler(request):
    """Пауза локальной модели сейчас, свежесть проверки видеокарты и расписание (P17-A)."""
    import local_ai
    return web.json_response(await asyncio.to_thread(local_ai.status),
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/admin/ai/local/check")
@require_admin
async def admin_local_ai_check_handler(request):
    """Проверка подключения из админки: есть ли модель на сервере и отвечает ли она JSON.

    Адрес и модель берутся из формы (проверить до сохранения), ключ в маске — из сохранённых настроек.
    Наружу уходят только имена моделей и время ответа.
    """
    import ai_service
    import local_ai
    from urllib.parse import urlparse
    try:
        body = await request.json()
    except Exception:
        body = {}
    cfg = get_ai_config()
    base = str(body.get("api_base") or cfg.get("local_api_base") or "").strip()
    model = str(body.get("model") or cfg.get("local_model") or "").strip()
    key = str(body.get("api_key") or "").strip()
    if not key or "***" in key or "..." in key:
        key = cfg.get("local_api_key") or ""
    parsed = urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        return web.json_response({"status": "error", "message": "Адрес: http(s)://хост:порт/v1"}, status=400)
    if not model:
        return web.json_response({"status": "error", "message": "Укажите модель"}, status=400)
    check = await ai_service.check_local_model(base, model, key)
    return web.json_response({"status": "ok", "check": check, "local": await asyncio.to_thread(local_ai.status)},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/ai/prices")
@require_admin
async def admin_ai_prices_handler(request):
    """Подсказка цен с публичного прайса провайдера. Ничего не сохраняет — решает владелец."""
    import ai_prices
    models = [m.strip() for m in (request.query.get("models") or "").split(",") if m.strip()][:10]
    if not models:
        return web.json_response({"status": "error", "message": "Не указано, для каких моделей"},
                                 status=400)
    data = await ai_prices.suggest(models)
    return web.json_response({"status": "ok", **data},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/admin/monitoring/matching/ai")
@require_admin
async def monitoring_matching_ai_handler(request):
    """Режим AI-части сопоставления (P09): off → shadow → on. Включение — решение владельца."""
    import catalog_ai
    import config
    import monitoring
    try:
        data = await request.json()
    except Exception:
        data = {}
    mode = str(data.get("mode") or "").strip()
    if mode not in catalog_ai.MODES:
        return web.json_response({"status": "error",
                                  "message": f"Режим: {', '.join(catalog_ai.MODES)}"}, status=400)
    try:
        await asyncio.to_thread(config.save_settings, {"ai_matching_mode": mode})
    except ValueError as e:
        return web.json_response({"status": "error", "message": str(e)}, status=400)
    view = await asyncio.to_thread(monitoring._matching_ai_view)
    return web.json_response({"status": "ok", "ai": view},
                             dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/ai-usage")
@require_admin
async def monitoring_ai_usage_handler(request):
    """Расходы AI по задачам и моделям (P08): вызовы, токены, деньги, кэш и запасные провайдеры."""
    import monitoring
    try:
        days = max(1, min(90, int(request.query.get("days") or monitoring.AI_USAGE_DAYS)))
    except ValueError:
        days = monitoring.AI_USAGE_DAYS
    data = await asyncio.to_thread(monitoring.ai_spending, days)
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.get("/api/admin/monitoring/search")
@require_admin
async def monitoring_search_handler(request):
    """Отчёт по поиску (P06): точные дневные агрегаты, доля успеха, частые и проблемные запросы."""
    import monitoring
    q = request.query
    try:
        days = max(1, min(90, int(q.get("days") or monitoring.SEARCH_ANALYTICS_DAYS)))
    except ValueError:
        days = monitoring.SEARCH_ANALYTICS_DAYS
    data = await asyncio.to_thread(monitoring.search_analytics, days, q.get("city") or None)
    return web.json_response(data, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@routes.post("/api/scan/shopkz-yml")
@require_admin
async def sync_shopkz_yml_handler(request):
    """Сверхбыстрая выгрузка всего каталога shop.kz через официальный YML фид."""
    if scan_state["is_running"]:
        return web.json_response({"status": "already_running", "message": "Сканирование уже выполняется"})
    spawn_scan(["shopkz"])
    return web.json_response({"status": "started", "message": "Обход Белого Ветра запущен"})

@routes.get("/api/logs")
@require_admin
async def logs_handler(request):
    """Возвращает системные логи в реальном времени с поддержкой since_id для инкрементальной передачи."""
    try:
        since_id = int(request.query.get("since", 0))
    except (ValueError, TypeError):
        since_id = 0

    try:
        limit = int(request.query.get("limit", 250))
    except (ValueError, TypeError):
        limit = 250

    level = request.query.get("level", None)
    query = request.query.get("q", None)

    logs = log_buffer.get_logs(since_id=since_id, limit=limit, level=level, query=query)
    return web.json_response({
        "logs": logs,
        "latest_id": log_buffer._counter,
        "total_buffer": len(log_buffer._buffer)
    })

@routes.post("/api/logs/clear")
@require_admin
async def logs_clear_handler(request):
    """Очищает кольцевой буфер логов."""
    log_buffer.clear()
    return web.json_response({"status": "ok", "message": "Буфер логов очищен"})

@routes.get("/api/logs/export")
@require_admin
async def logs_export_handler(request):
    """Экспортирует логи в текстовый файл .txt для скачивания."""
    text = log_buffer.export_text()
    return web.Response(
        text=text,
        content_type="text/plain",
        charset="utf-8",
        headers={"Content-Disposition": 'attachment; filename="kz_price_hunter_logs.txt"'}
    )

def apply_adaptive_order(target_shops):
    """Порядок обхода волны с учётом шага включения адаптивного планировщика (P11).

    Возвращает (список магазинов, пояснение). При выключенном шаге и при любой ошибке возвращается
    исходный список: новый порядок — необязательная надстройка, он не имеет права ломать обходы.
    """
    try:
        import scheduler_rollout as rollout
        stage = rollout.stage_of()
        if stage == rollout.OFF:
            return list(target_shops), ""
        from database import scheduler_candidates
        candidates = scheduler_candidates(days=7)
        result = rollout.select_targets(stage, list(target_shops), candidates)
        return result["targets"], result["explanation"] if result["changed"] else ""
    except Exception as e:
        print(f"[AutoScan] Адаптивный порядок не применён: {type(e).__name__}")
        return list(target_shops), ""


def _catchup_sources(enabled_keys, settings, wave_interval_sec):
    """План добора по источникам (catchup_plan) для включённых магазинов и категорий."""
    from catchup_plan import plan_catchup
    from database import get_source_last_scans, get_shop_scans
    enabled = set(get_wave_plan(enabled_categories=settings.get("enabled_categories"),
                                wave_mode="all")["active_categories"])
    hot = set(get_wave_plan(enabled_categories=settings.get("enabled_categories"),
                            hot_categories=settings.get("hot_categories", DEFAULT_HOT_CATEGORIES),
                            wave_size=settings.get("wave_size", 2))["hot_categories"])
    scans = get_shop_scans()
    blocked = [k for k in enabled_keys if (scans.get(k) or {}).get("next_retry_at")
               and scans[k]["next_retry_at"] > time.time()]
    return plan_catchup({k: SHOP_REGISTRY[k][1] for k in enabled_keys}, enabled, hot,
                        get_source_last_scans(list(enabled_keys)), time.time(),
                        wave_interval_sec, CYCLE_BUDGET_HOURS * 3600, blocked)


async def auto_scan_background_worker(app):
    """Фоновый монитор: строгое поочередное волновое сканирование за 24 часа + контроль свежести магазинов."""
    settings = load_settings()
    init_plan = get_wave_plan(
        enabled_categories=settings.get("enabled_categories"),
        hot_categories=settings.get("hot_categories", DEFAULT_HOT_CATEGORIES),
        wave_size=settings.get("wave_size", 2),
        wave_mode="rolling"
    )
    init_wave_interval = get_wave_interval_seconds(settings, init_plan["total_waves"])
    print(f"[AutoScan] 🤖 Автономный фоновый монитор запущен (интервал волны: {init_wave_interval // 60} мин, лимит полного круга: 24ч)...")
    import environment
    while True:
        try:
            # Пульс работника (P14): «сайт отвечает» ещё не значит, что обходы идут
            await asyncio.to_thread(environment.heartbeat, environment.SCHEDULER, "цикл планировщика")
            await asyncio.sleep(20)
            if scan_state.get("is_running"):
                continue

            settings = load_settings()
            wave_mode = settings.get("wave_mode", "rolling")
            enabled_keys = enabled_shop_keys(settings)
            if not enabled_keys:
                continue

            if wave_mode == "rolling":
                plan = get_wave_plan(
                    enabled_categories=settings.get("enabled_categories"),
                    hot_categories=settings.get("hot_categories", DEFAULT_HOT_CATEGORIES),
                    wave_size=settings.get("wave_size", 2),
                    wave_mode="rolling"
                )
                total_waves = max(1, plan.get("total_waves", 1))
                wave_interval_sec = get_wave_interval_seconds(settings, total_waves)

                last_run_raw = await run_db(get_metadata, "wave_last_run_at")
                now = time.time()
                try:
                    last_run_time = float(last_run_raw) if last_run_raw else None
                except (ValueError, TypeError):
                    last_run_time = None

                is_wave_due = (last_run_time is None) or ((now - last_run_time) >= wave_interval_sec)

                if is_wave_due:
                    reason = f"время очередной волны (шаг: {wave_interval_sec // 60}м, круговой лимит: 24ч)"
                    # Контролируемое включение адаптивного порядка (P11): по умолчанию выключено, а
                    # включённый порядок может только переставить и сократить эту же волну
                    target_shops, adaptive_note = apply_adaptive_order(enabled_keys)
                    if adaptive_note:
                        reason += f"; {adaptive_note}"
                    print(f"[AutoScan] 🌊 Запуск волны: {reason}")
                    spawn_scan(target_shops, scan_type="auto")
                else:
                    # Добор (6.42.7): отставшие или упавшие источники, без сдвига ротации и таймера волны
                    catchup = await run_db(_catchup_sources, enabled_keys, settings, wave_interval_sec)
                    if catchup:
                        total = sum(len(v) for v in catchup.values())
                        names = ", ".join(SHOP_REGISTRY[k][2] for k in list(catchup)[:4]) + ("..." if len(catchup) > 4 else "")
                        print(f"[AutoScan] 🧩 Добор отставших источников: {total} у {len(catchup)} магазинов ({names})")
                        spawn_scan(list(catchup), scan_type="auto", catchup_sources=catchup)
            else:
                max_age_seconds = get_scan_interval_seconds(settings)
                stale = await run_db(get_stale_shops, enabled_keys, max_age_seconds)
                if stale:
                    names = ", ".join(SHOP_REGISTRY[k][2] for k in stale[:4]) + ("..." if len(stale) > 4 else "")
                    print(f"[AutoScan] ⏰ Требуют обновления {len(stale)} магазинов (порог {max_age_seconds // 60} мин): {names}")
                    spawn_scan(stale, scan_type="auto")
        except asyncio.CancelledError:
            print("[AutoScan] Фоновый монитор остановлен.")
            break
        except Exception as e:
            print(f"[AutoScan] Ошибка в фоновом мониторе: {e}")
            from telemetry import telemetry, COMPONENT_SCHEDULER
            telemetry.record_system_error(COMPONENT_SCHEDULER, "auto_scan_worker", e)
            await asyncio.sleep(15)

WATCH_REFRESH_STARTUP_PAGE = 500


async def _run_db_shielded(func, *args):
    """Выполняет синхронную операцию БД в пуле и при отмене дожидается её завершения (S01).

    Задача создаётся один раз и ожидается через asyncio.wait, которое при отмене ожидающего
    саму задачу не трогает. Отмена (в том числе повторная) запоминается и поднимается только
    после завершения операции: отменённый вызывающий не завершится, пока страница ещё пишет
    в базу. Страница короткая и ограничена по размеру. Ошибка самой операции после отмены
    логируется; наружу уходит отмена.
    """
    task = asyncio.ensure_future(run_db(func, *args))
    cancelled = False
    while not task.done():
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        if not task.cancelled() and task.exception() is not None:
            print(f"[DB] Операция {getattr(func, '__name__', func)} завершилась ошибкой во время остановки: "
                  f"{type(task.exception()).__name__}")
        raise asyncio.CancelledError()
    return task.result()


async def startup_watch_refresh_worker(app=None) -> int:
    """Фоновый разбор заданий watch_refresh после открытия HTTP-порта (P-6.4.12 / Задача 1).

    Выполняется страницами через run_db, чтобы тысячи накопленных заданий не держали порт
    закрытым на старте. При сбое невыполненные задания остаются в watch_refresh и повторяются
    суточным обслуживанием или следующим стартом (G03).
    """
    import database as db
    done = 0
    try:
        total = await _run_db_shielded(db.watch_refresh_count)
        if not total:
            return 0
        page_size = WATCH_REFRESH_STARTUP_PAGE
        if total > page_size:
            print(f"[DB] G03: фоновое обновление памяти наблюдений запущено ({total} заданий, страницами по {page_size})")
        while True:
            before = await _run_db_shielded(db.watch_refresh_count)
            if not before:
                break
            processed = await _run_db_shielded(db.drain_watch_refresh, page_size, 1)
            if not processed:
                break
            done += processed
            if total > page_size:
                print(f"[DB] G03: фоновое обновление памяти наблюдений — {done}/{total}")
            after = await _run_db_shielded(db.watch_refresh_count)
            if after >= before and done >= total:
                break
            await asyncio.sleep(0)
        if done:
            print(f"[DB] G03: память наблюдений обновлена по {done} снятым товарам")
        return done
    except asyncio.CancelledError:
        if done:
            print(f"[DB] G03: фоновое обновление памяти наблюдений прервано на {done} товарах (остаток в очереди)")
        raise
    except Exception as e:  # noqa: BLE001 — задания остаются в watch_refresh и будут повторены
        print(f"[DB] G03: память наблюдений не обновлена, повтор при следующем старте: {type(e).__name__}")
        return done


async def freshness_reaper_background_worker(app):
    """
    Периодический фоновый списатель (Reaper) устаревших офферов (S2-E25, KZ Price Hunter 2.0).
    Списывает просроченные предложения (TTL / TTL источника) раз в час пачками по 5000 без монопольных блокировок.
    """
    try:
        await asyncio.sleep(60.0)  # Даем серверу запуститься и завершить первичный прогрев
    except asyncio.CancelledError:
        return

    while True:
        try:
            def _reap_in_thread():
                from database import get_connection
                from domain.freshness_v2 import reap_expired_offers_full_pass
                conn = get_connection()
                try:
                    return reap_expired_offers_full_pass(conn, batch_size=5000)
                finally:
                    conn.close()

            res = await asyncio.to_thread(_reap_in_thread)
            # Прежде задача читала несуществующие reaped_count/candidates_examined: всегда 0,
            # проход обрывался на первой пачке и журнал молчал.
            if res.get("total_reaped", 0) > 0 or not res.get("complete", True):
                print(
                    f"[Freshness Reaper] Фоново списано {res.get('total_reaped', 0)} устаревших предложений "
                    f"(кандидатов {res.get('scanned_candidates', 0)}, пачек {res.get('batches', 0)}, "
                    f"каталог {res.get('legacy_products_deactivated', 0)}, пропущено обновлённых "
                    f"{res.get('skipped_refreshed', 0)}{'' if res.get('complete', True) else ', проход не завершён'})"
                )
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[Freshness Reaper] Ошибка периодического списания: {e}")

        try:
            await asyncio.sleep(3600.0)  # Повтор через 1 час
        except asyncio.CancelledError:
            break


async def channel_sync_background_worker(app):
    """Фоновый воркер: периодическое обновление цен витрин маркетплейсов по расписанию."""
    from domain.channel_scheduler import run_channel_sync_batch, DEFAULT_SYNC_INTERVAL_HOURS
    from database import get_connection

    print("[ChannelSync] 🏬 Автономный планировщик витрин маркетплейсов запущен...")
    try:
        await asyncio.sleep(30.0)
    except asyncio.CancelledError:
        return

    while True:
        try:
            settings = load_settings()
            enabled = settings.get("channel_auto_sync_enabled", True)
            interval_hours = settings.get("channel_sync_interval_hours", DEFAULT_SYNC_INTERVAL_HOURS)

            if enabled and not scan_state.get("is_running"):
                await run_channel_sync_batch(
                    conn_getter=get_connection,
                    default_interval_hours=interval_hours,
                    max_channels=3,
                    max_pages=5,
                    delay_between_channels=3.0,
                )
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[ChannelSync] Ошибка в планировщике витрин: {e}")
            from telemetry import telemetry, COMPONENT_SCHEDULER
            try:
                telemetry.record_system_error(COMPONENT_SCHEDULER, "channel_sync_worker", e)
            except Exception:
                pass

        try:
            await asyncio.sleep(120.0)
        except asyncio.CancelledError:
            break


async def browse_cache_warmer_worker(app):
    """Фоновый прогрев кэша популярных вкладок каталога, чтобы переходы открывались мгновенно."""
    import local_search
    try:
        await asyncio.sleep(5)
    except asyncio.CancelledError:
        return

    warm_presets = [
        {},
        {"condition": "OPEN_BOX"},
        {"condition": "USED"},
        {"installment": True},
        {"category": "electronics"},
        {"category": "appliances"},
        {"category": "clothing"},
        {"category": "home"},
        {"category": "food"},
        {"category": "kids"},
        {"category": "beauty"},
        {"category": "sport"},
        {"category": "auto"},
        {"category": "pets"},
        {"category": "jewelry"},
    ]
    warm_cities = ["Астана", "Алматы", None]

    while True:
        try:
            cache = app.get("search_browse_cache")
            if cache is not None:
                warmed = 0
                use_local = local_search.enabled()
                for city in warm_cities:
                    for preset in warm_presets:
                        args = dict(
                            query="",
                            city=city,
                            condition=preset.get("condition"),
                            channel_type=None,
                            seller_type=None,
                            seller_id=None,
                            installment=preset.get("installment"),
                            gift=None,
                            in_stock=None,
                            delivery=None,
                            min_price=None,
                            max_price=None,
                            sort_by="relevance",
                            limit=20,
                            page=1,
                            offset=None,
                            category=preset.get("category"),
                            brand=None,
                            model=None,
                            kind=None,
                            attributes={},
                        )
                        sig = json.dumps(
                            [
                                "", city, args["condition"], None, None, None,
                                args["category"], None, None, None, None, args["installment"], None, None,
                                None, None, "relevance", 20, 1, None, {},
                            ],
                            ensure_ascii=False, sort_keys=True,
                        )
                        try:
                            if use_local:
                                data = await asyncio.to_thread(
                                    local_search.search_sync, args, {"corrected_query": None}, {}
                                )
                            else:
                                resp = await asyncio.to_thread(_run_search_v2_sync, **args)
                                data = resp.to_dict()
                                data["search_phase"] = "final"
                                data["ai_pending"] = False
                                data["recovery_actions"] = list(getattr(resp, "recovery_actions", []) or [])
                            if isinstance(data, dict) and data.get("outcome") != "ERROR":
                                cache[sig] = data
                                warmed += 1
                        except asyncio.CancelledError:
                            raise
                        except Exception:
                            pass
                        await asyncio.sleep(0.25)
                if warmed:
                    print(f"[BrowseCache] ⚡ Прогрето вкладок каталога в фоне: {warmed}")
            deals_cache = app.get("deals_cache")
            if isinstance(deals_cache, BoundedTTLCache):
                from database import get_store_deals
                for d_city in (None, "Астана", "Алматы"):
                    for d_lim in (50, 60):
                        dk = (None, d_city, None, None, "all", "discount_desc", d_lim, 0, (), None)
                        try:
                            d_data = await asyncio.to_thread(
                                get_store_deals, city=d_city, deal_type="all", sort_by="discount_desc", limit=d_lim, offset=0
                            )
                            if isinstance(d_data, dict):
                                deals_cache[dk] = d_data
                        except asyncio.CancelledError:
                            raise
                        except Exception:
                            pass
                        await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            print(f"[BrowseCache] ⚠️ Ошибка фонового прогрева: {exc}")
        try:
            await asyncio.sleep(SEARCH_BROWSE_WARM_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            return


async def background_tasks(app):
    from queue_service import product_queue
    await product_queue.initialize()

    from telegram_bot import run_telegram_bot_task
    startup_refresh_task = asyncio.create_task(startup_watch_refresh_worker(app))
    app["startup_watch_refresh_task"] = startup_refresh_task
    tasks = [
        asyncio.create_task(single_db_writer_worker(app)),
        startup_refresh_task,
        asyncio.create_task(auto_scan_background_worker(app)),
        asyncio.create_task(channel_sync_background_worker(app)),
        asyncio.create_task(ai_normalize_background_worker(app)),
        asyncio.create_task(disputed_pairs_background_worker(app)),
        asyncio.create_task(category_ai_sort_background_worker(app)),
        asyncio.create_task(product_evidence_background_worker()),
        asyncio.create_task(catalog_enrichment_background_worker(app)),
        asyncio.create_task(mpn_merge_background_worker(app)),
        asyncio.create_task(used_ai_background_worker(app)),
        asyncio.create_task(family_refresh_background_worker(app)),
        asyncio.create_task(freshness_reaper_background_worker(app)),
        asyncio.create_task(notification_worker()),
        asyncio.create_task(browse_cache_warmer_worker(app)),
        asyncio.create_task(run_telegram_bot_task()),
    ]
    import local_search
    if local_search.enabled():
        tasks.append(asyncio.create_task(local_search.worker(app)))
    from telemetry import telemetry
    telemetry.start()
    yield
    for task in tasks + list(_scan_tasks):
        task.cancel()
    await asyncio.gather(*tasks, *list(_scan_tasks), return_exceptions=True)
    await asyncio.to_thread(telemetry.stop)

@web.middleware
async def not_found_html_middleware(request, handler):
    """Отдаёт кастомную HTML-страницу 404 (с кодом 404) для неизвестных браузерных путей."""
    try:
        return await handler(request)
    except web.HTTPNotFound:
        if request.path.startswith("/api/"):
            raise
        return web.Response(
            text=_NOT_FOUND_HTML,
            status=404,
            content_type="text/html",
            charset="utf-8",
            headers={"Cache-Control": "no-store"},
        )


@web.middleware
async def gzip_middleware(request, handler):
    """Gzip для крупных ответов, если клиент его принимает.

    Сжимаем только обычные Response (не потоковые), без уже выставленного Content-Encoding,
    при Accept-Encoding: gzip. Vary обязателен, чтобы прокси не отдали gzip клиенту без gzip.
    """
    response = await handler(request)
    if not isinstance(response, web.Response) or response.body is None:
        return response
    if response.headers.get("Content-Encoding"):
        return response
    if response.status < 200 or response.status in (204, 304):
        return response
    body = response.body
    if len(body) < GZIP_MIN_BYTES:
        return response
    accepted = request.headers.get("Accept-Encoding", "").lower()
    if "gzip" not in accepted:
        return response
    compressed = gzip.compress(body)
    if len(compressed) >= len(body):
        return response
    response.body = compressed
    response.headers["Content-Encoding"] = "gzip"
    response.headers["Content-Length"] = str(len(compressed))
    response.headers["Vary"] = "Accept-Encoding"
    return response


# Кэш сводных счётчиков: ключ (пользователь/гость, город). Значения живут недолго и
# сбрасываются после обхода, смены порогов и разбора алертов — счётчики не должны
# застывать на время жизни кэша. Прогресс обхода (scan_state) не кэшируется.
STATS_CACHE_TTL_SECONDS = 30
SEARCH_BROWSE_CACHE_TTL_SECONDS = 300
SEARCH_BROWSE_WARM_INTERVAL_SECONDS = 180
# BoundedTTLCache наследует MutableMapping (не hashable), поэтому храним слабые ссылки
# списком: приложение может быть создано и закрыто много раз (тесты), кэш не утекает.
_stats_caches = []


def _register_stats_cache(cache) -> None:
    _stats_caches.append(weakref.ref(cache))


def _invalidate_stats_caches() -> None:
    """Сбрасывает закэшированные счётчики во всех приложениях процесса."""
    alive = []
    for ref in list(_stats_caches):
        cache = ref()
        if cache is not None:
            cache.clear()
            alive.append(ref)
    _stats_caches[:] = alive


def _current_request_id() -> str:
    from telemetry import current_request_id
    return current_request_id.get() or ""


def _request_correlation_ids(request) -> dict:
    """Сквозные ID запроса (S2-E24, V07): свой request_id у каждого запроса и продавец, если
    запрос о нём (витрина продавца, фильтр seller_id). Значения из адреса — только метки
    телеметрии: длина ограничена, на доступ они не влияют."""
    ids = {"request_id": uuid.uuid4().hex[:16]}
    seller = request.match_info.get("id_or_slug") or request.query.get("seller_id")
    if seller:
        ids["seller_id"] = str(seller).strip()[:100] or None
    return ids


@web.middleware
async def telemetry_middleware(request, handler):
    """Необработанные исключения обработчиков → system_error (маршрут-шаблон, без параметров и тела; P01).

    Здесь же каждому запросу выдаётся request_id: он попадает во все события запроса, включая
    задачи и пулы потоков, и в заголовок ответа X-Request-ID. Контекст сбрасывается по выходе —
    keep-alive соединение обслуживает запросы в одной задаче, и без сброса ID утекал бы в следующий.
    """
    from telemetry import correlation_context
    ids = _request_correlation_ids(request)
    with correlation_context(**ids):
        response = await _telemetry_guarded(request, handler)
    try:
        response.headers["X-Request-ID"] = ids["request_id"]
    except Exception:
        pass
    return response


async def _telemetry_guarded(request, handler):
    try:
        return await handler(request)
    except web.HTTPException as exc:
        exc.headers.setdefault("X-Request-ID", _current_request_id())
        raise
    except asyncio.CancelledError:
        raise
    except Exception as e:
        from telemetry import telemetry, COMPONENT_SYSTEM
        route = getattr(getattr(request.match_info, "route", None), "resource", None)
        telemetry.record_system_error(COMPONENT_SYSTEM, "http_handler", e,
                                      data={"method": request.method,
                                            "route": getattr(route, "canonical", None) or "unmatched"})
        raise


def _extract_request_hostname(request: web.Request) -> str:
    """Возвращает нормализованный hostname запроса (X-Forwarded-Host только от доверенного прокси)."""
    from urllib.parse import urlparse
    import auth as auth_mod

    raw_host = ""
    if auth_mod.trusted_proxy(request.remote or ""):
        xfh = (request.headers.get("X-Forwarded-Host") or "").split(",", 1)[0].strip()
        if xfh:
            raw_host = xfh
    if not raw_host:
        raw_host = (request.host or "").strip()
    if not raw_host:
        return ""
    try:
        return (urlparse(f"http://{raw_host}").hostname or "").strip().lower()
    except ValueError:
        return ""


def _build_canonical_redirect_url(request: web.Request, target_origin: str) -> str:
    """Строит безопасный канонический URL на target_origin с сохранением пути и query."""
    raw_path = (request.raw_path or "/").replace("\r", "").replace("\n", "")
    path_part, sep, query_part = raw_path.partition("?")
    clean_path = "/" + path_part.lstrip("/\\")
    return f"{target_origin}{clean_path}{sep}{query_part}"


@web.middleware
async def canonical_host_redirect_middleware(request: web.Request, handler):
    """301-редирект со старых хостов (CANONICAL_REDIRECT_HOSTS) на канонический PUBLIC_ORIGIN."""
    import config as cfg_mod
    import auth as auth_mod
    from urllib.parse import urlparse

    redirect_hosts = getattr(cfg_mod, "CANONICAL_REDIRECT_HOSTS", ()) or ()
    if request.method not in ("GET", "HEAD"):
        return await handler(request)

    target_origin = auth_mod.normalized_origin(getattr(cfg_mod, "PUBLIC_ORIGIN", "") or "")
    if not target_origin:
        return await handler(request)

    parsed_target = urlparse(target_origin)
    target_host = (parsed_target.hostname or "").strip().lower()
    target_scheme = (parsed_target.scheme or "").strip().lower()
    req_host = _extract_request_hostname(request)
    if not req_host or not target_host:
        return await handler(request)

    if req_host == target_host:
        fwd_proto = (request.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        if target_scheme == "https" and fwd_proto == "http":
            location = _build_canonical_redirect_url(request, target_origin)
            raise web.HTTPMovedPermanently(location=location, headers={"Vary": "X-Forwarded-Proto"})
        return await handler(request)

    if req_host in redirect_hosts:
        location = _build_canonical_redirect_url(request, target_origin)
        raise web.HTTPMovedPermanently(location=location, headers={"Vary": "Host"})

    return await handler(request)


async def _init_thread_pool(app):
    from concurrent.futures import ThreadPoolExecutor
    from config import worker_thread_count
    loop = asyncio.get_running_loop()
    workers = worker_thread_count()
    print(f"[System] Пул рабочих потоков: {workers} (ядер: {os.cpu_count() or '?'})")
    loop.set_default_executor(ThreadPoolExecutor(max_workers=workers, thread_name_prefix="kzph-worker"))

def create_app():
    # Старт процесса отмечается здесь, а не при импорте diagnostics: модуль грузится лениво,
    # при первом обращении к /api/diag, и иначе снимок показывал бы uptime ≈ 0 (B12).
    import diagnostics
    diagnostics.mark_process_start()
    init_db()
    app = web.Application(
        middlewares=[telemetry_middleware, canonical_host_redirect_middleware, auth_middleware, gzip_middleware, not_found_html_middleware],
        client_max_size=16 * 1024 * 1024,
    )
    app.on_startup.append(_init_thread_pool)
    app["stats_cache"] = BoundedTTLCache(maxsize=128, ttl=STATS_CACHE_TTL_SECONDS)
    _register_stats_cache(app["stats_cache"])
    app["search_browse_cache"] = BoundedTTLCache(maxsize=512, ttl=SEARCH_BROWSE_CACHE_TTL_SECONDS)
    _register_stats_cache(app["search_browse_cache"])
    app["catalog_context_cache"] = BoundedTTLCache(maxsize=4, ttl=60)
    _register_stats_cache(app["catalog_context_cache"])
    app["deals_cache"] = BoundedTTLCache(maxsize=128, ttl=120)
    _register_stats_cache(app["deals_cache"])
    if ALLOW_DEV_LOGIN:
        print("[Auth] 🧑‍💻 Вход разработчика включен (локальный запуск): кнопка «Вход разработчика» в шапке, права администратора")
    elif not ADMIN_TELEGRAM_IDS:
        print("[Auth] ⚠️ ADMIN_TELEGRAM_IDS не задан — администраторов нет, общие настройки и логи недоступны")
    if not get_bot_token():
        print("[Auth] ⚠️ TELEGRAM_BOT_TOKEN не задан — вход через Telegram и уведомления отключены")
    app.cleanup_ctx.append(background_tasks)
    app.add_routes(routes)
    # Статические модули витрины (P04 U08): без листинга каталогов
    app.router.add_static("/static/", BASE_DIR / "web" / "static", show_index=False)
    return app
