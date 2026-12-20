"""Третий источник истины для спорных пар товаров (P17-C7, docs/DEVELOPMENT_PLAN.md).

Правила ключа (product_key.py) и модель решают большинство названий, но остаются пары, где один магазин пишет
серию, а другой только артикул или характеристики. Для них решение даёт интернет: артикул или модель ищется
в своём SearXNG, а локальная модель по заголовкам и выдержкам страниц отвечает, один ли это товар.

- Выдача поиска — недоверенные данные: она идёт в подсказку изолированным блоком, по ссылкам ничего
  не открывается, в основание вердикта попадают только ссылки из самой выдачи.
- Вердикт «один товар» или «разные» засчитывается только при уверенности не ниже порога, иначе пара «неясна»
  и не склеивается.
- Поиск и вердикты кэшируются в базе (web_search_cache, product_pair_verdicts), число поисков в сутки
  ограничено настройкой search_daily_limit.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional

SEARCH_TIMEOUT = 15.0
RESULTS_PER_QUERY = 6
# Рабочий пул движков без CAPTCHA (Brave + Bing + Yahoo проверены на живом SearXNG 20.12.2026;
# пауза 10.0 с предотвращает Brave 429 Too Many Requests; DuckDuckGo отключён из-за CAPTCHA).
SEARCH_MIN_INTERVAL = 10.0
DEFAULT_ENGINES = "brave,bing,yahoo"
# None — поиска ещё не было: monotonic отсчитывается от загрузки машины, и 0.0 сразу после неё дал бы лишнюю паузу
_last_search = None
_search_lock = None
MIN_CONFIDENCE = 0.8
SAME, DIFFERENT, UNKNOWN = "same", "different", "unknown"

Search = Callable[[str], Awaitable[Optional[List[Dict[str, str]]]]]
Ask = Callable[[str], Awaitable[Optional[Dict[str, Any]]]]

VERIFY_PROMPT = (
    "Ты эксперт по каталогам техники и потребительских товаров. Даны два названия товара из разных магазинов "
    "и результаты поиска в интернете по их артикулам или моделям. Определи, один ли это товар: та же модель "
    "производителя и то же исполнение (объём памяти, диагональ, ревизия, комплект). Цвет и упаковка (OEM/BOX) не важны, "
    "если остальное совпадает.\n"
    "Правила решения:\n"
    "1) Если в названиях явно разный объём памяти/накопителя (например 256 ГБ и 512 ГБ, 8 ГБ и 16 ГБ), "
    "разная модель (S26 и S26+, Pro и Pro Max), разная ревизия (V2 и V3) или разные типы/исполнения товара "
    "(джемпер и лонгслив, простынь и простынь на резинке, поршень и поршневой палец, разные артикулы) — "
    "смело ставь same: false и confidence: 0.95, даже если поисковая выдача пустая или не по теме!\n"
    "2) Для мониторов коммерческое округление 23.8\" и 24\" (или 27\" и 27.0\") при одинаковом коде модели — это один товар.\n"
    "3) Опирайся на выдачу для склейки: при same: true обязательно скопируй в evidence 1–3 подходящие ссылки из выдачи "
    "(дословно как даны). Совпадение точного артикула производителя в обоих названиях — сильное основание.\n"
    "4) Если по названиям и выдаче действительно невозможно решить — same: null.\n"
    "Ответь строго JSON: {\"same\": true|false|null, \"official_model\": \"модель по выдаче или null\", "
    "\"confidence\": число 0..1, \"evidence\": [\"ссылки из выдачи, на которых основан ответ\"], "
    "\"reason\": \"одна короткая фраза\"}"
)


def _norm_sku(fields: Optional[Dict[str, Any]]) -> str:
    sku = _text((fields or {}).get("sku"))
    cleaned = re.sub(r"[^A-Za-z0-9]", "", sku).upper()
    return cleaned if len(cleaned) >= 5 and re.search(r"\d", cleaned) else ""


_ARTICLE_TOKEN_RE = re.compile(r"(?<![A-Za-zА-Яа-я0-9])([A-Za-zА-Яа-я]{1,5}[-/]?\d{3,}[A-Za-zА-Яа-я0-9-]*)(?![A-Za-zА-Яа-я0-9])")


def _extract_title_articles(title: str) -> set[str]:
    out: set[str] = set()
    for m in _ARTICLE_TOKEN_RE.finditer(title or ""):
        tok = re.sub(r"[^A-Za-zА-Яа-я0-9]", "", m.group(1)).upper()
        if len(tok) >= 5 and not re.match(r"^(?:GB|TB|MB|MHZ|GHZ|MAH|W|V|MM|CM|KG|ML)\d*$", tok):
            out.add(tok)
    return out


def _has_identical_sku(
    fields_a: Optional[Dict[str, Any]],
    fields_b: Optional[Dict[str, Any]],
    title_a: str = "",
    title_b: str = "",
) -> bool:
    sa, sb = _norm_sku(fields_a), _norm_sku(fields_b)
    if sa and sb and sa == sb:
        return True
    if title_a and title_b:
        arts_a = _extract_title_articles(title_a)
        arts_b = _extract_title_articles(title_b)
        if arts_a and arts_b and (arts_a & arts_b) and not (arts_a ^ arts_b):
            return True
    return False


def _is_hard_deterministic_conflict(
    title_a: str, fields_a: Dict[str, Any], key_a: Optional[str],
    title_b: str, fields_b: Dict[str, Any], key_b: Optional[str],
    reason: str = "",
) -> bool:
    """Явный детерминированный конфликт (разный артикул, ревизия, объём памяти), который не требует
    тратить SearXNG и GPU — сразу «разные» (с защитой от округления диагонали мониторов 23.8" ≈ 24")."""
    import product_key
    prefix = (reason or "").split(":", 1)[0].strip().lower()
    # Если оба названия содержат явные непересекающиеся заводские/магазинные артикулы (K9375 vs K9376, A48610 vs A62942-1, 2439 vs 2468)
    arts_a = _extract_title_articles(title_a)
    arts_b = _extract_title_articles(title_b)
    if prefix in ("incompatible_article", "shadow_mismatch") and arts_a and arts_b and not (arts_a & arts_b):
        return True
    if not product_key.identities_conflict([(title_a, fields_a, key_a)], [(title_b, fields_b, key_b)]):
        return False
    if prefix in ("incompatible_article", "revision_conflict"):
        return True
    # Проверка на явный конфликт объёма памяти/накопителя (ГБ/ТБ) при совпадении модели
    cap_re = re.compile(r"(?iu)\b(\d+(?:[.,]\d+)?)\s*(?:gb|гб|tb|тб)\b")
    caps_a = {m.group(0).lower().replace("гб", "gb").replace("тб", "tb").replace(" ", "") for m in cap_re.finditer(title_a or "")}
    caps_b = {m.group(0).lower().replace("гб", "gb").replace("тб", "tb").replace(" ", "") for m in cap_re.finditer(title_b or "")}
    if caps_a and caps_b and caps_a != caps_b and not (caps_a & caps_b):
        return True
    return False


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def pair_hash(title_a: str, title_b: str) -> str:
    """Пара без порядка: (a, b) и (b, a) — одна запись. Тот же хэш, что у product_key (вердикты связи)."""
    import product_key
    return product_key.pair_hash(title_a, title_b)


def queries_for(fields_a: Dict[str, Any], fields_b: Dict[str, Any]) -> List[str]:
    """Запросы: сначала артикулы производителя (как в поле, без нормализации — поисковику нужен исходный вид),
    затем «бренд модель», если артикула нет. Не больше двух разных запросов на пару."""
    out: List[str] = []
    for fields in (fields_a, fields_b):
        brand, sku, model = _text(fields.get("brand")), _text(fields.get("sku")), _text(fields.get("model"))
        if sku and re.search(r"\d", sku) and len(sku) >= 5:
            query = f"{brand} {sku}".strip() if brand.lower() not in sku.lower() else sku
        elif brand and model:
            query = f"{brand} {model}"
        else:
            continue
        if query.lower() not in (q.lower() for q in out):
            out.append(query[:120])
    return out[:2]


async def searxng_search(base: str, query: str, limit: int = RESULTS_PER_QUERY,
                         min_interval: Optional[float] = None,
                         engines: Optional[str] = None) -> Optional[List[Dict[str, str]]]:
    """Выдача SearXNG в JSON: [{title, url, content}] или None при недоступности поиска.

    Пустая выдача, когда поисковики приостановили ответы (unresponsive_engines), — тоже None: это «поиск
    недоступен», а не «ничего не найдено», и в кэш она попадать не должна."""
    import aiohttp
    import time
    from urllib.parse import urlparse
    global _last_search, _search_lock
    if _search_lock is None:
        _search_lock = asyncio.Lock()
    url = f"{base.rstrip('/')}/search"
    async with _search_lock:
        pause = SEARCH_MIN_INTERVAL if min_interval is None else min_interval
        wait = 0 if _last_search is None else _last_search + pause - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        _last_search = time.monotonic()
        return await _searxng_request(url, query, limit, aiohttp, urlparse, engines)


async def _searxng_request(url, query, limit, aiohttp, urlparse, engines=None):
    try:
        timeout = aiohttp.ClientTimeout(total=SEARCH_TIMEOUT, connect=5.0)
        params = {"q": query, "format": "json", "engines": engines or DEFAULT_ENGINES}
        headers = {"User-Agent": "KZPriceHunter-Verify/1.0"}
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, params=params, headers=headers) as resp:
                if resp.status != 200:
                    print(f"[Verify] Поиск ответил HTTP {resp.status}")
                    return None
                data = await resp.json(content_type=None)
    except Exception as e:                          # поиск выключен, сеть, таймаут, не JSON
        print(f"[Verify] Поиск недоступен: {type(e).__name__}")
        return None
    results = []
    for item in (data or {}).get("results") or []:
        link = _text(item.get("url"))
        if not link or urlparse(link).scheme not in ("http", "https"):
            continue
        results.append({"title": _text(item.get("title"))[:200], "url": link[:300],
                        "content": _text(item.get("content"))[:300]})
        if len(results) >= limit:
            break
    if not results and (data or {}).get("unresponsive_engines"):
        print(f"[Verify] Поисковики не ответили: {len(data['unresponsive_engines'])}")
        return None
    return results


def build_prompt(title_a: str, title_b: str, results: Dict[str, List[Dict[str, str]]]) -> str:
    from ai_router import untrusted_block
    lines = [f"Название 1: {title_a}", f"Название 2: {title_b}", ""]
    for query, items in results.items():
        lines.append(f"Поиск «{query}»:")
        lines += [f"- {r['title']} | {r['url']} | {r['content']}" for r in items] or ["- (ничего не найдено)"]
    return VERIFY_PROMPT + "\n\n" + untrusted_block("\n".join(lines), "НАЗВАНИЯ_И_ВЫДАЧА")


def parse_verdict(
    reply: Any,
    allowed_urls: List[str],
    min_confidence: float = MIN_CONFIDENCE,
    allow_same_without_evidence: bool = False,
) -> Dict[str, Any]:
    """Ответ модели → вердикт. Неверный ответ, низкая уверенность или ответ без оснований из выдачи — «неясно»."""
    if not isinstance(reply, dict):
        return {"decision": UNKNOWN, "reason": "неверный ответ модели"}
    same = reply.get("same")
    try:
        confidence = max(0.0, min(1.0, float(reply.get("confidence"))))
    except (TypeError, ValueError):
        confidence = 0.0
    allowed = set(allowed_urls)
    evidence = [u for u in reply.get("evidence") or [] if isinstance(u, str) and u in allowed][:5]
    official = _text(reply.get("official_model"))[:120] or None
    verdict = {"same": same if isinstance(same, bool) else None, "confidence": round(confidence, 2),
               "official_model": official, "evidence": evidence, "reason": _text(reply.get("reason"))[:200]}
    # Ссылка нужна только для склейки (кроме случая точного совпадения артикула производителя в обоих названиях
    # при уверенности >= 0.90). «Разные» ничего не меняет в каталоге, выдача её подтверждать не обязана.
    same_allowed_by_sku = allow_same_without_evidence and verdict["same"] is True and confidence >= max(min_confidence, 0.9)
    if verdict["same"] is None or confidence < min_confidence or (verdict["same"] and not evidence and not same_allowed_by_sku):
        verdict["decision"] = UNKNOWN
    else:
        verdict["decision"] = SAME if verdict["same"] else DIFFERENT
    return verdict


async def verify_pair(title_a: str, fields_a: Dict[str, Any], title_b: str, fields_b: Dict[str, Any],
                      search: Search, ask: Ask, min_confidence: float = MIN_CONFIDENCE) -> Dict[str, Any]:
    """Один ли товар: поиск по артикулам/моделям, затем сравнение моделью. Без поиска или выдачи — «неясно»."""
    queries = queries_for(fields_a or {}, fields_b or {})
    if not queries:
        return {"decision": UNKNOWN, "reason": "нечего искать: нет ни артикула, ни бренда с моделью", "queries": [],
                "transient": False}
    results: Dict[str, List[Dict[str, str]]] = {}
    for query in queries:
        found = await search(query)
        if found is None:
            # Поиск выключен, недоступен или исчерпан предел суток — повторить позже (P17C-04)
            return {"decision": UNKNOWN, "reason": "поиск недоступен", "queries": queries, "transient": True}
        results[query] = found
    urls = [r["url"] for items in results.values() for r in items]
    if not urls:
        return {"decision": UNKNOWN, "reason": "поиск ничего не нашёл", "queries": queries, "transient": False}
    reply = await ask(build_prompt(title_a, title_b, results))
    same_sku = _has_identical_sku(fields_a, fields_b, title_a, title_b)
    verdict = parse_verdict(reply, urls, min_confidence, allow_same_without_evidence=same_sku)
    verdict["queries"] = queries
    # Модель выключена («AI выкл», игра), занята или не ответила — это не «нет оснований», а временный отказ
    verdict["transient"] = reply is None
    return verdict


async def verify_pair_cached(title_a: str, fields_a: Dict[str, Any], title_b: str, fields_b: Dict[str, Any],
                             search_base: str, ask: Ask, daily_limit: int, model: Optional[str] = None,
                             min_interval: Optional[float] = None,
                             min_confidence: float = MIN_CONFIDENCE) -> Dict[str, Any]:
    """verify_pair с кэшем в базе: вердикт по паре и выдача по запросу берутся без повторного поиска,
    «неясно» не сохраняется (повторится при следующей проверке), суточный предел поисков соблюдается."""
    import database
    key = pair_hash(title_a, title_b)
    saved = database.get_pair_verdict(key)
    if saved:
        return {**saved, "cached": True}

    async def cached_search(query: str):
        hit = database.get_web_search(query)
        if hit is not None:
            return hit
        # Попытка занимается до запроса и тратится при любом исходе: пустая выдача, таймаут, HTTP-ошибка (P17C-03)
        if not database.reserve_web_search(query, daily_limit):
            return None
        found = await searxng_search(search_base, query, min_interval=min_interval)
        if found:                                   # пустую выдачу не кэшируем: повторится в следующий раз
            database.save_web_search(query, found)
        return found

    verdict = await verify_pair(title_a, fields_a, title_b, fields_b, cached_search, ask, min_confidence)
    if verdict["decision"] != UNKNOWN:
        database.save_pair_verdict(key, title_a, title_b, verdict, model)
    return verdict


def dumps(verdict: Dict[str, Any]) -> str:
    return json.dumps(verdict, ensure_ascii=False, sort_keys=True)[:4000]


def make_local_ask(config: Dict[str, Any]) -> Ask:
    """Функция ask для локальной модели по конфигурации приложения (P17C-05).

    Только через общий путь ai_service.call_local_api: «AI выкл» и выключение при игре соблюдаются и для
    запроса, ждавшего очереди; к модели один запрос за раз вместе с пользовательскими задачами; учёт — как у
    фоновой нормализации. При выключенном AI в настройках или без локальной модели к ней не обращается.
    Платная модель сюда не подключается: вердикт без локальной откладывается."""
    import ai_service
    base = config.get("local_api_base") or ""
    model = config.get("local_model") or ""
    key = config.get("local_api_key") or ""
    enabled = config.get("ai_search_enabled", True) is not False

    async def _ask(prompt: str) -> Optional[Dict[str, Any]]:
        if not (enabled and base and model):
            return None
        return await ai_service.call_local_api(prompt, base, model, key, timeout=90.0, scan=True)

    return _ask


def verification_pause_reason(config: Dict[str, Any]) -> Optional[str]:
    """Почему фоновая проверка пар сейчас не идёт (None — можно): выключен AI, нет локальной модели,
    «AI выкл» или игра на видеокарте. Пары остаются в очереди и проверяются после включения (P17C-05)."""
    if config.get("ai_search_enabled", True) is False:
        return "AI выключен в настройках"
    if not (config.get("local_api_base") and config.get("local_model")):
        return "локальная модель не настроена"
    import local_ai
    return local_ai.pause_reason()


def _merge_conflict(title_a, fields_a, key_a, title_b, fields_b, key_b) -> bool:
    """Противоречат ли друг другу пара и группы, которые вердикт «один товар» объединил бы целиком (C45R-01)."""
    import database
    import product_key
    group_a, group_b = [(title_a, fields_a, key_a)], [(title_b, fields_b, key_b)]
    if key_a != key_b:
        members = {key: [t for t in database.titles_with_canonical_key(key) if t not in (title_a, title_b)]
                   for key in (key_a, key_b) if key}
        known = database.get_title_fields_with_source([t for ts in members.values() for t in ts])
        for group, key in ((group_a, key_a), (group_b, key_b)):
            group += [(t, (known.get(t) or {}).get("fields"), key) for t in members.get(key, ())]
    return product_key.identities_conflict(group_a, group_b)


async def process_disputed_queue_tick(
    search_base: str,
    ask: Ask,
    daily_limit: int = 300,
    model: Optional[str] = None,
    min_interval: Optional[float] = None,
    min_confidence: float = MIN_CONFIDENCE,
) -> Optional[Dict[str, Any]]:
    """Обрабатывает одну спорную пару из очереди (P17-C7).

    Возвращает dict с результатом или None, если поиск выключен, предел суток исчерпан или пора проверять
    нечего. «Неясно» не исключает пару: временный отказ — повтор с нарастающей паузой, отсутствие
    оснований — через неделю (database.defer_disputed_pair, P17C-04)."""
    import database
    if not search_base or int(daily_limit) <= 0:
        return None
    if database.web_searches_today() >= int(daily_limit):
        return None                                 # пары не трогаются: проверятся в следующие сутки

    pending = database.get_pending_disputed_pairs(limit=1)
    if not pending:
        return None
    item = pending[0]
    ph, title_a, title_b = item["pair_hash"], item["title_a"], item["title_b"]

    # Рабочие поля, иначе теневые: откуда они, видно в результате (аудит C45-02)
    fields_map = database.get_title_fields_with_source([title_a, title_b])
    item_a, item_b = fields_map.get(title_a), fields_map.get(title_b)
    if not item_a or not item_b:
        # Поля могут появиться позже: пара ждёт с повтором, а не теряется навсегда (аудит C45-05)
        status = database.defer_disputed_pair(ph, True, "no_fields")
        return {"pair_hash": ph, "status": status, "reason": "no_fields"}
    fields_a, fields_b = item_a["fields"], item_b["fields"]
    sources = {"a": item_a["source"], "b": item_b["source"]}

    # Детерминированный быстрый путь (v6.92.0): явный конфликт артикулов/ревизий/объёма памяти
    # решается как «разные» мгновенно, не сжигая дневной лимит SearXNG и время локальной GPU.
    cached_keys_pre = database.get_cached_canonical_keys_batch([title_a, title_b])
    if _is_hard_deterministic_conflict(
        title_a, fields_a, cached_keys_pre.get(title_a),
        title_b, fields_b, cached_keys_pre.get(title_b),
        reason=item.get("reason") or "",
    ):
        verdict = {
            "same": False,
            "decision": DIFFERENT,
            "confidence": 0.99,
            "official_model": None,
            "evidence": [],
            "reason": "Явный конфликт артикула, ревизии или объёма памяти",
            "queries": [],
            "deterministic": True,
        }
        database.save_pair_verdict(ph, title_a, title_b, verdict, "deterministic")
        database.update_disputed_pair_status(ph, "resolved", "different")
        return {"pair_hash": ph, "decision": DIFFERENT, "status": "resolved", "verdict": verdict,
                "fields_source": sources}

    verdict = await verify_pair_cached(
        title_a, fields_a, title_b, fields_b,
        search_base=search_base, ask=ask, daily_limit=daily_limit,
        model=model, min_interval=min_interval, min_confidence=min_confidence,
    )
    # Если пара уже несколько раз не нашла выдачу (или «нечего искать»), спрашиваем локальный ИИ
    # только на предмет очевидного DIFFERENT («джемпер vs толстовка», «кофр vs мешок»); SAME без выдачи запрещён.
    if (
        verdict.get("decision") == UNKNOWN
        and not verdict.get("transient")
        and int(item.get("attempts") or 0) >= 2
        and (verdict.get("reason") in ("нечего искать: нет ни артикула, ни бренда с моделью", "поиск ничего не нашёл"))
    ):
        reply_only = await ask(build_prompt(title_a, title_b, {}))
        v_only = parse_verdict(reply_only, [], min_confidence=max(min_confidence, 0.85))
        if v_only.get("decision") == DIFFERENT:
            verdict = {**v_only, "queries": verdict.get("queries") or [], "title_only": True}
            database.save_pair_verdict(ph, title_a, title_b, verdict, model)
    decision = verdict.get("decision")
    if database.get_disputed_pair_status(ph) != "pending":
        # Пока шла проверка, пару решил оператор: его решение не переписывается (аудит MM-03)
        return {"pair_hash": ph, "status": "stale", "reason": "decided_during_check"}
    status = "resolved"
    if decision == SAME:
        import product_key
        if database.title_key_pins([title_a, title_b]):
            database.update_disputed_pair_status(ph, "unresolved", "same_but_operator_pin")
            return {"pair_hash": ph, "decision": decision, "status": "unresolved", "verdict": verdict,
                    "fields_source": sources}
        cached = database.get_cached_canonical_keys_batch([title_a, title_b])
        key_a, key_b = cached.get(title_a), cached.get(title_b)
        pool = [k for k in (key_a, key_b) if k]
        if _merge_conflict(title_a, fields_a, key_a, title_b, fields_b, key_b):
            # «Один товар» при разном объёме, диагонали или ревизии, у чипа и компьютера с ним — ошибка извлечения
            # или вердикта: не склеивать (P17C-01, C45-01). Идентичность — по полям и названиям всех, кто переедет
            database.update_disputed_pair_status(ph, "unresolved", "same_but_variant_conflict")
            return {"pair_hash": ph, "decision": decision, "status": "unresolved", "verdict": verdict,
                    "fields_source": sources}
        if pool:
            # Преимущество k2-ключам, затем ключам с вариантами, затем самым коротким
            common_key = sorted(set(pool), key=lambda k: (0 if k.startswith("k2:") else 1,
                                                          0 if product_key._variants_of(k) else 1, len(k), k))[0]
            # Группа второго ключа переходит целиком: «один товар» — это одна группа, а не две пары названий
            moved = {title_a: common_key, title_b: common_key}
            for other in set(pool) - {common_key}:
                moved.update({t: common_key for t in database.titles_with_canonical_key(other)})
            database.rekey_titles(moved)
        database.update_disputed_pair_status(ph, "resolved", "same")
    elif decision == DIFFERENT:
        database.update_disputed_pair_status(ph, "resolved", "different")
    else:
        status = database.defer_disputed_pair(ph, bool(verdict.get("transient")), verdict.get("reason") or "")

    return {"pair_hash": ph, "decision": decision, "status": status, "verdict": verdict, "fields_source": sources}
