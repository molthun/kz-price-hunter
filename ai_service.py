"""
ai_service.py - Универсальный сервис искусственного интеллекта для KZ Price Hunter.

Реализует:
1. Асинхронное взаимодействие с Google Gemini REST API (gemini-3.5-flash-lite / gemini-3.5-flash) и OpenAI API без сторонних тяжелых SDK.
2. Интеллектуальный разбор сложных человеческих запросов (Natural Language Query Parsing) в структурированные фильтры базы данных.
3. Определение необходимости AI-парсинга (эвристика разговорных запросов).
4. Встроенное кэширование ответов AI в оперативной памяти (LRU Cache) для мгновенного отклика и экономии квоты API.
5. Защита от зависаний (таймаут 3.5 с) и прозрачный откат к стандартному FTS5-поиску при отсутствии ключа или сбое сети.
"""

import asyncio
import contextvars
import os
import re
from model_matching import normalize_ai_canonical_key
import json
import time
from typing import Optional, Dict, Any, List, Tuple, Callable
import aiohttp

import config
from bounded_cache import BoundedTTLCache

# Кэш в памяти: query_key -> (timestamp, parsed_dict)
_CACHE_TTL_SECONDS = 3600 * 4  # 4 часа
# Ограничен по числу записей и сроку: уникальные запросы не копятся до перезапуска (M03)
_QUERY_CACHE = BoundedTTLCache(maxsize=2000, ttl=_CACHE_TTL_SECONDS)

# Список стандартных категорий каталога для точной привязки AI
CATALOG_CATEGORIES = [
    "Смартфоны", "Ноутбуки", "Видеокарты", "Мониторы", "Наушники",
    "Планшеты", "Телевизоры", "Игровые приставки", "Процессоры",
    "Материнские платы", "SSD", "Корпуса", "Блоки питания",
    "Клавиатуры", "Мыши", "Смарт-часы", "Пылесосы",
    "Стиральные машины", "Холодильники", "Кондиционеры"
]

# Регулярные выражения для выявления разговорных запросов
_NL_PATTERNS = [
    re.compile(r'\b(до|от|дешевле|дороже|около|примерно|в пределах)\s+\d+', re.IGNORECASE),
    re.compile(r'\b\d+\s*(к|k|тыс|тысяч|млн|тенге|тг|₸)\b', re.IGNORECASE),
    re.compile(r'\b(посоветуй|подбери|найди|какой|порекомендуй|покажи|выбери)\b', re.IGNORECASE),
    re.compile(r'\b(для учебы|для работы|для игр|для гейминга|для офиса|для дома|для подарка|в подарок)\b', re.IGNORECASE),
    re.compile(r'\b(хороший|лучший|недорогой|дешевый|бюджетный|мощный|тихий|компактный|легкий|тонкий)\b', re.IGNORECASE),
    re.compile(r'\b(со скидкой|на скидках|по акции|с акцией|с выгодой|подешевле|максимальная скидка)\b', re.IGNORECASE),
    re.compile(r'\b(с хорошей камерой|с мощным аккумулятором|с большой батареей|с олед|oled)\b', re.IGNORECASE),
]

def should_use_ai_parsing(query: str) -> bool:
    """
    Определяет, содержит ли поисковый запрос естественный язык или условия цены/назначения,
    требующие интеллектуального разбора.
    """
    if not query or len(query.strip()) < 3:
        return False

    q = query.strip().lower()
    for pattern in _NL_PATTERNS:
        if pattern.search(q):
            return True

    # Запрос из 4 и более слов чаще всего является разговорным описанием
    words = [w for w in re.split(r'\s+', q) if len(w) > 1]
    if len(words) >= 4 and not any(w in ("rtx", "gtx", "core", "ryzen", "pro", "max", "ultra") for w in words):
        return True

    return False


def _get_api_credentials() -> Dict[str, Any]:
    """Извлекает ключи API из переменных окружения или системных настроек settings.json."""
    creds = dict(config.get_ai_config())
    selected = creds.get("ai_provider", "auto")
    if selected == "gemini":
        creds["openai_api_key"] = ""
    elif selected == "openai":
        creds["gemini_api_key"] = ""
    return creds


async def parse_natural_query(query: str, current_city: str = "Все", force: bool = False,
                              dialog_context: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Анализирует произвольный запрос пользователя с помощью Gemini Flash / OpenAI
    и возвращает структурированный фильтр для поиска по базе товаров.

    Возвращает dict с полями:
    - clean_query: очищенный поисковый запрос (например: "ноутбук ASUS")
    - category: стандартная категория или None
    - brand: бренд или None
    - min_price: минимальная цена (int) или None
    - max_price: максимальная цена (int) или None
    - only_discount: bool
    - keywords: list[str]
    - negative_keywords: list[str]
    - sort: 'price_asc' | 'price_desc' | 'savings_desc'
    - explanation: понятное пояснение от AI на русском языке
    """
    clean_q = query.strip()
    if not clean_q:
        return None

    creds = _get_api_credentials()
    if not creds.get("has_ai") or not creds.get("ai_search_enabled", True):
        return None
    # Model/provider changes take effect immediately, without stale query responses.
    cache_key = (clean_q.lower(), current_city, creds.get("ai_provider", "auto"),
                 creds.get("gemini_model"), creds.get("openai_model"), dialog_context or "")
    now = time.time()
    if cache_key in _QUERY_CACHE:
        ts, cached_val = _QUERY_CACHE[cache_key]
        if now - ts < _CACHE_TTL_SECONDS:
            return cached_val

    creds = _get_api_credentials()
    if not creds.get("has_ai") or not creds.get("ai_search_enabled", True):
        return None

    gemini_key = creds.get("gemini_api_key")
    openai_key = creds.get("openai_api_key")
    openai_base = creds.get("openai_api_base", "https://api.openai.com/v1")

    prompt = f"""
Ты — высокоточный аналитик поисковых запросов в казахстанском агрегаторе цен (Kaspi, DNS, Белый Ветер, Лемана ПРО, Arbuz, 12 Месяцев, Мечта, Технодом и др.).
Твоя задача — разобрать запрос пользователя и вернуть СТРОГО JSON-объект с параметрами фильтрации для базы данных.

Доступные категории: {', '.join(CATALOG_CATEGORIES)}.

Запрос пользователя: "{clean_q}"
Текущий город: "{current_city}"
{_dialog_block(dialog_context)}
Правила разбора:
1. "clean_query": главное ключевое слово товара без цен и слов вежливости (например: "ноутбук", "робот-пылесос", "iPhone 15", "видеокарта RTX 4060").
2. "category": выбери ТОЛЬКО одну из доступных категорий выше, если она однозначно ясна. Если не уверена, оставь null.
3. "brand": бренд на английском, если указан (Apple, Samsung, ASUS, Xiaomi, Sony, LG, TCL и т.д.) или null.
4. "min_price" и "max_price": преобразуй в целые числа в тенге (₸). "300к", "300 тыс", "300000" -> 300000. Если не указано -> null.
5. "only_discount": true, если пользователь ищет "со скидкой", "по акции", "выгодно", "дешевле", "распродажа". Иначе false.
6. "keywords": 2-4 наиболее релевантных слова/серии для дополнения поиска (например, для "легкий ноут" -> ["Air", "Zenbook", "VivoBook", "Swift", "IdeaPad"]).
7. "negative_keywords": слова для исключения (например: ["чехол", "стекло", "копия", "ремешок"]).
8. "sort": "price_asc" (по умолчанию), "price_desc" (если ищет топовый/самый дорогой) или "savings_desc" (если ищет максимальную выгоду).
9. "explanation": краткое понятное описание для пользователя, что именно понял AI (на русском, до 10-12 слов).

Формат ответа — ТОЛЬКО валидный JSON:
{{
  "clean_query": "...",
  "category": "...",
  "brand": "...",
  "min_price": null,
  "max_price": 300000,
  "only_discount": false,
  "keywords": ["..."],
  "negative_keywords": ["..."],
  "sort": "price_asc",
  "explanation": "..."
}}
"""

    # Провайдер, запасной провайдер, бюджет и учёт — по политике задачи «разбор запроса» (P08)
    import ai_router
    try:
        routed = await ai_router.run("query_parse", prompt, config=creds,
                                     validate=lambda value: value if isinstance(value, dict) else None)
        parsed_result = routed["result"]
    except ai_router.AIUnavailable:
        parsed_result = None

    if parsed_result:
        # Валидация и очистка полей
        parsed_result = _sanitize_parsed_result(parsed_result, clean_q)
        _QUERY_CACHE[cache_key] = (now, parsed_result)
        return parsed_result

    return None


# Shared process budget covers web search, consultant, bot and scanner.
from auth import RateLimiter
_provider_limiter = RateLimiter(max_calls=60, period=60)
_provider_active = 0

# Фоновая нормализация названий получает только часть общего бюджета, чтобы поиск
# и консультант пользователей не упирались в лимит во время обхода магазинов
SCAN_AI_CALLS_PER_MINUTE = 20
_scan_limiter = RateLimiter(max_calls=SCAN_AI_CALLS_PER_MINUTE, period=60)
# Одно из трех одновременных обращений всегда остается пользователям
SCAN_MAX_ACTIVE = 2

# Таймауты ответа: пользователь в поиске ждет недолго, фоновым задачам можно дольше
SEARCH_TIMEOUT_SECONDS = 10
DEFAULT_TIMEOUT_SECONDS = 30

# Пределы ответа консультанта, который показывается пользователю
MAX_ANSWER_CHARS = 4000
MAX_SUGGESTIONS = 4
MAX_SUGGESTION_CHARS = 120

# Названия, для которых AI не вернул ключ (или вызов не удался), повторно не отправляются столько дней
AI_RETRY_DAYS = 7


# Дневной бюджет вызовов провайдера (все пути: поиск, консультант, бот, нормализация).
# Счётчик в БД по UTC-дню — перезапуск его не сбрасывает. Фоновой нормализации — не больше доли (M10).
DAILY_AI_CALL_LIMIT = int(os.getenv("AI_DAILY_CALL_LIMIT", "1500"))
SCAN_DAILY_SHARE = 0.7
# Предел длины ответа модели (у Gemini 2.5 сюда входят и токены размышления)
MAX_OUTPUT_TOKENS = 8192


# Расход считается отдельно для людей и для фоновых задач проекта (P08 H01): исчерпанный лимит одной
# стороны не должен закрывать доступ другой. Ключ вида ai_calls:user:2026-09-20.
AUDIENCES = ("user", "internal")


def _daily_key(audience: str = "user") -> str:
    side = audience if audience in AUDIENCES else "user"
    return f"ai_calls:{side}:" + time.strftime("%Y-%m-%d", time.gmtime())


def ai_calls_today(audience: Optional[str] = None) -> int:
    """Вызовы за сегодня: одной стороны (user/internal) или всего, если сторона не указана."""
    from database import get_metadata
    sides = [audience] if audience in AUDIENCES else list(AUDIENCES)
    total = 0
    for side in sides:
        try:
            total += int(get_metadata(_daily_key(side), "0") or 0)
        except (TypeError, ValueError):
            continue
    return total


def reserve_ai_call(audience: str = "user", limit: Optional[float] = None) -> bool:
    """Занимает единицу дневной квоты своей стороны — проверка и списание одной операцией (P08 H01).

    Раздельные проверка и увеличение счётчика позволяли двум исполнителям с общей базой превысить предел:
    оба видели свободное место. Здесь условный UPDATE выполняется в транзакции на запись, поэтому последнюю
    единицу квоты получает ровно один.
    """
    from database import get_connection
    side = audience if audience in AUDIENCES else "user"
    cap = DAILY_AI_CALL_LIMIT * (SCAN_DAILY_SHARE if side == "internal" else 1) if limit is None else limit
    key = _daily_key(side)
    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT OR IGNORE INTO schema_metadata (name, value) VALUES (?, '0')", (key,))
        reserved = conn.execute(
            "UPDATE schema_metadata SET value = CAST(value AS INTEGER) + 1 "
            "WHERE name = ? AND CAST(value AS INTEGER) < ?", (key, cap)).rowcount
        conn.commit()
    return bool(reserved)


def _count_ai_call(audience: str = "user") -> None:
    from database import get_connection
    with get_connection() as conn:
        conn.execute("""INSERT INTO schema_metadata (name, value) VALUES (?, '1')
                        ON CONFLICT(name) DO UPDATE SET value = CAST(value AS INTEGER) + 1""",
                     (_daily_key(audience),))
        # Счётчики старше 30 дней не нужны
        oldest = "ai_calls:" + time.strftime("%Y-%m-%d", time.gmtime(time.time() - 30 * 86400))
        conn.execute("DELETE FROM schema_metadata WHERE name LIKE 'ai_calls:%' AND name < ?", (oldest,))
        conn.commit()


def daily_budget_allows(scan: bool = False) -> bool:
    """Остался ли дневной лимит у своей стороны: у фоновых задач он свой и меньше (P08 H01)."""
    audience = "internal" if scan else "user"
    limit = DAILY_AI_CALL_LIMIT * (SCAN_DAILY_SHARE if scan else 1)
    return ai_calls_today(audience) < limit


# Итог одного вызова провайдера для телеметрии: причина сбоя и токены (если провайдер их вернул).
# Задаётся внутри _call_*_api в той же задаче, читается в _limited_provider_call (P01).
_call_info: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar("ai_call_info", default=None)

# Куда маршрутизатор задач (P08) собирает итоги вызовов: список, выставленный вызывающей задачей.
# Контекстная переменная, поэтому параллельные задачи не перемешивают свои записи.
usage_sink: contextvars.ContextVar[Optional[list]] = contextvars.ContextVar("ai_usage_sink", default=None)


def _note_call(**fields) -> None:
    info = _call_info.get()
    if info is not None:
        info.update(fields)


def _record_ai(provider: str, purpose: str, outcome: str, duration_ms: float = 0.0,
               info: Optional[Dict[str, Any]] = None) -> None:
    """Реальный вызов провайдера или отказ до вызова. Промпт и ответ не сохраняются."""
    try:
        from telemetry import telemetry, EVENT_AI_QUERY, SEVERITY_INFO, SEVERITY_WARNING, COMPONENT_AI
        severity = SEVERITY_INFO if outcome in ("ok", "skipped_busy") else SEVERITY_WARNING
        data = {"provider": provider, "purpose": purpose, "outcome": outcome,
                "provider_called": outcome not in ("skipped_busy", "budget_exhausted", "local_paused"),
                "duration_ms": round(duration_ms, 1), **(info or {})}
        throttle = f"ai:{purpose}:{outcome}" if outcome in ("skipped_busy", "budget_exhausted") else None
        telemetry.record_event(EVENT_AI_QUERY, severity, COMPONENT_AI, f"AI {provider}/{purpose}: {outcome}",
                               data=data, throttle_key=throttle, throttle_per_minute=5)
    except Exception:
        pass


async def _limited_provider_call(fn, *args, scan: bool = False, **kwargs):
    global _provider_active
    provider = "gemini" if "gemini" in fn.__name__ else "openai"
    purpose = "normalize" if scan else "user"
    def _skip(reason: str):
        _record_ai(provider, purpose, reason)
        sink = usage_sink.get()
        if sink is not None:
            # Локальный отказ (занятость, бюджет) не должен выглядеть обращением к провайдеру (H03)
            sink.append({"provider": provider, "outcome": reason, "provider_called": False})
        return None

    if scan and (_provider_active >= SCAN_MAX_ACTIVE or _scan_limiter.retry_after("scan")):
        return _skip("skipped_busy")
    if _provider_active >= 3 or _provider_limiter.retry_after("shared"):
        return _skip("skipped_busy")
    # Проверка и списание квоты — одна операция: два исполнителя не заберут последнюю единицу вдвоём (H01)
    audience = "internal" if scan else "user"
    if not reserve_ai_call(audience):
        print(f"[AI] Дневной бюджет исчерпан ({'фоновые задачи' if scan else 'обращения людей'}), "
              f"лимит {DAILY_AI_CALL_LIMIT}")
        _record_ai(provider, purpose, "budget_exhausted")
        sink = usage_sink.get()
        if sink is not None:
            # Отказ своего бюджета — это не обращение к провайдеру и не его ошибка (H03)
            sink.append({"provider": provider, "outcome": "budget_exhausted", "provider_called": False})
        return None
    _provider_active += 1
    info: Dict[str, Any] = {}
    token = _call_info.set(info)
    started = time.monotonic()
    result = None
    try:
        if kwargs:
            import inspect
            target = getattr(fn, "side_effect", None) or fn
            try:
                sig = inspect.signature(target)
                valid_kw = {k: v for k, v in kwargs.items()
                            if k in sig.parameters or any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values())}
            except Exception:
                valid_kw = kwargs
            result = await fn(*args, **valid_kw)
        else:
            result = await fn(*args)
        return result
    finally:
        _call_info.reset(token)
        _provider_active -= 1
        outcome = "ok" if result is not None else info.pop("failure", None) or "empty"
        info.pop("failure", None)
        duration_ms = (time.monotonic() - started) * 1000.0
        _record_ai(provider, purpose, outcome, duration_ms, info)
        sink = usage_sink.get()
        if sink is not None:
            sink.append({"provider": provider, "outcome": outcome, "duration_ms": duration_ms, **info})


async def call_gemini_api(prompt: str, api_key: str, *, timeout: float = DEFAULT_TIMEOUT_SECONDS,
                          scan: bool = False, model: Optional[str] = None,
                          image_bytes: Optional[bytes] = None, mime_type: str = "image/jpeg",
                          on_token: Optional[Callable[[str], Any]] = None):
    extra = {}
    if on_token is not None:
        extra["on_token"] = on_token
    if image_bytes is not None:
        return await _limited_provider_call(_call_gemini_api, prompt, api_key, timeout, model,
                                            image_bytes, mime_type, scan=scan, **extra)
    return await _limited_provider_call(_call_gemini_api, prompt, api_key, timeout, model, scan=scan, **extra)


# ---------------------------------------------------------------------------
# Список моделей у самого провайдера: имена моделей меняются, и зашивать их в код нельзя —
# ровно так проект уже обжёгся на недоступной gemini-модели (24.09.2026).
# Ключ наружу не отдаётся: сюда приходит только список имён.
# ---------------------------------------------------------------------------

MODELS_TIMEOUT_SECONDS = 15.0

# Режим «Авто» выбирает живую модель из списка провайдера. Кэш — чтобы не спрашивать список на каждый
# вызов; на проде это тысяча запросов в день.
AUTO_MODEL_TTL_SECONDS = 3600
_auto_model_cache: Dict[str, Any] = {}
_model_cooldown: Dict[Tuple[str, str], float] = {}


def mark_model_cooldown(provider: str, model: str, duration_seconds: float = 600) -> None:
    """Временное исключение модели из ротации при 429 (квота) или 404/400 (недоступна)."""
    if provider and model:
        _model_cooldown[(provider, model)] = time.time() + duration_seconds
        _auto_model_cache.pop(provider, None)


def is_model_on_cooldown(provider: str, model: str) -> bool:
    until = _model_cooldown.get((provider, model))
    if not until:
        return False
    if time.time() >= until:
        _model_cooldown.pop((provider, model), None)
        return False
    return True


def clear_model_cooldowns() -> None:
    _model_cooldown.clear()


def auto_model_cached(provider: str) -> Optional[str]:
    """Последняя выбранная «Авто» модель, если она уже известна (для отчётов, без сетевых вызовов)."""
    item = _auto_model_cache.get(provider)
    return item["model"] if item else None


async def auto_model(provider: str, cfg: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Модель для режима «Авто»: самая свежая дешёвая из доступных этому ключу.

    Если список получить не удалось, возвращается настроенное значение — работать на прежнем имени
    лучше, чем не работать вовсе, и это видно в отчёте.
    """
    import model_choice
    import time as _time
    cfg = cfg or config.get_ai_config()
    fallback = cfg.get(f"{provider}_model")
    item = _auto_model_cache.get(provider)
    if item and _time.time() - item["at"] < AUTO_MODEL_TTL_SECONDS:
        cached_model = item["model"] or fallback
        if not is_model_on_cooldown(provider, cached_model):
            return cached_model

    if provider == "gemini":
        listing = await list_gemini_models(cfg.get("gemini_api_key") or "")
    else:
        listing = await list_openai_models(cfg.get("openai_api_key") or "",
                                           cfg.get("openai_api_base") or "")
    names = [m["name"] for m in listing.get("models") or []]
    usable_names = [n for n in names if not is_model_on_cooldown(provider, n)]
    chosen = model_choice.preferred(usable_names or names, fallback)
    _auto_model_cache[provider] = {"model": chosen, "at": _time.time(), "names": names,
                                   "from_list": bool(names), "error": listing.get("error")}
    return chosen


def alternatives(provider: str, chosen: Optional[str], limit: int = 2) -> List[str]:
    """Запасные модели того же провайдера: следующие подходящие из его же списка.

    Замысел запасной модели сохраняется (сбой одной не должен останавливать работу), но имена берутся
    из ответа провайдера, а не зашиваются в код: зашитые устаревают молча.
    """
    import model_choice
    item = _auto_model_cache.get(provider) or {}
    names = item.get("names") or []
    usable_names = [n for n in names if not is_model_on_cooldown(provider, n)]
    pool = usable_names if usable_names else names
    return [n for n in model_choice.candidates(pool) if n != chosen][:limit]


async def list_gemini_models(api_key: str, timeout: float = MODELS_TIMEOUT_SECONDS) -> Dict[str, Any]:
    """Модели Gemini, доступные этому ключу и умеющие генерировать ответ."""
    if not api_key:
        return {"models": [], "error": "ключ Gemini не задан"}
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return {"models": [], "error": f"Gemini ответил HTTP {resp.status}"}
                data = await resp.json()
    except Exception as e:                          # сеть, таймаут, неожиданный ответ
        return {"models": [], "error": f"{type(e).__name__}"}
    models = []
    for item in (data or {}).get("models", []):
        methods = item.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        name = str(item.get("name") or "").split("/")[-1]
        if name:
            models.append({"name": name, "title": str(item.get("displayName") or name)})
    models.sort(key=lambda m: m["name"])
    return {"models": models, "error": None}


async def list_openai_models(api_key: str, api_base: str = "",
                             timeout: float = MODELS_TIMEOUT_SECONDS) -> Dict[str, Any]:
    """Модели OpenAI (или совместимого сервиса), доступные этому ключу."""
    if not api_key:
        return {"models": [], "error": "ключ OpenAI не задан"}
    base = (api_base or "https://api.openai.com/v1").rstrip("/")
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.get(f"{base}/models",
                                   headers={"Authorization": f"Bearer {api_key}"}) as resp:
                if resp.status != 200:
                    return {"models": [], "error": f"OpenAI ответил HTTP {resp.status}"}
                data = await resp.json()
    except Exception as e:
        return {"models": [], "error": f"{type(e).__name__}"}
    models = []
    for item in (data or {}).get("data", []):
        name = str(item.get("id") or "")
        if name:
            models.append({"name": name, "title": name})
    models.sort(key=lambda m: m["name"])
    return {"models": models, "error": None}


async def call_openai_api(prompt: str, api_key: str, api_base: str, *,
                          timeout: float = DEFAULT_TIMEOUT_SECONDS, scan: bool = False,
                          model: Optional[str] = None,
                          image_bytes: Optional[bytes] = None, mime_type: str = "image/jpeg",
                          on_token: Optional[Callable[[str], Any]] = None):
    extra = {}
    if on_token is not None:
        extra["on_token"] = on_token
    if image_bytes is not None:
        return await _limited_provider_call(_call_openai_api, prompt, api_key, api_base, timeout, model,
                                            image_bytes, mime_type, scan=scan, **extra)
    return await _limited_provider_call(_call_openai_api, prompt, api_key, api_base, timeout, model, scan=scan, **extra)


class IncrementalJsonAnswerExtractor:
    """Извлекает поле 'answer' из потокового JSON-ответа LLM на лету (TG-02б).

    Модель возвращает JSON со структурой:
    {"answer": "...", "recommended_product_ids": [...], "suggested_questions": [...]}
    Этот парсер отслеживает появление ключа "answer", считывает содержимое строки, декодирует
    escape-последовательности (\\", \\n, \\r, \\t, \\\\, \\uXXXX) и передаёт очищенный текст в коллбэк
    on_delta порциями. Как только строка answer закрывается кавычкой, парсер переходит в DONE
    и игнорирует внутренние служебные поля (recommended_product_ids и т.д.).
    Если модель ответила обычным текстом без JSON, он безопасно переходит в passthrough.
    """
    def __init__(self, on_delta: Callable[[str], Any]):
        self.on_delta = on_delta
        self.buffer = ""
        self.state = "SEARCHING_KEY"  # SEARCHING_KEY -> IN_STRING -> DONE | PASSTHROUGH
        self.escape = False
        self.unicode_buf = ""
        self.in_unicode = False

    def feed(self, chunk: str) -> None:
        if not chunk or self.state == "DONE":
            return
        if self.state == "SEARCHING_KEY":
            self.buffer += chunk
            stripped = self.buffer.lstrip()
            # Если текст явно не JSON (например, модель начала ответ словами без '{')
            if stripped and not stripped.startswith("{") and len(stripped) > 20:
                self.state = "PASSTHROUGH"
                try:
                    self.on_delta(self.buffer)
                except Exception:
                    pass
                self.buffer = ""
                return
            idx = self.buffer.find('"answer"')
            if idx == -1:
                return
            colon_idx = self.buffer.find(":", idx + 8)
            if colon_idx == -1:
                return
            quote_idx = self.buffer.find('"', colon_idx + 1)
            if quote_idx == -1:
                return
            self.state = "IN_STRING"
            remaining = self.buffer[quote_idx + 1:]
            self.buffer = ""
            self._process_string_chars(remaining)
        elif self.state == "IN_STRING":
            self._process_string_chars(chunk)
        elif self.state == "PASSTHROUGH":
            try:
                self.on_delta(chunk)
            except Exception:
                pass

    def _process_string_chars(self, text: str) -> None:
        out = []
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            if self.in_unicode:
                self.unicode_buf += ch
                if len(self.unicode_buf) == 4:
                    try:
                        out.append(chr(int(self.unicode_buf, 16)))
                    except Exception:
                        out.append("?")
                    self.in_unicode = False
                    self.unicode_buf = ""
                i += 1
                continue
            if self.escape:
                self.escape = False
                if ch == '"':
                    out.append('"')
                elif ch == "\\":
                    out.append("\\")
                elif ch == "/":
                    out.append("/")
                elif ch == "n":
                    out.append("\n")
                elif ch == "r":
                    out.append("\r")
                elif ch == "t":
                    out.append("\t")
                elif ch == "u":
                    self.in_unicode = True
                    self.unicode_buf = ""
                else:
                    out.append(ch)
                i += 1
                continue
            if ch == "\\":
                self.escape = True
                i += 1
                continue
            if ch == '"':
                self.state = "DONE"
                if out:
                    try:
                        self.on_delta("".join(out))
                    except Exception:
                        pass
                return
            out.append(ch)
            i += 1
        if out:
            try:
                self.on_delta("".join(out))
            except Exception:
                pass


# Запасная цепочка на случай, когда список моделей у провайдера получить не удалось. Имена здесь
# устаревают — поэтому они последняя линия, а не первая: сначала спрашиваем провайдера (Antigravity
# предложил каскад, Claude — выбор из списка; работает и то, и другое, в этом порядке).
STATIC_GEMINI_FALLBACK = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash",
                          "gemini-flash-latest"]


async def _call_gemini_api(prompt: str, api_key: str, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
                           model: Optional[str] = None,
                           image_bytes: Optional[bytes] = None,
                           mime_type: str = "image/jpeg",
                           on_token: Optional[Callable[[str], Any]] = None) -> Optional[Dict[str, Any]]:
    """Вызов Gemini REST API через aiohttp.

    Модель приходит от вызывающего: в ручном режиме — заданная владельцем, в «Авто» — выбранная из
    списка провайдера. Если ничего не передали, работает прежний порядок с запасной цепочкой.
    Поддерживает SSE-потоковую отдачу токенов через on_token (TG-02б).
    """
    ai_cfg = config.get_ai_config()
    configured_model = model or ai_cfg.get("gemini_model") or STATIC_GEMINI_FALLBACK[0]
    if not model and ai_cfg.get("gemini_model_mode") == "manual":
        models_to_try = [configured_model]
    else:
        chain = [configured_model] + alternatives("gemini", configured_model) + STATIC_GEMINI_FALLBACK
        active_chain = [m for m in chain if not is_model_on_cooldown("gemini", m)]
        models_to_try = list(dict.fromkeys(active_chain or chain))      # без повторов, порядок сохраняется

    for model in models_to_try:
        endpoint = "streamGenerateContent?alt=sse&key=" if on_token is not None else "generateContent?key="
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:{endpoint}{api_key}"
        parts: List[Dict[str, Any]] = [{"text": prompt}]
        if image_bytes:
            import base64
            parts.append({
                "inline_data": {
                    "mime_type": mime_type or "image/jpeg",
                    "data": base64.b64encode(image_bytes).decode("ascii"),
                }
            })
        payload = {
            "contents": [
                {
                    "parts": parts
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.1,
                "maxOutputTokens": MAX_OUTPUT_TOKENS
            }
        }

        try:
            timeout = aiohttp.ClientTimeout(total=timeout_seconds, connect=min(10, timeout_seconds))
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(url, json=payload) as resp:
                    _note_call(http_status=resp.status, model=model)
                    if resp.status == 200:
                        if on_token is not None:
                            accumulated: List[str] = []
                            extractor = IncrementalJsonAnswerExtractor(on_token)
                            async for line in resp.content:
                                line_str = line.decode("utf-8", "replace").strip()
                                if not line_str.startswith("data:"):
                                    continue
                                data_part = line_str[5:].strip()
                                if not data_part:
                                    continue
                                try:
                                    event = json.loads(data_part)
                                    candidates = event.get("candidates") or []
                                    if candidates:
                                        p_list = candidates[0].get("content", {}).get("parts", [])
                                        if p_list:
                                            part_text = p_list[0].get("text", "")
                                            if part_text:
                                                accumulated.append(part_text)
                                                extractor.feed(part_text)
                                    usage = event.get("usageMetadata") or {}
                                    if usage:
                                        _note_call(input_tokens=usage.get("promptTokenCount"), output_tokens=usage.get("candidatesTokenCount"))
                                except Exception:
                                    pass
                            full_text = "".join(accumulated)
                            return _extract_json_from_text(full_text)

                        data = await resp.json()
                        usage = data.get("usageMetadata") or {}
                        _note_call(input_tokens=usage.get("promptTokenCount"), output_tokens=usage.get("candidatesTokenCount"))
                        candidates = data.get("candidates", [])
                        if candidates:
                            parts = candidates[0].get("content", {}).get("parts", [])
                            if parts:
                                text = parts[0].get("text", "").strip()
                                return _extract_json_from_text(text)
                    elif resp.status == 404:
                        print(f"[AI Service] Gemini отказал ({model}, HTTP 404) — "
                              f"модель недоступна для этого ключа, исключаем из ротации")
                        mark_model_cooldown("gemini", model, 86400)
                        _note_call(failure="http_404")
                        continue
                    elif resp.status == 429:
                        print(f"[AI Service] Gemini исчерпал квоту ({model}, HTTP 429), "
                              f"исключаем модель на 10 минут и пробуем следующую")
                        mark_model_cooldown("gemini", model, 600)
                        _note_call(failure="http_429")
                        continue
                    elif resp.status in (400, 500, 502, 503, 504):
                        print(f"[AI Service] Gemini временно недоступен ({model}, HTTP {resp.status}), пробуем следующую модель")
                        _note_call(failure=f"http_{resp.status}")
                        continue
                    else:
                        print(f"[AI Service] Ошибка Gemini API ({model}, HTTP {resp.status})")
                        _note_call(failure=f"http_{resp.status}")
                        return None
        except Exception as e:
            print(f"[AI Service] Исключение при вызове Gemini API ({model}): {type(e).__name__}")
            _note_call(failure="timeout" if isinstance(e, asyncio.TimeoutError) else "error", error=type(e).__name__)
            continue

    return None


async def _call_openai_api(prompt: str, api_key: str, api_base: str,
                           timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
                           model: Optional[str] = None,
                           image_bytes: Optional[bytes] = None,
                           mime_type: str = "image/jpeg",
                           on_token: Optional[Callable[[str], Any]] = None) -> Optional[Dict[str, Any]]:
    """Вызов OpenAI-совместимого API через aiohttp. Поддерживает streaming через on_token (TG-02б)."""
    url = f"{api_base.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    ai_cfg = config.get_ai_config()
    # Модель выбирает вызывающий: в ручном режиме — заданная владельцем, в «Авто» — выбранная из
    # списка провайдера. Зашитых запасных имён здесь больше нет: они устаревают молча.
    configured_model = model or ai_cfg.get("openai_model")
    raw_chain = ([configured_model] + alternatives("openai", configured_model)
                 if configured_model else [])
    active_chain = [m for m in raw_chain if not is_model_on_cooldown("openai", m)]
    models_to_try = list(dict.fromkeys(active_chain or raw_chain))

    if image_bytes:
        import base64
        user_content: Any = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime_type or 'image/jpeg'};base64,{base64.b64encode(image_bytes).decode('ascii')}"}}
        ]
    else:
        user_content = prompt

    for model in models_to_try:
        # Для совместимости: современные модели OpenAI (gpt-5.4, o-серия, gpt-4o) требуют
        # max_completion_tokens вместо устаревшего max_tokens.
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": "You are a helpful JSON parser for e-commerce search queries."},
                {"role": "user", "content": user_content}
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
            "max_completion_tokens": MAX_OUTPUT_TOKENS
        }
        if on_token is not None:
            payload["stream"] = True

        try:
            timeout = aiohttp.ClientTimeout(total=timeout_seconds, connect=min(10, timeout_seconds))
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(url, json=payload, headers=headers) as resp:
                    _note_call(http_status=resp.status, model=model)
                    if resp.status == 200:
                        if on_token is not None:
                            accumulated: List[str] = []
                            extractor = IncrementalJsonAnswerExtractor(on_token)
                            async for line in resp.content:
                                line_str = line.decode("utf-8", "replace").strip()
                                if not line_str.startswith("data:"):
                                    continue
                                data_part = line_str[5:].strip()
                                if data_part == "[DONE]":
                                    break
                                try:
                                    chunk = json.loads(data_part)
                                    choices = chunk.get("choices") or []
                                    delta = choices[0].get("delta", {}).get("content", "") if choices else ""
                                    if delta:
                                        accumulated.append(delta)
                                        extractor.feed(delta)
                                    usage = chunk.get("usage") or {}
                                    if usage:
                                        _note_call(input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"))
                                except Exception:
                                    pass
                            full_text = "".join(accumulated)
                            return _extract_json_from_text(full_text)

                        data = await resp.json()
                        usage = data.get("usage") or {}
                        _note_call(input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"))
                        choices = data.get("choices", [])
                        if choices:
                            content = choices[0].get("message", {}).get("content", "")
                            return _extract_json_from_text(content)
                    elif resp.status == 400:
                        # Если сервер старый и не знает max_completion_tokens, пробуем с max_tokens
                        err_text = await resp.text()
                        if "max_completion_tokens" in err_text:
                            payload_fallback = dict(payload)
                            payload_fallback.pop("max_completion_tokens", None)
                            payload_fallback["max_tokens"] = MAX_OUTPUT_TOKENS
                            async with session.post(url, json=payload_fallback, headers=headers) as resp2:
                                if resp2.status == 200:
                                    data2 = await resp2.json()
                                    choices = data2.get("choices", [])
                                    if choices:
                                        content = choices[0].get("message", {}).get("content", "")
                                        return _extract_json_from_text(content)
                        print(f"[AI Service] OpenAI отказал ({model}, HTTP 400), пробуем следующую модель")
                        _note_call(failure="http_400")
                        continue
                    elif resp.status == 404:
                        print(f"[AI Service] OpenAI модель {model} не найдена (HTTP 404), исключаем из ротации")
                        mark_model_cooldown("openai", model, 86400)
                        _note_call(failure="http_404")
                        continue
                    elif resp.status == 429:
                        print(f"[AI Service] OpenAI лимит исчерпан ({model}, HTTP 429), исключаем на 10 минут")
                        mark_model_cooldown("openai", model, 600)
                        _note_call(failure="http_429")
                        continue
                    elif resp.status in (500, 502, 503, 504):
                        print(f"[AI Service] OpenAI временно недоступен ({model}, HTTP {resp.status}), пробуем следующую модель")
                        _note_call(failure=f"http_{resp.status}")
                        continue
                    else:
                        print(f"[AI Service] Ошибка OpenAI API ({model}, HTTP {resp.status})")
                        _note_call(failure=f"http_{resp.status}")
                        return None
        except Exception as e:
            print(f"[AI Service] Ошибка OpenAI API ({model}): {type(e).__name__} (лимит ответа {timeout_seconds:g} с)")
            _note_call(failure="timeout" if isinstance(e, asyncio.TimeoutError) else "error", error=type(e).__name__)
            continue

    return None


# ---------------------------------------------------------------------------
# Локальная модель (P17-A): OpenAI-совместимый сервер в своей сети (Ollama на машине прода).
# Одна модель на все задачи; видеокарта общая для прода и стенда, поэтому одновременно идёт не больше
# LOCAL_MAX_ACTIVE запросов из процесса, остальные ждут своей очереди в пределах таймаута задачи.
# Дневной лимит вызовов существует ради денег — локальные вызовы его не расходуют (решение владельца
# 29.10.2026). Модель выгружается из видеопамяти самим Ollama через 5 минут простоя (OLLAMA_KEEP_ALIVE).
# ---------------------------------------------------------------------------

LOCAL_MAX_ACTIVE = 1
# Первый запрос после простоя заново загружает модель в видеопамять — это несколько секунд сверх ответа
LOCAL_MIN_TIMEOUT_SECONDS = 20.0


class PriorityLocalSlot:
    """Очередь к локальной модели с приоритетом для интерактивных пользовательских запросов (scan=False).
    Пользовательские поисковые запросы не должны простаивать в таймаутах позади пачек фоновой
    нормализации каталога. Фоновые задачи (scan=True) уступают очередь активному пользователю.
    """
    def __init__(self, limit: int = 1):
        self._limit = limit
        self._active = 0
        self._high_waiters: List[asyncio.Future] = []
        self._low_waiters: List[asyncio.Future] = []

    @property
    def _waiters(self):
        return self._high_waiters + self._low_waiters

    async def acquire(self, is_high_priority: bool = True):
        loop = asyncio.get_running_loop()
        if self._active < self._limit and not self._high_waiters:
            self._active += 1
            return True
        fut = loop.create_future()
        if is_high_priority:
            self._high_waiters.append(fut)
        else:
            self._low_waiters.append(fut)
        try:
            await fut
            return True
        except (asyncio.CancelledError, asyncio.TimeoutError):
            if fut.done() and not fut.cancelled():
                self.release()
            else:
                if is_high_priority and fut in self._high_waiters:
                    self._high_waiters.remove(fut)
                elif not is_high_priority and fut in self._low_waiters:
                    self._low_waiters.remove(fut)
            raise

    def release(self):
        while self._high_waiters:
            fut = self._high_waiters.pop(0)
            if not fut.done():
                fut.set_result(True)
                return
        while self._low_waiters:
            fut = self._low_waiters.pop(0)
            if not fut.done():
                fut.set_result(True)
                return
        if self._active > 0:
            self._active -= 1


_local_slots: Dict[int, PriorityLocalSlot] = {}


def _local_slot() -> PriorityLocalSlot:
    loop = asyncio.get_running_loop()
    slot = _local_slots.get(id(loop))
    if slot is None:
        slot = _local_slots[id(loop)] = PriorityLocalSlot(LOCAL_MAX_ACTIVE)
    return slot


def _local_headers(api_key: str) -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


async def call_local_api(prompt: str, api_base: str, model: str, api_key: str = "", *,
                         timeout: float = DEFAULT_TIMEOUT_SECONDS, scan: bool = False,
                         image_bytes: Optional[bytes] = None, mime_type: str = "image/jpeg",
                         on_token: Optional[Callable[[str], Any]] = None):
    """Вызов локальной модели с тем же учётом, что у платных (usage_sink, телеметрия), но без бюджета.
    Поддерживает SSE-стриминг через on_token (TG-02б).
    """
    purpose = "normalize" if scan else "user"
    info: Dict[str, Any] = {}
    token = _call_info.set(info)
    started = time.monotonic()
    budget = max(float(timeout), LOCAL_MIN_TIMEOUT_SECONDS)
    result = None
    try:
        slot = _local_slot()
        try:
            await asyncio.wait_for(slot.acquire(not scan), timeout=budget)
        except asyncio.TimeoutError:
            info["failure"] = "busy"   # GPU занят другим запросом всё время ожидания — пусть решит запасной
            return None
        try:
            # Пока ждали место, могли нажать «AI выкл» или проверка видеокарты выключила модель для игры:
            # режим проверяется ещё раз прямо перед сетевым вызовом, иначе ожидавший запрос заново загрузил
            # бы модель в видеопамять во время игры (V660-01). Это отказ до обращения к модели.
            import local_ai
            paused = local_ai.pause_reason()
            if paused:
                info["failure"] = "local_paused"
                info["paused_reason"] = paused
                return None
            remaining = max(1.0, budget - (time.monotonic() - started))
            extra = {}
            if on_token is not None:
                import inspect
                target = getattr(_call_local_api, "side_effect", None) or _call_local_api
                try:
                    sig = inspect.signature(target)
                    if "on_token" in sig.parameters or any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values()):
                        extra["on_token"] = on_token
                except Exception:
                    extra["on_token"] = on_token
            if image_bytes is not None:
                result = await _call_local_api(prompt, api_base, model, api_key, remaining,
                                               image_bytes, mime_type, **extra)
            else:
                result = await _call_local_api(prompt, api_base, model, api_key, remaining, **extra)
            return result
        finally:
            slot.release()
    finally:
        _call_info.reset(token)
        outcome = "ok" if result is not None else info.pop("failure", None) or "empty"
        info.pop("failure", None)
        duration_ms = (time.monotonic() - started) * 1000.0
        _record_ai("local", purpose, outcome, duration_ms, info)
        sink = usage_sink.get()
        if sink is not None:
            entry = {"provider": "local", "outcome": outcome, "duration_ms": duration_ms, **info}
            if outcome == "local_paused":
                entry["provider_called"] = False   # модель не вызывалась: не её ошибка и не обращение
            sink.append(entry)


async def _call_local_api(prompt: str, api_base: str, model: str, api_key: str,
                          timeout_seconds: float,
                          image_bytes: Optional[bytes] = None,
                          mime_type: str = "image/jpeg",
                          on_token: Optional[Callable[[str], Any]] = None,
                          _compacted: bool = False) -> Optional[Dict[str, Any]]:
    url = f"{api_base.rstrip('/')}/chat/completions"
    if image_bytes:
        import base64
        user_content: Any = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime_type or 'image/jpeg'};base64,{base64.b64encode(image_bytes).decode('ascii')}"}}
        ]
    else:
        user_content = prompt

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a helpful JSON parser for e-commerce search queries."},
            {"role": "user", "content": user_content},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.1,
        "max_tokens": min(MAX_OUTPUT_TOKENS, 2048) if _compacted else MAX_OUTPUT_TOKENS,
        # Без этого qwen3 сначала «рассуждает»: на стенде 43 с вместо 4 с на тот же ответ (29.10.2026)
        "reasoning_effort": "none",
    }
    if on_token is not None:
        payload["stream"] = True

    try:
        timeout = aiohttp.ClientTimeout(total=timeout_seconds, connect=min(5.0, timeout_seconds))
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, json=payload, headers=_local_headers(api_key)) as resp:
                _note_call(http_status=resp.status, model=model)
                if resp.status != 200:
                    err_body = ""
                    try:
                        err_body = (await resp.text()).strip().replace("\n", " ")[:180]
                    except Exception:
                        pass
                    if (
                        resp.status == 400
                        and not _compacted
                        and len(prompt) > 4500
                        and ("context length" in err_body.lower() or "too long" in err_body.lower())
                    ):
                        # Сжимаем середину длинного промпта (сохраняя инструкцию в начале и формат ответа в конце)
                        compact_prompt = prompt[:4800] + "\n...[часть контекста сокращена под лимит окна]...\n" + prompt[-2000:]
                        print(f"[AI Service] Промпт ({len(prompt)} симв.) превысил контекст {model}, повтор со сжатием")
                        return await _call_local_api(
                            compact_prompt, api_base, model, api_key, timeout_seconds,
                            image_bytes=image_bytes, mime_type=mime_type, on_token=on_token, _compacted=True,
                        )
                    suffix = f" — {err_body}" if err_body else ""
                    print(f"[AI Service] Локальная модель ответила HTTP {resp.status} ({model}){suffix}")
                    _note_call(failure=f"http_{resp.status}")
                    return None
                if on_token is not None:
                    accumulated: List[str] = []
                    extractor = IncrementalJsonAnswerExtractor(on_token)
                    async for line in resp.content:
                        line_str = line.decode("utf-8", "replace").strip()
                        if not line_str.startswith("data:"):
                            continue
                        data_part = line_str[5:].strip()
                        if data_part == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_part)
                            choices = chunk.get("choices") or []
                            delta = choices[0].get("delta", {}).get("content", "") if choices else ""
                            if delta:
                                accumulated.append(delta)
                                extractor.feed(delta)
                            usage = chunk.get("usage") or {}
                            if usage:
                                _note_call(input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"))
                        except Exception:
                            pass
                    full_text = "".join(accumulated)
                    parsed = _extract_json_from_text(full_text)
                    if parsed is None:
                        _note_call(failure="bad_json")
                    return parsed

                data = await resp.json(content_type=None)
    except Exception as e:                          # сервер выключен, сеть, таймаут, не JSON
        print(f"[AI Service] Локальная модель недоступна ({model}): {type(e).__name__}")
        _note_call(failure="timeout" if isinstance(e, asyncio.TimeoutError) else "error", error=type(e).__name__)
        return None
    usage = (data or {}).get("usage") or {}
    _note_call(input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"))
    choices = (data or {}).get("choices") or []
    content = (choices[0].get("message") or {}).get("content", "") if choices else ""
    parsed = _extract_json_from_text(content or "")
    if parsed is None:
        _note_call(failure="bad_json")
    return parsed


async def list_local_models(api_base: str, api_key: str = "",
                            timeout: float = MODELS_TIMEOUT_SECONDS) -> Dict[str, Any]:
    """Модели локального сервера (у Ollama /v1/models отвечает и без ключа)."""
    if not api_base:
        return {"models": [], "error": "адрес локальной модели не задан"}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.get(f"{api_base.rstrip('/')}/models", headers=_local_headers(api_key)) as resp:
                if resp.status != 200:
                    return {"models": [], "error": f"локальный сервер ответил HTTP {resp.status}"}
                data = await resp.json(content_type=None)
    except Exception as e:
        return {"models": [], "error": f"{type(e).__name__}"}
    models = [{"name": str(i.get("id")), "title": str(i.get("id"))} for i in (data or {}).get("data", []) if i.get("id")]
    models.sort(key=lambda m: m["name"])
    return {"models": models, "error": None}


async def check_local_model(api_base: str, model: str, api_key: str = "") -> Dict[str, Any]:
    """Проверка подключения из админки: модель есть на сервере и отвечает JSON. Промпт — служебный."""
    listing = await list_local_models(api_base, api_key)
    names = [m["name"] for m in listing["models"]]
    result: Dict[str, Any] = {"models": names, "error": listing["error"], "model_present": model in names,
                              "answered": False, "latency_ms": None}
    if listing["error"] or model not in names:
        return result
    started = time.monotonic()
    reply = await _call_local_api('Верни JSON {"ok": true}.', api_base, model, api_key, 60.0)
    result["latency_ms"] = round((time.monotonic() - started) * 1000)
    result["answered"] = isinstance(reply, dict)
    return result


def clean_ai_json_response(text: str) -> str:
    """Очищает текстовый ответ LLM от markdown-разметки (```json ... ```)."""
    if not text:
        return ""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _extract_json_from_text(text: str) -> Optional[Dict[str, Any]]:
    """Извлекает и парсит JSON из ответа LLM, устойчиво к тексту до и после объекта.

    Берём первую «{» и последнюю «}», а не жадное регулярное выражение: так ответ
    с пояснением модели перед JSON и после него всё равно разбирается.
    """
    if not text:
        return None

    start_idx = text.find("{")
    end_idx = text.rfind("}")
    if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
        try:
            return json.loads(text[start_idx:end_idx + 1])
        except json.JSONDecodeError:
            pass  # возможно, мусор внутри markdown-обёртки — пробуем после очистки

    cleaned = clean_ai_json_response(text)
    start_idx = cleaned.find("{")
    end_idx = cleaned.rfind("}")
    if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
        try:
            return json.loads(cleaned[start_idx:end_idx + 1])
        except json.JSONDecodeError:
            pass
    return None


def _sanitize_parsed_result(data: Dict[str, Any], original_query: str) -> Dict[str, Any]:
    """Проверяет типы и нормализует поля структурированного ответа AI."""
    clean_q = str(data.get("clean_query") or original_query).strip()
    category = data.get("category")
    if category and category not in CATALOG_CATEGORIES:
        category = None

    brand = str(data.get("brand") or "").strip() or None

    min_p = data.get("min_price")
    max_p = data.get("max_price")
    try:
        min_p = int(min_p) if min_p and int(min_p) > 0 else None
    except (ValueError, TypeError):
        min_p = None

    try:
        max_p = int(max_p) if max_p and int(max_p) > 0 else None
    except (ValueError, TypeError):
        max_p = None

    keywords = data.get("keywords") or []
    if isinstance(keywords, str):
        keywords = [k.strip() for k in keywords.split(",") if k.strip()]
    elif not isinstance(keywords, list):
        keywords = []

    neg_words = data.get("negative_keywords") or []
    if isinstance(neg_words, str):
        neg_words = [k.strip() for k in neg_words.split(",") if k.strip()]
    elif not isinstance(neg_words, list):
        neg_words = []

    sort = data.get("sort")
    if sort not in ("price_asc", "price_desc", "savings_desc"):
        sort = "price_asc"

    explanation = str(data.get("explanation") or "").strip()
    if not explanation:
        parts = []
        if category:
            parts.append(category)
        if brand:
            parts.append(f"бренд {brand}")
        if max_p:
            parts.append(f"до {max_p:,} ₸".replace(",", " "))
        explanation = "Поиск: " + ", ".join(parts) if parts else "Умный подбор по критериям"

    return {
        "clean_query": clean_q,
        "category": category,
        "brand": brand,
        "min_price": min_p,
        "max_price": max_p,
        "only_discount": bool(data.get("only_discount", False)),
        "keywords": keywords[:5],
        "negative_keywords": neg_words[:5],
        "sort": sort,
        "explanation": explanation
    }


# Сколько истории учитывать и насколько сокращать реплики
HISTORY_MAX_TURNS = 8
HISTORY_TURN_CHARS = 1500
PARSE_CONTEXT_TURN_CHARS = 400


def _dialog_block(dialog_context: Optional[str]) -> str:
    if not dialog_context:
        return ""
    return f"""
Предыдущий диалог (последние реплики, включая показанные товары):
{dialog_context}

Если текущий запрос — уточнение предыдущего («а подешевле», «а от Samsung», «а с 256 ГБ», «а что-то тише»),
сформируй САМОДОСТАТОЧНЫЙ запрос: сохрани товар, категорию и ограничения из диалога и примени изменения
из текущего сообщения. «Подешевле» — max_price ниже цен уже показанных товаров. Если текущий запрос —
новая тема, диалог не учитывай.
"""


def normalize_history(history: Any) -> List[Dict[str, str]]:
    """Последние реплики диалога в едином виде: role user/model, текст не длиннее HISTORY_TURN_CHARS."""
    turns = []
    for turn in (history or [])[-HISTORY_MAX_TURNS:]:
        if not isinstance(turn, dict) or not isinstance(turn.get("content"), str):
            continue
        role = "user" if turn.get("role") == "user" else "model"
        content = turn["content"].strip()
        if content:
            turns.append({"role": role, "content": content[:HISTORY_TURN_CHARS]})
    return turns


def history_entry_for_answer(answer: str, products: List[Dict[str, Any]]) -> str:
    """Реплика консультанта для истории: сокращенный ответ + показанные товары (для «первый», «сравни их»)."""
    text = (answer or "").strip()
    lines = []
    for i, p in enumerate(products[:6], 1):
        price = f"{int(p.get('price') or 0):,} ₸".replace(",", " ")
        lines.append(f"{i}) {p.get('title', '')} — {price} ({p.get('shop', '')})")
    tail = ("\nПоказанные товары:\n" + "\n".join(lines)) if lines else ""
    budget = HISTORY_TURN_CHARS - len(tail)
    if len(text) > budget:
        text = text[:max(0, budget - 1)].rstrip() + "…"
    return text + tail


def _format_products_for_ui(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Форматирует найденные товары в чистую структуру для карточек в Web и Telegram."""
    formatted = []
    for it in items:
        p = it.get("current_price", it.get("price", 0))
        old_p = it.get("old_price_on_site") or it.get("first_seen_price") or 0
        drop_pct = 0
        if old_p > p and p > 0:
            drop_pct = int(round((1 - p / old_p) * 100))
        formatted.append({
            "id": str(it.get("id", "")),
            "shop": it.get("shop", "Магазин"),
            "city": it.get("city", "Астана"),
            "title": it.get("title", ""),
            "category": it.get("category", ""),
            "price": p,
            "old_price": old_p if drop_pct > 0 else 0,
            "drop_pct": drop_pct,
            "url": it.get("url", "#"),
            "image_url": it.get("image_url", "")
        })
    return formatted


async def ask_ai_consultant(
    message: str,
    history: Optional[List[Dict[str, str]]] = None,
    city: str = "Все",
    on_stage: Optional[Callable[[str, int], Any]] = None,
    on_token: Optional[Callable[[str], Any]] = None
) -> Dict[str, Any]:
    """
    Интерактивный AI-консультант по покупкам (RAG) на базе Gemini Flash / OpenAI / Local:
    1. Распознает потребность пользователя и ищет в локальной базе магазинов лучшие товары.
    2. Инжектирует актуальные цены, скидки и магазины в контекст LLM.
    3. Генерирует аргументированный ответ эксперта с подборкой конкретных товаров.

    on_stage(имя, число) — необязательное уведомление о ходе работы: "search" перед выборкой из базы,
    "generate" с числом найденных предложений перед обращением к модели. Ошибка в нём ответу не мешает.
    on_token(текст_дельта) — потоковая передача текста поля 'answer' для живых черновиков в Telegram (TG-02б).
    """
    def stage(name: str, count: int = 0) -> None:
        if on_stage:
            try:
                on_stage(name, count)
            except Exception:
                pass

    clean_msg = message.strip()
    if not clean_msg:
        return {
            "answer": "Пожалуйста, задайте вопрос о товаре или покупке (например: *«Посоветуй игровой ноутбук до 350к»* или *«Какой iPhone сейчас выгоднее купить?»*).",
            "products": [],
            "suggested_questions": [
                "Подбери игровой ноутбук до 400 000 ₸",
                "Какой iPhone сейчас выгоднее брать?",
                "Посоветуй хороший телевизор 55 дюймов",
                "Что лучше: RTX 4060 или RX 7600?"
            ]
        }

    creds = _get_api_credentials()
    if not creds.get("has_ai") or not creds.get("ai_search_enabled", True):
        # Fallback без ключа: ищем напрямую в базе и даем простой ответ
        from search_engine import search_in_database
        found = search_in_database(clean_msg, city=city)
        return {
            "answer": (
                "⚠️ **AI-сервис не настроен** (не задан `GEMINI_API_KEY` в Настройках).\n\n"
                "Вот что нашлось в базе данных по вашему запросу:"
                if found else
                "⚠️ **AI-сервис не настроен**. Перейдите в раздел **Настройки** и укажите бесплатный Google Gemini API Key."
            ),
            "products": _format_products_for_ui(found[:6]),
            "suggested_questions": []
        }

    turns = normalize_history(history)
    parse_context = "\n".join(
        f"{'Пользователь' if t['role'] == 'user' else 'Консультант'}: {t['content'][:PARSE_CONTEXT_TURN_CHARS]}"
        for t in turns
    ) or None

    # 1. Извлекаем критерии поиска; уточняющий вопрос разбирается с учетом предыдущего диалога
    parsed = await parse_natural_query(clean_msg, current_city=city, force=True, dialog_context=parse_context)
    search_query = parsed.get("clean_query", clean_msg) if parsed else clean_msg
    cat = parsed.get("category") if parsed else None
    min_p = parsed.get("min_price") if parsed else None
    max_p = parsed.get("max_price") if parsed else None
    only_disc = parsed.get("only_discount", False) if parsed else False

    # 2. Выборка товаров из базы данных
    stage("search")
    from search_engine import search_in_database
    db_items = search_in_database(
        query=search_query,
        city=city,
        category=cat or "Все",
        min_price=min_p,
        max_price=max_p,
        only_discount=only_disc,
        sort_by="price_asc"
    )

    if not db_items:
        return {"answer": "По вашим условиям товары не найдены. Попробуйте изменить бюджет, город или категорию.",
                "products": [], "suggested_questions": [], "query_used": search_query}

    top_items = db_items[:12]
    stage("generate", len(db_items))

    # 3. Подготовка контекста товаров для промпта
    context_lines = []
    for idx, it in enumerate(top_items, 1):
        price_val = it.get('current_price', 0)
        price_str = f"{price_val:,} ₸".replace(',', ' ')
        old_price = it.get('old_price_on_site') or it.get('first_seen_price') or 0
        discount_str = ""
        if old_price > price_val:
            pct = int((1 - price_val / old_price) * 100)
            discount_str = f" (Скидка -{pct}%, была {old_price:,} ₸)".replace(',', ' ')
        context_lines.append(
            f"[{idx}] ID: {it['id']} | Товар: {it['title']} | Магазин: {it['shop']} | Город: {it.get('city', 'Астана')} | Цена: {price_str}{discount_str}"
        )
    catalog_context = "\n".join(context_lines) if context_lines else "В базе данных пока нет точных совпадений по этому запросу."

    # 4. История диалога (если передана)
    history_lines = [
        f"{'Пользователь' if t['role'] == 'user' else 'Консультант'}: {t['content']}" for t in turns
    ]
    dialog_context = "\n".join(history_lines) if history_lines else "Диалог только начат."

    # 5. Формирование промпта консультанта
    prompt = f"""
Ты — персональный AI-консультант сервиса KZ Price Hunter (Казахстан).
Твоя цель — помочь пользователю выбрать оптимальный товар, сравнить варианты, указать на подводные камни и посоветовать, где купить выгоднее всего.

АКТУАЛЬНЫЕ ДАННЫЕ ИЗ МАГАЗИНОВ КАЗАХСТАНА (Kaspi, DNS, Белый Ветер, Лемана ПРО, Arbuz, 12 Месяцев, Мечта, Sulpak и др.):
{catalog_context}

ПРЕДЫДУЩИЙ ДИАЛОГ:
{dialog_context}

ТЕКУЩИЙ ВОПРОС ПОЛЬЗОВАТЕЛЯ: "{clean_msg}"
ГОРОД ПОЛЬЗОВАТЕЛЯ: "{city}"

ТРЕБОВАНИЯ К ОТВЕТУ:
0. Это продолжение одного разговора. Если вопрос уточняет предыдущий («он», «первый вариант», «сравни их», «а подешевле»),
   отвечай в контексте ПРЕДЫДУЩЕГО ДИАЛОГА и показанных там товаров, не начинай тему заново.
1. Отвечай дружелюбно, профессионально и по делу. Используй Markdown (жирный шрифт, списки, выделения).
2. Опирайся на реальные товары и цены из списка выше: называй точные цены в тенге (₸) и конкретный магазин с лучшим предложением.
3. Если пользователь выбирает между несколькими устройствами, кратко сравни плюсы и минусы каждого.
4. В поле "recommended_product_ids" укажи ID от 1 до 5 лучших товаров из списка выше, которые ты рекомендуешь рассмотреть.
5. В поле "suggested_questions" предложи 2-3 логичных коротких вопроса, которые пользователь может задать дальше.

СТРОГО ОТВЕТЬ В ФОРМАТЕ JSON:
{{
  "answer": "Подробный структурированный ответ консультанта в Markdown...",
  "recommended_product_ids": ["...", "..."],
  "suggested_questions": ["...", "..."]
}}
"""

    gemini_key = creds.get("gemini_api_key")
    openai_key = creds.get("openai_api_key")
    openai_base = creds.get("openai_api_base", "https://api.openai.com/v1")

    # Через роутер: задача «консультант» принадлежит людям, у неё свой бюджет, политика и учёт (P08 H02)
    import ai_router
    try:
        routed = await ai_router.run("consultant", prompt, config=creds,
                                     validate=lambda v: v if isinstance(v, dict) else None,
                                     on_token=on_token)
        res = routed["result"]
    except ai_router.AIUnavailable:
        res = None

    if res and isinstance(res, dict) and isinstance(res.get("answer"), str) and res["answer"].strip():
        # Ответ AI — недоверенные данные: строгая форма и длина; карточки только из БД (M10)
        answer = res["answer"].strip()[:MAX_ANSWER_CHARS]
        raw_ids = res.get("recommended_product_ids")
        rec_ids = {str(x) for x in raw_ids[:10]} if isinstance(raw_ids, list) else set()
        rec_products = [it for it in top_items if str(it["id"]) in rec_ids]
        if not rec_products:
            rec_products = top_items[:4]
        raw_questions = res.get("suggested_questions")
        questions = [q.strip()[:MAX_SUGGESTION_CHARS] for q in (raw_questions if isinstance(raw_questions, list) else [])
                     if isinstance(q, str) and q.strip()][:MAX_SUGGESTIONS]

        ui_products = _format_products_for_ui(rec_products)
        return {
            "answer": answer,
            "history_turn": history_entry_for_answer(answer, ui_products),
            "products": ui_products,
            "suggested_questions": questions or [
                "Где сейчас самая низкая цена?",
                "Есть ли варианты со скидкой?",
                "Какие главные минусы у этой модели?"
            ],
            "query_used": search_query
        }

    # Fallback при сбое генерации
    answer_fallback = "Я проанализировал ваш запрос по каталогам магазинов Казахстана.\n\n"
    if top_items:
        best = top_items[0]
        p_val = best.get('current_price', 0)
        answer_fallback += f"Лучшее предложение в базе: **{best['title']}** в магазине **{best['shop']}** за **{p_val:,} ₸**.\n\nНиже представлена подборка подходящих вариантов:".replace(',', ' ')
    else:
        answer_fallback += "К сожалению, по точному запросу сейчас нет предложений в наличии. Попробуйте уточнить модель или ценовой диапазон."

    fallback_products = _format_products_for_ui(top_items[:4])
    return {
        "answer": answer_fallback,
        "history_turn": history_entry_for_answer(answer_fallback, fallback_products),
        "products": fallback_products,
        "suggested_questions": [
            "Покажи товары со скидкой",
            "Посоветуй альтернативы",
            "Поиск по всем городам"
        ],
        "query_used": search_query
    }


async def normalize_product_titles_batch(
    titles: List[str],
    *,
    for_scan: bool = False,
    max_ai_calls: Optional[int] = None,
) -> Dict[str, str]:
    """Пакетная AI-нормализация наименований товаров для консервативного сопоставления между магазинами.

    Порядок: постоянный кэш SQLite → эвристика `extract_canonical_key` → AI (по 20 названий за вызов).
    Возвращает { название: ключ } для распознанных, { название: "" } для отправленных в AI без результата.
    Названия, до которых AI не дошел (лимит вызовов, бюджет), в ответе отсутствуют — их можно передать позже.

    for_scan=True — фоновая нормализация при обходе: отдельный урезанный лимит вызовов и резерв
    для пользовательских запросов. Названия, уже отправленные в AI за последние AI_RETRY_DAYS дней,
    повторно не отправляются, поэтому неудачи не расходуют квоту при каждом обходе.
    """
    from model_matching import extract_canonical_key
    from database import (get_cached_canonical_keys_batch, save_cached_canonical_keys_batch,
                          get_recent_ai_attempts, record_ai_attempts)

    unique = list(dict.fromkeys(t for t in titles if t and t.strip()))
    results: Dict[str, str] = dict(await asyncio.to_thread(get_cached_canonical_keys_batch, unique))
    heuristic: Dict[str, str] = {}
    missing_for_ai: List[str] = []

    for t in unique:
        if t in results:
            continue
        heur = extract_canonical_key(t)
        if heur:
            results[t] = heur
            heuristic[t] = heur
        else:
            missing_for_ai.append(t)

    # Найденные эвристикой ключи сохраняются в постоянный кэш
    if heuristic:
        await asyncio.to_thread(save_cached_canonical_keys_batch, heuristic)
    if not missing_for_ai:
        return results

    creds = _get_api_credentials()
    if not creds["has_ai"] or not creds["ai_search_enabled"]:
        return results

    # Недавние неудачи не повторяем
    recent = await asyncio.to_thread(get_recent_ai_attempts, missing_for_ai, AI_RETRY_DAYS)
    for t in missing_for_ai:
        if t in recent:
            results[t] = ""
    missing_for_ai = [t for t in missing_for_ai if t not in recent]
    if not missing_for_ai:
        return results

    # Формируем компактный пакетный промпт (до 20 товаров)
    system_prompt = (
        "Ты эксперт по каталогам товаров, техники и потребительских цен в Казахстане. "
        "Твоя задача — извлечь канонический идентификатор модели (canonical_key) для каждого товара.\n"
        "Формат canonical_key: '<brand>:<model_or_family>:<capacity_or_spec>' (только латиница в нижнем регистре, цифры, дефисы и двоеточия).\n"
        "Игнорируй артикулы магазинов в скобках, слова 'смартфон', 'ноутбук', цвета, маркетинг и гарантию.\n"
        "Примеры:\n"
        "- 'Смартфон Apple iPhone 15 128Gb черный' -> 'apple:iphone 15:128gb'\n"
        "- 'Samsung Galaxy S24 Ultra 12/256GB' -> 'samsung:galaxy s24 ultra:256gb'\n"
        "- 'Видеокарта Palit GeForce RTX 4060 Dual 8GB' -> 'palit:rtx 4060:8gb'\n"
        "- 'Монитор 27\" LG UltraGear 27GP850-B' -> 'lg:27gp850:27'\n"
        "- 'Телевизор Samsung 55CU7100 4K' -> 'samsung:55cu7100:55'\n\n"
        "Ответь строго в формате JSON:\n"
        "{\n"
        "  \"items\": [\n"
        "    {\"title\": \"исходное название\", \"canonical_key\": \"бренд:модель:память\"}\n"
        "  ]\n"
        "}"
    )

    # Стандарт ключа (P17-C): k2 — модель извлекает поля, ключ собирает product_key.py одинаково для любой модели
    standard = str(creds.get("ai_key_standard") or "v1")
    if standard == "k2":
        system_prompt = K2_NORMALIZE_PROMPT

    calls = 0
    for i in range(0, len(missing_for_ai), 20):
        if max_ai_calls is not None and calls >= max_ai_calls:
            break
        chunk = missing_for_ai[i:i + 20]
        # Названия приходят с сайтов магазинов: в них может оказаться текст, адресованный модели.
        # Поэтому они вставляются как размеченный блок данных, а не как часть указаний (P08).
        import ai_router
        user_prompt = ("Нормализуй товары, перечисленные в блоке данных ниже.\n"
                       + ai_router.untrusted_block("\n".join(f"- {t}" for t in chunk), "НАЗВАНИЯ"))
        full_prompt = system_prompt + "\n\n" + user_prompt

        # Через роутер: у задачи «нормализация» свой бюджет, запрет запасного провайдера и учёт (P08 H02)
        ai_res, attempted, provider, used_model = None, False, None, None
        try:
            routed = await ai_router.run("normalize", full_prompt, config=creds, validate=_normalize_reply)
            ai_res, attempted = routed["result"], True
            provider, used_model = routed.get("provider"), routed.get("model")
        except ai_router.AIUnavailable:
            attempted = True
        calls += 1

        if ai_res is None and attempted and for_scan and _budget_exhausted():
            # Бюджет исчерпан — вызова по сути не было: оставляем названия на потом, не помечая попыткой
            break

        new_cached = _normalize_items(ai_res, chunk, standard, provider, used_model)
        # Локальная ответила, но часть названий «не поняла» (нет ключа или пустышка) — эти названия
        # досылаются платной модели в рамках бюджета, как и весь вызов при сбое локальной (P17-A).
        # Явный выбор «только локальная» — без досылки: обходить решение администратора нельзя.
        leftovers = [t for t in chunk if t not in new_cached]
        paid = {**creds, "has_local": False, "local_api_base": "", "local_model": "",
                "has_ai": bool(creds.get("gemini_api_key") or creds.get("openai_api_key"))}
        if (provider == ai_router.LOCAL and leftovers and paid["has_ai"]
                and creds.get("ai_provider", "auto") == "auto"
                and (max_ai_calls is None or calls < max_ai_calls)):
            retry_prompt = system_prompt + "\n\n" + (
                "Нормализуй товары, перечисленные в блоке данных ниже.\n"
                + ai_router.untrusted_block("\n".join(f"- {t}" for t in leftovers), "НАЗВАНИЯ"))
            try:
                # Досылка — продолжение после частичного отказа локальной: в учёте это переход (V660-02)
                retried = await ai_router.run("normalize", retry_prompt, config=paid, validate=_normalize_reply,
                                              fallback_from=ai_router.LOCAL)
                new_cached.update(_normalize_items(retried["result"], leftovers, standard,
                                                   retried.get("provider"), retried.get("model")))
                calls += 1   # досылка, которая не состоялась (бюджет, сбой), не отнимает вызов у локальной
            except ai_router.AIUnavailable:
                pass
        results.update(new_cached)
        if new_cached:
            await asyncio.to_thread(save_cached_canonical_keys_batch, new_cached)

        # Теневой режим на проде (P17-C5): если основная модель — платная (Gemini/OpenAI, local_normalize_enabled=False),
        # основная модель действительно ответила (provider не None), а локальная доступна и не отключена,
        # параллельно в фоне запрашиваем поля у локальной модели, сравниваем с ключом основной и пишем в normalize_shadow.
        # При отказе основной (provider=None) сравнивать не с чем; при local_normalize_enabled=True fallback на платную
        # означает, что локальная только что не ответила — повторный удар в неё лишь плодит failed/missing.
        if (provider and provider != ai_router.LOCAL and not creds.get("local_normalize_enabled")
                and creds.get("has_local") and creds.get("local_api_base")
                and creds.get("local_model")):
            import local_ai
            if not local_ai.pause_reason():
                asyncio.create_task(_run_shadow_normalize(chunk, creds, new_cached, standard))

        # Все названия пакета помечаются попыткой: без ключа они не уйдут в AI еще AI_RETRY_DAYS дней
        await asyncio.to_thread(record_ai_attempts, chunk)
        for t in chunk:
            results.setdefault(t, "")

    return results


def _normalize_reply(value):
    """Проверка ответа нормализации для роутера: нужен объект со списком items."""
    return value if isinstance(value, dict) and isinstance(value.get("items"), list) else None


def _normalize_items(ai_res, chunk: List[str], standard: str = "v1", provider: Optional[str] = None,
                     model: Optional[str] = None) -> Dict[str, str]:
    """Ключи из ответа нормализации только для названий этого пакета.

    v1: модель пишет строку ключа; заглушки «0»/«none» приводятся к «null», пустышка вместо бренда или модели
    отвергается (P17-A). k2: модель возвращает поля, ключ собирает product_key.build_key, а сами поля
    сохраняются в title_fields — ключи можно пересобрать без повторных вызовов модели (P17-C).
    Ответ AI — недоверенные данные в обоих случаях.
    """
    found: Dict[str, str] = {}
    if not (isinstance(ai_res, dict) and isinstance(ai_res.get("items"), list)):
        return found
    if standard == "k2":
        import hashlib
        import product_key
        from database import (save_title_fields_batch, find_titles_by_articles,
                              save_title_articles_batch, enqueue_disputed_pair, get_pair_decisions)
        fields = {item["title"]: {k: item.get(k) for k in product_key.FIELDS_SCHEMA}
                  for item in ai_res["items"] if isinstance(item, dict) and item.get("title") in chunk}
        if not fields:
            return {}
        save_title_fields_batch(fields, product_key.KEY_VERSION, provider, model)
        articles = set()
        for f in fields.values():
            for art in product_key.article_tokens(f):
                articles.add(art)
        existing = find_titles_by_articles(articles) if articles else []
        # Сохранённые вердикты третьего источника: «разные» запрещает связь по артикулу (P17C-01)
        keys = product_key.resolve_keys_with_articles(fields, existing, pair_verdicts=get_pair_decisions,
                                                      on_disputed=enqueue_disputed_pair)
        article_rows = []
        for t, k in keys.items():
            if not k:
                continue
            th = hashlib.sha256(t.strip().encode("utf-8")).hexdigest()
            for art in product_key.article_tokens(fields.get(t)):
                article_rows.append((art, th, k))
        if article_rows:
            save_title_articles_batch(article_rows)
        return {t: k for t, k in keys.items() if k}
    for item in ai_res["items"]:
        if not isinstance(item, dict):
            continue
        orig = item.get("title")
        ckey = normalize_ai_canonical_key(item.get("canonical_key"))
        if orig in chunk and ckey:
            found[orig] = ckey
    return found


# Подсказка нормализации по стандарту ключа k2 (P17-C): только поля, строку ключа собирает код
K2_NORMALIZE_PROMPT = (
    "Ты эксперт по каталогам товаров, техники и потребительских товаров в Казахстане. "
    "Для каждого товара извлеки поля, по которым один и тот же товар узнаётся в разных магазинах.\n"
    "Поля:\n"
    "- brand: бренд производителя как на упаковке (латиницей, если он так пишется); null, если бренда нет;\n"
    "- model: серия и номер модели производителя БЕЗ бренда, цвета, типа товара, исполнения, артикула и "
    "маркетинга («Galaxy S24 Ultra», «RTX 4060», «Ryzen 5 3500X», «B850 Pro RS»); если у товара нет названия модели, "
    "а есть только тип/описание («Брюки женские», «Сандалии», «Туалет», «Коврик», «Игровой набор») и артикул — "
    "в model пиши null, а код — в sku;\n"
    "- sku: артикул или код модели производителя (не артикул магазина в скобках); null, если нет;\n"
    "- edition: исполнение внутри модели — Gaming, Dual, OC, Edition, ревизия V2/V3 и т. п.; null, если нет;\n"
    "- variants: только характеристики, отличающие варианты одной модели: память, объём, диагональ экрана, "
    "вес или объём упаковки, мощность, ёмкость аккумулятора. НЕ габариты, НЕ частоты, НЕ числа из названия модели. Каждая — {\"value\": число, \"unit\": одна из "
    "гб, тб, мб, мм, см, м, л, мл, г, кг, дюйм, вт, мач, шт, гц}. Пустой список, если нет;\n"
    "- unbranded: true, если у товара нет бренда.\n"
    "Не выдумывай: чего нет в названии — null. Цвет в поля не попадает.\n"
    "Примеры:\n"
    "- «Смартфон Apple iPhone 15 128Gb черный» → {\"brand\": \"Apple\", \"model\": \"iPhone 15\", \"sku\": null, "
    "\"edition\": null, \"variants\": [{\"value\": 128, \"unit\": \"гб\"}], \"unbranded\": false}\n"
    "- «Видеокарта Afox GeForce RTX 4060 Gaming Dual 8GB (AF4060-8GD6H4)» → {\"brand\": \"Afox\", \"model\": \"RTX 4060\", "
    "\"sku\": \"AF4060-8GD6H4\", \"edition\": \"Gaming Dual\", \"variants\": [{\"value\": 8, \"unit\": \"гб\"}], "
    "\"unbranded\": false}\n"
    "- «Телевизор Samsung 55CU7100 4K» → {\"brand\": \"Samsung\", \"model\": \"CU7100\", \"sku\": \"55CU7100\", "
    "\"variants\": [{\"value\": 55, \"unit\": \"дюйм\"}], \"unbranded\": false}\n"
    "- «Кондиционер для белья Vernel Max свежий бриз 0,96 л» → {\"brand\": \"Vernel\", \"model\": \"Max свежий бриз\", "
    "\"sku\": null, \"variants\": [{\"value\": 0.96, \"unit\": \"л\"}], \"unbranded\": false}\n"
    "- «Стремянка (6 ступеней)» → {\"brand\": null, \"model\": null, \"sku\": null, \"variants\": [], \"unbranded\": true}\n\n"
    "Ответь строго JSON: {\"items\": [{\"title\": \"исходное название\", \"brand\": ..., \"model\": ..., "
    "\"sku\": ..., \"variants\": [...], \"unbranded\": ...}]}"
)


async def _run_shadow_normalize(chunk: List[str], creds: Dict[str, Any],
                                primary_cached: Dict[str, str], standard: str) -> None:
    """Фоновая теневая нормализация локальной моделью (P17-C5, аудит C45-02/04/05/07).

    Поля и ключи тени лежат отдельно (title_fields_shadow): рабочие поля, артикулы, ключи и группы она не меняет.
    Каждое запланированное название получает исход в normalize_shadow, сбой тоже, поэтому охват виден.
    Расхождения групп в обе стороны ставятся в очередь спорных пар. Ошибки не затрагивают основной конвейер."""
    import database
    done = set()

    def mark(kinds, pk="", sk=""):
        for t, kind in kinds.items():
            done.add(t)
            database.record_normalize_shadow(kind, pk, sk, t)

    try:
        import local_ai
        import product_key

        for t in chunk:
            database.record_normalize_shadow("scheduled", "", "", t)
        base, model = creds.get("local_api_base") or "", creds.get("local_model") or ""
        if not base or not model:
            mark({t: "unconfigured" for t in chunk})
            return

        reply = await _shadow_fields(chunk, base, model, creds.get("local_api_key") or "")
        if reply is None:
            mark({t: "paused" if local_ai.pause_reason() else "failed" for t in chunk})
            return
        if not isinstance(reply, dict):
            mark({t: "invalid" for t in chunk})
            return
        mark({t: "missing" for t in chunk if t not in reply})
        fields = {t: f for t, f in reply.items() if t in chunk}
        await asyncio.to_thread(_shadow_compare, chunk, fields, primary_cached, model, mark)
        neighbours = await asyncio.to_thread(_shadow_enqueue, chunk, fields, primary_cached)
        if neighbours:
            # Сосед по группе без полей: без них проверить пару нельзя, а старые названия v1 полей не имеют (C45-05)
            found = await _shadow_fields(neighbours, base, model, creds.get("local_api_key") or "")
            if isinstance(found, dict) and found:
                await asyncio.to_thread(database.save_shadow_fields_batch, found,
                                        {t: product_key.build_key(f, t) for t, f in found.items()},
                                        product_key.KEY_VERSION, "local", model)
    except Exception as e:
        # Теневой режим никогда не должен поднимать исключение наружу
        print(f"[Shadow Normalize] Сбой теневой нормализации: {type(e).__name__}")
        mark({t: "failed" for t in chunk if t not in done})


async def _shadow_fields(titles: List[str], base: str, model: str, key: str):
    """Поля локальной модели: {название: поля}, None — модель не ответила, False — ответ не того вида."""
    import ai_router
    import product_key
    prompt = (K2_NORMALIZE_PROMPT + "\n\n"
              + "Нормализуй товары, перечисленные в блоке данных ниже.\n"
              + ai_router.untrusted_block("\n".join(f"- {t}" for t in titles), "НАЗВАНИЯ"))
    reply = await call_local_api(prompt, base, model, key, timeout=60.0, scan=True)
    if reply is None:
        return None
    if not (isinstance(reply, dict) and isinstance(reply.get("items"), list)):
        return False
    allowed = set(titles)
    # Неполный элемент ответа — «missing» в учёте, а не сравнение с пустым ключом (C45R-02)
    return {item["title"]: {k: item.get(k) for k in product_key.FIELDS_SCHEMA}
            for item in reply["items"] if isinstance(item, dict) and item.get("title") in allowed
            and product_key.fields_usable(item)}


def _shadow_compare(chunk, fields, primary_cached, model, mark) -> None:
    """Теневой ключ собирается тем же кодом и той же связью по артикулам, что основной, но по теневым данным."""
    import database
    import product_key
    articles = {a for f in fields.values() for a in product_key.article_tokens(f)}
    keys = product_key.resolve_keys_with_articles(fields, database.shadow_items_by_articles(articles),
                                                  pair_verdicts=database.get_pair_decisions)
    database.save_shadow_fields_batch(fields, keys, product_key.KEY_VERSION, "local", model)
    for t in chunk:
        if t not in fields:
            continue
        pk, sk = primary_cached.get(t) or "", keys.get(t) or ""
        if pk and sk:
            mark({t: product_key.compare_keys(pk, sk)}, pk, sk)
        elif pk:
            mark({t: "shadow_empty"}, pk)
        elif sk:
            mark({t: "primary_empty"}, "", sk)
        else:
            mark({t: "both_empty"})


def _shadow_enqueue(chunk, fields, primary_cached) -> List[str]:
    """Спорные пары по расхождению групп: один основной ключ при разных теневых (подозрение на склейку) и один
    теневой при разных основных (пропущенное совпадение). Возвращает соседей без полей (их надо запросить)."""
    import database
    import product_key
    shadow = database.shadow_keys_for_titles(fields)
    need_fields = set()
    for t in fields:
        pk, sk = primary_cached.get(t) or "", shadow.get(t) or ""
        if not sk:
            continue
        pairs = []
        if pk and product_key.compare_keys(pk, sk) == "mismatch":
            others = [o for o in database.titles_with_canonical_key(pk, limit=5) if o != t]
            known = database.shadow_keys_for_titles(others)
            pairs += [(o, f"shadow_mismatch:split {pk} vs {sk}") for o in others if known.get(o) != sk]
        others = [o for o in database.titles_with_shadow_key(sk, limit=5) if o != t]
        current = database.get_cached_canonical_keys_batch(others)
        pairs += [(o, f"shadow_mismatch:missed {pk} vs {current.get(o)}") for o in others
                  if (primary_cached.get(o) or current.get(o)) != pk]
        for other, reason in pairs:
            database.enqueue_disputed_pair(t, other, reason)
            need_fields.add(other)
    have = database.get_title_fields_with_source(need_fields)
    return sorted(t for t in need_fields if t not in have)[:20]


def _budget_exhausted() -> bool:
    """Исчерпан ли бюджет фоновой нормализации (проверка без расхода лимита)."""
    now = time.monotonic()
    calls = _scan_limiter._calls.get("scan") or []
    recent = [c for c in calls if now - c <= _scan_limiter.period]
    return (_provider_active >= SCAN_MAX_ACTIVE or len(recent) >= _scan_limiter.max_calls
            or not daily_budget_allows(scan=True))


async def get_or_normalize_title(title: str) -> Optional[str]:
    """Быстрое получение канонического ключа для одного названия (кэш -> эвристика -> AI)."""
    if not title:
        return None
    res = await normalize_product_titles_batch([title])
    return res.get(title)


async def classify_categories_batch_ai(categories: List[Dict[str, Any]]) -> Dict[int, str]:
    """Пакетная классификация списка неразобранных категорий в родительские мастер-группы каталога.
    Использует:
    1. Расширенную эвристику (determine_category_and_master) для мгновенного и бесплатного сопоставления.
    2. AI (Gemini / OpenAI) для оставшихся неразобранных категорий.
    3. Детерминированный fallback.
    """
    if not categories:
        return {}

    from config import MASTER_CATEGORIES
    from search_engine import determine_category_and_master

    results: Dict[int, str] = {}
    remaining_for_ai: List[Dict[str, Any]] = []

    # 1. Быстрая эвристика по названиям и запросам
    for cat in categories:
        cid = cat.get("id")
        if not cid:
            continue
        cname = cat.get("name", "")
        cquery = cat.get("query", "")
        _, m_id = determine_category_and_master(title="", query=cquery, raw_category=cname)
        if m_id and m_id in MASTER_CATEGORIES:
            results[cid] = m_id
        else:
            remaining_for_ai.append(cat)

    if not remaining_for_ai:
        return results

    # 2. Попытка классификации через AI
    creds = _get_api_credentials()
    gemini_key = creds.get("gemini_api_key")
    openai_key = creds.get("openai_api_key")
    openai_base = creds.get("openai_api_base")

    if (gemini_key or openai_key) and daily_budget_allows(scan=False):
        valid_groups_info = "\n".join(
            [f"- \"{gid}\": {g['name']} ({g.get('description', '')})" for gid, g in MASTER_CATEGORIES.items()]
        )
        cats_to_classify = "\n".join(
            [f"- ID {c['id']}: Название: \"{c.get('name', '')}\", Исходный запрос: \"{c.get('query', '')}\"" for c in remaining_for_ai]
        )

        prompt = f"""Ты эксперт по категоризации товаров в маркетплейсах Казахстана (Kaspi, Arbuz, Zeta, DNS, MasterOK).
Твоя задача — сопоставить каждую подкатегорию с ОДНИМ наиболее подходящим идентификатором родительской мастер-группы (master_category).

Список доступных master_category:
{valid_groups_info}

Список категорий для распределения:
{cats_to_classify}

Ответь СТРОГО в формате JSON без markdown и пояснений:
{{
  "mappings": [
    {{"id": 1, "master_category": "smartphones"}}
  ]
}}
"""
        # Через роутер: у классификации категорий своя политика (фоновая задача проекта) и учёт (P08 H02)
        import ai_router
        parsed = None
        try:
            routed = await ai_router.run("category_classify", prompt, config=creds,
                                         validate=lambda v: v if isinstance(v, dict) and "mappings" in v else None)
            parsed = routed["result"]
        except ai_router.AIUnavailable:
            parsed = None
        except Exception as e:
            print(f"[AI Service] Ошибка при AI-классификации категорий: {type(e).__name__}")

        if parsed and isinstance(parsed, dict) and "mappings" in parsed:
            for item in parsed["mappings"]:
                try:
                    c_id = int(item.get("id"))
                    m_cat = str(item.get("master_category", "")).strip()
                    if m_cat in MASTER_CATEGORIES:
                        results[c_id] = m_cat
                except Exception:
                    pass

    # 3. Fallback для тех, кто так и остался не классифицирован
    for cat in remaining_for_ai:
        cid = cat.get("id")
        if cid not in results:
            q_lower = (cat.get("query", "") + " " + cat.get("name", "")).lower()
            if "акци" in q_lower or "скидк" in q_lower:
                results[cid] = "actions"
            else:
                results[cid] = "household"

    return results

