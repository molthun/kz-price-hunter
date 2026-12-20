"""Доменная логика Кабинета магазина (/partner): заявки на владение, opt-out, импорт прайсов и управление предложениями."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import secrets
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from curl_cffi import requests as cffi_requests

from domain.models import Condition, utc_now_iso
from scrapers.base import price_value

PARTNER_DDL = """
CREATE TABLE IF NOT EXISTS seller_owner_claims (
    id TEXT PRIMARY KEY,
    seller_id TEXT NOT NULL REFERENCES sellers(id),
    user_id TEXT NOT NULL,
    user_label TEXT DEFAULT '',
    claim_type TEXT NOT NULL DEFAULT 'manage',
    status TEXT NOT NULL DEFAULT 'pending',
    verify_code TEXT DEFAULT '',
    contact TEXT DEFAULT '',
    comment TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_seller_owner_claims_user ON seller_owner_claims(user_id, status);
CREATE INDEX IF NOT EXISTS idx_seller_owner_claims_seller ON seller_owner_claims(seller_id, status);
"""


def ensure_partner_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(PARTNER_DDL)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(seller_owner_claims)").fetchall()}
    if "verify_code" not in cols:
        conn.execute("ALTER TABLE seller_owner_claims ADD COLUMN verify_code TEXT DEFAULT ''")


def generate_verify_code() -> str:
    return "KZPH-" + secrets.token_hex(3).upper()


def is_seller_owner(conn: sqlite3.Connection, seller_id: str, user_id: str, is_admin: bool = False) -> bool:
    if is_admin:
        return True
    if not seller_id or not user_id:
        return False
    ensure_partner_schema(conn)
    row = conn.execute(
        "SELECT 1 FROM seller_owner_claims WHERE seller_id = ? AND user_id = ? AND claim_type = 'manage' AND status = 'approved' LIMIT 1",
        (seller_id, str(user_id)),
    ).fetchone()
    return row is not None


def submit_owner_claim(
    conn: sqlite3.Connection,
    *,
    seller_id: str,
    user_id: str,
    user_label: str = "",
    claim_type: str = "manage",
    contact: str = "",
    comment: str = "",
) -> Dict[str, Any]:
    """Создаёт заявку на управление магазином ('manage') или запрос на удаление из каталога ('opt_out')."""
    ensure_partner_schema(conn)
    ctype = "opt_out" if str(claim_type).strip().lower() == "opt_out" else "manage"
    seller = conn.execute("SELECT id, name, slug FROM sellers WHERE id = ?", (seller_id,)).fetchone()
    if not seller:
        raise ValueError("Магазин не найден")

    now = utc_now_iso()
    cid = "claim_" + hashlib.sha256(f"{seller_id}:{user_id}:{ctype}:{now}".encode("utf-8")).hexdigest()[:16]
    vcode = generate_verify_code()
    conn.execute(
        """
        INSERT INTO seller_owner_claims (id, seller_id, user_id, user_label, claim_type, status, verify_code, contact, comment, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)
        """,
        (cid, seller_id, str(user_id), (user_label or "")[:120], ctype, vcode, (contact or "")[:200], (comment or "")[:500], now, now),
    )
    return {
        "id": cid,
        "seller_id": seller_id,
        "seller_name": seller[1],
        "claim_type": ctype,
        "status": "pending",
        "verify_code": vcode,
        "created_at": now,
    }


def list_owner_claims(conn: sqlite3.Connection, status: Optional[str] = None) -> List[Dict[str, Any]]:
    ensure_partner_schema(conn)
    sql = """
        SELECT c.id, c.seller_id, s.name AS seller_name, s.slug AS seller_slug,
               c.user_id, c.user_label, c.claim_type, c.status, COALESCE(c.verify_code, ''),
               c.contact, c.comment, c.created_at, c.updated_at
        FROM seller_owner_claims c
        JOIN sellers s ON s.id = c.seller_id
    """
    params: List[Any] = []
    if status:
        sql += " WHERE c.status = ?"
        params.append(status)
    sql += " ORDER BY c.created_at DESC LIMIT 100"
    rows = conn.execute(sql, params).fetchall()
    return [
        {
            "id": r[0], "seller_id": r[1], "seller_name": r[2], "seller_slug": r[3],
            "user_id": r[4], "user_label": r[5], "claim_type": r[6], "status": r[7],
            "verify_code": r[8], "contact": r[9], "comment": r[10], "created_at": r[11], "updated_at": r[12],
        }
        for r in rows
    ]


def verify_claim_automatically(conn: sqlite3.Connection, claim_id: str, user_id: str) -> Dict[str, Any]:
    """Автоматически проверяет проверочный код KZPH-XXXXXX на сайте магазина или в его публичном Telegram-канале."""
    ensure_partner_schema(conn)
    row = conn.execute(
        """
        SELECT c.id, c.seller_id, c.user_id, c.status, COALESCE(c.verify_code, ''), s.domain
        FROM seller_owner_claims c
        JOIN sellers s ON s.id = c.seller_id
        WHERE c.id = ?
        """,
        (claim_id,),
    ).fetchone()
    if not row:
        raise ValueError("Заявка не найдена")
    if str(row[2]) != str(user_id):
        raise PermissionError("Чужая заявка")
    if row[3] == "approved":
        return {"verified": True, "via": "already_approved", "status": "approved"}
    vcode = str(row[4] or "").strip()
    if not vcode:
        raise ValueError("У заявки отсутствует проверочный код")

    urls_to_check: List[Tuple[str, str]] = []
    domain = (row[5] or "").strip().lower()
    if domain and "." in domain and not domain.startswith(("localhost", "127.", "10.", "192.168.")):
        urls_to_check.append(("website_txt", f"https://{domain}/kzph-verify.txt"))
        urls_to_check.append(("website_meta", f"https://{domain}/"))

    ch_rows = conn.execute(
        "SELECT channel_type, base_url FROM channels WHERE seller_id = ? AND base_url IS NOT NULL AND base_url != ''",
        (row[1],),
    ).fetchall()
    for ctype, burl in ch_rows:
        u = str(burl or "").strip()
        if ctype == "telegram" or "t.me/" in u:
            handle = u.rstrip("/").split("/")[-1].lstrip("@")
            if handle and re.match(r"^[A-Za-z0-9_]{3,64}$", handle):
                urls_to_check.append(("telegram_bio", f"https://t.me/s/{handle}"))

    for via, url in urls_to_check:
        try:
            r = cffi_requests.get(url, impersonate="chrome124", timeout=8)
            if r.status_code == 200 and vcode in (r.text or ""):
                res = resolve_owner_claim(conn, claim_id, "approved")
                return {"verified": True, "via": via, "status": res["status"]}
        except Exception:
            continue

    return {
        "verified": False,
        "status": row[3],
        "checked": len(urls_to_check),
        "hint": "Код не найден на сайте/в Telegram-канале. Если вы разместили код в био Instagram — дождитесь подтверждения администратора.",
    }


_GSHEET_ID_RE = re.compile(r"https?://docs\.google\.com/spreadsheets/d/([a-zA-Z0-9_-]{15,80})")
_GSHEET_GID_RE = re.compile(r"[#?&]gid=(\d+)")


def build_google_sheet_csv_url(sheet_url: str) -> str:
    """Преобразует публичную ссылку Google Таблицы в безопасный URL экспорта CSV (только docs.google.com)."""
    url = (sheet_url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or parsed.hostname != "docs.google.com":
        raise ValueError("Поддерживаются только публичные ссылки docs.google.com/spreadsheets/d/...")
    m = _GSHEET_ID_RE.match(url)
    if not m:
        raise ValueError("Некорректная ссылка на Google Таблицу")
    sid = m.group(1)
    gid_m = _GSHEET_GID_RE.search(url)
    gid = gid_m.group(1) if gid_m else "0"
    return f"https://docs.google.com/spreadsheets/d/{sid}/export?format=csv&gid={gid}"


def fetch_google_sheet_items(sheet_url: str, default_city: str = "Алматы") -> List[Dict[str, Any]]:
    csv_url = build_google_sheet_csv_url(sheet_url)
    r = cffi_requests.get(csv_url, impersonate="chrome124", timeout=15)
    if r.status_code != 200:
        raise ValueError(f"Google Таблица недоступна (HTTP {r.status_code}). Откройте доступ «Все, у кого есть ссылка».")
    if len(r.content) > 2 * 1024 * 1024:
        raise ValueError("Таблица слишком большая (> 2 МБ)")
    return parse_text_or_csv_price_list(r.text, default_city=default_city)


def resolve_owner_claim(conn: sqlite3.Connection, claim_id: str, decision: str) -> Dict[str, Any]:
    """Одобряет или отклоняет заявку владельца. При одобрении opt_out скрывает магазин из каталога."""
    ensure_partner_schema(conn)
    dec = str(decision or "").strip().lower()
    if dec not in ("approved", "rejected"):
        raise ValueError("Решение должно быть approved или rejected")
    row = conn.execute(
        "SELECT id, seller_id, claim_type, status FROM seller_owner_claims WHERE id = ?",
        (claim_id,),
    ).fetchone()
    if not row:
        raise ValueError("Заявка не найдена")

    now = utc_now_iso()
    conn.execute(
        "UPDATE seller_owner_claims SET status = ?, updated_at = ? WHERE id = ?",
        (dec, now, claim_id),
    )
    if dec == "approved" and row[2] == "opt_out":
        set_seller_visibility(conn, row[1], visible=False, opt_out=True)

    return {"id": claim_id, "seller_id": row[1], "claim_type": row[2], "status": dec}


def set_seller_visibility(
    conn: sqlite3.Connection,
    seller_id: str,
    *,
    visible: bool,
    opt_out: bool = False,
) -> Dict[str, Any]:
    """Включает или скрывает магазин и все его предложения из каталога (поддержка opt-out)."""
    row = conn.execute("SELECT id, name, metadata_json FROM sellers WHERE id = ?", (seller_id,)).fetchone()
    if not row:
        raise ValueError("Магазин не найден")
    try:
        meta = json.loads(row[2] or "{}")
        if not isinstance(meta, dict):
            meta = {}
    except Exception:
        meta = {}

    now = utc_now_iso()
    if not visible:
        meta["opt_out"] = bool(opt_out)
        meta["hidden_at"] = now
    else:
        meta.pop("opt_out", None)
        meta.pop("hidden_at", None)

    active_val = 1 if visible else 0
    conn.execute(
        "UPDATE sellers SET is_active = ?, metadata_json = ?, updated_at = ? WHERE id = ?",
        (active_val, json.dumps(meta, ensure_ascii=False), now, seller_id),
    )
    cur = conn.execute(
        "UPDATE offers SET is_active = ?, updated_at = ? WHERE seller_id = ?",
        (active_val, now, seller_id),
    )
    return {
        "seller_id": seller_id,
        "seller_name": row[1],
        "is_active": bool(visible),
        "opt_out": bool(meta.get("opt_out")),
        "offers_updated": cur.rowcount,
    }


def list_partner_sellers(conn: sqlite3.Connection, user_id: str, is_admin: bool = False) -> List[Dict[str, Any]]:
    """Возвращает магазины, доступные пользователю в кабинете (админу — все магазины)."""
    ensure_partner_schema(conn)
    if is_admin:
        rows = conn.execute(
            """
            SELECT s.id, s.slug, s.name, s.domain, s.phone, s.is_active, s.metadata_json,
                   (SELECT COUNT(*) FROM offers o WHERE o.seller_id = s.id AND o.is_active = 1) AS active_offers
            FROM sellers s
            ORDER BY active_offers DESC, s.name ASC
            LIMIT 200
            """
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT DISTINCT s.id, s.slug, s.name, s.domain, s.phone, s.is_active, s.metadata_json,
                   (SELECT COUNT(*) FROM offers o WHERE o.seller_id = s.id AND o.is_active = 1) AS active_offers
            FROM sellers s
            JOIN seller_owner_claims c ON c.seller_id = s.id
            WHERE c.user_id = ? AND c.claim_type = 'manage' AND c.status = 'approved'
            ORDER BY active_offers DESC, s.name ASC
            """,
            (str(user_id),),
        ).fetchall()

    out: List[Dict[str, Any]] = []
    for r in rows:
        try:
            meta = json.loads(r[6] or "{}")
            if not isinstance(meta, dict):
                meta = {}
        except Exception:
            meta = {}
        out.append({
            "id": r[0],
            "slug": r[1],
            "name": r[2],
            "domain": r[3] or "",
            "phone": r[4] or "",
            "is_active": bool(r[5]),
            "opt_out": bool(meta.get("opt_out")),
            "active_offers": int(r[7] or 0),
        })
    return out


_LINE_PRICE_RE = re.compile(r"(?:[-–—:|]\s*|\s+)(\d[\d\s.,]{2,12})\s*(?:₸|тг\.?|kzt|тенге)?\s*$", re.I)


def parse_text_or_csv_price_list(raw_text: str, default_city: str = "Алматы") -> List[Dict[str, Any]]:
    """Быстрый детерминированный разбор прайс-листа из текста (WhatsApp/Instagram) или CSV без GPU."""
    text = (raw_text or "").strip()
    if not text:
        return []

    items: List[Dict[str, Any]] = []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    # Пробуем CSV (разделитель ; или , или \t), если в первой/второй строке >= 2 колонки и есть число цены
    first_sep = ";" if ";" in lines[0] else ("\t" if "\t" in lines[0] else ("," if lines[0].count(",") >= 1 else None))
    if first_sep:
        reader = csv.reader(io.StringIO(text), delimiter=first_sep)
        csv_items: List[Dict[str, Any]] = []
        for row in reader:
            cols = [c.strip() for c in row]
            if len(cols) < 2:
                continue
            title = cols[0]
            price = price_value(cols[1])
            if not title or price <= 0:
                continue
            city = cols[2] if len(cols) >= 3 and cols[2] else default_city
            cond_raw = cols[3] if len(cols) >= 4 and cols[3] else "NEW"
            url = cols[4] if len(cols) >= 5 and cols[4].startswith("http") else ""
            csv_items.append({
                "title": title[:200],
                "price": price,
                "city": city[:50],
                "condition": Condition.normalize(cond_raw, default=Condition.NEW),
                "url": url,
            })
        if csv_items:
            return csv_items

    # Текстовый прайс-лист (строки вида: "iPhone 16 Pro 256GB — 540 000 ₸" или "Samsung S25 128gb 390000")
    for ln in lines:
        m = _LINE_PRICE_RE.search(ln)
        if not m:
            continue
        price = price_value(m.group(1))
        if price < 500:
            continue
        title = ln[: m.start()].strip(" -–—:|•*▪▫✅🔥📱💻")
        if len(title) < 4:
            continue
        cond = Condition.USED if re.search(r"(?i)\b(?:б/у|б\.у\.|used|бу)\b", title) else Condition.NEW
        items.append({
            "title": title[:200],
            "price": price,
            "city": default_city,
            "condition": cond,
            "url": "",
        })
    return items


def publish_partner_items(
    conn: sqlite3.Connection,
    seller_id: str,
    items: List[Dict[str, Any]],
    default_city: str = "Алматы",
) -> Dict[str, Any]:
    """Публикует список позиций прайса от имени магазина в таблицы v2."""
    from domain.adapter import prepare_legacy_offer_v2, write_legacy_offers_v2

    srow = conn.execute("SELECT id, slug, name, domain, phone FROM sellers WHERE id = ?", (seller_id,)).fetchone()
    if not srow:
        raise ValueError("Магазин не найден")

    # Берём лучший публичный URL контакта магазина (сайт -> Instagram -> WhatsApp)
    ch_row = conn.execute(
        """
        SELECT base_url FROM channels
        WHERE seller_id = ? AND is_active = 1 AND base_url IS NOT NULL AND base_url != ''
        ORDER BY CASE channel_type WHEN 'website' THEN 0 WHEN 'instagram' THEN 1 WHEN 'telegram' THEN 2 WHEN 'whatsapp' THEN 3 ELSE 4 END
        LIMIT 1
        """,
        (seller_id,),
    ).fetchone()
    fallback_url = (ch_row[0] if ch_row else "") or (f"https://{srow[3]}" if srow[3] else f"https://shop.molthun.ru/seller/{srow[1]}")

    prepared: List[Dict[str, Any]] = []
    now = utc_now_iso()
    for raw in items:
        title = str(raw.get("title") or "").strip()
        price = price_value(raw.get("price"))
        if len(title) < 3 or price <= 0:
            continue
        city = str(raw.get("city") or default_city).strip() or default_city
        cond = Condition.normalize(raw.get("condition"), default=Condition.NEW)
        url = str(raw.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            url = fallback_url
        sku_hash = hashlib.sha256(f"{seller_id}:{title.lower()}:{city.lower()}:{cond}".encode("utf-8")).hexdigest()[:14]
        prod = {
            "shop": srow[2],
            "shop_key": srow[1],
            "id": f"partner_{srow[1]}_{sku_hash}",
            "title": title,
            "category": str(raw.get("category") or "Электроника"),
            "url": url,
            "image_url": str(raw.get("image_url") or ""),
            "price": price,
            "old_price_on_site": price_value(raw.get("old_price")) if raw.get("old_price") else 0,
            "city": city,
            "condition": cond,
        }
        it = prepare_legacy_offer_v2(prod)
        if it:
            # Привязываем строго к существующему seller_id партнёра
            it["seller_id"] = seller_id
            it["seller_slug"] = srow[1]
            it["seller_name"] = srow[2]
            prepared.append(it)

    if not prepared:
        return {"published": 0, "skipped": len(items)}

    own_tx = not conn.in_transaction
    if own_tx:
        conn.execute("BEGIN IMMEDIATE")
    try:
        write_legacy_offers_v2(conn, prepared, now)
        if own_tx:
            conn.commit()
    except BaseException:
        if own_tx:
            conn.rollback()
        raise

    return {"published": len(prepared), "skipped": max(0, len(items) - len(prepared))}
