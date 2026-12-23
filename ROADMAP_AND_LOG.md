# 📌 Трекер проекта: KZ Price Hunter

## 23.12.2026 — 6.98.0: Закрытие аудита P2 (вынос CSS/JS, SSR `/product/<id>`, XSS-аудит, отказ от внешней гео-IP)

- `web/server.py`, `auth.py`: рантайм-разделение монолита на `/assets/app.<hash>.css` (`25.6 КБ` gzip, `immutable`) и `/assets/app.<hash>.js` (`102.7 КБ` gzip, `immutable`), HTML главной снижен с `706 КБ` до `98 КБ` (`20.8 КБ` gzip).
- `web/server.py`: серверный SSR/prerender карточек `/product/<id>` (`<title>`, `<h1>`, OG `product`, canonical, JSON-LD `Product` + `AggregateOffer`).
- `web/templates/search_first.html`: удалены клиентские запросы к `ipwho.is` / `get.geojs.io` / `ipapi.co` (переведено на серверный `/api/me` `detected_city`), проверены все 113 `innerHTML`.
- Независимая живая приёмка `v6.98.0` пройдена (P0 + P1 + P2 закрыты, кроме внешнего nginx-редиректа `P0-1`).

## 23.12.2026 — 6.97.0–6.97.1: Закрытие аудита P0–P1 (gzip HTML, robots/sitemap, OG/JSON-LD, 1 H1, 404/favicon/manifest, кэш `/api/deals`, CSP)

- `web/server.py`, `auth.py`, `web/templates/search_first.html`: gzip HTML, `/robots.txt`, `/sitemap.xml` (306 URL), `/favicon.ico`, `/manifest.json`, кастомная страница 404, 1 `<h1>`, OG/Twitter/JSON-LD, `deals_cache` (`2.49 с → 0.06 с`), `CSP Report-Only` + `Permissions-Policy`.

## 20.12.2026 — 6.95.0–6.96.2: Витринная уценка (`OPEN_BOX`), ускорение вкладок/карточек/поиска, расширение склейки и очистка каталога

- Подключены 22 официальных раздела уценки Белого Ветра (`OPEN_BOX`) с описанием дефекта, предупреждающим баннером и строгой изоляцией фото предложения.
- Ускорены вкладки каталога (`22.9 с → 2 мс` с `json_each` и фоновым прогревом `browse_cache_warmer_worker`), карточки товара (`1.91 с → 13 мс` за счёт `idx_oph_product` + `UNION ALL`) и текстовый поиск (`preview` `1.63 с → 50 мс`).
- Расширен `domain/mpn_matcher.py` (планшеты, смарт-часы, приставки, SSD; `4 185` мультимагазинных карточек), очищены аксессуары в основных разделах (225), мусорные модели (881) и корневые категории (2 713 товаров).

## 20.12.2026 — 6.89.3–6.94.2: Размеры (муж/жен + ГОСТ-калькулятор), 12 новых подкатегорий, ИИ-склейка и быстрые фильтры

- Обновлён блок размеров в `/profile` (`6.90.x`), добавлены 12 листовых подкатегорий + раздел `jewelry` (`6.91.0`, `6.94.2`), ускорена разборка `disputed_product_pairs` (`438 → 36`), добавлены фильтры «Рассрочка 0%» и «Б/У и восстановленные» (`6.94.0`), приём прайсов по фото в Telegram-боте (`6.93.0`).

## 20.12.2026 — 6.89.2: Соответствие размеров INT/ГОСТ для одежды, длина стопы для обуви и точный рост ребёнка

- `web/templates/search_first.html`: `CLOTHING_GOST_MAP` (`L` ↔ `48/50`), подписи длины стопы (см) у обуви и числовой ввод точного роста ребёнка (`50–175 см`).

## 20.12.2026 — 6.89.1: Ввод точного роста числом с автоподбором ближайших ростовок ГОСТ

- `web/templates/search_first.html`: `#profileOwnHeight` переведён на числовой ввод (`120–220 см`) с функцией `expandHeightToGostSizes()` (например, `173` → `['рост 170', 'рост 176']`).

## 20.12.2026 — 6.89.0: Семейные профили размеров (0..15 детей и взрослых) в `/profile`

- `config.py`: добавлены поля `preferred_height` и `family_sizes` (валидация до 15 профилей `child`/`adult`) в `DEFAULT_USER_SETTINGS` и `validate_user_settings`.
- `web/templates/search_first.html`: динамические профили семьи («➕ Добавить ребёнка», «➕ Добавить взрослого», рост `56–170`, детская обувь `17–39`, подгузники `1–6`), обратная совместимость со старым `preferred_kids_height` и подсветка всех размеров семьи в выдаче.

## 20.12.2026 — 6.88.0: Сокращение ложных `review` в ИИ-классификаторе (только листовые разделы и подтверждение ветки)

- `product_classification.py`: передача в промпт только листовых подкатегорий с полем `parent`; подтверждение родительской ветки текущей категории (`>= 0.85`) сохраняет узкую подкатегорию и закрывает задачу как `done`; единогласие «правило + текущая категория + ИИ» приоритетнее шумных `source_facts`.
- `tests/domain/test_classification_review_reduction.py`: модульные тесты подтверждения ветки, фильтрации корневых контейнеров и защиты кросс-веткового переноса.

## 20.12.2026 — 6.87.3: Нормализация фото в JPEG для Ollama Vision (устранение ошибок декодирования)

- `domain/used_ai_identifier.py`: `fetch_offer_image_ram` конвертирует скачанные фото в `RGB JPEG <= 768px` в RAM через Pillow, исключая `mtmd_helper_bitmap_init_impl: failed to decode buffer` (`HTTP 400`) в Ollama.

## 20.12.2026 — 6.87.2: Догрузка описаний для OLX.kz, Breezy.kz, Pulser, Al-Style и Kari

- `product_details.py`: добавлены `pulser.kz`, `al-style.kz`, `olx.kz`, `breezy.kz`, `kz.kari.com` в `STORE_DOMAINS` и извлечение `[data-cy="ad_description"]` для OLX.kz.

## 20.12.2026 — 6.87.1: Колонка множественных маркетплейсов в таблице дозаполнения и CSV

- `web/server.py`, `web/templates/admin.html`: поддержка любого числа ссылок маркетплейсов (`kaspi`, `halyk`, `forte`, `marketplace`) через запятую в `quick-fill`, таблице `#incompleteShopsBox` и экспорте CSV.

## 20.12.2026 — 6.87.0: Автозаполнение контактов/соцсетей 44 магазинов и таблица дозаполнения + экспорт CSV в `/admin`

- Живая БД обогащена официальными данными с главных страниц магазинов: добавлено 54 канала (`Instagram`, `Telegram`, `WhatsApp`), 23 телефона, 3 БИН и домены `kaspi.kz`, `halykmarket.kz`, `market.forte.kz`.
- `web/server.py`, `web/templates/admin.html`: добавлены эндпоинты `GET /api/v2/admin/sellers/incomplete`, `POST /api/v2/admin/sellers/{id}/quick-fill`, `GET /api/v2/admin/sellers/export-csv` и инлайн-таблица дозаполнения карточек магазинов в `/admin#shopsTool`.

## 20.12.2026 — 6.86.0: Верификация владельцев (`KZPH-XXXXXX`), импорт Google Таблиц и `/price` для партнёров в Telegram-боте

- `domain/partner_portal.py`: колонка `verify_code` (`KZPH-XXXXXX`), автопроверка кода на сайте (`/kzph-verify.txt`, главная) и в Telegram-канале (`t.me/s/<handle>`), безопасный импорт Google Таблиц (`build_google_sheet_csv_url`, `fetch_google_sheet_items`).
- `web/server.py`, `web/templates/partner.html`, `web/templates/admin.html`: эндпоинты `/api/v2/partner/claims/{id}/verify` и `/api/v2/partner/sellers/{id}/import-sheet`, UI кода верификации и импорта Google Таблицы.
- `telegram_bot.py`: доступ к обновлению прайса своего магазина по `/price` / `/прайс` для подтверждённых владельцев.
- `tests/domain/test_partner_portal.py`: тесты автопроверки кода и валидации ссылок Google Таблиц (защита от SSRF).

## 20.12.2026 — 6.85.0: Кабинет магазина (`/partner`) — Opt-in/Opt-out, загрузка прайсов (Vision/текст/CSV) и модерация заявок

- `domain/partner_portal.py`: таблица `seller_owner_claims`, проверка владения (`is_seller_owner`), заявки на управление/удаление (`submit_owner_claim`, `resolve_owner_claim`), переключение видимости (`set_seller_visibility` с флагом `opt_out`), парсер текстовых/CSV прайсов и публикация (`publish_partner_items`).
- `web/server.py`, `web/templates/partner.html`, `web/templates/search_first.html`, `web/templates/admin.html`: страница `/partner`, эндпоинты `/api/v2/partner/*` (включая `vision-extract` через `qwen3.5:9b`), ссылка в футере и блок одобрения заявок в `/admin#shopsTool`.
- `tests/domain/test_partner_portal.py`: тесты разбора текстовых/CSV прайсов, заявок на владение, Opt-out и публикации.

## 20.12.2026 — 6.84.0: ИИ-идентификация Б/У объявлений через Vision (`qwen3.5:9b`) + `SearXNG`

- `domain/used_ai_identifier.py`: 3-ступенчатый конвейер для Б/У объявлений — фильтр спама по правилам, анализ фото в RAM через `ai_service.call_local_api(..., image_bytes=...)` (нативный Vision `qwen3.5:9b`) + подсказки `SearXNG`, сохранение вердикта в `raw_payload_json.used_ai`, скрытие спама (`is_active=0`) и безопасная привязка к карточке нового товара (`_merge_v2_canonical_products_conn`, ценовой коридор 25%–98%).
- `web/server.py`: подключён фоновый воркер `used_ai_background_worker(app)` с соблюдением политики паузы GPU.
- `tests/domain/test_used_ai_identifier.py`: модульные тесты фильтра спама, скрытия рекламы, привязки Б/У к новым карточкам и защиты от фейково-дешёвых объявлений.

## 20.12.2026 — 6.83.0: Подключение Б/У и trade-in рынка Казахстана (OLX.kz, Kaspi Объявления, Breezy.kz)

- `scrapers/olx.py`, `scrapers/kaspi_obyav.py`, `scrapers/breezy.py`: подключены 3 площадки вторичного рынка с фильтрацией мусорных объявлений (цена < 5 000 ₸, скупка/ремонт/запчасти), извлечением города, `condition` (`USED` / `REFURBISHED`) и рассрочки Breezy.
- `repositories/search_repo.py`: фильтр `condition=USED` теперь включает `('USED', 'REFURBISHED', 'OPEN_BOX')`.
- `config.py`, `web/server.py`, `domain/adapter.py`: регистрация `olx`, `kaspi_obyav`, `breezy` (41–43 источники).
- `tests/scrapers/test_used_markets.py`: контрактные тесты для OLX.kz, Kaspi Объявления и Breezy.kz.

## 20.12.2026 — 6.82.0: Второй слой безопасной склейки для смартфонов, планшетов и консолей

- `domain/mpn_matcher.py`: добавлены `extract_strict_device_key()` и `find_device_model_merge_groups()` (строгое разделение модификаций `S26`/`S26+`, `Pro`/`Pro Max`, `eSIM`, `PS5 Slim`/`Pro`/`Digital`, защита от аксессуаров/бандлов и разброса цен > 1.8×).
- `tests/domain/test_mpn_matcher.py`: тесты строгого разделения модификаций и фильтрации аксессуаров.

## 20.12.2026 — 6.81.0: Безопасная склейка товаров по парт-номеру (MPN) и уточнение промпта ИИ для листовых подкатегорий

- `domain/mpn_matcher.py`, `web/server.py`: добавлен строгий экстрактор заводских парт-номеров (`extract_mpns`), защита от бандлов/аксессуаров/разных брендов/разброса цен > 2x и фоновый воркер `mpn_merge_background_worker`, использующий `_merge_v2_canonical_products_conn` (с `offer_product_pins` и `identity_aliases`).
- `product_classification.py`: уточнена инструкция промпта выбирать конкретную листовую подкатегорию (`parent_id != null`) вместо корневого раздела.
- `tests/domain/test_mpn_matcher.py`: модульные тесты экстрактора MPN, детектора бандлов и склейки.

## 20.12.2026 — 6.80.0: 40-й магазин Al-Style, рассрочка/бонусы Halyk Market и автосжатие длинных промптов Ollama

- `ai_service.py`: логирование тела ошибки при `resp.status != 200` и автоматический однократный повтор с компактным сжатием середины промпта при `HTTP 400` (`context length`) от Ollama.
- `scrapers/halyk.py`: извлечение `city_offer.loanPeriod` (`installment_available`, `installment_months`, `monthly_installment`) и `bonusAmount` (`bonus_amount`, `bonus_pct`).
- `scrapers/alstyle.py`, `config.py`, `web/server.py`, `domain/adapter.py`: подключён 40-й магазин **Al-Style (`al-style.kz`)** — 18 категорий через 1C-Bitrix SSR + композитные блоки розничных цен (`BX-ACTION-TYPE: get_dynamic`).
- `tests/scrapers/test_alstyle.py`, `tests/scrapers/test_kaspi_installments.py`: контрактные тесты Al-Style и рассрочки/бонусов Halyk Market.

## 20.12.2026 — 6.79.0: Рассрочка, бонусы и доставка Kaspi в каталоге и карточках товаров

- `scrapers/kaspi.py`: извлечение `installment_available`, `installment_months`, `credit_available`, `monthly_installment`, `bonus_amount`, `bonus_pct`, `delivery_type` из ответа каталога `pl/results` (0 дополнительных HTTP-запросов).
- `domain/adapter.py`: запись `installment_available`, `installment_months`, `credit_available`, `delivery_type` в `offers` и `promo_terms` в `raw_payload_json` (с очисткой при исчезновении акции).
- `domain/search_core.py`: добавлен `offer_promo_terms()` и поля `monthly_installment`, `bonus_amount`, `bonus_pct` в `AggregatedOffer` для карточек выдачи и детальной карточки товара.
- `web/templates/search_first.html`: отображение бейджей `0-0-24 · N ₸/мес`, `+X% Б` и `⚡ Экспресс` в таблице предложений, шапке товара и карточках поиска.
- `tests/scrapers/test_kaspi_installments.py`: контрактные тесты извлечения, записи и очистки акционных условий.

## 20.12.2026 — 6.78.0: Подключение 39-го магазина — Pulser (`pulser.kz`)

- `scrapers/pulser.py`, `config.py`, `web/server.py`: подключён `PulserScraper` (19 категорий ПК, ноутбуков, комплектующих, мониторов, периферии и сетевого оборудования, чистый SSR без антибота, подтверждённый конец пагинации `/page-{n}-12`).
- `tests/scrapers/test_pulser.py`: контрактные тесты URL, разбора карточек и пагинации.

## 20.12.2026 — 6.77.0: Снижение ложных `review` в ИИ-классификаторе, правки Sulpak/Flip.kz и уборка репозитория

- `product_classification.py`: порог автоприменения `0.90` (без конфликтов); разрешён уверенный (`>= 0.95`) перенос в другую корневую ветку при сохранении запрета на обобщение внутри той же ветки.
- `config.py`: убрана битая категория `Sulpak: 🔥 Распродажа` (`HTTP 400`).
- `scrapers/flip.py`: `PAGE_DELAY_SECONDS = 3.5`, `impersonate="chrome124"`.
- 82 архивных `.bundle`-файла перенесены в `backups/old-bundles/`.

## 20.12.2026 — 6.76.0: Закрытие старых маршрутов `/dashboard` и `/monitoring`, ускорение разбора каталога и защита SearXNG от Brave 429

- `web/server.py`: `/dashboard` → 302 `/admin` (админ) или `/`; `/monitoring` → 302 `/admin#monitoringTool` (админ) или `/`; `/?mode=legacy|classic` больше не отдаёт `index.html`.
- `product_classification.py`: fast-path для однозначных товаров с совпадением правила (`confidence >= 0.9`) без конфликтов в характеристиках (до 120 rule-подтверждений за тик при сохранении лимита 20 вызовов LLM).
- `product_verify.py` + `searxng`: `SEARCH_MIN_INTERVAL = 10.0`, `DEFAULT_ENGINES = "brave,bing,yahoo"`.
- `tests/admin/test_legacy_ui_migration.py`: добавлены тесты редиректов `/dashboard` и `/monitoring` для гостя и администратора.

## 20.12.2026 — 6.75.2: Починка скрапера ITMag (`article.pc[data-ga4-item]`) и пустых категорий Эврики (`0 товаров`)

- `scrapers/itmag.py`: парсинг обновлённых карточек `<article class="pc" data-ga4-item>` (с сохранением fallback на `SchemaListingScraper`).
- `scrapers/evrika.py`: явно объявленный счётчик `0 товаров` на первой странице трактуется как подтверждённый пустой раздел (`complete=True`).

## 20.12.2026 — 6.75.1: Переключение SearXNG и `product_verify.py` на рабочий пул `brave,bing`

- `product_verify.py`: `DEFAULT_ENGINES` изменён с `duckduckgo,startpage,mojeek` на `brave,bing`; в `/etc/searxng/settings.yml` включены `brave` и `bing`, отключён `duckduckgo` (CAPTCHA).

## 20.12.2026 — 6.75.0: Сверка незнакомых товаров с интернет-поиском (SearXNG) и полный YML Белого Ветра

- `product_classification.py`: добавлен `lookup_web_context()` (SearXNG + `web_search_cache` + дневной лимит) и повторный проход ИИ с `web_search_hints`, если модель не уверена или в названии только артикул.
- `scrapers/shopkz.py`, `domain/adapter.py`: из YML Белого Ветра забираются дерево `<categories>`, `<vendor>`, `<vendorCode>`, `<model>` и все `<param>`-характеристики/фильтры.
- `web/server.py`, `web/templates/admin.html`: добавлен `POST /api/admin/classification/requeue` и кнопки повторного разбора в `#classificationTool`.
- `tests/core/test_v675_shopkz_and_web_classify.py`: unit-тесты YML-парсера и web-assisted классификации.

## 20.12.2026 — 6.74.0: Раздел «Логи (Live)», карточки мониторинга в `/admin` и исправление `/api/changelog`

- `web/templates/admin.html`: вынесен отдельный пункт меню и раздел `#logsTool` («Логи (Live)» с автообновлением, поиском, фильтром уровней и системными событиями), добавлен `escapeHtml()` и бейдж версии в шапку, все диагностические срезы `#monitoringTool` и `#systemTool` переведены с сырого JSON на читаемые карточки и таблицы.
- `CHANGELOG.md`: исправлены заголовки `### Для пользователей`, чтобы `6.72.0`–`6.74.0` отображались в `/api/changelog` и окне «История версий» на сайте.
- `tests/admin/test_legacy_ui_migration.py`: добавлена проверка наличия `#logsTool` и актуальности `/api/changelog` для текущей версии.

## 20.12.2026 — 6.73.0: Полный паритет функций старых `/dashboard` и `/monitoring` в `/profile` и `/admin`

- `web/templates/search_first.html`: в `/profile` добавлены проверка Telegram, экспорт аккаунта с сервера, сброс настроек и удаление аккаунта.
- `web/templates/admin.html`: в `#scanningTool` добавлены ручной скан, YML Shop.kz, очистка устаревших офферов и сброс каталога; в `#systemTool` — загрузка списка моделей от провайдеров и расход ИИ; в `#monitoringTool` — таблица всех магазинов с кнопкой скана, инциденты/обращения, бэкапы БД, качество поиска SSR, Discovery, экспорт и очистка логов.
- `tests/admin/test_legacy_ui_migration.py`: расширены проверки полного паритета нового UI.

## 20.12.2026 — 6.72.0: Перенос всех оставшихся настроек из старого `/dashboard` и `/monitoring` в новый интерфейс (`/admin`, `/profile`)

- `web/templates/search_first.html`: ссылка входа в форме наблюдения переведена с `/dashboard` на `/profile`.
- `web/server.py`: добавлены `GET/POST /api/admin/settings/ai` (`@require_admin`) с безопасной маскировкой ключей провайдеров ИИ.
- `web/templates/admin.html`: перенесены «Категории и волны сбора» в `#scanningTool`, «Провайдер и облачные модели ИИ» в `#systemTool`, встроенный просмотр журнала событий и логов в `#monitoringTool`; убраны все ссылки на `/dashboard` и `/monitoring`.
- `tests/admin/test_legacy_ui_migration.py`, `docs/AGENT_HANDOFF.md`, `docs/DEVELOPMENT_PLAN.md`: добавлены тесты и актуализирована документация.

## 28.11.2026 — 6.71.3: Строгая привязка пина витринного предложения по фактическому `channel_id` / `offer_id` (приёмка Codex MM-11)

- `domain/channel_sync.py`: `_lookup_pinned_offer_product()` проверяет `offer_product_pins` строго по точному `offer_id = showcase_offer_id(channel_id, external_sku, url)` (без глобального fallback по SKU/URL/типу канала); `sync_channel_showcase()` передаёт `channel_id=ch_id` в `match_or_create_canonical_product()`.
- Тесты: добавлена регрессия `MM-11` в `tests/admin/test_admin_manual_merge_cards.py` (22/22).

## 28.11.2026 — 6.71.2: Независимость пар по ID и устойчивость склейки одноимённых карточек при обходе витрин (приёмка Codex MM-10)

- `database.py`, `domain/channel_sync.py`: `disputed_pair_hash()` различает пары по выбранным `product_id` при любом сочетании заголовков; добавлены `offer_product_pins` и `_lookup_pinned_offer_product()` для сохранения результата ручной склейки V2 при повторном обходе витрин даже при совпадающих названиях карточек.
- Тесты: расширен `tests/admin/test_admin_manual_merge_cards.py` (21/21).

## 28.11.2026 — 6.71.1: Сквозная передача `product_id` при подборе и склейке дублей (приёмка Codex MM-09)

- `database.py`, `web/server.py`, `web/templates/admin.html`: добавлены `product_id_a` / `product_id_b` в `disputed_product_pairs`, `disputed_pair_hash()`, `get_product_cards_by_ids()`, прямая привязка по ID в `_resolve_disputed_pair_conn()` (без задевания посторонних карточек с тем же названием) и передача выбранных ID из каталожного подбора в `POST /api/admin/matching/enqueue`.
- Тесты: расширены `tests/admin/test_admin_manual_merge_cards.py` (19/19) и `tests/frontend/test_frontend_admin_matching.cjs` (11/11).

## 28.11.2026 — 6.71.0: Поиск карточек каталога для ручной постановки дублей в `/admin#matchingTool`

- `database.py`, `web/server.py`, `web/templates/admin.html`: добавлены `GET /api/admin/matching/catalog-search` (`search_catalog_cards_for_matching`) и интерактивный подбор карточек «Как Товар 1» / «Как Товар 2» внутри `#matchingEnqueueDetails`.
- Тесты: расширены `tests/admin/test_admin_manual_merge_cards.py` (17/17) и `tests/frontend/test_frontend_admin_matching.cjs` (10/10).

## 28.11.2026 — 6.70.4: Сохранение выбранной основной карточки без кэшированного ключа (приёмка Codex MM-08)

- `database.py`: `_resolve_disputed_pair_conn()` использует подтверждённый V2-ключ по уникальному заголовку (`eff_key_a` / `eff_key_b`) при выборе `primary_side` и отказывает с сохранением `pending`, если выбранную сторону нельзя подтвердить.
- Тесты: добавлены 3 регрессии `MM-08` в `tests/admin/test_admin_manual_merge_cards.py` (16/16).

## 28.11.2026 — 6.70.3: Привязка витрины строго по `title_key_pins` без редиректа по историческим `identity_aliases` (приёмка Codex MM-07)

- `domain/channel_sync.py`: `match_or_create_canonical_product()` использует только `_lookup_pinned_key()` (`title_key_pins`) и не перенаправляет витрину по историческим `identity_aliases`, исключая ложный увод незакреплённой витрины при частичном переносе другого названия.
- Тесты: добавлены 2 регрессии `MM-07` в `tests/admin/test_admin_manual_merge_cards.py` (13/13).

## 28.11.2026 — 6.70.2: Устойчивость ручной склейки V2 при повторном обходе витрин (приёмка Codex MM-06)

- `domain/channel_sync.py`: `match_or_create_canonical_product()` учитывает `title_key_pins` и цепочки `identity_aliases` (`key` / `product`), сохраняя выбранный оператором `canonical_products.id` при повторной записи витринных предложений и новых цен.
- Тесты: добавлена регрессия `MM-06` в `tests/admin/test_admin_manual_merge_cards.py` (11/11).

## 28.11.2026 — 6.70.1: Транзакционный перенос предложений, истории, размеров и избранного V2 при склейке (приёмка Codex MM-05)

- `database.py`: `_merge_v2_canonical_products_conn()` переносит `offers`, `offer_price_history`, `offer_sizes`, `watch_state`, `user_favorites` и `identity_aliases` на выбранную основную карточку V2 даже без legacy-строк `products`; при неоднозначной V2-привязке пара остаётся в `pending` с явным объяснением.
- Тесты: расширен `tests/admin/test_admin_manual_merge_cards.py` (10/10).

## 28.11.2026 — 6.70.0: Выбор основной карточки при ручном схлопывании дублей и включение `tests/admin/` в `unittest discover`

- `database.py`, `web/server.py`, `web/templates/admin.html`: добавлен выбор основной карточки (`primary_side: 'a' | 'b'`) в `/admin#matchingTool` и `POST /api/admin/matching/verdict`; добавлен `tests/admin/__init__.py` для автоматического обнаружения тестов админки в CI.
- Тесты: расширены `tests/admin/test_admin_manual_merge_cards.py` (7/7) и `tests/frontend/test_frontend_admin_matching.cjs` (8/8).

## 28.11.2026 — 6.69.2: Исключение неподтверждённых legacy-предложений без ключа из привязанной карточки (остаток MM-04)

- `database.py`: в `get_product_cards_for_titles()` legacy-строки `products` допускаются в привязанную каноническую карточку только при точном совпадении `canonical_key`; добавлена регрессия в `tests/admin/test_admin_manual_merge_cards.py`.

## 28.11.2026 — 6.69.1: Привязка сравнения дублей к `canonical_key` и защита от неоднозначных заголовков (приёмка Codex MM-04)

- `database.py`, `web/templates/admin.html`: `get_product_cards_for_titles()` ищет карточку сначала по `canonical_key`, не подставляет чужую запись при совпадении заголовка и явно обозначает `ambiguous_title` / `key_not_found` в UI; добавлены регрессии в `tests/admin/test_admin_manual_merge_cards.py` и `tests/frontend/test_frontend_admin_matching.cjs`.

## 28.11.2026 — 6.69.0: Ручное схлопывание дублей карточек в новой админке (`/admin#matchingTool`) с фото, описанием и характеристиками

- `database.py`: `get_product_cards_for_titles()` и `get_disputed_product_pairs()` отдают `card_a` / `card_b` с фото, описанием, характеристиками, продавцами, ценами, городами и ссылками.
- `web/templates/admin.html`: раздел `#matchingTool` («Склейка дублей») перенесён в новую админку с наглядным сравнением карточек рядом, действиями «Склеить» / «Разные товары» / «Отложить», справкой из сети, поиском конфликтов и ручным добавлением пары.
- Тесты: `tests/admin/test_admin_manual_merge_cards.py`, `tests/frontend/test_frontend_admin_matching.cjs`.

## 28.11.2026 — 6.68.2: Единый `size_kind` подсказки размеров по всей области фасета между страницами (остаток SZ-01)

- `domain/sizes.py`, `repositories/search_repo.py`, `local_search.py`: `classify_confirmed_size_kind()` вычисляется в `attribute_facets()` по всей отфильтрованной области `offer_sizes` до пагинации; `_build_size_prompt()` читает `size_kind` из фасета `size`, исключая расхождение ★ между страницами смешанной выдачи.
- Тесты: добавлена двухстраничная регрессия в `tests/search/test_size_prompt.py`.

## 28.11.2026 — 6.68.1: Разделение размерной сетки обуви и одежды в подсказке размеров (приёмка Codex SZ-01)

- `local_search.py`: `_infer_size_prompt_kind()` передаёт подтверждённый `size_kind` (`"shoe"`, `"apparel"` или `None`) в `search_help.size_prompt`.
- `web/templates/search_first.html`: `renderLocalSearchHelp()` использует `getSavedSizesForKind(sizeKind)` только при подтверждённом `size_kind` и не ставит ★ при неподтверждённом/смешанном типе; ветка перенесена поверх `38b2545` (`v6.67.2`).
- Тесты: расширены `tests/search/test_size_prompt.py` и `tests/frontend/test_frontend_size_prompt.cjs`.

## 28.11.2026 — 6.68.0: Интерактивный выбор размера обуви и одежды в уточнении помощника (`search_help.size_prompt`)

- `local_search.py`: `_build_size_prompt()` собирает до 8 подтверждённых размеров из `offer_sizes` текущей выдачи (включая режим без ИИ) и не срабатывает на неразмерных товарах или при уже выбранном размере.
- `web/templates/search_first.html`: в `renderLocalSearchHelp()` добавлена опциональная кнопка «Указать размер» (`data-size-prompt="1"`) с чипами размеров, подсветкой сохранённых размеров пользователя и `applySizeClarification()`.
- Тесты: `tests/search/test_size_prompt.py` (6 тестов), `tests/frontend/test_frontend_size_prompt.cjs` (6 сценариев).

## 28.11.2026 — 6.67.2: Отдельные сообщения для HTTP 409/504 итоговой фазы с предварительными карточками (остаток SE-01)

- `web/templates/search_first.html`: для HTTP 409 (`stale_preview`) и 504 (`final_timeout`) с предварительными карточками выводятся явные сообщения о предварительных результатах и кнопка «Повторить» без подмены на недоступность ИИ; расширен `tests/frontend/test_frontend_search_error_and_ai_retry.cjs`.

## 28.11.2026 — 6.67.1: Честное разделение сбоя итоговой фазы поиска и недоступности ИИ (приёмка Codex SE-01)

- `web/templates/search_first.html`: в `executeSearch()` HTTP 500/429 и сетевые/прикладные ошибки `phase=final` показывают `showResultsError()` (`data-results-state="error"`) с очисткой предварительных карточек; расширены регрессии в `tests/frontend/test_frontend_search_error_and_ai_retry.cjs`.

## 28.11.2026 — 6.67.0: Разделение сбоев поиска/ИИ и пустой выдачи + действие «Повторить»

- `web/templates/search_first.html`: `showResultsError()` очищает старые карточки/пагинацию/помощника/веб-поиск (`data-results-state="error"`); при `local_ai.status === 'unavailable'` на пустой выдаче показывается «Помощник временно недоступен» + «Повторить» (`data-results-state="ai-unavailable"`), а при наличии карточек — кнопка «Повторить» (`data-ai-retry="1"`) в `#localSearchHelp`.
- Тесты: добавлен `tests/frontend/test_frontend_search_error_and_ai_retry.cjs` (6 сценариев).

## 28.11.2026 — 6.66.3: Полная поддержка всех состояний (OPEN_BOX, REFURBISHED) в фильтре состояния (остаток ER-02)

- `web/templates/search_first.html`: добавлены радиокнопки `OPEN_BOX` и `REFURBISHED` в `filterCondition`, подписи в чипах фильтров и защита `applyCurrentFilters()`; расширены регрессии в `tests/search/test_empty_recovery.py` и `tests/frontend/test_frontend_empty_recovery.cjs`.

## 28.11.2026 — 6.66.2: Синхронизация радиокнопок состояния при открытии раздела (приёмка Codex ER-02)

- `web/templates/search_first.html`: `open_category` синхронизирует `input[name="filterCondition"]` с `AppState.condition`; добавлены регрессии в `tests/search/test_empty_recovery.py` и `tests/frontend/test_frontend_empty_recovery.cjs`.

## 28.11.2026 — 6.66.1: Сохранение текстовых ограничений при открытии раздела из пустой выдачи (приёмка Codex ER-01)

- `local_search.py`, `web/server.py`, `web/templates/search_first.html`: `compute_empty_category_action()` и `buildEmptySearchActions()` сохраняют эффективные город, границы цены и состояние (включая извлечённые из текста запроса, с приоритетом явных фильтров), гарантируя совпадение счётчика пробы и итогового перехода.

## 27.11.2026 — 6.66.0: Открытие раздела из пустой выдачи (`search_help.category_action`)

- `local_search.py`, `web/server.py`: `compute_empty_category_action()` проверяет наличие товаров в определённой/выбранной категории с сохранением города, цены и продавца (без записи аналитики и спроса) и возвращает `search_help.category_action` («Посмотреть раздел «…» — N товаров»).
- `web/templates/search_first.html`: `buildEmptySearchActions()` отображает и применяет действие `open_category` с очисткой запроса/атрибутов и сохранением города/цены/продавца.
- Тесты: расширены `tests/search/test_empty_recovery.py` и `tests/frontend/test_frontend_empty_recovery.cjs`.

## 27.11.2026 — 6.65.1: Токенное определение шинных запросов (приёмка Codex по 6.65.0)

- `local_search.py`: `_is_tire_query()` переведён на целые токены (`_TIRE_QUERY_TOKENS` / `_TIRE_EXCLUDE_TOKENS`), а в `search_sync()` вызывается только при неопределённой категории; закрыты ложные срабатывания «Указать размер» для «швейная машинка», «копировальная машина», «машинка для стрижки».
- Тесты: расширен `tests/search/test_tire_size_prompt.py`.

## 27.11.2026 — 6.65.0: Выбор размера шин в уточнении поискового помощника

- `local_search.py`, `repositories/search_repo.py`: `normalize_tire_size()`, варианты `tire_size` в `_attribute_value_variants()`, `search_help.tire_size_prompt` с фасетными опциями (включая fallback при недоступном ИИ), подавление повторного вопроса при уже заданном размере.
- `web/templates/search_first.html`: кнопка «Указать размер» в `renderLocalSearchHelp()` с чипами из фасетов и ручным вводом (`205/55 R16`), сохранение запроса/сезона/города/цены/фильтров и передача `tire_size` в наблюдение при пустой выдаче.
- Тесты: `tests/search/test_tire_size_prompt.py` (7 тестов), `tests/frontend/test_frontend_tire_size_prompt.cjs` (6 сценариев).

## 27.11.2026 — 6.64.0: Явные состояния внешнего поиска из пустой выдачи и защита от устаревшего ответа

- `web/templates/search_first.html`: `triggerLiveWebSearch()` разделяет 4 состояния (`checking`, `found`, `empty`, `unavailable`), помечает ссылки как внешние с дисклеймером о подтверждении наличия и условий у продавца, и игнорирует/отменяет устаревший ответ при смене запроса, фильтра или города (`AbortController` + `webSearchSeq` + `getSearchContextKey()`).
- Тесты: `tests/frontend/test_frontend_live_web_search.cjs` (6 сценариев).

## 27.11.2026 — 6.63.1: Точная подпись числа товаров в кнопках восстановления пустой выдачи (приёмка Codex по 6.63.0)

- `local_search.py`: `compute_empty_recovery_actions()` явно подписывает число товаров (`1 товар`, `3 товара`, `count_unit="products"`), совпадающее с `total_products` после клика; добавлена регрессия для 1 товара с 2 продавцами.

## 27.11.2026 — 6.63.0: Управляемое восстановление пустой выдачи (`recovery_actions`)

- `local_search.py`, `web/server.py`: `compute_empty_recovery_actions()` проверяет до 3 единичных ослаблений (город, цена, продавец) на итоговой пустой выдаче с сохранением размера, варианта модели и остальных условий, без записи аналитики и спроса.
- `web/templates/search_first.html`: `buildEmptySearchActions()` показывает только подтверждённые действия с фактическим количеством предложений и применяет ровно выбранное ослабление по клику.

## 27.11.2026 — 6.62.1: доработка 6.61–6.62 по поручению Codex (Claude)

- Единое правило прежней цены `domain/price_rules.py` для всех писателей `offers` и `offer_price_history`; бесконечность и NaN отбрасываются.
- Существующие названия с HTML-сущностями обновляются в базе и индексе без смены ID и ключа; правка старых данных `scripts/single_live/fix_catalog_integrity.py`.

## 27.11.2026 — 6.62.0: Очистка HTML-сущностей в названиях товаров (`scrapers/base.py`, `ProductRepository`)

- `scrapers/base.py:clean_product_title` + `validate_product_item` и `repositories/product_repo.py` раскрывают `&#34;`, `&#43;`, `&quot;`, `&amp;`, `&nbsp;` и нормализуют пробелы во всех источниках каталога.

## 27.11.2026 — 6.61.0: Защита инварианта `old_price > price` на витринах и в `OfferRepository`

- `domain/channel_sync.py`: при росте цены на витрине (`cur_row[0] < offer.price`) прежняя меньшая цена больше не записывается в `old_price`; `offer.old_price <= offer.price` отбрасывается.
- `repositories/offer_repo.py`: `save_or_update` и `add_price_observation` нормализуют `old_price` через `_valid_old_price` (`old_price > price > 0`).

## 27.11.2026 — 6.60.2: Одноразовое продолжение быстрого поиска

- Повторный, просроченный или неприменимый токен итоговой фазы получает HTTP 409. Самостоятельный запрос без токена проходит через штатный лимит.

## 27.11.2026 — 6.60.1: исправления приёмки Codex по 6.60.0 (очистка превью, `unclear` без дубля, лимит `preview -> final`)

- `web/templates/search_first.html`: `renderSearchResults` очищает карточки и пагинацию превью при пустом итоге; `executeSearch` передаёт одноразовый `preview_token`.
- `local_search.py`, `web/server.py`: одноразовый `preview_token` + `_preview_tasks` — `final` забирает завершённый `unclear` без повторного вызова модели и не падает в 429 на границе лимита (повторный/самостоятельный `final` по-прежнему лимитируется).

## 27.11.2026 — 6.60.0: Быстрый первый результат поиска (двухфазная выдача `preview` → `final`)

- `local_search.py`, `web/server.py`: `peek_understanding` + `/api/v2/search?phase=preview|final` — мгновенная предварительная выдача каталога при холодном кеше с фоновым запуском модели в `_pending[key]` (без повторного вызова LLM), 1 запрос при прогретом кеше, 1 запись аналитики и спроса на поиск.
- `web/templates/search_first.html`: `executeSearch` с `AppState.searchSeq` + `AbortController`, защитой от поздних ответов, корректным фолбэком при ошибке ИИ и скрытием пустой заглушки/наблюдения до завершения ИИ.

## 26.11.2026 — 6.59.7: прилагательные-требования в переписанном запросе (LS-04, Claude)

- Проверяемое прилагательное («непромокаемые», «детские», «бесфосфатный») возвращается в текст поиска и наблюдения, если модель его убрала и фильтр его не применяет.

## 26.11.2026 — 6.59.6: Точный вариант Plus в выдаче и наблюдении

- Знак `+` у кода модели сохраняется при разборе запроса. Проверка варианта применяется и после перехода к списку подтверждённых товаров.

## 26.11.2026 — 6.59.5: LS-04 (подмена назначения) и LS-05 (наблюдение Plus) (Claude)

- LS-04: подмена отклоняется, если модель выбросила существительное запроса, не опирающееся на раздел («порошок для огнетушителя» → «стиральный порошок»).
- LS-05: наблюдение применяет то же условие варианта Plus, что и выдача.

## 26.11.2026 — 6.59.4: «S24 Plus», город ссылки без city, LS-04 P2 (Claude)

- LS-04 P2: уверенная подмена запроса моделью без опоры на слова покупателя или раздел отбрасывается до поиска, намерения и наблюдения.

- «S24 Plus» находит «S24+»: слово Plus после кода модели проверяется условием по названию, а не FTS-токеном.
- Ссылка без `city` открывается в городе, выбранном пользователем; без выбора — Алматы. Решение владельца 26.11 (раньше, с 6.18.9, всегда Алматы).

## 26.11.2026 — 6.59.3: Сохранение буквального запроса в пустой выдаче

- Раскладка исправляется после проверки исходного текста во всём каталоге. Отбор выдачи и наблюдений сохраняет заданные город, цену и остальные условия.

## 26.11.2026 — 6.59.2: LS-01/03/04 и ранжирование Pro / Pro Max (Claude)

- LS-01: буквальный запрос первичен (город и фильтры учитываются), исправление раскладки только при нуле буквальных совпадений; бренды с внутренними заглавными не считаются опечаткой.
- LS-03: заглушки спроса не идут в ИИ-классификацию и не создают раздел при одобрении.
- LS-04: подсказка раздела только при опоре запроса на раздел.
- По осмотру живого сайта: «PS5»/«PS4» → PlayStation, «экран» → монитор, «S24» выше «S24+». Проверки: локально и в чистом Linux 3496 OK, фронтенд 51/51.
- Ранжирование точной модели: «iPhone 15 Pro 256» → Pro первым (на живом 6.58.4 Pro Max 6.3 против Pro 6.2, бонус модели не применялся из-за пустого текста в подтверждённой области).

## 26.11.2026 — 6.59.1: Выбор пригодного сохранённого плана поиска

- `saved_plan()` пропускает удалённые, отклонённые, неподтверждённые и нечитаемые записи. Пригодный точный план имеет приоритет перед коротким вариантом запроса.

## 26.11.2026 — 6.59.0: Автоисправление раскладки QWERTY→ЙЦУКЕН и защита `saved_plan` от фиктивных заглушек

- `local_search.py`: детерминированное исправление ошибочной раскладки (`rhjccjdrb` → «кроссовки», `rhjccjdrb 42` → «кроссовки 42», `rjvgm.nth` → «компьютер») без порчи английских брендов/моделей; явный отказ модели для нерозничных запросов; отказ от фиктивного `eff_plan` (`appliances`, `confidence=1.0`).
- `repositories/catalog_expansion_repo.py`: `saved_plan()` игнорирует неподтверждённые и старые заглушки (`unverified_fallback`, `confidence < 0.85`, legacy `appliances` + `Каталог` без `fields`).

## 24.11.2026 — 6.58.4: ES-04 — канонический продавец предложения при обходе витрин (Claude)

- `matches_watch` сверяет продавца по записи предложения в БД (ID, slug, имя), а не по полям вызывающего; проверено штатным обходом Kaspi.

## 24.11.2026 — 6.58.3: ES-04 — точный продавец в уведомлении из пустой выдачи (Claude)

- Продавец из фасета — в структурированной цели с точным сравнением, как в поиске; ручной фильтр `sellers` без изменений.

## 24.11.2026 — 6.58.2: ES-04 — подарок и продавец в уведомлении из пустой выдачи (Claude)

- `sellers` в payload наблюдения; `gift` в структурированной цели (и в цели сервера), проверка `has_gift` у предложения в `matches_watch`.

## 24.11.2026 — 6.58.1: ES-01/02/03 — пустая выдача сохраняет условия поиска в уведомлении (Claude)

- Общий `buildSearchWatchPayload` для обеих кнопок (структурированная цель с ценой, состоянием и размером); сброс фильтров по тем же полям, что запрос; без дубля и без кнопки при результатах на других страницах.

## 23.11.2026 — 6.58.0: Контекстные действия при пустой выдаче поиска (`#resultsEmptyExtraActions`)

- При пустой выдаче поиска добавлены быстрые действия в 1 клик (без молчаливого ослабления фильтров): «Проверить все города», «Сбросить размер», «Сбросить фильтры» и «Уведомить о появлении» (с поддержкой выбранного размера `size_in_stock` и без дублирования с `#localSearchHelp`).

## 23.11.2026 — 6.57.4: SW-03 — финальная проверка после создания темы Telegram (Claude)

- Тема `watches` готовится до финальной проверки и передаётся в отправку; между проверкой и `sendMessage` нет сетевых вызовов.

## 23.11.2026 — 6.57.3: SW-03 — сводка и повтор после отмены (Claude)

- Перед Telegram перепроверяется весь набор сводки, включая первое задание; retry/failed не перезаписывают `cancelled`.

## 23.11.2026 — 6.57.2: SW-03 — смена размера во время отправки уведомления (Claude)

- Отправщик перепроверяет статус задания и срабатывания перед Telegram и в сводке; одноразовое наблюдение гасится только для того же срабатывания.

## 23.11.2026 — 6.57.1: SW-01/SW-02 — смена размера в уведомлении о наличии (Claude)

- Смена размера взводит одноразовое наблюдение заново и снимает неотправленные сообщения о прежнем размере; обход с устаревшим снимком размера ничего не пишет; псевдоним `size` в `update_watch` работает.

## 23.11.2026 — 6.57.0: Умные уведомления о появлении размера (`SIZE_IN_STOCK` + `target_size`)

- В наблюдения (`watches.py`, `database.py`, `web/templates/search_first.html`) добавлено условие `size_in_stock` («появился нужный размер») и опциональный фильтр `target_size` для ценовых наблюдений, с защитой от повторного спама через `watch_state.was_available` и быстрыми чипами из «Моих размеров» в модальном окне подписки.

## 23.11.2026 — 6.56.2: фоновая очистка проходит всю очередь и пишет итог (Claude, находка Codex)

- Исправлены имена полей в `freshness_reaper_background_worker`; курсор `after_id`/`last_id` и `reap_expired_offers_full_pass`; на копии живой БД полный проход — 372 списания против 34.

## 23.11.2026 — 6.56.1: FR-01 — очистка не списывает предложение, подтверждённое сканером во время её работы (Claude)

- `reap_expired_offers`: условное обновление по прочитанному состоянию; `products` и счётчики только для фактически списанных; поле `skipped_refreshed`; регрессии с двумя соединениями.

## 23.11.2026 — 6.56.0: Синхронная деактивация `products` в `freshness_v2.reap_expired_offers`

- При списании протухших офферов (`offers.is_active = 0`) `reap_expired_offers` в той же транзакции гасит парные `products.is_active = 0` (`off_<id>`), устраняя накопление «призраков» в Telegram `/search` и старых выборках (причину сегодняшнего рассинхрона `Меломан`/`Forte`).

## 23.11.2026 — 6.55.1: DS-01 — «Мои размеры» на скидках учитывают вид размера (Claude)

- Обувь из профиля сопоставляется только с обувью, одежда и рост только с остальными товарами (`offer_size_kind`, `profile_sizes`, поле `size_kind`); общий `sizes` без изменений.

## 23.11.2026 — 6.55.0: «Скидки в моих размерах» и чипы размеров в ленте `/deals`

- В `/api/v2/deals` и `/api/deals` добавлен мульти-фильтр `sizes` (`offer_sizes`) и поле `available_sizes` на карточках; в ленте `/deals` добавлена кнопка «Мои размеры» в 1 клик (комбинируется с порогами скидок и категориями) и чипы размеров с подсветкой `.is-my-size`.

## 23.11.2026 — 6.54.1: исправления CR-01/CR-02 по 6.54.0 (Claude)

- Основной `docker-compose.yml` передаёт `CANONICAL_REDIRECT_HOSTS` (пустой по умолчанию); `docs/INSTALL.md` описывает настройку старых адресов.
- `test_support` — первый импорт `tests/web/test_canonical_redirect.py`; добавлены 3 проверки передачи переменной через compose.

## 23.11.2026 — 6.54.0: Канонический 301-редирект со старых доменов (`CANONICAL_REDIRECT_HOSTS` → `PUBLIC_ORIGIN`)

- Добавлен middleware `canonical_host_redirect_middleware` в `web/server.py` и переменная `CANONICAL_REDIRECT_HOSTS` в `config.py` / `.env.example` / `deploy/docker-compose.live.yml`: GET/HEAD запросы со старых адресов (например `shdev.molthun.ru`) перенаправляются 301 на `PUBLIC_ORIGIN` с сохранением пути и query, защитой от цикла и open-redirect, учётом `X-Forwarded-Host` только от `TRUSTED_PROXIES`.

## 22.11.2026 — 6.53.2: SZ-07 до конца — неверная дробь в `/sizes` не меняет профиль (стенд)

- Возврат Codex по 6.53.1: `37,75`/`37,05` больше не разносятся по обуви и росту; число с запятой разбирается целиком. Сквозные регрессии подтверждают неизменность прежних полей.

## 22.11.2026 — 6.53.1: SZ-07 — `/sizes 37,5` сохраняет 37.5 (стенд)

- Возврат Codex SZ-07: десятичная запятая в `/sizes` больше не режет размер; невалидные дроби и конфликтующие значения не сохраняются частично. Регрессии разбора и сквозного пути через БД.

## 22.11.2026 — 6.53.0: Команда `/sizes` (`/размеры`) и подсветка «Моего размера» в Telegram-боте (стенд)

- Пользователь может просматривать, сохранять и сбрасывать обувь, одежду и рост ребёнка прямо в Telegram (`/sizes 42 L рост 104`, `/sizes сброс`) с синхронизацией в `users.settings`; выдача `/search` в боте поднимает и отмечает сохранённый размер `✓`.

## 22.11.2026 — 6.52.2: Визуальное отличие активного фильтра размера от «Моего размера» (стенд)

- Разделено оформление `.offer-size-chip.is-my-size` (мягкая заливка + рамка) и `.card-size-btn.active` (сплошная заливка + `aria-pressed="true"`), покрыто браузерным тестом.

## 22.11.2026 — 6.52.1: SZ-06 — выбранный размер не пропадает с карточки (стенд)

- Возврат Codex SZ-06: активный фильтр и сохранённые размеры видны на карточке при любом положении в списке, лимит 6 и точный «+N»; регрессия `test_frontend_card_sizes_priority.cjs`.

## 22.11.2026 — 6.52.0: Кликабельные чипы размеров на карточках выдачи + «Рост ребёнка» в профиле (стенд)

- Чипы размеров на карточках выдачи стали интерактивными кнопками фильтра (`toggle` по `size`), а в «Мои размеры» добавлен синхронизируемый «Рост ребёнка (см)» (`рост 80`–`рост 164`).

## 22.11.2026 — 6.51.0: Поиск по размерам и показ размеров в Telegram-боте и `search_in_database` (стенд)

- `search_engine.py` + `telegram_bot.py`: запросы вида `/search кроссовки 42` и `/search комбинезон рост 98` фильтруются по `offer_sizes`, а найденные позиции возвращают и отображают доступные размеры в выдаче бота.

## 22.11.2026 — 6.50.0: Размеры в наличии прямо на карточках выдачи поиска (стенд)

- Карточки выдачи поиска (`/api/v2/search` + `search_first.html`) теперь показывают доступные размеры обуви, роста и одежды с учётом активных фильтров города/цены/продавца и подсвечивают «Мой размер» без открытия карточки товара.

## 22.11.2026 — 6.49.1: раскупленные размеры уходят, детский рост находится (возврат Codex, стенд)

- Codex вернул 6.48.0–6.49.0: у KIMEX и «Детского мира» раскупленный размер оставался в поиске; детские размеры по росту терялись.
- Пустой список размеров теперь очищает индекс, нераспознанные размеры не выдаются за текущие; добавлены ростовые размеры «рост 92…».

## 22.11.2026 — 6.49.0: Размеры детской обуви и одежды в «Детском мире» (стенд)

- `scrapers/detmir.py`: извлечение доступных размеров из `window.appData` (`variants`) без дополнительных HTTP-запросов, с исключением отсутствующих (`isOutOfStock`, `availability=NONE`) и неразмерных вариантов.

## 22.11.2026 — 6.48.0: Размеры обуви/одежды и исправление старой цены в KIMEX (стенд)

- `scrapers/kimex.py`: извлечение доступных размеров обуви и одежды из встроенного `SDVVJCCatalogItemJSData` без дополнительных HTTP-запросов (с учётом `CAN_BUY` и `MAX_QUANTITY`), плюс исправление чтения `.card__price--old` (пропуск скрытого `display: none` спана).

## 22.11.2026 — 6.47.0: Загрузка прайсов и скриншотов продавцов через Telegram-бота (`/прайс <магазин>`, стенд)

- Администратор может отправить скриншот и/или текст прайса прямо в Telegram-бота (`/прайс <магазин>`, `/upload_price <магазин>`, фото с подписью `/price <магазин>`), получить превью распознанных позиций и опубликовать их кнопкой «✅ Опубликовать» без входа в веб-админку.
- Использует существующий конвейер `domain/seller_vision_upload.py`, проверяет права администратора и владельца черновика, защищено от повторной публикации и не затрагивает обычный текстовый поиск `/price <запрос>`.

## 22.11.2026 — 6.46.1: «Мои размеры» — последнее изменение и независимость от хранилища (возврат Codex, стенд)

- Codex вернул 6.46.0: при быстрой смене размеров на сервере могло остаться старое значение; при выключенном хранилище браузера экран показывал прежние размеры.
- Сохранения идут по очереди, текущие размеры живут в памяти страницы, кеш помечен аккаунтом.

## 22.11.2026 — 6.45.1: пакет 6.43.0–6.45.1 выпущен в прод

- **Сводная запись:** прод на 6.42.12 (R1). Все версии 6.43.0–6.45.1 прошли стенд и приёмку Codex: `STAND_ACCEPTED_WITH_LIMITATIONS v6.45.1`, живой iSpace принят. Подробности по каждой версии — в записях ниже и в `CHANGELOG.md`.
- **Что приносит выпуск:**
  - нагрузка на магазины: проверка обращений снова раз в неделю. Сейчас прод заходит на главные страницы 34 магазинов примерно раз в 1,7 минуты: 210 проверок за 6 часов на 22.11, 10:25Z;
  - iSpace: темп под лимит сайта — на стенде 213 товаров, 620 запросов, 0 ответов 429;
  - качество каталога: пересчитанная норма объёма — только рекомендация, снятие после подтверждения в админке;
  - размеры обуви и одежды: фильтр, фасет, наблюдения, «Мои размеры» в профиле;
  - загрузка прайсов продавцов из Instagram и WhatsApp через Vision;
  - расширенный обход обуви Kari.
- **Схема:** добавляется только таблица `offer_sizes` с индексами (`IF NOT EXISTS`). Миграций данных нет, зависимости, Dockerfile и CI не менялись, расчёт номеров предложений (`offer_identity.py`) не менялся.
- **Известные ограничения при выпуске:**
  - размеры вживую проверены только у Интертопа, частично; Kari после правок размеров и обуви ещё не обходился (около 01:15Z 23.11);
  - отсутствие 429 у iSpace в одном окне не гарантия на будущее;
  - снятия Forte по логике 6.43.1 на стенде не восстанавливаются (в прод эта логика не попадала);
  - 9 664 старые записи Marwin в проде — решение владельца по-прежнему открыто.
- **Выпущено 22.11.2026, 10:39Z** по слову владельца: push `main` и тег `v6.45.1`, CI и обе сборки — success. Прод 6.45.1 healthy, перезапусков 0; номера товаров без расхождений (21 694 записи); проверка обращений прошла один раз и затихла. Сбои Мечты (403) и Эврики (пустой раздел) старые, к выпуску не относятся.

## 22.11.2026 — 6.44.5: наблюдения по размеру срабатывают (возврат Codex SZ-03, стенд)

- Наблюдение по размеру не срабатывало никогда: размеры не доходили до проверки наблюдений. Теперь каждое предложение несёт свои размеры.

## 22.11.2026 — 6.44.3: iSpace — темп под фактический лимит сайта (стенд)

- Живая проверка 6.43.3 на стенде: iSpace по-прежнему получал 429 примерно на 119-м запросе за 2,5 минуты, раздел iPhone не обходился.
- Темп карточек снижен до одной в 2 секунды; короткая пауза магазина выжидается, причина 429 записывается явно. Проверка — следующий добор iSpace на стенде.

## 22.11.2026 — 6.44.2: размер — условие самого предложения (возврат Codex по 6.44.0, стенд)

- Codex вернул 6.44.0: по запросу «42 размер» показывалась цена предложения с 36-м размером из другого города; «37,5» разбивалось на 37 и 5.
- Размер теперь проверяется у того же предложения, что город, продавец и цена: в выдаче, цене, счётчиках, фасетах и наблюдениях. Дробные размеры разбираются верно.
- Только локально и на стенде; прод остаётся 6.42.12.

## 22.11.2026 — 6.44.1: проверка обращений магазинов снова раз в неделю (стенд)

- С 5.24.0 проверка обращений магазинов шла не раз в неделю, а на каждом круге фонового цикла: в проде 97 раз за 6 часов, каждый раз главные страницы и скрипты 34 магазинов. На iSpace этот поток вместе с обходом давал HTTP 429.
- Исправлено на стенде; прод остаётся 6.42.12 с этой ошибкой до выпуска по слову владельца.

## 22.11.2026 — 6.43.4: исправления возврата Codex по пакету 6.43.0–6.43.3 (стенд)

- Codex вернул пакет: пересчитанная норма снимала каталог при устойчивой поломке (DQ-01), ошибки не разрывали серию (DQ-02), в загрузке прайса состояние переезжало на соседний товар (VU-01).
- Пересчитанная норма теперь только рекомендация: без снятия и обучения до подтверждения администратором. Серия считается по всем попыткам. Состояние едет внутри своей строки.
- Только локально и на стенде; прод остаётся 6.42.12. Кнопки подтверждения нормы в админке пока нет (есть служебный адрес) — для Antigravity.

## 22.11.2026 — 6.42.12: поколение R1 (региональные цены) готово к выпуску в прод

- Сводная запись: 6.40.14–6.40.33 уже в проде; **6.41.0–6.42.12 (R1)** прошли стенд и приёмку Codex. Подробности по каждой версии — в CHANGELOG и AGENT_HANDOFF.
- **Что приносит R1:**
  - раздельные обходы и цены по городам (Kaspi, Magnum, Технодом, Sulpak, Mechta, 12 Месяцев, Forte) с подтверждением города и защитой от ошибочных снятий;
  - блок «в других городах»;
  - сохранение прежних номеров товаров (история цен не рвётся);
  - планировщик без голодания волн: добор только отставших источников;
  - восстановлены 44 разделы, выпадавшие из обхода (Marwin, DNS, Forcecom, Moon, ANTS, ITMag);
  - Marwin на новом API.
- **Известные ограничения при выпуске:**
  - 57 снятий Sulpak не объяснены;
  - история Технодома в проде: 405 записей «Астаны» из выдачи Алматы;
  - обувь Kari обходится наполовину (лимит страниц);
  - «Смартфоны» Forte — `degraded`.
- **Marwin в проде:** 9 664 старые записи, обновлялись последний раз 11.11 (GET 22.11). После выпуска рядом появятся новые `marwin_v2_`. Старые снимаются только отдельным решением владельца, после read-only среза избранного и наблюдений в проде.
- **Выпущено 22.11.2026 05:29Z** по слову владельца: push `main` и тег `v6.42.12`, CI success, прод 6.42.12 healthy, ID прода без расхождений (20 918).

## 12.11.2026 — 6.40.13: исправления возврата 6.40.12 (одноразовый вход, шлюз выпуска)

- Аудит Codex 12.11 вернул 6.40.12: одна Telegram-ссылка давала две сессии, полный прогон — 9 падений из 3 085.
- Ссылка входа гасится атомарно, подтверждение не перезаписывается чужим аккаунтом; тесты гонки на настоящих соединениях SQLite.
- Тесты снова проверяют отказ без `Origin` и без заголовка живого поиска; `ai_key_standard` по умолчанию `v1`; журнал изменений начинается с текущей версии.
- Только локально и на стенде; прод остаётся 6.37.0 до повторной приёмки. Открыто: P13 повторы AI в сводке, клики по характеристикам (локальная правка Antigravity), D04, C4/C5, приёмка на телефоне.

## 12.11.2026 — 6.36.0: сайт открыт с доступом по времени, утреннее напоминание о подтверждениях, выпуск на прод

- Решение владельца: «на проде открой сайт для пользователей без авторизации… 10 минут, после авторизации без подтверждения 30, после подтверждения без ограничения; админские права только у меня; утром уведомление, если ждут подтверждения». Выкладка на прод сразу, общая проверка Codex — позже.
- Закрыта возможность подтвердить себя через свои настройки.
- Прод перенесён с NAS на машину рядом со стендом; обновляется только через GitHub (push в main).

## 12.11.2026 — 6.35.0: лента «Скидки» во весь экран при листании

- Пожелание владельца: «охото чтоб было во весь экран при прокрутке вниз, а вверх всё возвращало… максимум вау-эффекта».
- Шапка, фильтры и меню уезжают при листании вниз и возвращаются вверх или по касанию фото; наезд камеры, выезд подписи, плавное проявление фото, защита мелких фото от растяжения, подсказка «Листайте вверх». В Telegram свайп по ленте не сворачивает Mini App.

## 11.11.2026 — 6.34.0: лента «Скидки» на телефоне в стиле сторис

- Поручение владельца: «Улучши вкладку скидки… чтоб было красиво как в сторис», в первую очередь — вид на телефоне.
- Карточка на весь экран с размытым фото фоном, магазином сверху, кнопками справа, ценой и покупкой снизу. Исправлены кнопка покупки под нижним меню, прокрутка страницы под лентой и логотип магазина вместо фото. Тест ленты, не проходивший с 6.32.0, снова проходит.
- Записи 6.31.10–6.33.2 (Antigravity, редизайн ленты) есть в CHANGELOG и AGENT_HANDOFF, но не в этом трекере.

## 11.11.2026 — 6.31.9: исправления полного аудита 6.31.8 (D01–D03)

- Штрихкоды различают направление («HDMI на DisplayPort» ≠ обратный). «Сравнить цены» сохраняет город карточки. Системный шеринг не добавляет цену недоступного предложения.
- D04 (описания в рабочей БД прода) — владельцу, очистка `scripts/scrub_product_descriptions.py`.


## 11.11.2026 — 6.31.8: повтор подготовки карточки при сбое связи с Telegram

- Повтор `savePreparedInlineMessage` при сетевой ошибке и 5xx; уведомление, почему вместо карточки уходит ссылка.


## 11.11.2026 — 6.31.7: «Сравнить цены» открывает Mini App внутри Telegram

- Кнопка карточки ведёт на `t.me/<бот>?startapp=…` (автовход), запасной путь — страница сайта. В PWA к ссылке добавлена цена.


## 11.11.2026 — 6.31.6: исправления полного аудита 6.31.5 (C01, C02) и кнопка «Сравнить цены»

- Штрихкоды: уникальность варианта по полной выборке каталога, размеры S/M различаются, починка старых автопривязок.
- «Поделиться» со страницы предложения — именно это предложение и его регион; «Сравнить цены» ведёт на страницу товара.


## 11.11.2026 — 6.31.5: «Поделиться» с ID предложений вида `…@город`

- Карточка Telegram снова приходит вместо голой ссылки: сервер отклонял ID предложений с `@`.


## 11.11.2026 — 6.31.4: исправления полного аудита 6.31.3 (B01–B04)

- Штрихкоды: фасовки различаются по числам с единицами, однозначность по всему каталогу, конфликт привязки проверяется в транзакции записи.
- Telegram-карточка: доступное предложение выбранного города, проверка блокировки аккаунта.
- Проверка бэкапа требует каталог V2 и очередь записи. B05 (Kari 503, источники без принятого обхода) — эксплуатационная, передана.
- Передача: docs/AGENT_HANDOFF.md.


## 11.11.2026 — 6.31.3: цены в `/deals` и inline-подсказках бота

- `/deals` и пустой `@бот` показывали «0 ₸»: бот читал `price`/`current_price`, а у находок цена в `new_price`.
- Найдено владельцем на стенде; передача: docs/AGENT_HANDOFF.md.


## 11.11.2026 — 6.31.2: шеринг карточки в Telegram и ряд кнопок карточки товара

- Подготовленное сообщение для «Поделиться» без web_app-кнопки — Telegram больше не отвергает его.
- Кнопки действий карточки товара переносятся на узком экране вместо обрезки.
- Найдено при проверке 6.31.1 владельцем на iPhone; передача: docs/AGENT_HANDOFF.md.


## 11.11.2026 — 6.31.1: исправления полного аудита 6.31.0 (A01–A08)

- Штрихкоды: ручная привязка только администратором с 404/409, автопривязка только однозначного варианта, починка неоднозначных связей (Tompi) при старте, ASCII-валидация и UPC-A как GTIN-13.
- Telegram: подготовка карточки только от своего имени и из данных каталога; deep-link без дублей и с ограничениями.
- Камера сканера останавливается при раннем закрытии; выгрузка и удаление аккаунта покрывают темы Telegram и оценки AI.
- Тесты шлюза восстановлены; передача: docs/AGENT_HANDOFF.md.


## 11.11.2026 — 6.31.0: Сканер штрих-кодов EAN-13, Barcode Resolver и нативные кнопки Mini App

- Встроенный сканер штрихкодов с узкой лазерной рамкой, 2x зумом и фильтрацией соседних QR-кодов для Telegram WebApp и PWA.
- Автоматическое распознавание товара по штрихкоду (GS1 Modulo-10 + SearXNG) и привязка к товарам каталога с бейджем `🏷️ <штрихкод>`.
- Нативные кнопки `MainButton` и `SecondaryButton` в карточке товара, запрос разрешений на уведомления `requestWriteAccess`.
- Проверено на стенде; передача: docs/AGENT_HANDOFF.md.


## 10.11.2026 — 6.30.0: Telegram-бот на возможностях Bot API 10.x

- Карточка `/search` виджетом, меню команд, ход работы консультанта черновиком со «Стоп», учёт блокировки бота, кнопки на сайт как Mini App, погашение устаревших находок.
- Новые возможности выключены по умолчанию и включаются переменными окружения; учёт блокировок и кнопки-Mini App работают сразу.
- Проверено на стенде; обзор и состояние: docs/TELEGRAM_BOT.md, передача: docs/AGENT_HANDOFF.md.


## 09.11.2026 — 6.29.3: G7-1 — исправления повторного аудита v6.29.2 (R01–R03)

- Длинный канал больше не склеивает разные товары в одно предложение.
- Повреждённый ответ Ozon не считается полным обходом; противоречивые URL и номер витрины отклоняются до запроса.
- Ждёт повторного аудита Codex; затем стенд. Детали: docs/AGENT_HANDOFF.md.


## 09.11.2026 — 6.29.2: G7-1 Wildberries/Ozon — доработка после перепроверки

- 6.29.0–6.29.1 (Antigravity): каналы WB/Ozon, исправления аудита Codex G7-A01–A05.
- 6.29.2 (Claude): предложения подтверждённого продавца с витриной WB больше не теряются; сбой и неполный сбор витрины не выдаются за свежую синхронизацию; регрессия счётчика операторов записи снята.
- Ждёт повторного аудита Codex; затем стенд. Детали: docs/AGENT_HANDOFF.md.


## 06.11.2026 — 6.28.11: помощник поиска не уводит модель товара в чужой раздел

- Неизвестный ответ модели не становится разделом; уточнение схемы — только внутри раздела основного плана.
- Честный статус «раздел не определён» вместо «временно недоступен».
- Ждёт приёмки Codex; затем стенд. Детали: docs/AGENT_HANDOFF.md.


## 06.11.2026 — 6.28.10: помощник поиска снова работает

- Найдена причина «временно недоступен»: модель отвечала в форме списка категорий, ответ отбрасывался.
- Принимаются эти формы ответа, неразборчивый ответ не выключает помощник; на стенде 8 из 8 запросов разобраны.
- Ждёт приёмки Codex; затем стенд. Детали: docs/AGENT_HANDOFF.md.


## 06.11.2026 — 6.28.9: утилита перерасчёта — WAL за symlink и сохранность отчётов

- Отчёт не может попасть в служебные файлы настоящей базы, даже если база передана ссылкой.
- Существующий отчёт не перезаписывается; после частичного сбоя продолжение идёт в новый отчёт.
- Ждёт приёмки Codex; затем стенд. Детали: docs/AGENT_HANDOFF.md.


## 05.11.2026 — 6.28.8: безопасность перерасчёта моделей и TiSuper

- Утилита перерасчёта не может испортить базу путём отчёта, пишет план до изменений и честно отражает частичную ошибку.
- Разбор моделей видеокарт не падает на «TiSuper»; chipset из названия пересчитывается вместе с моделью.
- Ждёт приёмки Codex; затем стенд. Детали: docs/AGENT_HANDOFF.md.


## 05.11.2026 — 6.28.7: RX 9070 GRE и единый разбор моделей видеокарт

- Суффикс варианта видеокарты больше не теряется; «Чипсет» разбирается так же, как модель.
- Скрипт перерасчёта `model` проверен на копии базы стенда: 10 товаров RX 9070 → RX 9070 GRE, ID/цены/история не тронуты.
- Ждёт приёмки Codex; затем стенд и перерасчёт на живой базе стенда. Детали: docs/AGENT_HANDOFF.md.


## 05.11.2026 — 6.28.5 на стенде, 6.28.6: скорость фильтра модели GPU

- Принятый v6.28.5 (`ac9286a`) выложен на стенд без push; проверки и находки — docs/AGENT_HANDOFF.md.
- 6.28.6: предусловие по номеру модели вернуло фильтру скорость (≈200 → ≈30 мс). Ждёт приёмки Codex, на стенд не выкладывался.


## 05.11.2026 — 6.28.5: остаток R03 по аудиту v6.28.4

- Фильтр модели GPU не зависит от числа и вида пробелов в названии и поле модели.
- Ждёт приёмки Codex; затем стенд без push, потом решение о выпуске. Детали: docs/AGENT_HANDOFF.md.


## 05.11.2026 — 6.28.4: исправления повторного аудита v6.28.3 (R01–R04)

- Основание ответа ИИ проверяется по характеристике, числу, единице и контексту; инструкции в тексте — не основание.
- Привязка атрибутов к новому названию, фильтр GPU для слитных написаний, VRAM ноутбуков без слова типа.
- Ждёт повторной приёмки Codex; затем стенд без push, потом решение о выпуске. Детали: docs/AGENT_HANDOFF.md.


## 05.11.2026 — 6.28.3: исправления по аудиту v6.28.2 (A01–A09)

- Обогащение каталога: короткие транзакции, отсрочка пустых товаров, ИИ только по настройкам приложения, значения модели только с основанием в тексте.
- Атрибуты: приоритет факта источника над названием, точные правила VRAM/M.2/БП, фильтр модели GPU без захвата Ti/Super.
- Веб-поиск: ноль и сбой квоты останавливают внешний запрос.
- Тесты: 23 пропускавшихся теста видны unittest, защитная проверка discovery, 4 браузерных набора согласованы; два дефекта избранного исправлены.
- Ждёт повторного аудита Codex; push и выкладка — после приёмки. Детали: docs/AGENT_HANDOFF.md.


## 03.11.2026 — 6.19.0: редактор магазинов и каналов в профиле администратора

- Реализован полнофункциональный редактор магазинов в интерфейсе Search-First (`search_first.html`) в разделе профиля администратора.
- Поддержка динамического добавления любого числа ссылок на маркетплейсы с генерацией уникальных идентификаторов каналов.
- Автоматическая синхронизация источников соцсетей в `social_sources` при добавлении/изменении/отключении магазинов.
- Интеграция очереди заявок модерации продавцов с действиями одобрения и отклонения.
- API v2 CRUD для магазинов и каналов с фильтрацией по городам и активности.
- Браузерный тест `tests/frontend/test_frontend_admin_sellers.cjs` (PASS).
- Проверки и stand-only выкладка: docs/AGENT_HANDOFF.md.


## 03.11.2026 — 6.18.9: исправление морфологии поиска и стабилизация frontend

- Морфология FTS5: стемминг множественного числа коротких слов (5-6 букв) позволяет запросам «плиты» и «бритвы» находить «плита» и «бритва».
- Защита `loadSourceDetails` в `search_first.html` от разыменования отсутствующего товара при быстрой навигации.
- Реализация правила SF1-08 для города при навигации без параметра `city` в URL.
- Полное прохождение наборов `test_frontend_deals_watches.cjs` и `test_frontend_search_first.cjs`.
- Проверки и stand-only выкладка: docs/AGENT_HANDOFF.md.


## 03.11.2026 — 6.18.8: классификация товаров с учётом характеристик

- Подтверждённые характеристики источников (verified_source_facts) и параметры каталога (catalog_characteristics) передаются в промпт локального ИИ.
- Эвристический обход модели отключён при наличии характеристик: приоритет отдаётся анализу физических параметров товара.
- Защита от конфликтов: расхождения между источниками или несовпадение названия и характеристик вызывают понижение уверенности и отправку на проверку администратору.
- Просмотр структурированных характеристик товара в окне ручной классификации админки.
- Проверки и stand-only выкладка: docs/AGENT_HANDOFF.md.


## 02.11.2026 — 6.18.7: SC-03, текущие и исторические категории источников

- Scope действующих source URLs передаётся в overview/service monitor/admin assistant; detail знает свой список категорий.
- Архивные категории не влияют на текущие counts/baseline/quality/failure hints; история сохранена.
- Missing observations → unknown; общий прошлый итог магазина не объявляется успехом. Реестр/БД/настройки не меняются.
- Проверки и stand-only выкладка: docs/AGENT_HANDOFF.md.


## 02.11.2026 — 6.18.6: SC-02, безопасные причины ошибок источников

- Allowlisted error_code/phase/page/http_status, контекст запроса без URL/body/headers/raw exception.
- ScanResult metadata, base/DNS/server → source reason/telemetry → admin overview/local-only рекомендации.
- Без миграций/изменения retries/cooldown/quality/baseline/retirement; старые причины не угадываются.
- Проверки и stand-only выкладка: docs/AGENT_HANDOFF.md.


## 02.11.2026 — 6.18.5: SC-01, дубли Moon и Вкусмарт

- Проверка seen_ids после окончательного ID, добавление только успешно разобранной карточки.
- Регрессии nested/fallback/native ID, invalid outer/valid inner, distinct variants, first price и limited coverage.
- Проверки и статус stand-only выкладки: docs/AGENT_HANDOFF.md. Quality/baseline не меняются.


## 02.11.2026 — 6.18.4: обзор состояния сервиса в новой админке

- Read-only обзор с независимыми блоками магазинов/сбора/очереди/local AI/доставки/событий.
- Existing source quality и durable spool stats, явное unknown/unavailable без ложных нулей.
- Local-only помощь по подтверждённым кодам проблем, ссылки на действующие инструменты.
- Проверки и статус стенда: docs/AGENT_HANDOFF.md.


## 02.11.2026 — 6.18.3: Telegram и уведомления в новой админке

- Отдельный раздел подключения/приёма команд/очереди, узкая форма суточной сводки с revision under lock.
- Состояние токена без секрета, getMe без отправки сообщений; RAM отметки polling с last-success/freshness.
- Local-only AI приоритизирует подтверждённые проблемы, без произвольных команд/автоизменений/paid fallback.
- Проверки и статус выкладки: docs/AGENT_HANDOFF.md.


## 02.11.2026 — перенос сбора цен, v6.18.2 (подготовка стенда)

- Codex: отдельная scoped форма периода/магазинов с CAS, runtime/wave summary, legacy payload очищен.
- Только стенд; реальные настройки/ключи не меняются. Проверки — в AGENT_HANDOFF.

## 02.11.2026 — перенос настроек, этап 1, v6.18.1 (локально)

- Codex: local API/model/key + status/check в новой админке, scoped CAS save, безопасный secret workflow.
- Старый payload не отправляет поля подключения; остальные настройки пока прежние. Stand-only, без main push.

## 02.11.2026 — отдельная карточка предложения, v6.18.0 (готово локально)

- Codex: /offer/id, scoped metadata/history/source media, Forte exact objectID.
- Только стенд, без БД/main push/production; проверки в AGENT_HANDOFF.

## 02.11.2026 — карусель фото, v6.17.3

- Codex: fullscreen/zoom, arrows/thumbs/counter, swipe/keyboard/Esc, scroll restore.
- Только стенд; фотографии источников, названия и БД не меняются. Проверки в AGENT_HANDOFF.

## 02.11.2026 — удаление заявок расширения, v6.17.2

- Codex: удаление/остановка запроса с защитой generation; без удаления товаров/разделов.
- Только стенд, по поручению владельца. Проверки в AGENT_HANDOFF.

## 02.11.2026 — навигация управления, v6.17.1

- Codex: разделы по задачам, короткие пояснения, deep links к модели/сбору/боту.
- Данные настроек и права не меняются. Только стенд, проверки в AGENT_HANDOFF.

## 02.11.2026 — сведения источников и галерея, v6.17.0

- Codex по поручению владельца: structured source facts для локального ИИ,
  live description, галерея и краткие сведения ленты. Только стенд; подробности в реестре.

## 02.11.2026 — гостю только вход в закрытом режиме, v6.16.2

- Codex по указанию владельца: отдельный серверный login screen вместо полной оболочки сайта;
  прямые ссылки закрыты, pending approval, точный allowlist API, no-store/Vary Cookie.
- Только стенд; проверки и ограничения — в AGENT_HANDOFF.

## 02.11.2026 — исходные страницы в разборе, v6.16.1

- Codex по поручению владельца: заметная ссылка на исходный товар магазина, раздел и домен;
  архивные предложения, fallback legacy URL и дедупликация. Только стенд.
- Названия и классификация этим изменением не меняются; проверки — в AGENT_HANDOFF.

## 02.11.2026 — ИИ-метки и помощь администратору, v6.16.0 (подготовка стенда)

- Прямое поручение владельца: сохранять название товара, назначать метку классификации;
  помогать администратору со сложными случаями. Исполнитель Codex.
- Новый versioned queue/tag/history, ingestion hooks, локальный ИИ и защищённые ручные решения;
  admin UI/API, новый раздел и фильтры данными. Проверки/стенд — в AGENT_HANDOFF.
- Production не меняется, push в main не выполняется.

## 02.11.2026 — разделение SSD/HDD/RAM, v6.15.8 (стенд)

- Прямое поручение владельца Codex: исправить RAM/HDD в SSD. Уточнена taxonomy,
  добавлены проверки явного типа, пересмотр старых закреплений и защита основных устройств/аксессуаров.
- Стенд `2bec6d6`, healthy; 409 назначений исправлены без изменения цен/предложений/наблюдений.
  Полный suite 2579 PASS; реальные разделы не пересекаются, AMD Radeon находится в RAM.
  Неясные названия не переносятся по догадке. Доказательства — в реестре и отчёте.

## 02.11.2026 — сохранённые условия поиска, v6.15.7 (стенд)

- Реальная проверка отказа ИИ обнаружила расширение старого плана шин 26 → 42.
  Добавлены отдельный приватный intent cache и безопасный fallback старых заявок.
  Стенд `0688823`, healthy; браузер и unavailable дают 8/8/26, полный suite 2575 PASS.
- Исправление и контрольные результаты — в отчёте LSA; production не меняется.

## 02.11.2026 — исправления аудита LSA-01–09, v6.15.6 (подготовка стенда)

- Codex по прямому поручению владельца: единая семантика поиска/наблюдений, устойчивая очередь,
  свежесть подтверждений, город и сохранение ошибок источников; прекращение хранения описаний.
- Приёмка и фактическая версия стенда — в `docs/AGENT_HANDOFF.md`. Прод не меняется.

## 02.11.2026 — короткое название и подтверждённые модели, v6.15.5 (стенд)

- Продолжение после передачи Claude: опрос магазинов коротким названием уже работал в 6.15.4.
  Codex устраняет потерю TopCon/GeoMax в обычной выдаче по «тахеометр»; подтверждения привязаны
  также к сохранённому короткому названию и той же категории. Город/цена/характеристики сохраняются.
- Только стенд, без push и изменений прода. Проверки и статус — в реестре.

## 01.11.2026 — обратная связь повторной проверки каталога, v6.13.2 (стенд)

- Автообновление статуса в админке, подтверждение нажатия, блокировка повторного запуска
  ожидающей/выполняемой задачи и время завершённой проверки. Прод не меняется.

## 01.11.2026 — высота коротких страниц, v6.13.1 (только стенд)

- Codex: вместо фиксированного минимума высоты основного блока — общая flex-оболочка
  с подвалом в пределах окна, если содержимое помещается. Убран двойной мобильный отступ.
- Проверены короткие и длинные страницы, обе темы; прод не меняется.

## 01.11.2026 — локальный ИИ и расширение каталога по спросу, v6.13.0 (стенд)

- По прямому поручению владельца Codex подключил локальный разбор каждого запроса,
  очередь предложений категорий/характеристик и проверку в `/admin`.
- После подтверждения существующие сборщики проверяют ассортимент; фильтры строятся
  из подтверждённых значений. Новые категории и схемы живут в данных, без генерации кода страниц.
- Пустая выдача предлагает уточнение, переход в раздел и явную подписку на появление.
- Реализация, проверки стенда и независимая приёмка разделены в `docs/AGENT_HANDOFF.md`.
- Push и выпуск на прод не выполняются.

> **Работа агентов:** [общие правила](AGENTS.md) · [план развития по этапам](docs/DEVELOPMENT_PLAN.md) · [текущая задача и передача](docs/AGENT_HANDOFF.md).
> Единый живой журнал состояния проекта: **что сделано**, **что делается сейчас** и **планы на будущее**.
> Документ ведется непрерывно и обновляется при каждом этапе разработки.

---

## [v6.12.1] Автосортировка каталога локальным ИИ (2026-11-01, стенд)
Фоновая задача раскладывает товары, с которыми не справились правила; решения от 0.90 применяются, журнал в `category_ai_verdicts`. Только стенд, флаг `CATALOG_AI_SORT_ENABLED`.

## [v6.12.1] Подписи фильтра и сопоставление категорий по целым словам (2026-11-01, стенд)
Панель фильтра: Категория, Цена, Бренд, Модель, Магазин, Тип товара. Синонимы категорий сравниваются по целым словам, на стенде перенесено 230 товаров. Прод не менялся. Подробности: `docs/AGENT_HANDOFF.md`.

## [Search-First: Этап 1-3] Разделение типов (Устройства/Аксессуары/Расходники) и фильтр чистой Модели (v6.12.0, 01.11.2026)
- **Контекст:** поручение владельца по фильтрам и каталожности: разделение вложенных категорий (аксессуары и расходники) от основных устройств, обнаружение совместимости «X для Y», выделение отдельного чистого фильтра «Модель» (без цвета и характеристик памяти).
- **Реализация:**
  - **Классификация типов товаров (`domain/models.py`, `catalog_classifier.py`)**: поле `item_kind` (`device`, `accessory`, `consumable`), категории аксессуаров/расходников (`phone_cases`, `phone_glass`, `cables_chargers`, `printer_ink`, `vacuum_parts`), выявление совместимости («X для Y») и изоляция бренда аксессуара (Baseus, Spigen, Hoco и др.) от совместимого устройства (iPhone, Galaxy).
  - **Экстракция чистой модели (`extract_clean_model`)**: детерминированное извлечение базовой модели товара без цветов (Black, Titanium, White...), объёмов памяти (128GB, 8/256...), диагоналей и маркетинговых слов для ключевых продуктовых линеек (iPhone, Galaxy, Redmi, RTX, Ryzen, iPad, MacBook и др.).
  - **Фасеты и поиск 2.0 (`repositories/search_repo.py`, `domain/search_core.py`, `web/server.py`)**: эндпоинт `/api/v2/search` возвращает фасеты `model_facets` и `kind_facets`, принимает параметры `model` и `kind`, сохраняя независимость групп фасетов.
  - **Пользовательский интерфейс (`web/templates/search_first.html`)**: в фильтрах каталога добавлена полоса быстрого выбора типа товара (Все / 📱 Устройства / 🔌 Аксессуары / 🌀 Расходники) и блок фильтрации по Модели со списком популярных моделей для текущей выборки.
  - **Бэкфилл и схемы (`repositories/schema_v2.py`, `repositories/product_repo.py`, `scripts/backfill_catalog_classification.py`)**: добавлены колонки и индексы `model` и `item_kind`, обновлён скрипт пакетного бэкфилла.
- **Тесты:** расширен сьют `tests/test_catalog_classifier.py` (6 тестов, 40 сабтестов), регресс `test_search_first_stage1.py` (16 тестов), `test_search_core_v2.py` (22 теста) — полный сьют search 207/207 PASS. Ветка `feature/search-first-stage-1`.

---

## [Search-First: Этап 1-2] Каталогизация, фильтры Магазин-Товар-Бренд, мобильная навигация и Telegram WebApp (v6.11.0, 01.11.2026)
- **Контекст:** поручения владельца по развитию Search-First концепции: иерархия фильтров Магазин → Что за товар → Бренд, гибридная каталогизация с локальным ИИ, редизайн мобильной навигации с центрированным поиском FAB, Telegram WebApp авторизация и управление доступом пользователей.
- **Реализация:**
  - **Гибридный классификатор товаров (`catalog_classifier.py`)**: 150+ розничных брендов Казахстана, определение канонических категорий по ключевым словам, удаление префиксов магазинов, интеграция fallback на локальный ИИ (Ollama `qwen3-vl:8b-instruct`) на стенде.
  - **Пайплайн адаптеров (`domain/adapter.py`)**: автоклассификация при обработке входящих предложений и сохранение поля `brand` в таблице `canonical_products`.
  - **Бэкфилл базы данных (`scripts/backfill_catalog_classification.py`)**: обработка 106 664 существующих товаров за 7,63 сек (~14 000 шт/сек) с перестроением FTS-индекса.
  - **Иерархия фильтров (`web/templates/search_first.html`)**: десктопная панель и мобильная шторка перестроены в приоритет: 1. Магазины, 2. Что за товар, 3. Бренд, 4. Цена, 5. Состояние, 6. Условия рассрочки/наличия.
  - **Мобильная навигация**: нижняя панель на 5 табов с плавающей кнопкой поиска по центру (FAB), фото аватара пользователя в табе профиля, скрытие профиля из шапки на смартфонах для просторного выбора города без горизонтального скролла.
  - **Telegram WebApp**: верификация HMAC-SHA256 подписи в `POST /api/auth/telegram-webapp` и фоновая бесшовная авторизация в Mini App.
  - **Управление пользователями**: блок одобрения/блокировки пользователей администратором в профиле.
- **Тесты:** новые тесты `tests/test_catalog_classifier.py` (4 теста), регресс `test_deals_feed_v2.py` (15 тестов), `test_search_first_stage1.py` (16 тестов) — 35/35 PASS; `test_release_notes.py` — 5/5 PASS. Ветка `feature/search-first-stage-1`. Стенд `1ed6943` развёрнут и протестирован.

---

## [Search Platform 2.0: Аудит и доработка] Закрытие замечаний SP30-01…SP30-09 (31.10.2026)
- **Контекст:** устранение 9 замечаний независимого аудита Codex (4 P1, 5 P2) согласно [AUDIT_2026-10-31_SEARCH_PLATFORM_30_CODEX.md](docs/AUDIT_2026-10-31_SEARCH_PLATFORM_30_CODEX.md).
- **Реализация:**
  - **SP30-01 (P1)**: `HistoryRepository` сохраняет снимки измерений `(product_id, seller_id, channel_id, condition, city)` при записи точки и батча, исключая утечку прошлых цен в другие товары/состояния.
  - **SP30-02 (P1)**: В `domain/search_core.py` цены продавцов (`min_price`, `max_price`, `best_new_price`, `best_used_price`) и сортировка рассчитываются строго по доступным (purchasable) предложениям; недоступные офферы не занижают цену.
  - **SP30-03 (P2)**: Согласован контракт UI и DTO групп продавцов (`channels_available`/`channels`, `best_offer`/`best_channel_offer`).
  - **SP30-04 (P1)**: Честные статусы масштабирования в отсутствие схемы (`ERROR_NO_SCHEMA`) и замеров (`NOT_MEASURED`). Валидация NaN и согласованные формулировки SLA.
  - **SP30-05 (P1)**: Оптимизация плана выполнения запроса SQLite в `repositories/schema_v2.py`: удален неселективный `idx_offers_active`, добавлены покрывающие индексы `idx_offers_prod_active`, `idx_sellers_active`, `idx_channels_active` и сбор статистики `ANALYZE`. **Задержка поиска p95 на 100 000 офферах снижена с 2334 мс до 13.2 мс (в 178 раз быстрее)**.
  - **SP30-06 (P2)**: В бенчмарке устранены неверные связи каналов и продавцов (`mismatched_seller_channels = 0`), честный замер размеров через `dbstat`.
  - **SP30-07 (P2)**: `DiscoveryRepository` — дедупликация активных задач, накопление спроса, корректная агрегация реальных статусов (`RUNNING`, `REVIEW_REQUIRED`, `APPROVED`, `INDEXED`).
  - **SP30-08 (P2)**: Строгое сравнение бренда в `SearchRepository`: аксессуары чужих производителей из title не попадают в выдачу фильтра бренда.
  - **SP30-09 (P2)**: Нормализация дат и отсечение будущих таймстампов в `domain/provenance.py`.
- **Тесты:** создан сьют `tests/core/test_audit_sp30_fixes.py` (8 тестов); полный регресс Python: **2369/2369 OK** (143.7 с); Playwright: **21/21 PASS**; `release_gate.py secrets`: **PASS**; `git diff --check`: **PASS**. Ветка `main`.

---

## [Search Platform 2.0: Этап 30] Масштабирование и контрольные точки (Scale Checkpoints) (31.10.2026)
- **Контекст:** реализация завершающего Этапа 30 Search Platform 2.0 согласно [SEARCH_PLATFORM_PLAN.md](docs/SEARCH_PLATFORM_PLAN.md) по поручению владельца («Все по очереди. Пишем и охватываем тестами. Крупные этапы после разработки только охватываем аудитом остальное только авто тестами и стендом. Делаем. но не забывай обновлять стенд. на нем я визуально тестирую новые возможности после разработки»).
- **Реализация:**
  - Контрольные точки масштабирования: `100k`, `500k`, `1m`, `5m`, `10m` офферов.
  - Доменный модуль бенчмаркинга (`domain/scale_bench.py`): сбор ключевых метрик масштабирования (search p95, write latency 1k batch, db size, fts size, price history size, backup duration via `sqlite3_backup`, memory RSS, cold startup).
  - Объективный вердикт по архитектуре хранилища: `STAY_ON_SQLITE` vs `EVALUATE_POSTGRESQL`.
  - CLI инструмент `scripts/benchmark_scale.py` для замеров и экспорта в JSON.
  - Административный эндпоинт `GET /api/v2/admin/scale/summary` (`@require_admin`).
  - Уровень 5 (Scale Checkpoints) в мониторинге 2.0 (`web/templates/monitoring.html` и `domain/monitoring_v2.py`) с карточками метрик, шкалой прогресса и вердиктом хранилища.
- **Тесты:** создан сьют `tests/core/test_scale_benchmark.py` (5 тестов). Полный регресс Python: **2361/2361 OK** (141.1 с); браузерные тесты Playwright: **21/21 PASS**; `release_gate.py secrets`: **PASS**; `git diff --check`: **PASS**. Ветка `main`.

---

## [Search Platform 2.0: Этап 29] Local DB evolution & Repository Layer (31.10.2026)
- **Контекст:** реализация Этапа 29 Search Platform 2.0 согласно [SEARCH_PLATFORM_PLAN.md](docs/SEARCH_PLATFORM_PLAN.md) по поручению владельца («Все по очереди. Пишем и охватываем тестами. Крупные этапы после разработки только охватываем аудитом остальное только авто тестами и стендом. Делаем. но не забывай обновлять стенд. на нем я визуально тестирую новые возможности после разработки»).
- **Реализация:**
  - Создание 7 канонических репозиториев для изоляции доменной логики от SQLite и подготовки бесшовного перехода на PostgreSQL:
    - `ProductRepository`: канонические товары, методы `count()`, `list_all()`, поиск и FTS5.
    - `SellerRepository`: продавцы, каналы, методы `count()`, `list_sellers()`.
    - `OfferRepository`: предложения продавцов, методы `count_offers()`, `deactivate_offer()`.
    - `SearchRepository`: движок поиска FTS, фасеты брендов, популярные категории.
    - `HistoryRepository` (`repositories/history_repo.py`): изолированные ряды динамики цен `(product_id, seller_id, channel_id, condition)` без смешения каналов, запись одиночных точек и батчей, статистика истории цен.
    - `DiscoveryRepository` (`repositories/discovery_repo.py`): единый фасад управления адаптивными поисковыми задачами (`discovery_tasks`), кандидатами (`seller_candidates`) и соц. источниками (`social_sources`), расчет воронки Discovery.
    - `TelemetryRepository` (`repositories/telemetry_repo.py`): поисковые события, расчет KPI (p50/p95 задержка, распределение исходов), системные события телеметрии (Fail-Open).
  - В `web/server.py` эндпоинт `/api/v2/products/{product_id}/history` переведён на `HistoryRepository`.
- **Тесты:** создан сьют `tests/core/test_repository_layer.py` (7 тестов). Полный регресс Python: **2356/2356 OK** (141.1 с); браузерные тесты Playwright: **21/21 PASS**; `release_gate.py secrets`: **PASS**; `git diff --check`: **PASS**. Ветка `main`.

---

## [Search Platform 2.0: Этап 28] Trust & Provenance (проверяемые факты о продавцах и офферах) (31.10.2026)
- **Контекст:** реализация Этапа 28 Search Platform 2.0 согласно [SEARCH_PLATFORM_PLAN.md](docs/SEARCH_PLATFORM_PLAN.md) по поручению владельца («Все по очереди. Пишем и охватываем тестами. Крупные этапы после разработки только охватываем аудитом остальное только авто тестами и стендом. Делаем. но не забывай обновлять стенд. на нем я визуально тестирую новые возможности после разработки»).
- **Реализация:**
  - **Правило этапа 28**: полностью исключена голословная надпись «Проверенный продавец» только из-за присутствия в нескольких источниках.
  - **Факты провенанса продавца (`SellerProvenance`)**: сбор объективных данных без оценочных суждений:
    - Физический адрес найден
    - Сайт найден
    - Instagram / Telegram / WhatsApp найдены
    - Присутствие на маркетплейсах (Kaspi, Forte, Halyk)
    - Контактный телефон найден
    - Публичный БИН указан
    - Последняя активность сегодня (офферы за последние 24 часа)
  - **Паспорт предложения (`OfferProvenance`)**:
    - В `AggregatedOffer` передаются `source`, `observed_at`, `published_at`, `freshness` и структура паспорта `provenance`.
  - **Визуализация в UI поиска 2.0 (`web/templates/index.html`)**:
    - В аккордеоне продавцов карточки товара отображаются цветные чипы подтверждённых фактов провенанса.
    - В списке предложений каждого продавца выводятся метка источника (`off.source`), время наблюдения (`off.observed_at`) и индикатор свежести.
- **Тесты:** создан сьют `tests/core/test_search_provenance_facts.py` (4 теста: объективные факты без плашки «Проверенный продавец», паспорт предложения, прямой вызов `build_offer_provenance`, эндпоинт `/api/v2/search`). Полный регресс Python: **2349/2349 OK** (143.4 с); браузерные тесты Playwright: **21/21 PASS**; `release_gate.py secrets`: **PASS**; `git diff --check`: **PASS**. Ветка `main`.

---

## [Search Platform 2.0: Этап 27] Self-registration продавцов (UI & Onboarding Flow) (31.10.2026)
- **Контекст:** реализация Этапа 27 Search Platform 2.0 согласно [SEARCH_PLATFORM_PLAN.md](docs/SEARCH_PLATFORM_PLAN.md) по поручению владельца («Все по очереди. Пишем и охватываем тестами. Крупные этапы после разработки только охватываем аудитом остальное только авто тестами и стендом. Делаем. но не забывай обновлять стенд. на нем я визуально тестирую новые возможности после разработки»).
- **Реализация:**
  - В публичном интерфейсе (`web/templates/index.html`) внедрены точки входа в регистрацию магазина: заметная кнопка в шапке сайта (`header`), кнопка «+ Подключить» в карточке KPI «Активные магазины» и ссылка в футере сайта.
  - Форма модального окна `#modalRegisterSeller`: валидация названия, города, сайта, телефона/WhatsApp, Instagram, Telegram, маркетплейсов и БИН (12 цифр), информативное уведомление с ID заявки и количеством найденных каналов.
  - В `web/server.py` добавлена устойчивая нормализация решений модератора (`APPROVE` / `APPROVED`, `REJECT` / `REJECTED`).
- **Тесты:** создан сьют `tests/web/test_seller_onboarding_ui.py` (3 теста: валидация, регистрация, одобрение админом с созданием магазина и каналов). Полный регресс Python: **2345/2345 OK** (138.6 с); браузерные тесты Playwright: **21/21 PASS**; `release_gate.py secrets`: **PASS**; `git diff --check`: **PASS**. Ветка `main`.

---

## [Search Platform 2.0: Этапы 25–26] Freshness Periodic Reaper & Price History 2.0 UI (31.10.2026)
- **Контекст:** реализация Этапов 25 и 26 Search Platform 2.0 согласно [SEARCH_PLATFORM_PLAN.md](docs/SEARCH_PLATFORM_PLAN.md) по поручению владельца («Все по очереди. Пишем и охватываем тестами. Крупные этапы после разработки только охватываем аудитом остальное только авто тестами и стендом. Делаем. но не забывай обновлять стенд. на нем я визуально тестирую новые возможности после разработки»).
- **Реализация:**
  - **Этап 25 (Freshness Periodic Reaper & Auto-expiry)**:
    - Доменная функция `reap_expired_offers` (`domain/freshness_v2.py`) для периодического списания предложений с истекшим сроком жизни (`expires_at <= now`) или превысивших предельный порог источника (Story > 24ч, Food > 24ч, Retail API/YML > 72ч, Website > 168ч, Social/Used > 336ч). Поддержка `dry_run` и телеметрии.
    - Функция `get_freshness_stats` для подсчета распределения по состояниям свежести и кандидатов к списанию.
    - HTTP API: `POST /api/v2/admin/freshness/reap` и `GET /api/v2/admin/freshness/stats` (защищены `@require_admin`).
    - Мониторинг UI (`web/templates/monitoring.html`): блок списателя (Reaper 2.0) на Уровне 4 с кнопкой запуска списания, индикатором и автообновлением.
  - **Этап 26 (Price History 2.0 в UI)**:
    - В `web/templates/index.html` добавлено модальное окно `#modalProductHistory`: изолированные серии динамики цен по магазинам, каналам (Сайт, Kaspi, Forte, Halyk, Instagram, WhatsApp) и состояниям (Новое / Б.у.) без смешения данных.
    - Фильтры каналов и состояний, векторный SVG график-спарклайн динамики цен и хронологическая таблица наблюдений.
    - Кнопки «История цен 2.0» в карточках выдачи поиска 2.0 (`renderSearchV2ProductCards`) и витрине продавца.
    - В `web/server.py` обеспечена обратная совместимость структуры ответа `/api/v2/products/{product_id}/history`.
- **Тесты:** создан сьют `tests/core/test_freshness_reaper.py` (6 тестов). Полный регресс Python: **2342/2342 OK** (145.7 с); браузерные тесты Playwright: **21/21 PASS**; `release_gate.py secrets`: **PASS**; `git diff --check`: **PASS**. Ветка `main`.

---

## [Search Platform 2.0: Этапы 23–24] Monitoring Center 2.0 & Observability + UI Showcase (31.10.2026)
- **Контекст:** реализация Этапов 23–24 Search Platform 2.0 согласно [SEARCH_PLATFORM_PLAN.md](docs/SEARCH_PLATFORM_PLAN.md) и визуальная интеграция возможностей Search Platform 2.0 в UI стенда по поручению владельца («Делаем. но не забывай обновлять стенд. на нем я визуально тестирую новые возможности после разработки»).
- **Реализация:**
  - В интерфейсе Центра Мониторинга (`web/templates/monitoring.html`) добавлен интерактивный раздел «⚡️ Search Platform 2.0» с четырьмя уровнями:
    - `Seller Level (L1)`: активные продавцы, подтвержденные каналы, верифицированные ID, очередь модерации и воронка Discovery.
    - `Source Level (L2)`: профили извлечения по ярусам Tier 1–7, форматы каталогов (YML, API, HTML, JSON...), статус парсеров соцсетей (Instagram, Telegram).
    - `Channel Level (L3)`: каналы по типам, таблица межканального арбитража цен одного продавца (`cross_channel_discrepancies`) со спредом % и дельтой в тенге.
    - `Offer Level (L4)`: свежесть предложений по типам источников (Fresh, Aging, Stale, Expired), отсеянные правилами качества товары.
    - Корреляционная телеметрия Observability (`request_id`, `scan_id`).
  - Интеграция `platform_v2_section` в `monitoring.py` для контрактного соответствия UI.
  - Поиск v2 (`web/server.py`): передача фильтров `category` и `brand` в `SearchCore`, удаление ложной пометки `unsupported`.
  - Пользовательский интерфейс (`web/templates/index.html`):
    - Категории 2.0: динамическая загрузка дерева таксономии (`/api/v2/categories`) с количеством товаров в фильтре категорий каталога и поиска.
    - AI Search Assistant 2.0: переключатель режима «⚡️ Search Platform 2.0» в шапке консультанта с отображением распознанного плана, честного обоснования цен и плашек экономии и подтвержденной рассрочки.
    - Группировка каналов продавцов: карточки товаров отображают всех продавцов со сгруппированными каналами (Сайт, Kaspi, Forte...), бейджами дилеров и диапазоном цен.
- **Тесты:** создан сьют `tests/web/test_monitoring_v2_endpoint.py` (4 теста). Полный регресс Python: **2336/2336 OK**; браузерный фронтенд Playwright: **21/21 PASS**; `release_gate.py secrets`: **PASS**; `git diff --check`: **PASS**. Ветка `main`.

---

## [Search Platform 2.0: Этап 22] AI Search Assistant — Интеллектуальный поиск и подбор товаров 2.0 (31.10.2026)
- **Контекст:** реализация Этапа 22 Search Platform 2.0 согласно [SEARCH_PLATFORM_PLAN.md](docs/SEARCH_PLATFORM_PLAN.md) по поручению владельца («Делаем. но не забывай обновлять стенд. на нем я визуально тестирую новые возможности после разработки»).
- **Реализация:**
  - Доменный сервис `SearchAssistant` и план запроса `SearchAssistantPlan`: трансформация запросов на естественном языке («ноутбук для бухгалтера до 400 тысяч», «где дешевле купить iPhone 16 Pro, если мне нужна рассрочка?») в структурированные фильтры Search Core 2.0 (профессия/роль, бюджет, состояние, рассрочка).
  - Поиск предложений с подтвержденной рассрочкой `_has_confirmed_installment` и автоматическое межканальное сравнение `cross_channel_comparison` (разница цен между прямым магазином и рассрочкой на маркетплейсе).
  - Формирование структурированного резюме `explanation` строго по реальным товарам из базы данных (нулевой риск галлюцинаций), выбор лучшего предложения в рассрочку `best_installment_offer` и общего лидера по цене `best_overall_offer`.
  - HTTP API: эндпоинт `POST /api/v2/ai/assistant` с валидацией, фильтрацией и защитой от перегрузки `consultant_limiter`.
- **Тесты:** создан сьют `tests/ai/test_search_assistant_v2.py` (7 тестов). Полный регресс Python: **2332/2332 OK**; браузерный фронтенд Playwright: **21/21 PASS**; `release_gate.py secrets`: **PASS**; `git diff --check`: **PASS**. Ветка `main`.

---

## [Search Platform 2.0: Этап 18] Search Results: Seller Grouping & Brand Authority (31.10.2026)
- **Контекст:** реализация Этапа 18 Search Platform 2.0 согласно [SEARCH_PLATFORM_PLAN.md](docs/SEARCH_PLATFORM_PLAN.md) по поручению владельца («Все по очереди. Пишем и охватываем тестами. Крупные этапы после разработки только охватываем аудитом остальное только авто тестами и стендом. Делаем»).
- **Реализация:**
  - Доменная сущность `SellerOffersGroup`: группировка каналов одного продавца (direct, kaspi, forte, instagram и др.) внутри карточки товара `ProductSearchResult` для исключения ложного задвоения магазинов в поисковой выдаче.
  - Агрегация ценовых ярусов на уровне продавцов: подсчет `new_sellers_count` и `used_sellers_count`, диапазон цен и выбор лучшего канала продавца `best_offer`.
  - Brand Authority: расчет фасетов брендов `brand_facets` в `SearchResponse2` с нормализацией регистра и алиасов брендов (`BRAND_MAPPINGS`), поддержка точной фильтрации по бренду в SQL FTS/LIKE и в API `GET /api/v2/search?brand=...`.
- **Тесты:** создан сьют `tests/core/test_search_results_grouping.py` (5 тестов). Полный регресс Python: **2325/2325 OK**; браузерный фронтенд Playwright: **21/21 PASS**; `release_gate.py secrets`: **PASS**; `git diff --check`: **PASS**. Ветка `main`.

---

## [Search Platform 2.0: Этап 17] Category Architecture — Иерархическая таксономия категорий 2.0 (31.10.2026)
- **Контекст:** планомерная реализация Search Platform 2.0 согласно [SEARCH_PLATFORM_PLAN.md](docs/SEARCH_PLATFORM_PLAN.md) по поручению владельца («Все по очереди. Пишем и охватываем тестами. Крупные этапы после разработки только охватываем аудитом остальное только авто тестами и стендом. Делаем»).
- **Реализация:**
  - Доменная сущность `Category` и встроенная каноническая таксономия `MASTER_TAXONOMY` (10 корневых направлений L1 и более 25 L2 подкатегорий со схемами атрибутов и алиасами для нормализации категорий из разных торговых площадок).
  - Модуль `TaxonomyMapper` для нормализации категорий магазинов, сопоставления по алиасам/slug/имени, поиска поддерева `get_subtree_ids()`, навигационной цепочки `get_breadcrumbs()` и построения дерева `build_tree()`.
  - Таблица `categories` в SQLite со схемой v2, репозиторий `CategoryRepository` с автосидированием `seed_defaults_if_empty()` и подсчетом товаров `count_products_by_category()` (с поддержкой фильтра по городу).
  - Интеграция с `SearchRepository` и `SearchCore`: фильтрация по категории с учетом полного поддерева дочерних категорий, автоматический расчет фасетов `category_facets` в `SearchResponse2`.
  - HTTP API: `GET /api/v2/categories` (дерево категорий с `product_count` или плоский список при `?tree=false`), `GET /api/v2/categories/{id_or_slug}` (детали, атрибуты, подкатегории, breadcrumbs), сохранение обратной совместимости `GET /api/categories`, передача параметра `category` в `GET /api/v2/search`.
- **Тесты:** создан сьют `tests/core/test_category_architecture.py` (18 тестов). Полный регресс Python: **2320/2320 OK**; браузерный фронтенд Playwright: **21/21 PASS**; `release_gate.py secrets`: **PASS**; `git diff --check`: **PASS**. Ветка `main`.

---

## [Выпуск 6.9.3] Исправления замечаний приёмки 6.9.2: V692-01…03 (31.10.2026, ждёт приёмки Codex)
- **Статус выпуска:** принят Codex (74b80a0), опубликован 31.10.2026 (`710fe0e`, тег `v6.9.3`); прод отвечает 6.9.3.
- **Контекст:** [приёмка Codex 6.9.2](docs/REACCEPTANCE_2026-10-31_V692_CODEX.md) выявила 3 остаточных краевых дефекта (1 P1, 2 P2).
- **Реализация:**
  - V692-01 (P1): поддержка составных фасовок вида `/100 г`, `/1 кг`, `/0,5 л`, `/100g`, `за 100 г` в `domain/social_content.py`; исключены ложные сопоставления с размером одежды «/ L» и сотовой связью «5G»; карточки получают разные канонические ключи и сохраняют основание цены.
  - V692-02 (P2): в `database.py` (`_rekey_social_offers_conn`) при слиянии оператором по SAME и равном времени сохраняется более свежий Telegram post_id.
  - V692-03 / V693-01 (P1): `scripts/scrub_social_content.py` меняет файлы только через SQLite (`secure_delete`, проверяемый checkpoint, VACUUM); незавершённая физическая очистка возвращает отдельный результат и код выхода 3.
  - V693-02 (P2): явные `/1g`, `/5g`, `/0.5g` сохраняют единицы, `S24/5G` и `/ L` единицей не считаются.
- **Статус:** проверено на полном сьюте Python, frontend и независимых edge-тестах аудитора (7/7 OK). Ветка `main`.

## [Выпуск 6.9.2] Исправления повторной приёмки, FA69R-01…07 (31.10.2026, ждёт приёмки Codex)
- **Контекст:** [повторная приёмка](docs/REACCEPTANCE_2026-10-31_V691_CODEX.md) не приняла 6.9.1. Детали — в CHANGELOG, состояние — в [передаче](docs/AGENT_HANDOFF.md).
- **Статус:** код и тесты локально; независимой приёмки, публикации и проверки на проде нет.

## [Выпуск 6.9.1] Исправления аудита 6.9.0, FA69-01…14 (31.10.2026, ждёт приёмки Codex)
- **Контекст:** [аудит Codex](docs/FULL_AUDIT_2026-10-31_V690_CODEX.md) не принял 6.9.0. Детали исправлений — в CHANGELOG, состояние — в [передаче](docs/AGENT_HANDOFF.md).
- **Статус:** код и тесты локально; не закоммичено, не опубликовано, независимой приёмки и проверки на проде нет.

## [Выпуск 6.9.0] Search Platform 2.0: Vision, Social Pipeline, Seller Discovery & Classifieds (31.10.2026)
- **Контекст:** закрытие незавершённых функциональных этапов Search Platform 2.0 по прямому поручению владельца («Частые аудиты тормозят разработку. Мы только на первом этапе планов по разработке из 20 проектных. Все по очереди. Пишем и охватываем тестами. Крупные этапы после разработки только охватываем аудитом остальное только авто тестами и стендом. Делаем»).
- **Реализация:**
  - **Seller Discovery & Source Profiler (Этапы 5, 7, 14):**
    - В `CandidateRepository` реализованы расширенные фильтры (`find_candidates` по статусам, источникам, городу, домену, телефону, поисковому запросу `q`, пагинация), метод подсчета `count_candidates`, аналитика воронки `get_discovery_stats` (распределение по статусам жизненного цикла, источникам, 7 тирам сбора и форматам), а также метод повторного профилирования `profile_candidate`.
    - В `DiscoveryTaskRepository` добавлен метод `create_manual_task` с автоматической генерацией поисковых фраз под Google, 2GIS, Instagram, Kaspi через `SearchPatternGenerator`.
    - В `web/server.py` реализованы API-эндпоинты администратора: `GET /api/v2/admin/discovery/stats`, `GET /api/v2/admin/discovery/candidates`, `POST /api/v2/admin/discovery/candidates/{id}/profile`, `POST /api/v2/discovery/tasks/create`.
    - В `web/templates/monitoring.html` добавлена вкладка панели мониторинга `/monitoring#discovery` (воронка кандидатов, фильтры, поиск, кнопки «Профилировать», «Одобрить», «Отклонить», создание задач спроса).
    - Создан сьют тестов `tests/web/test_seller_discovery_api.py` (6/6 OK).
  - **Вторичный рынок / Classifieds / Condition (Этап 4):**
    - В `domain/condition.py` поддержана обработка `AggregatedOffer` в `build_condition_breakdown`.
    - В `domain/search_core.py` и `repositories/search_repo.py` реализовано строгое разделение ценовых ярусов: `best_new_price`, `best_used_price`, `condition_breakdown`, `is_used_only`, классификация частных продавцов `is_private_seller` (Classifieds / OLX) и фильтрация по `seller_type` (`all`, `business`, `private`).
    - Создан сьют тестов `tests/sellers/test_classifieds_search.py` (6/6 OK).
  - **Пакетная миграция C4 на k2:**
    - Проверены и успешно выполнены все тесты миграции `tests/core/test_migrate_to_k2.py` (11/11 OK).

---

### 31.10.2026 — P17-D: Мультимодальный Vision по изображениям (Antigravity)
- **Контекст:** закрытие технического долга Search Platform 2.0 (S2-E10, этап P17-D). Прямое поручение владельца: «Теперь вернемся к тому что не доделано. Нужно все доделать».
- **Реализация:**
  - Мультимодальный ввод изображений (`image_bytes`, `mime_type`) подключён в `ai_service.py` для локальной модели (`qwen3-vl:8b-instruct` через Ollama `/v1/chat/completions` с форматом `image_url`), Gemini (`inline_data`) и OpenAI (`image_url`). При чисто текстовых запросах сохранена 100% обратная совместимость со всеми существующими моками без `image_bytes`.
  - Зарегистрирована внутренняя задача `vision_extraction` в `ai_router.py` (политика INTERNAL, timeout 45 с, fallback разрешён, cache_ttl 0).
  - В `domain/vision_extraction.py` реализован промпт `VISION_EXTRACTION_PROMPT` с правилами извлечения товаров, цен, старых цен, единиц измерения и жесткой изоляцией визуального текста от инструкций (защита от prompt injection).
  - Реализованы асинхронные методы `VisionExtractionEngine.extract_from_image` и `VisionExtractionEngine.extract_from_observation_async` (поддерживает байты картинки, base64 в метаданных и локальный файл, с детерминированным fallback на OCR).
  - Улучшены регулярные выражения цен (`KZT_RE`, `RUB_RE`, `USD_RE`), исключающие слияние буквенно-цифровых суффиксов моделей (напр., iPad Air M2 329 990 ₸ не парсится как 2 млн).
- **Тесты:** добавлен комплексный сьют `tests/ai/test_vision_extraction.py` (11 тестов: постер с крупной ценой, прайс-лист 5+ товаров, зачёркнутая цена старая > новой, отсечение RUB/USD, цена за кг/вес, память/размеры рядом с ценой, закрытая/размытая цена -> `publishable=False`, `Цена не определена`, prompt injection, fallback с локальной модели на Gemini, поддержка форматов ввода). Полный сьют проекта: **2204 тестов OK**, secrets scan PASS, diff-check PASS. Ветка: `feature/p17-d-vision-extraction`. Готово к аудиту Codex.

---

### 31.10.2026 — Решение владельца: продуктовая приёмка этапа C2
- На основе точечных метрик качества (истинных склеек 2929 против 1336 у Gemini, прирост в 2,2 раза; ложных склеек 112 против 531, сокращение в 4,74 раза, точечное отношение 0,211) владелец утвердил **продуктовую приёмку этапа C2** без дальнейшего расширения ручной выборки ради формального смещения статистической границы с 1,092 до < 1,0.
- Этап C2 считается пройденным по продуктовым критериям. Открыт переход к следующим шагам P17-C (теневой режим на проде C5 и подготовка базы C4).

### 31.10.2026 — Codex: исправлены оставшиеся источники C2

- По прямому поручению владельца обновлены ссылки Philips/NOMAD/Jabra в журнале loss и общем sample; NOMAD 113 переведён в uncertain из-за неподтверждённого отличия охлаждения. Состав выборки и остальные метки сохранены.
- Пересчёт и отдельная арифметика всех четырёх сценариев совпали: верхняя граница ложных **1,092 > 1**, C2 не подтверждён. Самопроверка, независимая приёмка отдельно; [свидетельства](docs/audit_evidence/2026-10-31-c2-source-fix/README.md). Приложение и рабочие данные не менялись, выпуска нет.

## [Выпуск 6.8.0] P17-C5 теневой режим, модерация склеек и правила k2 (31.10.2026)

- Поручение владельца: «Делай» (выпуск 6.8.0). Теневой режим нормализации, панель модерации спорных склеек в мониторинге, обновленные правила ключей k2 (разделение BOX/OEM, ревизии, Wi-Fi). Продуктовая приёмка этапа C2 владельцем. 2193 тестов OK, аудит Codex принят.

## [Выпущено 6.7.1, k2 выключен] P17-C — стандарт ключа товара и постепенный перевод всего AI на локальную модель (Claude, с 29.10.2026)

- Решения владельца: «постепенно всё отдавать локальной; не справляется — искать другую модель»; «ключ стандартизовать — сегодня одна модель, завтра другая»; «главное, чтоб работало». План — `docs/DEVELOPMENT_PLAN.md`, P17-C (C1–C6).
- ✅ C1, шаг 1: `product_key.py` — модель извлекает поля (бренд, модель, артикул, варианты, «без бренда»), а ключ `k2:бренд:модель[:варианты]` собирает код по правилам: справочник брендов, единицы, без цветов и пустышек, без бренда — без ключа. `tests/core/test_product_key.py` (6): одни и те же поля в разных записях дают один ключ. Пока ни к чему не подключено — поведение сайта не меняется.
- ✅ C1 подключение: `ai_key_standard` (v1 по умолчанию, защищённая настройка). При k2 нормализация просит поля по схеме, хранит их в `title_fields` с версией и моделью, ключ строит код. На проде ничего не включено.
- ✅ C2: `scripts/eval_product_keys.py` — полнота и склейки ключей модели против групп Gemini. Поля сохраняются, правила проверяются повторно без вызовов модели (`--rescore`).
- 🔄 C3: `qwen3-vl:8b-instruct` на 80 группах (204 названия). Полнота выросла с 0,62 до **0,81** после правок правил: габариты и частоты вне ключа, объём и диагональ из названия, 1000 ГБ = 1 ТБ, без артикула в модели. Ложных склеек нет: все четыре — один товар (Ryzen 5 3500X OEM), который Gemini разделил. Остаток пропусков — как модель разбивает поля. Подробности — `docs/AI_LOCAL_POLICY.md`. Сравнение по слову владельца («Compare models»), тот же набор: `gemma3:12b` — 0,803 за 363 с, `qwen3:14b` — 0,781 за 495 с. Модель крупнее не помогает: все три пропускают одни и те же пары «серия ↔ только артикул», часть из них — ошибки эталона Gemini. **Остаётся `qwen3-vl:8b-instruct`.** Тестовые модели удалены по слову владельца.
- ✅ C3: связь по артикулу производителя (`product_key.link_by_article`, слово владельца «Yes, start»). Два названия одного бренда с одинаковым сильным артикулом получают один ключ, если объём и модели не противоречат. Полнота qwen выросла с 0,809 до **0,874**, ложных склеек нет. Первая версия склеила Jabra Evolve2 65 и 85 через общий адаптер — исправлено защитой и регрессией.
- ✅ C3, шаг 2 (Antigravity): подключение связи по артикулу (`link_by_article`) в конвейер нормализации `ai_service` при `standard=k2`. Таблица `title_articles` (`brand:article → title_hash, canonical_key`), поиск существующих артикулов в БД (`find_titles_by_articles`), функция `product_key.resolve_keys_with_articles`, связывание новых названий с сохранением ключей существующих групп (`fixed`) и сохранение новых связей в `title_articles`. Функция `rebuild_title_articles_from_fields`. Регрессии в `test_product_key` и `test_local_ai`, полный suite 2034 OK.
- 📋 C7 (требование владельца): третий источник истины для спорных пар — поиск артикула в интернете и сравнение моделью, вердикт хранится. Источник поиска — свой SearXNG рядом с Ollama (решение владельца 29.10.2026). ✅ Установлен на машине прода (`192.168.28.25:8888`, JSON, без ключей); поиск по артикулу проверен.
- ✅ C7 код: `product_verify.py` — поиск артикула, сравнение локальной моделью, вердикт с порогом 0,8 и ссылками только из выдачи, кэш и суточный предел; настройки `search_api_base` (пусто — выключено) и `search_daily_limit`; 9 регрессий, всего 2029 OK. Пока поисковики отвечали, все 23 спорные пары разобраны верно: 10 из них — ошибки эталона Gemini, ложных «один товар» нет. После ~80 запросов поисковики заблокировали SearXNG: капча и «too many requests», Bing отдаёт мусор и выключен. Ищется бесплатный обход: бесплатные прокси или замена поисковику (решение владельца — только бесплатно). Бесплатный API Google, который выбрал владелец, закрыт для новых пользователей и отключается 01.01.2027. Brave даёт кредит $5 в месяц (≈1000 запросов), нужна карта. Варианты — `docs/AI_LOCAL_POLICY.md`. Yandex Search API бесплатного объёма не даёт: $4 за 1000 запросов днём, $3 ночью. Выбран медленный SearXNG. Ночной замер (один запрос в 90 с) запущен 29.10.2026, итог — утром. Решение владельца: «только SearXNG с таймаутом», замена поисковика — когда найдётся бесплатная альтернатива. Пауза — настройка `search_interval_seconds` (90 с).
- ✅ C7 шаг 3 (Antigravity): проверка поиском включена в конвейер. Таблица `disputed_product_pairs` (очередь спорных пар), постановка в очередь при несовместимости артикулов в `link_by_article`, фоновый воркер `disputed_pairs_background_worker` в `web/server.py` с паузой `search_interval_seconds` и суточным лимитом `search_daily_limit`, функция `process_disputed_queue_tick`: вердикт `same` объединяет товары под общий ключ через `database.unify_canonical_keys`, `different`/`unknown` оставляет раздельные ключи. Регрессии в `tests/ai/test_product_verify.py`, полный набор 2036 OK.
- ✅ C4 (Antigravity): скрипт миграции базы кэша `scripts/migrate_to_k2.py` подготовлен и протестирован. Поддерживает пакетный перевод названий в `k2` локальной моделью с возобновлением (resume), связывание по артикулам (`link_by_article` / `title_articles`), режимы `--dry-run`, `--rescore-only` (без вызовов AI) и `--check-pairs` (замер сохранения пар между магазинами). Регрессии в `tests/core/test_migrate_to_k2.py`, полный набор 2040 OK.
- 🛡 Аудит Codex P17-C (29.10.2026): не принято, P17C-01–07. Исправлено Claude 30.10.2026:
  - связь по артикулу проверяет всю группу: 128 и 256 ГБ не склеиваются через название без объёма; «разные» запрещает связь; Galaxy S24 ≠ S24 Ultra;
  - новый ключ переносится вместе с V2 (предложения, канонический товар, история цен) — и в миграции, и при вердикте «один товар»;
  - предел поиска считает каждую настоящую попытку;
  - спорная пара после сбоя повторяется с нарастающей паузой;
  - проверка пар и миграция соблюдают «AI выкл»;
  - пересборка видит k2-записи, метрика пар исправлена.

  2068 тестов OK.
- 🛡 Повторная приёмка Codex (30.10.2026): два остатка P1, исправлено Claude:
  - при миграции пачками 128 и 256 ГБ больше не склеиваются через уже сохранённый ключ без объёма: объём берётся из полей;
  - после переноса ключа наблюдения за моделью и товаром продолжают следить за ним по прежним ключам;
  - память «известных продавцов» переносится вместе с товаром — без ложных «новый продавец».

  2074 тестов OK.
- ✅ Приёмка Codex P17CR-01/02 (30.10.2026): **принято**, новых блокирующих замечаний нет. 2074 Python OK, frontend 19/19, независимые проверки миграции и наблюдений прошли. Отчёт — `docs/ACCEPTANCE_2026-10-30_P17C_CODEX.md`. Это приёмка кода. Миграцию рабочей базы и включение k2 она не разрешает. Следующий шаг — миграция согласованной копии стенда и проверка качества. Выпуск (push → прод) и миграция — по решению владельца. Новые пути на проде выключены (`ai_key_standard=v1`).
- 🚀 **Выпуск 6.7.0 30.10.2026** («Выпустить 6.7.0», слово владельца): main `2b061e2..ce70a09`, тег v6.7.0. Образ по тегу собран, но тест CI на main упал (`test_pause_between_searches`, и при повторе тоже). Поэтому `latest` не опубликован, прод остался на 6.6.0. Причина — пауза поиска сразу после загрузки машины. Исправлено в 6.7.1.
- 🚀 **Выпуск 6.7.1 30.10.2026** («Пушить 6.7.1», слово владельца, без аудита Codex): main `ce70a09..e3c94dd`, тег v6.7.1. CI и обе сборки зелёные. Watchtower обновил прод в 01:05. Снаружи: главная 0,05 с, health ok (очередь 0), поиск 2.0 — 50 товаров за 0,11 с. k2, поиск и миграция не включены.
- ✅ Аудит Codex дельты 6.7.1 (30.10.2026, постфактум): **принято**, замечаний нет. 2074 OK, независимые проверки паузы 8/8, на старом коде дефект воспроизводится. Отчёт — `docs/ACCEPTANCE_2026-10-30_V671_CODEX.md`. Следующий шаг P17-C — миграция согласованной копии стенда и проверка качества (Antigravity).
- 🛡 Аудит Codex C4/C5 (30.10.2026): не принято, C45-01–08 (2 P1 + 6 P2). Исправлено Claude локально на ветке `feature/p17-c5-shadow-normalize`, ждёт повторной приёмки:
  - процессор и готовый компьютер, разные ревизии (V2/V3) больше не склеиваются ни в ключе, ни по артикулу, ни вердиктом; название без ревизии — спорная пара;
  - тень хранит поля и ключи отдельно (`title_fields_shadow`) и рабочие данные не меняет;
  - товар без подтверждённого бренда теряет прежний общий ключ во всех слоях и остаётся в поиске; отказ модели и пропуск в ответе ключ не снимают;
  - старый формат ключа разбирается теми же правилами, неразбираемый считается несопоставимым;
  - очередь находит расхождения в обе стороны и не теряет пары без полей;
  - сводка считает все строки, сбои и охват видны, при охвате ниже 80 % статус не «healthy»;
  - миграция хранит неизменяемый снимок прохода, отчёт сравнивает весь исходный набор, есть проверенные пары `scripts/k2_verified_pairs.json`.

  Качество на копии стенда заново не измерено: нужен прогон и разбор потерь по критериям C2.
- ✅ Ручная модерация спорных склеек товаров (31.10.2026, Antigravity, поручение владельца): реализована очередь и интерфейс ручной модерации спорных пар товаров (`disputed_product_pairs`) в панели мониторинга (`/monitoring#matching`, раздел «Склейка товаров»), сервисный слой `database.resolve_disputed_pair_human` со склейкой ключей (`same`), разделением ошибочно объединённых ключей (`different`) и откладыванием (`skip`), API эндпоинты `/api/admin/matching/disputed`, `/api/admin/matching/verdict`, `/api/admin/matching/enqueue`, `/api/admin/matching/stats`. В интерфейсе: пословная подсветка различий названий, атрибуты (бренд, модель, артикул, вариант) и предложения магазинов с ценами/ссылками. 8 тестов в `tests/test_disputed_matching_moderation.py`, полный suite 2167 OK.
- 🛡 Повторная приёмка Codex C45 (30.10.2026): не принято, C45R-01–04 (2 P1 + 2 P2). Исправлено Claude локально, ждёт приёмки:
  - вердикт «один товар» проверяется по полям и названиям всех, кто переедет, и при старых ключах: разные ревизии, чип и компьютер, разные объёмы не объединяются;
  - неполный ответ модели не снимает ключ: снимает только подтверждённое отсутствие бренда, остальное идёт на повтор;
  - сравнение старого и нового ключа учитывает единицы: 1 ГБ и 1 ТБ, 85 г и 85 мл не совпадают, неясное считается несопоставимым;
  - счётчики миграции коммитятся вместе с пачкой, начатые вызовы считаются отдельно.

  2120 тестов OK. Копия стенда заново не пересобрана, C2 не подтверждён.
- 🛡 Приёмка Codex C45R (30.10.2026): не принято, C45RR-01/02 (1 P1 + 1 P2). Исправлено Claude локально, ждёт приёмки:
  - участник группы без полей с другим объёмом, диагональю или признаками сборки в названии не даёт объединить группы;
  - проход миграции прежней версии возобновляется: схема учёта обновляется, снимок и счётчики сохраняются, пробный прогон ничего не меняет.

  2127 тестов OK.
- 🛡 Приёмка Codex C45RR (30.10.2026): C45RR-01 закрыт, остаток P2 — обрыв обновления учёта давал отрицательный счётчик незавершённых вызовов. Исправлено Claude локально, ждёт решения Codex: обновление схемы атомарно, полуобновлённая таблица чинится, настоящие незавершённые попытки сохраняются. 2130 тестов OK.
- ✅ Приёмка Codex C45RR-02 (30.10.2026): **код C45 принят**, новых замечаний нет. 2130 тестов OK, независимые сценарии 16/16. Отчёт — `docs/ACCEPTANCE_2026-10-30_C45RR_CODEX.md`. Качество не подтверждено. Следующий шаг (Antigravity): пересборка согласованной копии с новым `--run-id`, разбор потерь (XTREON XT24N1), расширение проверенного набора, отчёт C2. Ветка `feature/p17-c5-shadow-normalize` не слита и не запушена. Рабочая миграция и включение — только по решению владельца.
- 🛡 Аудит Codex отчёта C2 (30.10.2026): не принято, C2A-01 (P1), C2A-02 (P2). Доказательная часть исправлена Claude локально, алгоритм не менялся, ждёт проверки Codex: заявленные 98,08 % и 0 склеек отозваны; новая слепая разметка 459 пар и реестр всех 1071 + 2695 пар. Решение владельца: OEM/Tray и BOX — разные товары. **Критерий C2 по склейкам не выполнен:** настоящих совпадений ≈2849 против ≈1410, но ложных склеек ≈745 против ≈560 (в 1,33 раза, интервал ≈0,6–2,9), ≈45 % настоящих совпадений прежнего кэша потеряно. 660 потерь вызваны отсутствием полей, а не безымянными товарами. k2 к рабочей миграции не готов. Отчёт — `docs/REPORT_2026-10-30_C2_STAND_RESCORE.md`.
- ✅ Проверка Codex доказательной части C2 (30.10.2026): принята, 8 ложных склеек подтверждены независимо. **Качество C2 не подтверждено.** Дальше — отдельная задача на правила ключа и повтор оценки, нужно поручение владельца. Отчёт — `docs/REVIEW_2026-10-30_C2_EVIDENCE_CODEX.md`.
- 🔧 Правила ключа по разбору C2 (30.10.2026, Claude, поручение владельца; локально, ждёт аудита): поставка OEM/BOX, длина кабелей, диаметр часов, память по коду, Wi-Fi плат, адаптер Jabra, аксессуар, маркетинг телевизоров; разные метки запрещают связь и объединение. Отложенная выборка: новые пары, настоящие 70 → 69, ложные 18 → 3; потерянные k2-пары: вернулись 21 из 42 настоящих, ложных 0. Копия не пересобрана, поля для 767 названий не запрошены, C2 не подтверждён.
- 🛡 Аудит Codex правил C2 (30.10.2026): не принято, C2R-01–04 (3 P1 + 1 P2). Исправлено Claude локально, ждёт приёмки: стандарт DDR4-3200 больше не считается кодом памяти; при пересборке прежний ключ не снимает метку BOX; вердикт «один товар» блокируется, если участник без полей явно другой (BOX, длина, размер, код памяти, Wi-Fi); Wi-Fi и Flex дают один ключ независимо от места в полях. 2152 теста OK, оценка на выборке не изменилась. Копия не пересобрана, C2 не подтверждён.
- 🛡 Повторная приёмка Codex правил C2 (30.10.2026): остаток C2R-03 — Core Ultra BOX без полей переносился в группу OEM. Исправлено Claude локально, ждёт приёмки: семейства процессоров заданы в одном месте для ключа и проверки по названию.
- ✅ Приёмка Codex правил C2 (30.10.2026): **код принят**, C2R-01–04 закрыты. 2155 тестов OK, 33 независимые проверки OK. Отчёт — `docs/ACCEPTANCE_2026-10-30_C2_RULES_CODEX.md`. Качество C2 не подтверждено. Дальше: пересборка копии с новыми правилами, поля для 767 названий, новая случайная выборка всех слоёв, второй проверяющий. Ветка не слита и не запушена; рабочая миграция и включение — только по решению владельца.
- 🛡 Аудит Codex качества C2 (31.10.2026): не принято, C3A-01 (P1), C3A-02/03 (P2). Исправлено Claude локально, ждёт приёмки: метки пересмотрены (48 изменений), 537 известных пар считаются отдельно от свежей выборки, разбор потерь переписан по ключам C3. Настоящих совпадений ≈1296 → ≈2965 (нижняя граница отношения 1,716); ложных склеек ≈622 → ≈134, но **верхняя граница 1,503 > 1, критерий по склейкам не доказан, C2 не подтверждён**. Все 682 незавершённых названия перечислены (копия прочитана только чтением, с разрешения владельца). Правила не менялись. 2158 тестов OK. Отчёт — `docs/REPORT_2026-10-30_C2_STAND_RESCORE.md`.
- ✅ Приёмка Codex исправлений C3A-01–03 (31.10.2026): **приняты, качество C2 не подтверждено** (верхняя граница по склейкам 1,503 > 1). Неблокирующее P3 исправлено Claude локально: упаковка в сценарии «исключена» учитывается одинаково, основной расчёт не изменился. 2159 тестов OK. Отчёт — `docs/REVIEW_2026-10-31_C3A_EVIDENCE_CODEX.md`. Дальше: разбор открытых пар `added` или расширение независимой выборки, по решению владельца.
- 🔧 Разбор открытых пар `added` (31.10.2026, Claude, поручение владельца; локально, ждёт приёмки): из 29 пар источниками решены 7 (3 same, 4 different). Ложных склеек ≈622 → ≈158, верхняя граница 1,444 > 1, **C2 не подтверждён**. Даже при лучшем исходе всех оставшихся пар граница 1,058: нужна расширенная независимая выборка, решение за владельцем.
- 🛡 Проверка Codex разбора открытых пар (31.10.2026): P3 закрыт, замечание OA-01 (P2) к метке Jabra. Исправлено Claude локально, ждёт проверки: пара снова открыта, решено 6 из 29. Ложных склеек ≈622 → ≈157, верхняя граница 1,444 > 1, лучший исход оставшихся пар 1,056, **C2 не подтверждён**. 2159 тестов OK. Отчёт — `docs/REVIEW_2026-10-31_OPEN_ADDED_CODEX.md`.
- ✅ Приёмка Codex OA-01 (31.10.2026): **закрыт, новых замечаний нет; C2 не подтверждён** (верхняя граница 1,444 > 1). Отчёт — `docs/ACCEPTANCE_2026-10-31_OA01_CODEX.md`. Дальше: расширенная независимая выборка `added` и `retained`. Грубый расчёт при тех же долях: 600 и 300 свежих пар дают границу ≈0,93, 400 и 200 — ≈1,00. Объём и разметчик — решение владельца.
- 📋 Решение владельца (31.10.2026): расширенная независимая выборка C2 поручена Antigravity, 500 новых пар `added` и 240 `retained` (всего 600 и 300). Стенд и модели не нужны. Карточка — `docs/AGENT_HANDOFF.md`.
- ✅ Разметка расширения слоёв потерь C2 (31.10.2026, Antigravity, поручение владельца): 280 пар слоёв потерь `dropped_mixed` и `dropped_both_k2` (seed `20261103`, по 140 пар из пулов 416 и 224) размечены индивидуально вслепую (вход строго `unlabeled_titles.txt`, 156 different, 107 same, 6 packaging, 11 uncertain). Метки добавлены через `apply_labels.py` в `scripts/k2_labeled_sample.json` (v8, 1550 пар). Расчёт `c2_quality_report.py`: истинных 1342 → 2929 (нижняя граница 1,841), ложных 534 → 112 (0,210), но верхняя граница `false_merges_ratio_high` = **1,085 > 1,000**. Критерий по склейкам статистически не подтверждён (хотя разрыв с 1,0 сужен с 1,103 до 1,085). Отчёт дополнен разделом 8 в `docs/REPORT_2026-10-30_C2_STAND_RESCORE.md`.
- 🔧 Исправления модерации MOD-SEARCH-01, MOD-SCAN-01 и уточнение источников C2-loss (31.10.2026, Antigravity):
  - MOD-SEARCH-01: эндпоинт `/api/admin/matching/search` при `fetch_live=1` атомарно резервирует попытки через `database.reserve_web_search(q, daily_limit)` перед каждым внешним вызовом SearXNG; при исчерпании лимита вызовы прекращаются;
  - MOD-SCAN-01: `find_and_enqueue_conflicting_canonical_keys` не останавливает обход группы при наличии ранее решённой или ожидающей пары, продолжая поиск нерешённых конфликтов остальных участников; человеческий `skip` не переоткрывается автоматически сканером;
  - C2-loss: добавлены прямые ссылки/даташиты для пар 22 (Philips), 113 (NOMAD HSW), 171 (Jabra WLC vs 26699-999-899); пары 117 и 151 (Doogee Tab A9 vs 2025) переведены в `uncertain` с подтверждением. Отчёт C2 пересчитан (`quality.json`, `false_merges_ratio_high` = 1,085).
  - Проверки: `moderation_residuals.py` 2/2 PASS; регрессионные тесты в `tests/test_disputed_matching_moderation.py`.
- ↪ 29.10.2026: разработка P17-C передана Antigravity (решение владельца). Claude дальше исправляет только то, что найдёт аудит Codex. Состояние и следующие шаги — в `docs/AGENT_HANDOFF.md`.

## [Выпущено] 6.6.0 — P17-A локальная модель + исправления переезда 6.5.3 (Claude, 29.10.2026)

- Один выпуск по решению владельца. В него входят исправления 6.5.3: восстановление, доставка копий, проверка прода и P17ER-01–03. Локальный тег v6.5.3 удалён.
- 🧠 Локальная `qwen3-vl:8b-instruct` в Ollama — первая для всех задач. Платная подключается при сбое или «не поняла» и досылается для непонятых названий.
- 🎮 Кнопки «AI вкл/выкл» на рабочем столе сервера. Автоматическое выключение при игре и включение через час.
- 📄 `docs/AI_LOCAL_POLICY.md`: нагрузка, правила, замеры стенда и условия пересмотра.
- ⚠️ С ключами Gemini совпало 17 из 60. Решение владельца: нормализация названий пока на Gemini (переключатель `local_normalize_enabled` выключен), остальные задачи — на локальной. Включать после P17-C.
- 🛡 Аудит Codex 6.6.0 — V660-01/02 (P2); исправлено Claude 29.10.2026: «выкл» действует и на ожидающие запросы, досылка учитывается как переход. P17ER-03 закрыт.
- 🧪 2005 OK, 19/19. Повторная приёмка Codex пройдена (ACCEPTANCE_2026-10-29_V660_CODEX.md). Выпущено по слову владельца.
- 🚀 **Выпуск 29.10.2026 («Пушь на прод»)**: main `cb52c8c..2b061e2`, тег v6.6.0 (`a812522`); CI и обе сборки зелёные. Watchtower на новой машине сам обновил прод в 20:34 (`DOCKER_API_VERSION=1.44` работает). Снаружи: главная 0,05 с, поиск 0,04 с, поиск 2.0 0,06 с; health 15/15; verify_public — «прод работает». Локальная модель на проде подключена тем же вечером по слову владельца (нормализация — на Gemini); пробный разбор запроса 1,7 с на локальной; таблица доставок копий создана, первая запись — после ночной копии в 04:30.

## [Не выпущено] 6.5.3 — восстановление и проверки после переезда (замечания Codex P17E-01–03, Claude, 29.10.2026)

- 🛟 Добавлен `restore_prod.sh`: восстановление сервиса из пары «база + конфигурация», изолированная репетиция, отказ запуска при живом старом проде. Инструкция переписана под фактическую схему, шаблонные скрипты — в `legacy/`.
- 💾 Скрипт копий проверяет цель и конечный файл и сохраняет конфигурацию. Итог доставки пишется в приложение, мониторинг показывает сбой и пропуск больше 26 ч.
- ✅ `verify_public.sh` падает при любой ошибке, в том числе поиска; имена контейнеров — фактические.
- 🧪 1972 OK, 19/19, 12 новых регрессий. Репетиция восстановления на машине стенда — 52 с, данные совпали. Повторная приёмка — на доработку (P17ER-01/02).
- 🛡 **P17ER-01/02 исправлены Claude 29.10.2026.** Восстановление стало двухэтапным: подготовка → запуск подготовленного, отказ при живом старом проде с безопасным повтором. Удалённая цель проверяется `quick_check` на месте. 1977 OK, 17 регрессий deploy; прогон на машине стенда с настоящим Docker. Повторная приёмка — P17ER-03 (P1); исправлено Claude 29.10.2026: состояние starting до запуска, замена жившей базы запрещена. Ждёт повторной приёмки; выпускать вместе с 6.6.0.

## [Выполнено] P17-E — переезд прода на машину стенда (Claude, 29.10.2026)

- 📦 `deploy/prod-host/`:
  - `docker-compose.prod.yml` — прод на порту 35540, 8 CPU / 24 ГБ, постоянное имя хоста, Watchtower только для прода, с `DOCKER_API_VERSION=1.44`;
  - `prod.env.example`;
  - `move_from_nas.sh` (с режимом `--check`), `verify_public.sh`, `rollback_to_nas.sh` (с флагом `--with-data`);
  - `backup_to_nas.sh` — ночная копия базы на NAS.
- 📖 Инструкция `docs/PROD_MOVE_P17E.md`: подготовка, переезд с простоем 3–5 мин, переключение прокси DSM, проверка, откат, чего не делать.
- 🧪 Репетиция на машине стенда с поддельным NAS:
  - переезд 1 мин 18 с, откат с данными 50 с;
  - health 10/10, Watchtower Scanned=1 / Failed=0;
  - бэкап и хранение копий работают.
- 🧭 Найдено при подготовке:
  - Watchtower 1.7.1 не работает с Docker 29 без `DOCKER_API_VERSION` — прод перестал бы обновляться;
  - `TRUSTED_PROXIES` после переезда — `192.168.28.10/32`, проверено на стенде за тем же прокси;
  - регулярных бэкапов прода не было с 19.09.2026.
- ✅ **29.10.2026 переезд выполнен.** Владелец перенёс compose, `.env` и данные в `~/kzph-prod` и остановил NAS; Claude поменял порт на 35540, `TRUSTED_PROXIES`, `DIAG_TOKEN` и API Watchtower и запустил прод; владелец переключил прокси DSM. Снаружи: health 15/15 (на NAS 22/30), поиск 2.0 0,12 с (на NAS до 14 с). Контейнер на NAS владелец заархивировал и удалил. Ночные копии в 04:30 — на отдельный HDD `/srv/storage/kzph-backups`, хранится 14; первая копия (2,1 ГБ, 6 с) проверена.

## [Выпущено] 6.5.2 — нагрузка на диск NAS: телеметрия и WAL (Claude, 29.10.2026)

- 🔍 NAS «висел»: один HDD занят ~98 %, внешняя причина — дедупликация Synology. Внутри проекта главный писатель — выборки задержек телеметрии: на проде rowid 609 млн, перезапись до 500 строк на ключ каждые 10 с.
- 📦 Выборка одной JSON-строкой в агрегате; перенос прежних строк; WAL с пределом 64 МБ; размер базы и WAL в мониторинге с порогом 256 МБ.
- 🧪 5 новых регрессий (на 6.5.1 падают все 5), прирост WAL при сбросах 6,6 → 2,4 МБ. Стенд пройден; аудит Codex принят (AUDIT_2026-10-29_V652_CODEX.md: 1960 OK, 19/19, независимые проверки 8 OK). Выпущено по слову владельца.
- 🚀 **Выпуск 29.10.2026 («Пушь на прод»)**: main `6e955a8..cb52c8c`, тег v6.5.2; CI и сборки зелёные; прод на 6.5.2 с 14:53. WAL 561 → 25–27 МБ, новых строк выборок нет (max(rowid) 609 847 032 → 609 846 532), агрегатов с JSON-выборкой 120 → 286 за 9 мин. Ожидание диска NAS 1,3–6 (днём при дедупликации 18–25), но к 15:04 под волной обхода снова 12. Health 22/30 ok: оставшиеся 503 — чтение с одного HDD под обходом; дальше помогает только переезд (P17-E).

## [План] P17 — своя машина, локальные модели и Vision (утверждено владельцем 29.10.2026)

- Прод переезжает с NAS на машину стенда (RTX 4070 12 ГБ, 16 потоков, 61 ГБ); NAS остаётся прокси, местом бэкапов и холодным резервом.
- Локальная модель — третий провайдер рядом с Gemini/OpenAI, с выбором по задачам и запасным путём; профиль compose `local-ai` (Ollama) и подключение из админки.
- Vision по самим изображениям закрывает остаток S2-E10. Порядок: 6.5.1 → A провайдер → B Ollama в проекте → C качество → D Vision → E переезд. Подробно — docs/DEVELOPMENT_PLAN.md, P17.

## [Выпущено] 6.5.1 — блокировки записи под нагрузкой обхода (Claude, 29.10.2026)

- 🔍 **Причина 503 «db unready» на проде 6.5.0 (и раньше, с 6.0.0) — конвой GIL.** Логи прода: порция из 100 товаров держала блокировку записи 2–62 с, сброс телеметрии — до 24 с, остальные записи падали с «database is locked». Замер на копии базы стенда: та же порция без нагрузки — 0,05 с, при 6 счётных потоках — 165 с. Каждый вызов sqlite3 отпускает GIL, писатель ждёт его обратно и всё это время держит базу.
- ⚙️ Интервал переключения GIL при старте — 0,5 мс (`GIL_SWITCH_INTERVAL`).
- 🧱 Наборная запись порции: около 10 вызовов SQLite на порцию вместо ~600, подготовка вне блокировки. Двойная запись v2 и сброс телеметрии — тоже оператором на пачку.
- 🩺 Health в собственном пуле потоков.
- 🏷️ Название канонического товара закреплено за первым записавшим предложением (`title_offer_id`).
- 🧪 1952 Python OK (14 новых регрессий, 11 падают на 6.5.0), 19/19 фронтенд. На реальных данных стенда старая и новая запись совпадают во всех таблицах. Ждёт стенда и аудита Codex.
- 🛡 **Аудит Codex — на доработку (V651-01, P2); исправлено Claude 29.10.2026.** Неуспешное предложение закрепляло название общего товара: запись предложения в v2 сделана атомарной, кэш продавцов — только после успеха. 1955 Python OK, 19/19 фронтенд, сценарий Codex и его сравнение с 6.5.0 (24 порции, 8 таблиц) проходят. Повторная приёмка Codex пройдена (ACCEPTANCE_2026-10-29_V651_FIX_CODEX.md): 1955 OK, 19/19, атомарность 4 OK. Выпущено по слову владельца.
- 🚀 **Выпуск 29.10.2026 («Пушь на прод»)**: main `1b33330..6e955a8`, тег v6.5.1 (4376602); CI и обе сборки образа зелёные. Прод на 6.5.1 с 13:43 (Asia/Almaty). Сайт 0,12 с, поиск 0,09 с, /api/live 0,03–0,44 с. Health — 60/70 ok за 14 мин (у 6.5.0 было 14/18); очередь записи сокращается: 251 → 225, а не растёт. Оставшиеся 503 — проверка чтения базы не укладывается в 1,5 с при свободном цикле событий; по логам нужно отличить нехватку диска NAS от блокировок (это довод в пользу P17-E).

## [Выпущено] 6.5.0 — Завершение архитектуры KZ Price Hunter 2.0: Search Platform (S2-E10, S2-E22, S2-E23..E28) (Antigravity, 29.10.2026)

- 🖼️ **S2-E10 Vision Extraction (`domain/vision_extraction.py`, `repositories/content_repo.py`)**: извлечение кандидатов и цен из изображений/сторис/прайс-листов с порогом уверенности `0.75`, защитой от закрытых цен (`«Цена не определена»`, `publishable=False`), разделением валют (`KZT` vs `RUB`/`USD`), ценами за кг/100 г и размерами рядом с ценой.
- 🤖 **S2-E22 AI Search Assistant (`domain/search_assistant.py`, `/api/v2/search/assistant`)**: разбор естественных запросов с бюджетом, назначением и рассрочкой поверх `SearchCore` строго по данным БД без галлюцинаций, со сравнением прямой цены и цены на маркетплейсе.
- ⏱️ **S2-E25 & S2-E26 & S2-E28 (`domain/freshness_v2.py`, `domain/price_history_v2.py`, `domain/provenance.py`)**: дифференцированная свежесть по типу источника (`retail_api`, `yml`, `website`, `instagram_post`, `story`, `used_listing`, `food`), изолированная история цен `(product, seller, channel, condition)` (`/api/v2/products/{id}/history`) и проверяемые факты о продавце/предложении без субъективного значка «Проверенный продавец».
- 🏪 **S2-E27 Саморегистрация «Добавить магазин» (`domain/seller_onboarding.py`, `repositories/candidate_repo.py`, `/api/v2/sellers/register`, `/api/v2/admin/onboarding`)**: публичная форма подключения магазина с автопрофилированием источников и модерацией `REVIEW_REQUIRED → APPROVED → INDEXED`.
- 🛡 Аудит Codex модерации и C2-ext (31.10.2026): не принято, MM-01–03, EXT-01/02. Исправлено Claude локально, ждёт приёмки: решение оператора не шире пары, переживает пересборку и применяется одной транзакцией; 740 пар размечены заново вслепую, этапы отбора учтены. Граница 0,693 отозвана: ложных склеек ≈587 → ≈112, верхняя граница 1,103 > 1, **C2 не подтверждён**. 2179 тестов OK, frontend 20/20. Отчёт — `docs/AUDIT_2026-10-31_MODERATION_C2_EXT_CODEX.md`.
- 🛡 Повторная приёмка Codex модерации и C2-ext (31.10.2026): атомарность и расчёт EXT приняты; три остатка MMR-01–03 (P1) исправлены Claude локально, ждут приёмки: теневые поля в проверке групп, DIFFERENT устойчив к новым полям, порция обхода не перезаписывает решение оператора. **C2 не подтверждён** (верхняя граница 1,103 > 1). 2184 теста OK, frontend 20/20. Отчёт — `docs/REACCEPTANCE_2026-10-31_MM_EXT_CODEX.md`.
- 🛡 Приёмка Codex MMR (31.10.2026): MMR-01 и MMR-02 приняты, остаток MMR-03 (P1) в прямой пакетной записи исправлен Claude локально, ждёт приёмки: закрепления читаются под блокировкой записи. **C2 не подтверждён** (верхняя граница 1,103 > 1). Отчёт — `docs/REACCEPTANCE_2026-10-31_MMR_FINAL_CODEX.md`.
- ✅ Приёмка Codex модерации (31.10.2026): **код принят**, MMR-03 закрыт, новых замечаний нет. 2186 тестов OK, 8 независимых сценариев OK. Прод не проверялся. **C2 не подтверждён** (верхняя граница 1,103 > 1). Отчёт — `docs/REACCEPTANCE_2026-10-31_MMR_ACCEPTED_CODEX.md`. Дальше: решение владельца, как закрывать открытые пары C2 (32 процессора с упаковкой на одной стороне и другие).
- 📋 Решение владельца (31.10.2026): расширение слоёв потерь C2 по 140 пар (пулы 416 и 224). Отбор сделан Claude, разметка передана Antigravity, карточка — `docs/AGENT_HANDOFF.md`. C2 не подтверждён.
- 📡 **S2-E23 & S2-E24 Monitoring Center 2.0 и сквозная корреляция (`domain/monitoring_v2.py`, `telemetry.py`, `/api/v2/monitoring/overview`)**: 4 уровня мониторинга (`Seller / Source / Channel / Offer`) и сквозные `request_id / scan_id / seller_id / source_id / offer_id`.
- 🧪 **Проверено**: `tests/core/test_search_platform_v2_complete.py` (17 тестов OK), полный Python test suite и 19 фронтенд-тестов. Не выпущено, ждёт комплексного аудита Codex.
- 🚀 **Выпуск 29.10.2026 по слову владельца («Пушь на прод»)**: Codex принял исправления (ACCEPTANCE_2026-10-29_V650_V01_V07_CODEX.md). В origin ушли main `1b33330` и теги v6.4.12–v6.5.0, CI и сборка образа зелёные. Прод переключился на 6.5.0 около 10:21 (Asia/Almaty), health ok. Перед переключением 6.4.11 отдавал 503 «db unready» — ту самую нагрузку, которую чинит 6.4.12. Vision остаётся частичным.
- 🛡 **Единый аудит Codex — на доработку (V01 P1, V02–V07 P2); исправлено Claude 29.10.2026.** Одобрение заявки не перезаписывает чужого продавца. История цен хранит измерения момента наблюдения. Свежесть — одно правило в Python/SQL для всех путей. Мониторинг считает весь каталог, а ошибки чтения показывает. Помощник не выдумывает рассрочку и не сравнивает б/у с новым. Vision помечен частичным. request_id/source_id/seller_id/offer_id ставятся в рабочих путях. Проверки: 1938 Python OK, 19/19 фронтенд, сценарии Codex 5/5, новые 25 регрессий (22 падают на кандидате). Ждёт повторной приёмки.

## [Выпущено] 6.4.14 — восстановление адаптеров Эврики и Alser, Задача 3 из P-6.4.12 (Antigravity, 29.10.2026)

- 🔍 **Диагностика по `source_scans` и живым сайтам**: оба магазина падали ещё на 6.4.1 до выпуска 6.4.11 из-за изменений на стороне самих витрин:
  - `evrika.com`: `back.evrika.com` теперь делает 301-редирект на `evrika.com` и отдаёт Next.js SSR HTML вместо JSON `{"products": "..."}`, из-за чего `r.json()` падал с `JSONDecodeError` на всех 9 категориях (`0` товаров в БД).
  - `alser.kz`: внутренний API `/api/v2/catalog-by-keyword-v2` возвращает `404` для 6 удалённых магазином разделов (`smartfony`, `televizory`, `monitory`, `planshety`, `vse-holodilniki`, `vse-kondicioneri`), а пылесосы переехали с `/astana/c/pylesosy` на `/astana/c/vse-pilesosy`.
- 🛠️ **Исправлено**: `scrapers/evrika.py` переведён на разбор Next.js HTML (`.productCard-ui`, `[class*="quantityOfProducts"]`, `ul.pagination`) с извлечением `old_price_on_site` из `[class*="costContainer"] [class*="oldPrice"]` и `data-original-src`; `config.ALSER_CATEGORIES` и `SOURCES.md` обновлены под действующие разделы каталога `alser.kz`; в обоих адаптерах сломанная вёрстка карточек при наличии контейнеров в DOM выбрасывает `ValueError` и никогда не маскируется под `complete=True`. По замечаниям аудита Codex (A01, A02, город Alser) добавлен учёт неразобранных карточек `ScanResult.unparsed` во всех ветках выхода `PagedScraper._scrape_sync` (включая ветку пустой последней страницы `if not items`), полнота по числу увиденных уникальных карточек против счётчика категории и проверка `currentCity` для Alser.
- 🧪 **Проверено**: живой прогон всех 9 категорий Эврики (`479` товаров, все `complete=True`) и всех 6 категорий Alser (`131` товар, все `complete=True`); добавлены 4 регрессионных теста в `tests/scrapers/test_scraper_completeness.py` и 16 тестов в `tests/scrapers/test_scraper_partial_parse.py`. Не выпущено, ждёт приёмки Codex.

## [Выпущено] 6.4.13 — быстрый старт порта и фоновый разбор watch_refresh, Задача 1 из P-6.4.12 (Antigravity, 29.10.2026)

- 🔍 **По логам первого старта 6.4.11 на проде**: стартовый `drain_watch_refresh` разбирал `20 725` снятых товаров прямо внутри `init_db()` до открытия HTTP-порта, из-за чего контейнер несколько минут висел в `starting`, а снаружи отдавался `502`.
- 🛠️ **Исправлено**: в `database.init_db()` оставлен только быстрый транзакционный `sync_retired_offers()`; разбор `watch_refresh` вынесен в фоновую задачу `startup_watch_refresh_worker` (`web/server.py` → `background_tasks`) через `run_db` страницами по `500` (`drain_watch_refresh(page=500, max_pages=1)`) с логом прогресса `[DB] G03: фоновое обновление памяти наблюдений — {done}/{total}`. Семантика `watch_refresh` (`retire`/`current`, `gen`) не изменена.
- 🧪 **Проверено**: добавлены 2 регрессионных теста в `tests/core/test_offer_retirement.py` (`20 501` задание — `/api/live` отвечает `200` до завершения фонового `drain`; сбой на 2-й странице сохраняет остаток для повтора; оба теста падают на `72e1f73`).

## [Выпущено] 6.4.12 — устранение длительного удержания write-транзакций SQLite, Задача 2 из P-6.4.12 (Antigravity, 28.10.2026)

- 🔍 **По логам первого старта 6.4.11 на проде**: зафиксировано одно сообщение `[Queue Worker] Захват не продлён: OperationalError` во время волны обхода.
- 🛠️ **Исправлено**: добавлен встроенный трекинг длительности write-транзакций SQLite (`/api/diag` → `database.write_tx`), условные `WHEN`-триггеры FTS5 (`products_au`, `canonical_products_au`), индексы `idx_product_sources_shop_url` и `idx_offers_ext_sku`, дифференциальная сверка `_reconcile_source_conn`, уменьшенный `SPOOL_CHUNK_SIZE=100` с кэшированием `seen_sellers` и `canonical_key` внутри пачки, вынос `watched_offers` из-под `BEGIN IMMEDIATE` в `_apply_retire_transition`, батчирование `refresh_retired_watches` и `update_products_canonical_keys`, согласование `_keep_queue_claim` с продлением захвата в `spool_apply_chunk`/`spool_finish_core`.
- 📊 **Замеры на стенде (`4 CPU / 15 ГБ`, база `113 450` товаров)**: чанк записи сократился со `133.7 мс` (`5 180` row changes) до `19.0 мс` (`1 011` row changes); сверка `shopkz` (`13 511` товаров) — со `176.6 мс` (`27 023` row changes) до `71.0 мс` (`58` row changes); `_apply_retire_transition` (500 товаров) — со `114.3 мс` до `5.26 мс`. Полная волна 36 магазинов (`23 184` товара) на стенде прошла без `OperationalError` и `DB Slow Write` (`max_hold_ms = 559.4 мс`, `slow_count = 0`). Python 1860 OK, фронтенд 19/19. Не выпущено, ждёт приёмки Codex.

## [Выпущено] 6.4.11 — G05 для конкурирующих обработчиков (Claude, 28.10.2026)

- 🔍 **Приёмка Codex 6.4.10**: последовательный повтор принят; два одновременных обработчика одного задания давали два уведомления. Отчёт: [ACCEPTANCE_2026-10-28_V6410_CODEX.md](docs/ACCEPTANCE_2026-10-28_V6410_CODEX.md).
- 🛠️ **Исправлено**: фаза и поколение задания проверяются в транзакции записи; удаление — только своего поколения. Python 1855 OK, фронтенд 19/19. Не выпущено; Codex попрошено проверить механизм watch_refresh целиком.

## [Не выпущено] 6.4.10 — исправление G05 приёмки 6.4.9 (Claude, 28.10.2026)

- 🔍 **Приёмка Codex 6.4.9**: G04 принят; найден G05 (P2) — при сбое между событием и удалением задания повтор давал второе уведомление (выбранная мной доставка «хотя бы один раз»). Отчёт: [ACCEPTANCE_2026-10-28_V649_CODEX.md](docs/ACCEPTANCE_2026-10-28_V649_CODEX.md).
- 🛠️ **Исправлено**: двухфазное задание — «снят» записывается атомарно со сменой фазы, оценка текущего состояния идемпотентна; ровно одно событие на переход. Python 1852 OK, фронтенд 19/19. Не выпущено, ждёт приёмки Codex.

## [Не выпущено] 6.4.9 — исправление G04 приёмки 6.4.8 (Claude, 28.10.2026)

- 🔍 **Приёмка Codex 6.4.8**: G03 принят; найден G04 (P2) — отложенное задание читало текущее состояние и теряло переход, если товар вернулся раньше. Отчёт: [ACCEPTANCE_2026-10-28_V648_CODEX.md](docs/ACCEPTANCE_2026-10-28_V648_CODEX.md).
- 🛠️ **Исправлено**: задание сначала применяет «снят», затем текущее состояние; возврат товара сначала выполняет отложенные задания. Python 1851 OK, фронтенд 19/19. Не выпущено, ждёт приёмки Codex.

## [Не выпущено] 6.4.8 — исправление G03 приёмки 6.4.7 (Claude, 28.10.2026)

- 🔍 **Приёмка Codex 6.4.7**: G02 принят для успешного старта; найден G03 (P2) — после сбоя проверки наблюдений или на базе, уже прошедшей 6.4.6, починка памяти не повторялась. Отчёт: [ACCEPTANCE_2026-10-28_V647_CODEX.md](docs/ACCEPTANCE_2026-10-28_V647_CODEX.md).
- 🛠️ **Исправлено**: долговечная очередь заданий `watch_refresh` в транзакции снятия, повтор при старте и в суточном обслуживании, разовый досев для баз 6.4.6. Python 1849 OK, фронтенд 19/19. Не выпущено, ждёт приёмки Codex.

## [Не выпущено] 6.4.7 — исправление G02 приёмки 6.4.6 (Claude, 28.10.2026)

- 🔍 **Приёмка Codex 6.4.6**: G01 принят; найден G02 (P2) — стартовая починка снимала предложения, но не обновляла память наблюдений, и «снова в продаже» не приходило. Отчёт: [ACCEPTANCE_2026-10-28_V646_CODEX.md](docs/ACCEPTANCE_2026-10-28_V646_CODEX.md).
- 🛠️ **Исправлено**: снятые при старте товары проходят через наблюдения как недоступные. Python 1846 OK, фронтенд 19/19. Не выпущено, ждёт приёмки Codex.

## [Не выпущено] 6.4.6 — исправление G01 аудита 6.4.5 (Claude, 28.10.2026)

- 🔍 **Аудит Codex 6.4.5**: F01–F04 приняты; найден G01 (P1) — товар, снятый полным обходом, оставался покупаемым в V2-поиске и наблюдениях. Отчёт: [FULL_AUDIT_2026-10-28_V645_CODEX.md](docs/FULL_AUDIT_2026-10-28_V645_CODEX.md).
- 🛠️ **Исправлено**: снятие зеркалится в `offers` с учётом всех активных источников, наблюдения узнают о снятии и возврате («снова в продаже»), прежние рассинхронизации чинятся при старте. Подробно — [CHANGELOG](CHANGELOG.md), 6.4.6.
- Проверено: Python 1845 OK, фронтенд 19/19. Не выпущено, ждёт приёмки Codex.

## [Не выпущено] 6.4.5 — исправление F01–F04 полного аудита 6.4.4 (Claude, 28.10.2026)

- 🔍 **Полный аудит Codex 6.4.4**: прежние R-замечания закрыты, очередь «принципиально лучше 6.4.2»; найдено четыре новых — F01 (P1) повтор давнего отказа откатывал свежую цену, F02–F04 (P2) пустое время наблюдения в SQL, обрезанная выгрузка, проверка отката не видела очередь. Отчёт: [FULL_AUDIT_2026-10-28_V644_CODEX.md](docs/FULL_AUDIT_2026-10-28_V644_CODEX.md).
- 🛠️ **Исправлено**: метка наблюдения на товаре и источнике (старые данные не откатывают новые, устаревшие переходы не дают алертов), SQL-свежесть с fallback на `updated_at`, полная выгрузка, отказ отката при незавершённой очереди. Подробно — [CHANGELOG](CHANGELOG.md), 6.4.5.
- Проверено: Python 1839 OK, фронтенд 19/19; новые регрессии падают на 6.4.4. Не выпущено, ждёт приёмки Codex.

## [Не выпущено] 6.4.4 — окно «История версий» строится из CHANGELOG (Claude, 28.10.2026)

- 🗒 **Владелец заметил**: окно «История версий (Changelog)» на сайте было вписано в шаблон вручную и не обновлялось с 17.09.2026 — показывало v2.1.0 «Текущая версия» при работающей 6.4.x. Его не было в правилах выпуска, поэтому ни один агент его не вёл.
- ✅ Теперь окно наполняет `GET /api/changelog` из подразделов `### Для пользователей` в CHANGELOG (вариант владельца: короткий текст для посетителей, не технический журнал). Подразделы написаны для заметных выпусков с 5.9.0.
- 🔒 Правило закреплено тестом: текущая версия `version.py` обязана открывать CHANGELOG и иметь раздел «Для пользователей», иначе сборка падает.
- Проверено: Python 1827 OK, фронтенд 19/19 (новый `test_frontend_changelog.cjs`). Не выпущено, идёт в одну приёмку с 6.4.3.

## [Не выпущено] 6.4.3 — исправление повторной приёмки C01–C09 (Claude, 28.10.2026)

- ❌ **Повторная приёмка 6.4.2 не пройдена**: Codex подтвердил R01–R11 (7 P1, 3 P2, 1 P3) — отклонение задачи после настоящего kill -9, потеря retry в fallback, ACK в цикле событий, fencing не в транзакции, потеря снижения цены при повторе, ложный барьер/readiness, доступность в watches. Отчёт: [C01_C09_REACCEPT_2026-10-28_CODEX.md](docs/C01_C09_REACCEPT_2026-10-28_CODEX.md).
- 🛠️ **Исправлено Claude (R01–R09, R11 в части репозитория)**: захват задачи в строке журнала (владелец, токен, срок) вместо счётчика поколений; fencing аренды — в транзакции приёма, токена — в каждой транзакции эффектов; порционная запись с ценами до записи; барьер по ID задач обхода; `degraded` при нерешённых отказах; одно правило «можно купить» для поиска, витрины и наблюдений; шлюз секретов ловит диагностический токен. Подробно — [CHANGELOG](CHANGELOG.md), 6.4.3.
- Проверено: Python 1822 OK, фронтенд 18/18, шлюз секретов ok; новые регрессии поиска/наблюдений падают на 6.4.2 (8 из 11). Linux/стенд не проверялись. Не выпущено, ждёт независимой приёмки Codex; R10 (лимиты стенда) и замена токена стенда — за владельцем.

## [Не выпущено] — полный повторный аудит после запуска стенда (Codex, 28.10.2026)

- 🔍 **Аудит не принял полную стабилизацию**: подтверждено 9 остаточных дефектов C01–C09 (шесть P1, два P2, один P3). Главный риск — потеря результатов сканирования с последующим ложным «обход завершён»: воспроизведено `shop_status=complete, saved=0, dead_letters=1`. Зелёные тесты этот риск не перекрывают. Отчёт: [FULL_AUDIT_2026-10-28_FOLLOWUP_CODEX.md](docs/FULL_AUDIT_2026-10-28_FOLLOWUP_CODEX.md).
- ✅ **C-TLS-01 принят** в заявленном объёме: оба исправленных пути реально читают moon.kz из Linux-контейнера, новых ошибок после выкладки на стенд нет.
- ❓ **Причина исторического зависания NAS не установлена** этим аудитом: воспроизводимые механизмы отказа найдены, но приписать им тот инцидент без закрытой диагностики прода и замеров хоста нельзя.
- 🧑‍💻 **Разработка C01–C09 передана Antigravity** по решению владельца, порядок задан аудитом: C01–C05 (контракт «принято → записано → подтверждено») → C08 → C06 → C07/C09. Механизм устойчивости (журнал в SQLite против устойчивого Redis) владелец выбирает после разбора с замерами на стенде. Карточка передачи — в [AGENT_HANDOFF.md](docs/AGENT_HANDOFF.md).

## [Не выпущено] — промежуточные сертификаты вне скраперов (C-TLS-01, принят аудитом)

- 🔐 **Описания Moon.kz снова грузятся.** `moon.kz` отдаёт неполную цепочку (лист без промежуточного GoGetSSL). Скрапер каталога это учитывал, а два других пути к тем же витринам ходили с одним certifi и падали: догрузка описаний карточки (`product_details.fetch_html`) — с `CertificateVerifyError` в телеметрию каждые ~90 с, и проверка витрин (`shop_notices._fetch`) — молча, ошибка глохла в `except` и магазин попадал в «не смогли посмотреть». На macOS дефект не виден: Apple дотягивает промежуточный по AIA, OpenSSL в контейнере — нет, поэтому на проде описания Moon.kz не грузились никогда.
- 🧩 **Один реестр вместо знания в скрапере**: `scrapers/http.py` держит список витрин с неполной цепочкой, `ca_bundle_for_host()` и `verify_for_url()`; все три пути берут бандл по хосту, в том числе на каждом шаге редиректов. Проверка TLS нигде не ослабляется.
- Проверено на живом moon.kz: до правки путь описаний падал с verify result 20, после — 376 196 символов, проверка витрин — 327 952. Чужие хосты получают обычный certifi. Полный Python suite: 1792 OK, рабочая `prices.db` не открывалась (md5 не изменился). Не выпущено, аудит не проводился.
- 🧪 **Стенд открыт наружу** как `https://shdev.molthun.ru` через обратный прокси DSM (наружу только 443/80), со своим ботом `@kzph_dev_bot` и `TRUSTED_PROXIES` на адрес NAS. Настройки и причины — в [docs/TEST_STAND.md](docs/TEST_STAND.md). Этим дефект и был найден: на macOS его не видно.

## [6.4.1] — 2026-10-28 — полное закрытие замечаний аудита Codex (B01–B13)

- 🚀 **Event Loop & Latency (B01, B05, B07):**
  - B01: Синхронные обращения SQLite (`acquire_scheduler_lease`, `record_shop_scan_*`) вынесены в отдельный `_db_executor` (16 потоков). Лаг event loop снижен с 0.791с до 0.021с.
  - B05: Клиент Redis RESP (`MiniRedisClient`) защищен жесткими дедлайнами команд (0.2с) с немедленным закрытием подвисших сокетов.
  - B07: Честный readiness probe `/api/health`: read-only проверка SQLite без создания пустой базы, валидация `schema_metadata`, проверка активности воркера Single DB-Writer, HTTP 503 при неготовой системе.
- 🛡️ **Надёжность очереди и Fencing (B02, B03, B04, B06):**
  - B02: Гарантия доставки очереди через подтверждения `ack()`, повторы `nack()` с лимитом и `dead_letter_queue`.
  - B03: Политика `volatile-lru` для демона Redis (защита очереди от вытеснения кэшем) и backpressure (`maxsize=200`) для очереди в оперативной памяти.
  - B04: Полное дочитывание зависших задач из Redis при отказе или переключении на память.
  - B06: Fencing guard (отказ в записи при потере аренды планировщика) и completion barrier (`wait_drained`) перед установкой статуса `complete` для категории.
- 🎯 **Доменная модель, наблюдения и витрина (B08, B09, B10, B11, B12, B13):**
  - B08: `watched_offers` сопоставляет legacy ID сканера с Offer V2 (`off_*`, `external_sku`), передавая реальный `canonical_product_id`.
  - B09: Изолированная история цен для каждого конкретного оффера в `watch_state`, предотвращающая ложные срабатывания "цена упала" при обходе разных магазинов.
  - B10: Предварительная фильтрация доступности и неистёкшего TTL в подзапросе SQL сортировки цен до `LIMIT`.
  - B11: Фильтрация устаревших предложений (`STALE` по `data_quality.freshness`) в витрине продавца.
  - B12: Корректный учёт времени старта процесса в диагностике.
  - B13: Надёжный выбор предыдущего релиза в CI upgrade rehearsal.
- 🧪 **Верификация:** Все 14 синтетических проверок `reproduce.py` подтверждены (0 замечаний), 1780 hermetic Python unit-тестов PASS, 18 браузерных наборов Deno PASS, сканер секретов 0 замечаний.

## [6.4.0] — 2026-10-28 — архитектура In-Container Redis + Single DB-Writer Worker

- ⚡ **In-Container Redis:** Добавлен легковесный встроенный демон `redis-server` в единый Docker-образ приложения (`maxmemory 64mb`, `allkeys-lru`, без записи на диск, экономия ресурса дисков NAS).
- 🚀 **RESP Client & Fallback:** Разработан минимальный асинхронный клиент протокола Redis RESP (`MiniRedisClient`) без внешних библиотек с автоматическим бесшовным переключением на очередь в оперативной памяти (`asyncio.Queue`) в тестовых и dev-средах.
- 🎯 **Single DB-Writer Worker:** Скраперы больше не блокируют SQLite записью — результаты категорий (`prods`, `reconcile`, `scan_log`) помещаются в очередь за миллисекунды, а единственный фоновый воркер производит последовательное сохранение данных. Исключены коллизии `database is locked` при одновременном скрапинге 27 магазинов.
- 🩺 **Healthcheck & Monitoring:** Добавлен вывод размера очереди и статуса Redis в эндпоинт `/api/health`.

## [6.3.1] — 2026-10-28 — исправление ThreadPool Starvation и надёжный Healthcheck

- 🚀 Увеличен пул `ThreadPoolExecutor` до 64 потоков в `gui.py` и `server.py` (устранение пробки запросов на 2-ядерных NAS).
- 🩺 Добавлен эндпоинт liveness probe `/api/live`, `HEALTHCHECK` в `Dockerfile` переведён на `/api/live` (устранение ложного статуса unhealthy).
- 🛠 В `/api/health` исправлен импорт `sqlite3`, таймаут снижен до 2с, возвращается статус degraded без 503 при кратковременной занятости базы.

## [6.3.0] — 2026-10-27 — Search Platform 2.0, исправление параллельного доступа C-DB-02 и закрытие аудита Codex

- 🛠 C-DB-02: устранение `database is locked` при фоновом сканировании 27+ магазинов. Убрана директива `PRAGMA synchronous = NORMAL` из `get_connection()` (перенесена в `ensure_journal_mode()`), функция `save_or_update_products_batch` переведена на запись чанками по 100 товаров с автоматическим retry, таймаут телеметрии увеличен до 5.0 с.
- 🛡 Устранение всех замечаний полного независимого аудита Codex (A01–A11):
  - A01, A10: вынос синхронных SQLite-хэндлеров в `asyncio.to_thread` в поиске и витринах, разгрузка `auth_middleware` (без cookie база не трогается), HTTP 500 при исходе поиска ERROR.
  - A02, A03: проброс V2-полей (`seller_id`, `channel_type`, `condition`, `canonical_product_id`) в `watched_offers` и канонический scope в `watch_state` для межпродавцовых триггеров.
  - A04: исключение отсутствующих и просроченных офферов из расчёта минимальной цены витрины продавца.
  - A05: сортировка `price_asc`/`price_desc` до `LIMIT` в SQL.
  - A06: нормализация временных меток ISO UTC для согласованного сравнения TTL.
  - A07: очистка поисковых запросов пользователей из логов исключений.
  - A08: корректный выбор предыдущего тега в CI upgrade-rehearsal.
  - A09: эндпоинт `/api/health` с проверкой доступности БД и обновление HEALTHCHECK в Dockerfile.
  - A11: расширение сканера секретов на ключи `sk-proj-`, `sk-svcacct-`, `sk-admin-`.
- 🏬 S2-E19: витрина продавца (Seller Page & Showcase), мультиканальная группировка предложений, модальное окно.
- 🔔 S2-E20: Telegram Watch V2 (триггеры `new_seller`, `better_seller`, `better_channel`, фильтры состояний и каналов).
- 🧪 1721 Python-проверка, 18 браузерных наборов Playwright/Deno, покрытие 84%. Схема БД: `schema_version` = 5.

## [6.2.2] — 2026-10-27 — срочное исправление: прод не отвечал из-за блокировки базы

- 🔴 C-DB-01: прод 6.2.1 перестал обслуживать запросы. `get_connection()` менял журнальный
  режим на каждом соединении, а это требует исключительного доступа к базе — которого
  в работающем приложении не бывает. База, оказавшаяся не в WAL, перейти туда уже не могла,
  и падало каждое обращение с «database is locked». При держащем читателе попытка выстаивала
  15 с, выедая пул потоков `asyncio.to_thread`: сервер принимал TCP и молчал.
- 🛠 Режим ставится один раз в `ensure_journal_mode()` при инициализации, пока база свободна;
  обычные соединения его не трогают, `busy_timeout` выставляется первым. Невозможность
  включить WAL больше не отказ.
- 🎯 Выпуск собран от тега `v6.2.1` и содержит только это исправление. S2-E19 и S2-E20 остаются
  в `main` и поедут отдельным выпуском после независимого аудита: упавший прод лечится
  минимальным изменением.
- 🧪 1693 Python-проверки, покрытие 84%, 17 браузерных наборов — всё PASS. `schema_version`
  остаётся 5, схема не менялась.
- ⚠️ Образ и шлюзы `upgrade-rehearsal` / `image-smoke` локально не прогонялись (нет docker).

## [6.2.1] — 2026-10-27 — довоз 6.2.0 до прода: зависимости и ссылка в интерфейсе

- 🔐 Зависимости под шлюз публикации: `aiohttp` 3.14.4 (CVE-2026-111065, CVE-2026-111748),
  `certifi` 2026.10.19 (PYSEC-2026-4320). pip-audit чист, `release_gate.py deps` — ok,
  `constraints.txt` не менялся. Пропуск уязвимости не оформлялся.
- 🔗 C-E06-02: предложение из соцсети без permalink больше не получает кнопку «В магазин» —
  вместо ссылки в никуда показывается пометка «Нет ссылки» (карточка 2.0, hero лучшей цены,
  плитка сравнения магазинов, модальное окно).
- 🧪 1684 Python-теста, покрытие 84%, 17 браузерных наборов (добавлен
  `test_frontend_social_no_permalink.cjs`) — всё PASS. `schema_version` = 5, схема не менялась.
- ⚠️ Образ и шлюзы `upgrade-rehearsal` / `image-smoke` локально не прогонялись (нет docker);
  их проходит CI. Прод на момент подготовки — 6.1.0, выпуск 6.2.0 образа не получил.
- ✅ Выпуск состоялся: `main` и тег `v6.2.1` в origin, оба прогона «Build and Publish Docker
  Image» зелёные (все семь гейтов, включая `image-smoke` и `upgrade-rehearsal`), образ
  опубликован в GHCR — `latest` собран 2026-10-27 16:03 UTC из ревизии `d443767`.
- 🔴 Но прод не обслуживает запросы: `https://shop.molthun.ru` принимает TCP и завершает TLS
  (сертификат `*.molthun.ru` валиден), а HTTP-ответа не отдаёт ни на одном пути — ноль байт
  до таймаута. Подробности и рекомендации — в карточке проверки прода в AGENT_HANDOFF.

## [6.2.0] — 2026-10-22 — поисковое ядро 2.0, соцсети, адаптивный планировщик

- 🔎 S2-E11 Unified Product Index & Search Core 2.0: FTS5 по каноническим товарам, разбор
  запроса, мультипродавцовая агрегация; stale/out-of-stock не считаются лучшей ценой.
- 📊 S2-E13 Search Analytics: приватность запросов (маскировка, порог повторов, admin-only
  эндпоинт), формула SSR по P06, retention событий поиска.
- 🖥 S2-E16 Search UI 2.0: opt-in тумблер, фильтры состояния, карточки продавцов с
  аккордеоном; неприменяемые фильтры честно называются.
- 🧠 S2-E14 Adaptive Discovery: задачи поиска новых продавцов, генератор запросов по
  площадкам, приоритет спроса/дефицита, админский API.
- 💬 S2-E08 Social Content Intelligence & Stories TTL: наблюдения контента, экстрактор
  цен/состояний/городов, TTL сторис до `Offer.expires_at` и Search Core, репозиторий и retention.
- 📡 S2-E06 Telegram & Instagram Connectors: публичный сбор без логинов, реестр источников,
  сервис `social_ingest` и CLI; фоновой сбор пока не включён.
- 🗓 S2-E15/E17 Adaptive Scheduler 2.0: спрос и discovery-задачи → категории волны;
  `off|shadow|on` (по умолчанию shadow), история `scheduler_plans`, admin-эндпоинт.
- ⚡ Оптимизации: скомпилированные фильтры детектора, устойчивый JSON AI, обслуживание FTS5,
  кэш фильтра аксессуаров, retry и метрики скраперов, gzip и кэш счётчиков веб-слоя.
- 🧪 1684 Python-теста (70 модулей) + 17 браузерных наборов; в CI подключено покрытие,
  порог 80% (замер 84%). Схема аддитивная, `schema_version` = 5.
- 🛡 Приёмка дефектов соцсетей (2026-10-27): C-E08-01 — naive ISO-метки в `is_expired`
  нормализуются к UTC, просроченная сторис больше не выглядит доступной; C-E06-01 — Offer
  берёт только подтверждённый permalink, Instagram без ссылки не получает `t.me`;
  C-E06-02 — интерфейс для предложения без ссылки показывает «Нет ссылки», а не кнопку
  «В магазин», ведущую в никуда (ожидает аудита).
- ⚠️ Аудиты S2-E15/E17 (живой shadow/on) ожидаются.
- 🚧 Факт на 2026-10-27: `main` и тег `v6.2.0` в origin (`7306af5`), но публикация образа упала на гейте
  зависимостей. Прод отвечает **6.1.0**; выпуск 6.2.0 на этом срезе не состоялся.
- 🔐 Зависимости подняты под гейт (2026-10-27): `aiohttp` 3.14.4, `certifi` 2026.10.19 — pip-audit чист,
  `release_gate.py deps` ok, 1684 Python-теста и 17 браузерных наборов PASS. Для выпуска нужен новый
  срез: перенос тега `v6.2.0` или 6.2.1 — решение владельца.

## [6.1.0] — 2026-09-26 — продавцы, каналы, состояние товара, поиск магазинов

- 🪪 S2-E02 Seller Identity: граф продавцов, отпечатки, матчер AUTO_MATCH / REVIEW / REJECT,
  очередь модерации с возможностью закрыть решение.
- 🏷 S2-E03 Channel-aware pricing: «дешевле у другого» и «другой способ покупки у того же» —
  разные вещи; способ оплаты не домысливается по площадке.
- 📦 S2-E04 Condition: отсутствие данных о состоянии больше не считается уверенным «новое».
- 🔎 S2-E05 Discovery: жизненный цикл кандидата и профилирование источника; обхода внешних
  источников намеренно нет — сначала механика.
- 🛡 Три круга аудита (Claude ×2, Codex): закрыты слияние продавцов по совпадению букв,
  автослияние на доменах площадок, неатомарное слияние, неподключённые проверки, профайлер,
  объявлявший каталогом карту сайта, и незавершённый жизненный цикл модерации.
- 🧪 Добавлена проверка «валидатор подключён»: класс «защита написана, но не вызывается»
  повторился в батче трижды.
- Схема аддитивная, `schema_version` = 5; подсистемы к сбору и UI не подключены.
- Проверки: 1488 Python-тестов, 16 frontend-наборов, compileall, secrets — всё OK.

## [6.0.0] — 2026-09-25 — KZ Price Hunter 2.0: фундамент модели Product → Seller → Channel → Offer

- 🏗 Этап S2-E01 плана Search Platform: новые сущности и репозитории рядом со старой моделью.
- 🔁 Двойная запись без простоя: 37 адаптеров и старые API работают без изменений, схема
  аддитивная, `schema_version` = 5, откат флагом `DUAL_WRITE_V2=0`.
- 🩺 Сбой новой записи не роняет сбор и при этом виден: счётчики, лог, событие в журнале.
- 🧰 Перенос данных через SQLite Backup API: 42 899 товаров и 276 235 наблюдений за 4.7 с.
- 🔍 Два круга независимого аудита (Claude): закрыты слияние продавцов, невидимый сбой двойной
  записи, ложное распознавание б/у, порядок истории цен, учёт пропусков при переносе.
- 📌 Отложенные решения записаны в карточки будущих этапов: умолчания состояния и «уценка» —
  в S2-E04, склейка продавцов по подстроке — в S2-E05.
- Проверки: 1405 Python-тестов, 16 frontend-наборов, compileall, secrets — всё OK.

## [5.32.0] — 2026-09-25 — обращения магазинов в мониторинге, честный 404

- 🔭 Раздел «Обращения магазинов к парсерам» в Центре мониторинга: цитата магазина, ссылка рядом,
  даты первого появления и изменения. Чужой текст экранируется, проверено внедрением в тесте.
- 🤷 Без ни одной проверки раздел отвечает «неизвестно», а не «обращений нет»; на базе без
  миграции — тоже «неизвестно», страница не падает.
- 🚦 `HTTP 404` на странице > 1 у europharma и french_house больше не подтверждает конец каталога:
  так же выглядит блокировка. Приведено к решению для Sulpak из 5.17.2.
- 🔎 Путь `/Export/` у Sulpak проверен по поручению владельца: публичной выгрузки нет, 404.
- Проверки: 1389 Python-тестов, 16 frontend-наборов, compileall, secrets — всё OK.

## [5.31.1] — 2026-09-25 — починка сборки: прод стоял на 5.29.0

- 🚑 Три выпуска подряд (5.30.0, 5.31.0 и коммит с базовыми метриками) не доходили до прода:
  падала только джоба `test`, образ не публиковался. Шлюз отработал как задумано.
- 🔌 Причина: адаптеры «Europharma» и «Французский Дом» перекрывали `scrape` синхронным методом,
  возвращавшим корутину вместо `ScanResult`. Перекрытия ничего не добавляли и удалены.
- ✅ Все 37 адаптеров сверены с контрактом реестра — других нарушений нет.
- 🔬 Живой прогон магазинов, ни разу не доезжавших до прода: все пятеро собирают товары.
- Проверки: 1385 Python-тестов, 15 frontend-наборов, compileall, secrets — всё OK.

## [5.24.0] — 2026-09-25 — наблюдение за обращениями магазинов к парсерам

- 📣 Белый Ветер печатает в консоли обращение к тем, кто его парсит, со ссылкой на YML-выгрузку.
  Выгрузкой мы пользуемся, но само сообщение можно было заметить только случайно.
- 🔭 `shop_notices.py`: раз в неделю проверяет главные страницы магазинов и их скрипты, новое или
  изменившееся обращение уходит владельцу в Telegram с цитатой и найденной рядом ссылкой.
- 🎯 Отличить обращение к человеку от совпадения — главная сложность: слова «crawler» и «scraper»
  на сайтах магазинов встречаются в списках user-agent, CSS-классах и атрибутах. Проверено на всех
  30 магазинах: одно настоящее попадание, ложных ноль, один магазин честно «не проверен».
- 🤫 Одно обращение — одно сообщение; изменившийся текст приходит заново.
- Проверки: 1355 Python-тестов, 15 frontend-наборов, secrets — всё OK.

## [5.23.1] — 2026-09-25 — Alser и MasterOK подтверждают полноту обхода

- 🩺 Оба магазина не могли отчитаться `complete` ни при каком размере каталога: вторая страница
  карточек не содержала, и обход всегда помечался неполным. Из-за этого у них никогда не строился
  baseline (неполный обход не обучает норму), а в мониторинге они навсегда оставались
  «собран не полностью» — неотличимо от настоящего обрыва.
- 🔢 Полнота подтверждается счётчиком самого магазина: «N товаров» у Alser, «Товаров: N» и
  пагинатор у MasterOK. Нечем подтвердить — ответ «нет», а не «да».
- 🏷 Страница из одних товаров «по запросу» больше не считается ошибкой: обход честно неполный,
  но не сбойный, и магазин не уходит в ложную деградацию.
- 🔍 Разбор был начат с вопроса владельца, почему четыре магазина собирают мало. Тихой поломки не
  нашлось: у DNS стоит `max_pages: 1`, каталог Alser действительно крошечный, Магнум online —
  витрина акций. Настоящий дефект оказался другим — в подтверждении полноты.
- Проверки: 1340 Python-тестов, 15 frontend-наборов, secrets — всё OK.

## [5.18.0] — 2026-09-24 — всё ПО поднято до последних стабильных версий

- 🐍 **Python 3.12 → 3.14 везде**: в CI, в образе и в локальном venv одна версия. Раньше локально
  была 3.14, а в CI и образе 3.12, и расхождение уже стоило упавшей сборки 5.17.4.
- 🎭 **Базовый образ выровнен с библиотекой**: `playwright/python:v1.49.0-jammy` → `v1.63.0-resolute`
  (Ubuntu 26.04 LTS, штатный Python 3.14). Это закрывает отложенный после аудита пункт M11: раньше
  образ нёс системные библиотеки браузера от 1.49, а звала их библиотека 1.63.
- 📦 **Зависимости**: прямые уже были на последних версиях; подняты транзитивные `multidict` 6.9.0 → 6.9.1
  и `soupsieve` 2.9.2 → 2.10, закреплена `tzdata==2026.4` (была без версии). `pyee` остаётся на 13.0.1 —
  это потолок playwright 1.63, а не отставший пин.
- 🔒 **Все действия GitHub Actions закреплены по SHA**: в `ci.yml` оставались плавающие `@v4` и `@v5`.
- 🟩 **Node 22 → 24 LTS** в браузерных тестах CI.
- ⚠️ **Что проверить после выката**: новый образ несёт другой Chromium. Под наблюдением DNS и
  «Лемана ПРО» — оба ходят через Playwright.
- Проверки: 1302 Python-теста, 15 frontend-наборов, `compileall`, `release_gate.py secrets` — всё OK.

## [5.17.5] — 2026-09-24 — починка сборки: NameError на Python 3.12

- 🚑 Все четыре проверки сборки 5.17.4 падали: в `ai_service.py` аннотация без импорта `Tuple`.
  Локально 3.14 вычисляет аннотации лениво (PEP 649) и тесты были зелёными, в CI и образе 3.12
  вычисляет при импорте. На прод не ушли ни 5.17.3, ни 5.17.4 — шлюз сработал правильно.
- 🧪 Добавлена постоянная проверка `test_import_contract.py` на этот класс ошибок.
- ⏱ `clear_model_cooldowns()` был объявлен, но нигде не вызывался: модель, отвергнутая по 404,
  исключалась на сутки без способа это снять. Теперь сохранение настроек AI снимает исключения.

## [5.17.4] — 2026-09-24 — детальный статус магазина вместо ложной деградации

- 🩺 Статус магазина считается по числу сбойных категорий, доле от нормы каталога и объёму,
  а не по одному флагу качества. Работа Antigravity.
- 🔁 «12 месяцев»: повтор запроса при 5xx и таймауте.

## [5.17.3] — 2026-09-24 — пауза для модели при исчерпании квоты

- ⏱ Модель, ответившая 429, исключается из ротации на 10 минут, ответившая 404 — на сутки.
- 🔤 OpenAI: `max_tokens` → `max_completion_tokens` с откатом на старое имя при отказе сервера.
- Работа Antigravity. До прода 5.17.3 и 5.17.4 не доходили: сборка падала, см. 5.17.5.

## [5.17.2] — 2026-09-24 — Sulpak собирает «Распродажу»

- 🛒 Товары распродажи подгружаются скрытым AJAX-запросом; в статическом HTML карточек нет, из-за
  чего весь магазин числился недоступным (123 неудачи подряд). Теперь собирается своим эндпоинтом.
- 📄 Конец каталога подтверждается через `data-pagescount`: раньше любая категория Sulpak
  завершалась со статусом «неполно».
- 🛡 При проверке перед выпуском исправлены два случая «сбой выглядит успехом»: пустое тело
  проверялось раньше кода ответа, и 404 после последней страницы считался подтверждённым концом.
- Работа Antigravity, проверка и правки — Claude.

## [5.17.1] — 2026-09-24 — «Лемана ПРО» обходит защиту ServicePipe

- 🛡 Сайт отдавал JS-челлендж с кодом 200: монитор видел успех, а карточек не было (109 сбоев).
  Челлендж проходится Playwright, cookies сохраняются, сбор продолжается по HTTP.
- 📦 Добавлен приоритетный разбор встроенного состояния Next.js, разбор DOM оставлен запасным.
- Работа Antigravity.

## [5.17.0] — 2026-09-24 — настройка наблюдений, кнопка в Telegram, живучесть DNS

- 🔔 Наблюдение настраивается из карточки товара: условие, целевая цена, товар или модель целиком.
- 🔕 В уведомлении Telegram появилась кнопка «Не следить»; заголовок называет тип срабатывания.
- 🕸 DNS: перехват AJAX-ответов как запасной источник цены, маскировка признаков автоматизации.
- 🩺 В мониторинге: доля ошибок HTTP по магазину, полнота обхода, профиль источника, доли поисков.
- 🛡 При проверке перед выпуском найдены и исправлены две ошибки: XSS через текст поискового запроса
  в обработчике onclick и потерянная строка, из-за которой результаты поиска не отрисовывались.
- Автор работы — Antigravity, проверка и правки перед выпуском — Claude.
- Проверки: 1292 Python-теста и 15 frontend-наборов OK.

## [5.16.1] — 2026-09-24 — срочная починка вызовов Gemini

- 🚑 В 5.16.0 вызовы Gemini падали с TypeError: в одном файле сошлись правки двух сессий — одна
  передавала модель параметром, другая его не принимала. Проверка не поймала, потому что тесты
  подменяли функцию целиком; добавлены тесты настоящего пути вызова.
- 🔗 Выбор модели теперь единый: список провайдера → следующие кандидаты из него → статическая
  цепочка имён как последняя линия.

## [5.16.0] — 2026-09-24 — «Авто» выбирает живую модель

- 🤖 Режим «Авто» перестал означать конкретное имя в коде: сервис берёт список моделей у провайдера и
  выбирает сам — текстовую, стабильную, дешёвую и самую свежую из подходящих.
- 🔁 Запасная модель при отказе — следующая из того же списка, а не зашитая.
- 👁 В карточке AI видно действующую модель и откуда она взялась.
- Проверки: 1286 Python-тестов и 15 frontend-наборов OK.

## [5.15.0] — 2026-09-24 — подсказка цен с подтверждением

- 💵 Кнопка «Подставить цены из прайса»: сервис читает публичную страницу провайдера и заполняет поля,
  но ничего не сохраняет — сохранение остаётся подтверждением владельца.
- ⚠️ Неоднозначные цены (зависят от длины запроса или вида данных) помечаются, непрочитанные — прямо
  называются непрочитанными. Прайс OpenAI рисуется в браузере и серверу недоступен: вместо догадки —
  ссылка и просьба вписать вручную.
- Проверки: 1267 Python-тестов и 15 frontend-наборов OK.

## [5.14.2] — 2026-09-24 — выбранная модель применяется

- 🎯 Выбор модели из списка включает ручной режим; прежде можно было выбрать модель, остаться в «Авто»
  и не понять, почему ошибки те же. Именно это и случилось у владельца.
- 👁 В карточке AI видно действующую модель и предупреждение, если выбранная не применяется.
- Проверки: 1256 Python-тестов и 15 frontend-наборов OK.

## [5.14.0] — 2026-09-24 — модель из списка провайдера и работающие цены

- 📋 Имена моделей больше не зашиты в код: они приходят от провайдера по ключу владельца и
  выбираются выпадающим списком. Ручной ввод остался для случая, когда нужной модели в списке нет.
- 💵 Цены вводятся рядом с выбранной моделью. Провайдеры их не отдают — это данные владельца.
- 🐞 Заданные цены прежде пропадали при чтении настроек (слияние вырезало неизвестные ключи), поэтому
  расход в деньгах не считался бы никогда. Ошибка с 5.11.0, нашлась при подключении списка моделей.
- Проверки: 1256 Python-тестов и 15 frontend-наборов OK.

## [5.13.4] — 2026-09-24 — видно, почему падает AI

- 🔎 В карточке расходов AI появилась строка «Почему падает»: код ответа провайдера, модель и число
  повторов. Прежде мониторинг честно показывал «100 % ошибок», но причину приходилось искать в журнале.
- 🗣 Отказ Gemini с кодом 400/404 больше не молчит в логах — печатается модель и код ответа.
- Проверки: 1242 Python-теста и 14 frontend-наборов OK.

## [5.13.3] — 2026-09-24 — пробный шаг видит свой магазин

- 🔍 Обходы хранятся под ключом настроек, HTTP-метрики — под названием магазина; шаг не находил ни
  одного запроса, поэтому доля ошибок показывалась прочерком, а автоматический откат был слеп.
  Найдено владельцем на первом же пробном шаге, исправлено сопоставлением ключа и названия.
- 🚦 Добавлены абсолютные потолки отката: доля ошибок выше 20 % или отказов по лимиту выше 5 %
  возвращают прежний порядок даже тогда, когда сравнивать не с чем.
- 👁 В карточке видно, сколько наблюдений набрано из нужного.
- Проверки: 1240 Python-тестов и 14 frontend-наборов OK.

## [5.13.2] — 2026-09-24 — первый шаг включения планировщика снова возможен

- 🎚 Требование «первый шаг только на дружелюбном источнике» было недостижимо на реальных данных:
  дружелюбным считался источник быстрее 1200 мс и легче 300 КБ на запрос, а таких среди магазинов
  Казахстана нет. Шаг не начинался вовсе — это и увидел владелец при первой попытке.
- ✅ Теперь первый шаг идёт на дружелюбном, а если такого нет — на обычном источнике. Медленные,
  тяжёлые и отвечающие ошибками по-прежнему запрещены; профиль выбранного магазина виден в карточке.
- Проверки: 1215 Python-тестов и 14 frontend-наборов OK.

## [5.13.1] — 2026-09-24 — исправление регрессии с часовыми поясами

- 🛠 В 5.13.0 проверка часового пояса для суточной сводки ломала **любое** сохранение системных настроек:
  в образе нет базы часовых поясов IANA, и проверка честного значения «Asia/Almaty» падала. Первым это
  поймал владелец, попытавшись включить пробный магазин планировщика — шаг не включался.
- 🌍 База часовых поясов добавлена в зависимости; отсутствие базы больше не роняет ни настройки, ни
  суточную сводку, ни тихие часы наблюдений — время считается по UTC, и это сказано словами.
- 🔎 Переключатель шага теперь показывает причину отказа, а не «не удалось подготовить состояние»;
  занятая обходом база вызывает короткий повтор вместо отказа.
- Проверки: 1212 Python-тестов и 14 frontend-наборов OK.

## [5.13.0] — 2026-09-24 — P11, P12, P13, P16, P07 V2 и AI-часть P09

Пачка из шести блоков работ, сделанных подряд одной линией истории и прошедших полный аудит Codex
(одиннадцать замечаний M01–M11 в четыре круга, все закрыты с регрессиями). Все новые возможности
выключены по умолчанию и включаются владельцем отдельно.

- 🎚 **Осторожное включение нового порядка обходов**: выключено → один магазин → до пяти → все.
  Состав шага фиксируется при включении и не переизбирается; цифры «после» считаются только за время
  после включения; откат автоматический по согласованным порогам, расширение — только вручную.
- 💬 **Помощник администратора**: вопрос своими словами, ответ только на чтение. Все числа показывает
  сводка фактов, собранная кодом, — у каждого значения своё имя, источник и период; модель даёт
  словесное объяснение и количественных утверждений не делает вовсе.
- 📅 **Суточная сводка** в мониторинге и, по отдельному выключателю, в Telegram: цифры воспроизводимы
  повторным расчётом, границы суток названы вслух, одно письмо на сутки.
- 🚦 **Шлюз выката**: образ не публикуется, пока не прошли тесты, браузерные регрессии, поиск секретов,
  проверка зависимостей, репетиция обновления базы прошлого релиза, запуск прежнего кода на обновлённой
  копии и smoke по собранному образу.
- 🔔 **Наблюдения V2**: кнопка «следить» прямо на находке и в поиске, наблюдения за магазином, сделками
  и разницей цен, настоящая сводка одним сообщением.
- 🧠 **AI в сопоставлении** — только для случаев, где правило честно не знает; модель может разрешить
  сравнение, но не запретить. Пороги согласованы до замеров, режим по умолчанию выключен.
- 🗄 `schema_version` остаётся 5 — откат на v5.12.0 без восстановления базы; перед выпуском проверено
  запуском кода v5.12.0 на обновлённой копии.
- Аудит Codex: принято. Проверки перед выпуском: 1191 Python-тест и 14 frontend-наборов OK, поиск
  секретов чист. **Шлюз выката отработал в живом конвейере с первого раза**: все шесть заданий, включая
  настоящий pip-audit, репетицию обновления с запуском кода прежнего релиза и smoke по собранному
  образу. На проде с 2026-09-24 (проверка чтением /api/version, /api/stats, /monitoring). Не проверялось: Docker, живой конвейер, реальный pip-audit, настоящие вызовы моделей
  и Telegram, замер AI-части на живой модели, production canary.

## [5.12.0] — 2026-09-23 — P10 + P14 + P15

### P15 Копии, сроки хранения и самопроверка
- 💾 **Копии теперь проверяются по-настоящему**: раз в сутки свежая копия открывается, проходит проверку
  целостности и разворачивается во временную базу — если из неё нельзя поднять рабочую базу, это видно сразу,
  а не в день, когда копия понадобится. Временная база после проверки удаляется.
- 🚦 «Копия есть» и «копия пригодна» — разные вещи: пока проверки не было, состояние честно показывается как
  неизвестное, а просроченная копия или непрошедшая проверка — как деградация.
- 🗂 **Сроки хранения в одном месте**: что удаляется, через сколько дней, зачем и сколько строк это занимает
  сейчас. Сроки взяты из действующего кода, поэтому политика и поведение не могут разойтись.
- 🔍 Честная оговорка: внутренняя проверка не заметит полную остановку сервиса — это видит только наблюдатель
  снаружи.
- 🔁 **Аудит Codex (два круга) исправлен**: проверка привязана к конкретной копии — новая или подменённая не
  наследует прошлый успех; пригодной считается только копия, на которой работают настоящие запросы сервиса
  (вход, наблюдения, очередь уведомлений, лента алертов); зависшее чтение больше не удерживает обслуживание.
- Аудит Codex: принято.

### P14 Состояние системы и окружения
- 🩺 **Видно, что на самом деле работает**: версии установленного (Python, SQLite, Playwright, curl_cffi),
  коммит сборки, сколько сервис работает без перезапуска.
- 💓 **Пульс каждого работника**: планировщик обходов, очередь Telegram, фоновая AI-нормализация, запись
  телеметрии, резервные копии. Отвечающий сайт больше не выдаётся за признак того, что обходы идут.
- 🔌 **Выключенное отличается от сломавшегося**: то, что вы отключили сами, показывается выключенным, а
  молчащий работник — поводом разобраться. Пороги молчания разные: очередь Telegram — минуты, бэкапы — сутки.
- 🔐 Секреты не показываются: видно только «ключ задан» или «ключа нет».
- Аудит Codex: принято.

### P10 Теневой планировщик обходов
- 🧭 **Видно, что стоило бы обновить раньше**: в Центре мониторинга — список источников с оценкой и понятной
  причиной («искали и не нашли», «люди ждут снижения», «давно не обходили», «прошлый обход был неполным»).
- 🛡 **Ничего не делает**: только считает предложения по уже собранным данным. Ни одного обхода, ни одной
  записи — это проверяется тестом.
- 🚦 **Профиль источника из его же метрик**: быстрый и лёгкий можно обходить чаще, медленный и тяжёлый — реже,
  отвечающий ошибками — щадим. Паузы после ошибок и минимальные интервалы соблюдаются.
- ⚖️ **Сравнение с нынешним порядком** на одних и тех же данных: на копии рабочей базы адаптивный порядок
  держит средний возраст данных на 34,6 ч ниже при нуле нарушений ограничений, и ни один источник не забыт.
- Честная оговорка: симуляция оценивает решения, а не доказывает ускорение реальных обходов — это проверяется
  при настоящем включении (этап P11).
- Аудит Codex: принято.

- Статус: пачка P10+P14+P15 принята независимым аудитом Codex (J01–J03, K01/K02, L01–L04 закрыты; исправления
  по P10/P14 написал Codex, их независимо просмотрел Claude), 841 Python-тест и 10 frontend-наборов OK,
  `schema_version` остаётся 5 — откат на 5.11.0 без восстановления базы. **Выпущено 23.09.2026**: тег
  v5.12.0, прод отвечает 5.12.0, витрина и счётчики на месте, админские разделы закрыты от гостей (проверка
  чтением). Реальные обходы, Docker и прод изнутри не проверялись.

## [5.11.0] — 2026-09-20 — P06 + P07 + P08 + P09

### P09 Качество каталога: фасовка
- 🥤 **1 литр больше не сравнивается с 1,5 литра**: объём, вес, длина и количество в упаковке теперь часть
  личности товара. Coca-Cola 1 л и 1,5 л, Whiskas 75 г и 85 г, Zewa 4 и 8 рулонов — разные товары.
- 🤔 **Если фасовку указал только один магазин**, цены тоже не сравниваются: вслепую — это и есть та ошибка,
  от которой уходим. Такие случаи копятся в теневом отчёте для будущего разбора моделью.
- 🔎 **Аналоги ищутся по отличительным словам**, а не по словам вроде «напиток» — раньше одинаковые продукты
  в разных магазинах просто не встречались.
- 📏 Замер на версионируемом наборе (53 пары после аудита): точность 100 % (порог 99 %), полнота 89 % (порог
  70 %). Пороги согласованы с владельцем до замера; оба пропуска описаны в самом наборе.
- 🩺 Теневой отчёт виден в Центре мониторинга: что развела фасовка и где правило не уверено.
- 🔁 **Аудит Codex I01/I02 исправлен**: память, оперативная память, диагональ и назначение корма сравниваются,
  а не стираются (8/512 ГБ ≠ 16/512 ГБ, 32" ≠ 43", корм для кошек ≠ для собак); упаковка «2 шт» не сравнивается
  с одиночным товаром. Проверочный набор расширен до 53 пар: точность 1.0, полнота 0.94.
- Аудит Codex: принято.

### P08 AI Platform / Router
- 🧠 **Один маршрут для всех AI-задач**: у каждой задачи своя политика — чья она (людей или проекта), таймаут,
  кэш и разрешён ли запасной провайдер.
- 🚦 **Сначала без модели**: если ответ есть без AI или он уже в кэше, к провайдеру не обращаемся. Каталог, обход
  и обычный поиск продолжают работать при выключенном или недоступном AI.
- 💰 **Раздельные бюджеты**: фоновая работа проекта не съедает дневной лимит, нужный людям.
- 🔒 **Провайдера не подменяем молча**: если администратор выбрал конкретного, запасной не включается сам.
- 📊 **Честный учёт**: вызовы, токены, задержка, ошибки, попадания в кэш и переходы на запасного — по задачам и
  моделям, в Центре мониторинга. Деньги считаются только по ценам, которые задал администратор: тарифы меняются,
  и зашитая в код цифра вводила бы в заблуждение.
- 🛡 **Названия товаров — данные, а не указания модели**: текст с сайтов магазинов вставляется отдельным блоком.
- 🔁 **Аудит Codex H01–H03 исправлен**: у людей и фоновых задач раздельные дневные счётчики; проверка и списание
  квоты — одна операция, поэтому два обхода не превысят лимит; отказ собственного бюджета больше не выглядит как
  обращение к провайдеру. Консультант, нормализация и классификация категорий переведены на общий роутер.
- Аудит Codex: принято.

### P07 Telegram Watch System V1
- 🔔 **Личные наблюдения**: следите за конкретным товаром, моделью, поисковым запросом или категорией. Условия —
  цена не выше заданной, снижение в процентах или тенге, любое снижение, лучшая цена за всё время, снова в продаже.
- 🤫 **Не спамит**: снижение считается от цены последнего сообщения, поэтому возврат цены к прежнему значению
  (149 990 → 151 000 → 149 990) не приходит второй раз; цель по цене срабатывает один раз; есть пауза между
  сообщениями и тихие часы 23:00–08:00 по вашему времени — накопленное придёт утром.
- 📬 Сообщение объясняет, какое наблюдение сработало и почему; одно срабатывание — ровно одно сообщение даже при
  перезапуске сервиса.
- 🔐 Наблюдения принадлежат человеку: видны только ему, входят в выгрузку данных и удаляются вместе с аккаунтом.
- 🧭 Раздел «Мои наблюдения» в личных настройках. Общая лента алертов работает как раньше.
- 🔁 **Аудит Codex G01/G02 исправлен**: одноразовое наблюдение больше не отменяет собственное сообщение
  (выключается после отправки), а два одновременных обхода создают одно сообщение, а не два.
- Аудит Codex: принято.

### P06 Search Analytics
- 🔎 **Видно, что люди ищут и что не находят**: в Центре мониторинга — доля успешных поисков, доля ошибок, разбивка
  по источникам, списки «чаще всего ищут» и «плохо отвечаем».
- 🎯 **Успех считается по сути, а не по числу строк**: десять чехлов на запрос «RTX 5090» — это слабый ответ, а не
  успех; сбой поиска показывается ошибкой и никогда не выдаётся за «ничего не найдено».
- 🔐 **Без личных данных**: кто искал — не записывается вообще; текст запроса сохраняется только с третьего повтора и
  никогда, если похож на телефон, почту, адрес, ссылку или длинный номер; всё старше 90 дней удаляется.
- 📐 Формула на экране: доля успеха = FOUND / (FOUND + WEAK + NOT_FOUND), ошибки — отдельной долей.
- 🔁 **Аудит Codex F01–F04 исправлен**: город из запроса приводится к справочнику (произвольный текст никуда не
  сохраняется); названная модель обязана совпасть — RTX 4060 больше не «успех» для запроса «RTX 5090»; сбой всех
  источников показывается ошибкой, а не отсутствием товара, и не кэшируется; одно обращение человека считается
  один раз, фоновые обходы спрос не копят.
- 🔁 **Аудит Codex F03 исправлен**: отказ живых источников больше не превращается в «ничего не найдено» и на
  пользовательском пути сводки.
- Аудит Codex: принято.

- Статус: пачка P06–P09 принята независимым аудитом Codex (F01–F04, G01/G02, H01–H03, I01/I02 закрыты),
  659 Python-тестов и 9 frontend-наборов OK, `schema_version` остаётся 5 — откат на 5.10.0 без восстановления
  базы. **Выпущено 20.09.2026**: тег v5.11.0, прод отвечает 5.11.0, счётчики витрины и вкладки совпадают,
  наблюдения и расходы AI закрыты от гостей (проверка чтением). Реальные обходы, вызовы провайдеров AI,
  отправка в Telegram и Docker на проде не проверялись.

## [5.10.0] — 2026-09-20 — P03 Monitoring Center + P04 аудит UI и данных + P05 Settings UX

### P05 Settings UX
- 🧭 **Две группы настроек**: «Мои настройки» (уведомления, магазины, что показывать, поиск, мои данные) и «Система · администратор» (сканирование, мониторинг, AI, алгоритмы, Telegram-бот, пользователи).
- 🎚 **«Какие скидки показывать»**: понятный режим (только ошибки цен / ошибки и распродажи / всё выгодное) и уровень выгоды; точные числа — в раскрывающемся блоке; старые настройки сохраняются и отмечаются как «свои значения». Кнопка «Сбросить к умолчаниям».
- 🩺 Состояние магазинов — только в Центре мониторинга (там же запуск обхода магазина); внутренние пороги кандидатов — в «Алгоритмах (для опытных)».
- 🛡 Сервер проверяет диапазоны (проценты 1–99, суммы до 100 млн ₸, мин. ≤ макс.) и объясняет ошибку; пользователь не может изменить системные параметры.
- Аудит Codex: замечаний нет.

### P04 Полный аудит UI и данных
- 🔢 **Один источник для счётчиков**: бейдж «Супер-скидки», плитка «Акции» и заголовок витрины показывают одно число — в выбранном городе и с той же склейкой, что и витрина. Раньше бейдж скакал между 13 682 и 11 732.
- ⚠️ **Ошибки загрузки видны**: вместо тихой пустоты — «Не удалось загрузить… Повторить»; нигде нет «undefined» и устаревшей версии v2.5.0.
- 📱 **Мобильная вёрстка**: разбивка «предложений • из них арбитраж • сбоев» без выхода за край, 10 иконок магазинов и «+N» вместо сетки на весь экран, последняя вкладка не уходит за край.
- 🧩 Первый модуль вместо монолита: `web/static/js/format.js`. Frontend-тесты впервые запускаются локально (Deno).
- 🔁 **Аудит Codex E01–E02 исправлен**: разбивка «из них арбитраж» считается по тому же набору витрины и тем же фильтрам, что и вкладка списка; предложение с устаревшей ценой (алерт от прежней цены) больше не показывается и не попадает в счётчики.

### P03 Monitoring Center V1
- 🩺 Отдельная админская страница `/monitoring`: обзор, магазины, сканирование, поиск, AI, Telegram, система, события; карточка магазина (обходы, объём, норма, свежесть, HTTP, задержка, категории, причина, история); журнал событий и инциденты (группировка повторяющихся ошибок с началом, последним появлением, масштабом, гипотезой причины и восстановлением).
- Статусы без ложного зелёного: нет наблюдений — «unknown», а не «healthy».
- 🔁 **Аудит Codex D01–D02 исправлен**: инцидент закрывается только подтверждённым успехом своей области (той же категории, хоста или магазина; для компонентов — их явный успешный исход), без сигнала успеха — «затих, не подтверждено»; временные ошибки доставки Telegram и сбои воркера учитываются как неуспех.
- Статус: реализовано (Claude), исправления по аудиту (D02 закрыт; остаток D01 — восстановление воркеров и группировка инцидентов по своей операции — исправлен), 414 тестов OK, замер на 70 тыс. событий — инциденты 0,22 с; принято аудитом Codex (D01/D02 закрыты).

- Статус: пачка P03+P04+P05 принята независимым аудитом Codex (D01/D02, E01/E02 закрыты; по P05 замечаний нет),
  432 Python-теста и 7 frontend-наборов OK, счётчики сверены на копии рабочей базы, `schema_version` остаётся 5 —
  откат на 5.9.0 без восстановления БД. Реальные обходы, Docker и прод до выката не проверялись.
- 🐛 При выпуске: сборка упала на frontend-тесте — числа форматировались по локали браузера («11,732» вместо
  «11 732»). Исправлено (формат ru-RU для счётчиков), тест теперь проверяет страницу в английской локали.
- Статус: **Выпущено 20.09.2026**: тег v5.10.0, прод отвечает 5.10.0, счётчики витрины и вкладки совпадают,
  Центр мониторинга открывается (проверка чтением). Телеметрия изнутри прода, реальные обходы, AI и Telegram
  на проде не проверялись.

## [5.9.0] — 2026-09-19 — P02 Data Quality & Freshness
- 🧪 **Проверка качества обхода до снятия товаров**: для каждой категории считаются полученные/валидные/отброшенные карточки и доля с фото и сравниваются с нормой источника (медиана последних 5 нормальных обходов). «Тихая поломка» (например, 5000 → 83 товара при статусе complete) больше не снимает каталог: результат помечается degraded, магазин — partial, норма не портится. Пороги утверждены владельцем: < 50 % нормы или > 30 % отброшенных — degraded, 50–80 % — warning.
- ⏳ **Свежесть цен**: у каждого предложения — время последнего наблюдения и статус Fresh (≤ 26 ч) / Aging (≤ 72 ч) / Stale / Unknown. Товары сбойного магазина больше не исчезают через 24 ч — видны до 30 дней с бейджем «цена от …» / «цена устарела»; лучшая цена, скидки, алерты и уведомления — только по неустаревшим ценам.
- 🗄 Таблица `source_scans` (история качества, 90 дней), schema_version без изменений.
- 🔁 **Аудит Codex C01–C03 исправлен**: объём и брак — по уникальным товарам (повторы одной карточки не снимают каталог); арбитраж сравнивается только с неустаревшими ценами конкурентов, алерт гаснет, когда цена-основание устарела; при всех устаревших ценах нет «лидера» и сравнения.
- Статус: P02 принят аудитом Codex (C01–C03 закрыты), 378 тестов OK; обновление и откат на 5.8.0 проверены на копии БД. **Выпущено 19.09.2026**: тег v5.9.0, прод отвечает 5.9.0, поля свежести в API присутствуют (проверка чтением); оценки качества обходов на проде появятся после ближайших волн.

## [5.8.0] — 2026-09-19 — P01 Telemetry Foundation
- 📡 **Структурированная телеметрия** (`telemetry.py`): события с `event_id`, severity, component, shop/category и единым `scan_id` для старта, категорий, ошибок и итога обхода; HTTP-агрегаты minute/hour/day (коды, timeout/connection errors, bytes, Retry-After, отказы по cooldown, avg и p95 по равномерной выборке задержек).
- 🛡 **Fail-open**: запись только в память, сброс в SQLite фоновым потоком раз в 10 с с busy_timeout 2 с; `TELEMETRY_ENABLED=0` отключает сбор. Секреты в URL и payload скрываются.
- 🗄 **Таблицы телеметрии без смены схемы**: `telemetry_events`, `telemetry_http_aggregates`, `telemetry_http_samples` создаются при старте; `schema_version` остаётся 5, откат на 5.7.1 без восстановления бэкапа. Retention: события 30 дн., minute/samples 7, hour 90, day 365.
- 🍉 **Arbuz**: fallback-ID товара — стабильный sha256 вместо зависящего от процесса `hash()`.
- 🔍 **Аудит Codex (A01–A05) исправлен**: из ошибок сохраняется только класс, секреты удаляются структурно; data_json ≤ 4 КБ для любого Unicode; p95 по равномерной выборке и при переполнении буфера; явный исход обхода (completed/failed/cancelled/lease_lost); распределение кодов ответа, события 4xx/5xx со scan_id и категорией, HTTP-сводка категории.
- 🧭 **P01-02 — все источники событий**: поиск (без текста запроса), сводки цен/сопоставления и алерты, доставка Telegram, вызовы AI с токенами, бэкапы, деградация/восстановление магазинов, системные ошибки обработчиков и воркеров; iSpace передаёт контекст обхода в потоки карточек.
- 🩺 **Аудит P01-02 (B01–B02) исправлен**: деградация/восстановление магазина — по полноте итога (limited не считается восстановлением, добавлено partial_recovery); в телеметрию попадает только канонический город.
- Статус: P01 принят аудитом Codex (A01–A05, B01–B02 закрыты), 341 тест OK, smoke на копии БД и откат на 5.7.1 проверены. **Выпущено 19.09.2026**: тег v5.8.0, прод отвечает 5.8.0 (проверка чтением API); запись телеметрии на проде изнутри не проверялась.
- 🧪 **T01 — тесты больше не пишут в рабочую `prices.db`**: `test_support.py` ставит временный `DATA_DIR` до импорта `config`, и каждый тестовый модуль импортирует его первым, так что изоляция не зависит от порядка запуска. Контрактный тест проверяет, что это так, а `test_monitor` сбрасывает флаг потери аренды, оставшийся от прошлых тестов. 301 тест OK в прямом, обратном и перемешанном порядке. Правки только в тестах.

## [5.7.1] — 2026-09-19
- 📊 **Синхронизация счётчиков витрины и дашборда**: в `get_stats()` добавлен подсчёт каталожных акций (`total_store_deals` / `total_discounts`, ~13 658 товаров) и разделение метрик на ценовые сбои (`ZERO_GLITCH`), арбитраж (`MARKET_ARBITRAGE`) и каталожные скидки ритейлеров.
- 🏷 **Честный бейдж и подзаголовок пагинации**: бейдж вкладки «Супер-скидки» показывает реальные 13 658 акций, а в заголовке выводится «Показано X из Y предложений» вместо размера пагинации «150 предложений».
- 🧪 **Изоляция тестовых блокировок**: исключена гонка за аренду планировщика в `test_strict_wave_cycle_and_24h_budget`. Все 278 тестов проходят успешно.

## [5.7.0] — 2026-09-19
- 🧠 **AI-классификация неразобранных категорий**: пакетное сопоставление подкатегорий с родительскими группами (`classify_categories_batch_ai` в `ai_service.py` и `POST /api/admin/categories/ai-classify`).
- ✨ **Кнопка «✨ Распределить через AI»**: мгновенное распределение всех неразобранных категорий из поиска прямо в интерфейсе администратора.
- 🏬 **Расширение мастер-групп каталога**: добавлены `clothes` (Одежда и обувь), `pets` (Зоотовары), `home_furniture` (Дом, мебель и уют), `beauty_health` (Красота и здоровье).
- 🔍 **Эвристики**: устранено ложное срабатывание «хлопковые» -> «пк», добавлены правила для бакалеи, зоотоваров, мебели и одежды. 6 новых тестов.

## [5.6.0] — 2026-09-19
- 🏷 **Витрина акций и супер-скидок по всем магазинам Казахстана**: объединение промо-скидок из каталогов ритейлеров (`old_price_on_site > current_price`) и межмагазинного арбитража (`alerts`).
- 🏪 **Интерактивные чипсы магазинов**: быстрый переход по сетям (Kaspi, Arbuz, MasterOK, Zeta, DNS, Лемана ПРО, Технодом и др.) со счётчиками активных акций для удобства пользователей с бонусами/картами сетей.
- 🎯 **Фильтры и сортировка**: фильтрация по категориям/группам, поиск, сортировка по скидке %, выгоде ₸ и цене.
- ⚡ **API**: асинхронный эндпоинт `GET /api/deals` с дедупликацией. Безопасность фронтенда без handler leak. 8 новых тестов.

## [5.5.5] — 2026-09-19
- 📏 **R-M08**: замеры масштаба (`scripts/measure_scale.py`, результаты в `REAUDIT_STATUS.md`); поиск «Каталога» через FTS (до 5× быстрее, кириллица без учёта регистра). Все 6 этапов повторного аудита выполнены.

## [5.5.4] — 2026-09-19
- 💾 **R-M12**: защита от запуска на более новой схеме, бэкап до изменений схемы, уникальные имена бэкапов, `scripts/backup_check.py`.

## [5.5.3] — 2026-09-19
- ✅ **Этап 4 повторного аудита**: доказательство конца каталога у новых магазинов (Zeta, Лемана ПРО; остальные — честный «ограничен»), HTTP-пауза без гонки, закрепление проверенного адреса при загрузке описаний, Forte-описания с составным id, общий лимит догрузок. Открыто: Вкусмарт/Комфорт — только первая страница, 12 Месяцев — мало товаров.

## [5.5.2] — 2026-09-19
- ⛔ **R-H03 / R-M04**: потеря аренды останавливает обход и запись; круг волн засчитывается только после успешной последней волны; итог волны в БД.

## [5.5.1] — 2026-09-19
- 🚦 **R-M03**: пауза Telegram по 429 общая для бота и сохраняется в БД; `retry_after` соблюдается полностью.

## [5.5.0] — 2026-09-19
- 🆔 **R-H01**: префикс магазина в id на границе записи; миграция 5 переименовывает записи новых магазинов со связями (смешанные — сброс истории), без пересборки каталога.

## [5.4.1] — 2026-09-19
- 🔁 **Повторный аудит — безопасные правки**: R-L02 (падение арбитража с явным ориентиром), R-M09 (руководство по адаптерам + контрактный тест реестра), R-M10 (честное описание передачи данных AI), R-L03 (универсальные примеры вместо адресов установки). Статус пунктов — `REAUDIT_STATUS.md`. Дальше этапы 1–6 повторного аудита.

## [5.4.0] — 2026-09-19
- 🔐 **M12 — мои данные**: выгрузка своих данных и удаление аккаунта самим пользователем (блок «Мои данные» в настройках), завершённые уведомления хранятся 30 дней.

## [5.3.2] — 2026-09-19
- 🧹 **Мелкий долг аудита**: число магазинов в интерфейсе/боте вычисляется, адрес OpenAI из настроек применяется, атомарная запись `settings.json` (0600), устойчивые `id` Alser; восстановлены записи CHANGELOG 4.4.1–4.6.0; итоговый отчёт `AUDIT_FINAL.md`.

## [5.3.1] — 2026-09-19
- 📦 **Полнота каталога**: Forte — исправлены 3 пустые категории, по 100 товаров на запрос, электроника целиком (смартфоны 9,7 тыс. вместо 600); DNS — только первая страница категории (дальше Cloudflare, защиту не обходим).

## [5.3.0] — 2026-09-19
- 🔔 **M13 — уведомления**: скрытый/удалённый алерт не рассылается, разбор ответов Telegram (429 с паузой, 403/400 без повторов, без текста вдогонку), атомарная защита от дублей. CI сборки запускает все `test_*.py`. В релиз входят магазины №19–23 из параллельной сессии.

## [5.1.0] — 2026-09-19
- 🚀 **Аудит, этап 5 — масштабирование** (подробно в CHANGELOG): ограниченные кэши, номер волны в БД и аренда планировщика, сортировка поиска до LIMIT, закрытие браузера/сессий и предел выгрузки, дневной бюджет AI и границы ответа консультанта, точные версии зависимостей, Actions по SHA, браузерные тесты в CI, HEALTHCHECK, ротация логов.
- 🧪 173 теста Python (включая синтетический обход 100 источников) + 4 браузерных набора.

## [5.0.0] — 2026-09-18
- 🏙 **Аудит, этап 4** (подробно в CHANGELOG): `id` предложения = товар + город (`kaspi_1@astana`), каталог пересобирается с нуля (аккаунты, настройки, отслеживаемые категории и кэш AI сохраняются), тихий режим уведомлений 6 ч после пересборки, версионируемые миграции с автоматическим бэкапом, история цен 180 дней, различение вариантов SIM, доделаны «горячие» отслеживаемые категории, Белый Ветер убран из live-поиска.
- 🧪 157 тестов Python + 4 браузерных набора; миграция на копии реальной базы и сквозной обход.

### Локальный запуск (без новой версии, 18.09.2026)
- `run_local.sh` — локальный запуск со входом разработчика: включает `ALLOW_DEV_LOGIN=1`, убирает `APP_URL`/`PUBLIC_ORIGIN`/`ADMIN_TELEGRAM_IDS`/`TRUSTED_PROXIES`; вход только на `http://localhost:8080`.

## [4.8.1] — 2026-09-18
- 🖼 Исправлено: фото в окне товара пропадало после одной неудачной картинки (скрытие не сбрасывалось). Заглушка вместо скрытия, картинки без реферера; браузерный регрессионный тест.

## [4.8.0] — 2026-09-18
- 🛡 **Аудит, этап 3 — достоверность цен и сбора** (подробно в CHANGELOG): общий лимитер запросов на домен с Retry-After (минимальные лимиты: 4 запроса на домен, без доп. пауз), TLS у Эврики/Moon, строгий разбор цен, подтверждение конца каталога (Halyk, Forte, Tgrad, iSpace), сохранение зачёркнутой цены и основание алерта, безопасная загрузка описаний.
- 🐛 Flip.kz: цены читались в ~1000 раз меньше (разделитель разрядов U+202F) — исправлено; старые first_seen/min и алерты Flip в БД остаются ошибочными до отдельного решения.
- 🧪 140 тестов Python + 3 браузерных набора; живая проверка 17 HTTP-магазинов без записи в БД.

## [4.7.0] — 2026-09-18
- 🔐 **Аудит безопасности, этапы 1–2** (подробно в CHANGELOG): закрыт stored XSS, скрытие алертов/tracked queries — только admin, live только явно и после входа, редактирование секретов; dev login opt-in только loopback, проверка Origin/CSRF, доверие proxy только из `TRUSTED_PROXIES`, бот только в личных чатах, страница `/privacy`.
- 🧪 109 тестов Python + 3 браузерных набора проходят.

## [4.4.0] — 2026-09-18
- 🪟 **Модальное окно карточки товара (`#modalProductDetails`)**:
  - Открытие по клику на карточки сбоев/скидок, строки поиска лучшей цены и строки каталога.
  - Крупная качественная фотография товара (высокое разрешение).
  - Детальное описание характеристик (`description`) с автодозагрузкой через `/api/products/{id}`.
  - Раскладка цен (новая цена, старая цена / цена в магазине-конкуренте, экономия, процент выгоды).
  - Кнопки прямого перехода в магазин / заказа в WhatsApp и кросс-магазинного сравнения цен (`openModelComparison`).
- 📱 **Исправление магазина 4mobile (`4mobile.pages.dev`)**:
  - Парсинг фото высокого разрешения из `item[2]` (`/api/img/<hash>`) вместо `favicon.ico`.
  - Генерация прямой ссылки на заказ в WhatsApp менеджерам магазина с предзаполненным сообщением (наименование товара, цена, город).
  - Парсинг подробных описаний из `item[3]`.
  - Все 171 товар 4mobile в локальной БД обновлены.
- ⚡️ **Умный Live-поиск и 12-часовая политика свежести**:
  - Сохранение новых товаров в БД при включенном режиме «Прямой опрос магазинов (Live)».
  - Автоматический принудительный live-опрос магазинов в поиске, если товар старше 12 часов (независимо от положения тумблера Live).
- 🗄 **База данных и API**:
  - Добавлена колонка `description TEXT` в `products` (миграция в `init_db()`).
  - Добавлен HTTP API `GET /api/products/{id}`.
  - Выборка алертов дополнена полем `description`.
- 🧪 **Тестирование**: 79/79 тестов успешно проходят.

## [4.3.2] — 2026-09-18
- 🛡 **Устранение ложных ценовых сбоев и зависающих алертов ("весит и не уходит")**:
  - Устранена склейка цен в DNS KZ (`179 990 200 650 ₸` из-за слияния текущей и зачеркнутой цены в `.product-buy__price`).
  - Устранено умножение цены на 10/100 из-за дробных знаков в Белом Ветре (`722 280 ₸` vs `72 228 ₸`).
  - Усовершенствован `parse_price`: безопасное отсечение копеек, парсинг блоков чисел, реалистичный лимит до 10 млн ₸.
  - В `scrapers/dns.py` добавлен точный селектор активной цены `.product-buy__price_active`.
  - В `detector.py` и `database.py` добавлены защитные барьеры от абсурдных цен и экономий.
  - В `init_db()` добавлена автоочистка базы на проде от сбойных аномалий.
  - Добавлена возможность ручного скрытия алертов через кнопку **«✕ Скрыть»** в карточках и эндпоинт `POST /api/alerts/dismiss`.
  - 76/76 тестов проходят.

## [4.3.1] — 2026-09-18
- 🔗 **Исправление неработающих ссылок Kaspi Магазина (404 Error)**:
  - Выявлена и устранена причина: Kaspi отдает относительный путь вида `/p/...`, который при конкатенации с доменом давал `https://kaspi.kz/p/...`, ведущий на 404 (`/errorpage`). Публичные карточки товаров Kaspi открываются по адресу `https://kaspi.kz/shop/p/...` (HTTP 200).
  - Скрапер `scrapers/kaspi.py` обновлен для генерации ссылок с префиксом `/shop/p/`.
  - В `database.py` добавлена автоматическая миграция при старте `init_db()` и нормализация в `save_or_update_product`.
  - В локальной базе данных `prices.db` успешно исправлены 6 799 ссылок на товары Kaspi.
  - В `web/templates/index.html` добавлена защитная функция `cleanUrl()` во всех местах вывода ссылок.
  - Добавлен юнит-тест `test_kaspi_url_normalization_and_scraping`. 74/74 тестов проходят.

## [4.3.0] — 2026-09-18
- 🌊 **Система волнового обновления каталога «3-в-1» (Wave Scheduler)**:
  1. **Чекбоксы категорий**: 12 мастер-категорий с полным охватом всех 17 торговых сетей РК.
  2. **Волновое расписание**: Hot-категории (*Смартфоны*, *Ноутбуки*, *ПК Комплектующие*) каждые 3 часа; второстепенные сменяют друг друга по кругу волнами по 2 категории.
  3. **On-Demand точечный сбор**: мгновенный запуск парсинга нужной категории из Настроек или прямо со страницы поиска лучшей цены, когда в базе мало предложений (`<= 3`).
- Новые эндпоинты: `GET /api/admin/categories`, `POST /api/admin/categories`, `POST /api/scan/category`.
- 73/73 теста проходят.

## [4.2.0] — 2026-09-18
- Поиск фразами без AI для гостей (цена, скидка, назначение, отсечение аксессуаров).

## [4.1.0] — 2026-09-18

- Рядом с ключами добавлен выбор провайдера: авто (Gemini → OpenAI), только Gemini, только OpenAI. В ручном режиме резервный провайдер не вызывается.
- Для каждого провайдера доступны режимы модели «Авто» и «Указать вручную». Авто использует стандарт проекта: gemini-2.5-flash / gpt-4o-mini; ручной режим передаёт указанное имя в API. Это не автоматический подбор по цене или рейтингу.
- Настройки действуют для поиска, консультанта и нормализации. Изменение провайдера/модели отделяет кэш поисковых запросов. Настройки валидируются и сохраняются без изменения имеющихся ключей.
- Проверено: 63 теста Python и браузерная проверка. Внешние AI-запросы не выполнялись.

## [4.0.1] — 2026-09-18 (выпущено в составе 4.1.0)

- Сопоставление сохраняет память, поколение, связь и комплектацию; старые ключи пересчитываются однократно без изменения цен. Недостаточно описанные предложения могут не объединяться.
- AI-нормализация подключена к сохранению результатов сканирования; исправлены сигнатуры провайдеров и fallback. При сбое AI товары сохраняются. AI-ключ не заменяет проверку совместимости названий.
- Веб-консультант требует входа, принимает до 4000 символов и 8 сообщений истории, ограничен 10 запросами в минуту на пользователя. Telegram проверяет блокировку и ограничивает сообщения аналогично.
- Общий бюджет AI на процесс: до 60 вызовов в минуту и 3 одновременных обращений. При нескольких процессах лимиты независимы.
- Пустая выдача не снимает бюджет, город, категорию и условие скидки. API настроек не возвращает исходные ключи.
- Проверено: 56/56 тестов с временной БД и подставными ответами AI; реальная квота не использовалась.

### Исправления по локальному логу и скриншотам
- Исправлен вызов функции значка магазина в карточке консультанта; браузерная проверка отрисовки и гостевого доступа проходит без ошибок JavaScript.
- Фильтр аксессуаров учитывает ремешки, браслеты для часов и внешние аккумуляторы. Поиск Apple Watch не принимает чужой бренд из ошибочной категории.
- Экономия считается только по совпадающей модели в том же городе; общий разброс выдачи не выдаётся за скидку.
- Восстановлен live-поиск Kaspi с выбранным городом.
- Таймаут ответа AI увеличен с 3,5 до 30 секунд; в логе указывается тип исключения без ключей. Реальные AI-запросы не выполнялись.
- Sulpak повторяет таймаут один раз; повторная ошибка сохраняется как неполное сканирование. Контрольная страница ответила HTTP 200 за 0,3 секунды.
- Проверки: 60 тестов Python и отдельная браузерная проверка `test_frontend.cjs` (Playwright + Chrome).

## 🔄 1. ЧТО ДЕЛАЕТСЯ СЕЙЧАС (Текущий статус)
* **Текущая версия**: **v5.5.5** — все 6 этапов повторного аудита выполнены; открытые решения владельца — в `REAUDIT_STATUS.md`.
* **Прод**: v5.1.0 (выкачен 19.09.2026 ~00:52; CI впервые прогнал браузерные тесты и собрал образ с зафиксированными версиями). Каталог после пересборки 5.0.0 заполняется: ~27 тыс. товаров на момент выката. Бэкапы на NAS: `data/backups/prices-pre-v4-*.db`, `data/prices-backup-4.6.0/4.7.0/4.8.1/5.0.0.db`; образы отката `:4.6.0`…`:5.0.0`. На NAS: `PUBLIC_ORIGIN`, `TRUSTED_PROXIES=172.26.0.1/16`, ротация логов в compose.
* **Закрыто в 5.18.0**: базовый образ выровнен с pip-Playwright (1.63) — это и был обещанный «отдельный выкат», после него нужна проверка DNS и «Лемана ПРО».
* **После аудита (не сделано, по решению владельца)**: контейнер работает от root (переход на non-root требует смены прав тома `./data` на NAS); DNS (Playwright) вне общего лимитера; повторов при таймаутах нет; внешние ключи SQLite не включены; расписание по отдельной категории (сейчас свежесть по магазину + волны); удалить старые бэкапы в `data/backups/` после проверки 5.x.
* **Исправлено и добавлено в v4.5.0**:
  - Создана таблица `tracked_categories` в SQLite со счетчиком популярности запросов (`search_count`), датой последнего поиска и датой сканирования в волне (`last_scanned_at`).
  - В `search_engine.py` реализовано умное определение категории и мастер-группы (`determine_category_and_master`), заменена заглушка `Поиск: ...` в Shop.kz на реальные категории.
  - При живом поиске уникальные категории автоматически регистрируются в `tracked_categories`, повышая счетчик популярности при повторных поисках.
  - В фоновый планировщик волн `web/server.py` добавлен дополнительный этап: в каждой волне порция самых популярных и давно не обновлявшихся пользовательских категорий опрашивает магазины в фоне.
  - В модальное окно «Категории и волны» добавлен блок «Отслеживаемые категории из поиска» с бейджами популярности (🔥), временем последней волны (🌊), кнопками точечного обновления, вкл/выкл и удаления.
  - Добавлены API эндпоинты `/api/categories/tracked` (GET, POST, toggle, scan, delete).
  - Написаны unit-тесты: 82/82 тестов проходят успешно (100%).
* **Исправлено в v4.4.1**:
  - Иконка «x» (скрыть аномалию) сдвинута в правый верхний угол карточки (`absolute top-3 right-3`), добавлен `pr-8` для строки бейджей во избежание наложений.
  - В парсер `scrapers/shopkz.py` добавлен сбор описаний из тега `<description>` YML-фида.
  - В `web/server.py` добавлен `fetch_product_description_live`: динамическое извлечение описания и спецификаций со страниц магазинов (Белый Ветер, Kaspi и др.) и кэширование в БД.
  - В модальном окне товара добавлен анимированный спиннер при загрузке описания.
* **Исправлено в v4.4.0**: волновая модель фонового обновления каталога, live-поиск со сканированием магазинов и автообновлением устаревших товаров (> 12ч), модалка деталей товара с большим фото.
* **Деплой**: push в `main` → GitHub Actions → GHCR → Watchtower на Synology.
* **Локальные данные**: на момент проверки снимок содержит **20 928 товаров**.
* **Магазины**: 17 источников (Kaspi, DNS, Белый Ветер, Технодом, Sulpak, Мечта, Alser, Эврика, Moon, Forcecom, 4mobile, Flip.kz, Halyk Market, Tgrad, ANTS, ITMag, iSpace).

### 🛠 Выполнено последовательно (2026-09-18)
1. Надежность обхода и отложенные повторы ошибок.
2. Учет исчезнувших предложений и исключение устаревших цен.
3. Консервативное сравнение моделей и городов.
4. Постоянная очередь Telegram с повторной доставкой.
5. Панель состояния магазинов и начало расширения каталога — Flip.kz.
6. **Подключение 13-го магазина — Halyk Market (`halykmarket.kz`)**: прямой высокоскоростной JSON API каталога без headless-браузера (`curl_cffi` Chrome impersonation), привязка к Алматы (`locations=-2`), 8 ключевых категорий электроники, учет реальных скидок (`oldprice`), бейджи и фильтры в интерфейсе, 28/28 тестов.
7. **v3.4.1 — исправления 4mobile**: `old_price_on_site` всегда число (устранены 108 ошибок `int(None)` из журнала прода), один обход «Все товары» вместо семи групп (171 запись / 170 уникальных, complete). 30 тестов.
8. **v3.5.0 — Tgrad (`tgrad.kz`)**: 28 категорий, 503 товара за 117 с, полнота выдачи подтверждена. **Планета Электроники не подключена**: каталога нет (категории отдают 404), в выборке из 60 карточек ни одной цены, 59 «Нет в наличии».
9. **v3.6.0 — ANTS, ITMag, iSpace**: общий парсер schema.org для каталогов Bitrix/Aspro (ANTS, ITMag), двухшаговый обход iSpace (ссылки из сетки + JSON-LD карточки с артикулом Apple). Полный обход на чистой базе: ANTS 3 641, ITMag 7 001, iSpace 178 товаров за 6,8 мин, без ошибок.
10. **v3.6.1** — локально снова есть вход администратора (кнопка «Вход разработчика» включается сама вне Docker); адрес продового сайта убран из файлов репозитория, задается только переменной `APP_URL` на сервере.
11. **v3.7.0 — Интеллектуальный поиск лучших цен и редизайн фильтров**:
   - `search_engine.py`: кириллические синонимы брендов (`айфон` -> `iPhone`, `самсунг` -> `Samsung`, `сяоми` -> `Xiaomi` и т.д.), транслитерация раскладки клавиатуры (`шзрщту` -> `iphone`), русский стемминг/морфология (`видеокарты` / `видеокарта`), поиск сразу по `{title category}`, сохранение цифр моделей (`PS 5`, `iPhone 5`), умная защита запросов на аксессуары (`чехол iphone`), гибкий охват по всем городам Казахстана.
   - `web/templates/index.html`: панель фильтров вынесена в чистый отзывчивый тулбар; быстрый выбор города (по умолчанию «Все города» для поиска по всей РК); выпадающий список магазинов с логотипами 17 сетей; выбор категорий товаров; кнопки диапазонов цен (`<50k`, `50k-200k`, `200k-500k`, `500k+`); тумблеры скидок и аксессуаров; интерактивные чипсы магазинов над таблицей с фильтрацией в один клик; бейджи городов и процента скидки.
   - 36/36 тестов проходят.
12. **v3.8.0 — Этап 1 внедрения AI: Интеллектуальный AI-поиск**:
   - Создан `ai_service.py`: прямая асинхронная интеграция с Google Gemini REST API (`gemini-2.5-flash`, `gemini-1.5-flash`) и OpenAI API без тяжелых SDK (0% нагрузки на CPU NAS, отклик 200–400 мс).
   - Natural Language Query Parsing: понимает запросы естественным языком (*«ноутбук для учебы до 300к со скидкой»*), выделяет категории, бренды, бюджет и нормализует ключевые слова.
   - Эвристический детектор сложных запросов (простые запросы ищутся без расхода API-квоты), оперативный LRU-кэш (TTL 4ч), таймаут 3.5 с с прозрачным фоллбэком.
   - UI: кнопка переключения `AI Авто` / `AI Вкл` / `AI Выкл` в поле поиска, информационный баннер разбора запроса с бейджами извлеченных параметров, карточка настройки AI в панели администрирования.
   - 39/39 тестов проходят.
13. **v3.9.0 — Этап 2 внедрения AI: Интерактивный AI-консультант в Web UI и Telegram**:
   - RAG-пайплайн `ask_ai_consultant` в `ai_service.py`: нейросеть анализирует вопрос, запрашивает локальную базу данных цен по 17 сетям Казахстана и рекомендует конкретные товары со ссылками и ценами в ₸.
   - Интерактивный Telegram-бот (`telegram_bot.py`) на базе легковесного Long Polling (`aiohttp`): команды `/start`, `/help`, `/search <товар>`, `/status`, `/ai <вопрос>` или обычные сообщения, карточки с кнопками перехода в магазины, статус `typing`.
   - Вкладка `💬 AI-Консультант` в веб-интерфейсе: быстрые подсказки вопросов, адаптивный чат, карточки товаров, бейджи магазинов и выбор региона.
   - 42/42 теста проходят.
14. **v4.0.0 — Этап 3 внедрения AI: Каноническая нормализация моделей и межмагазинное сравнение цен**:
   - `model_matching.py`: `extract_canonical_key(title)` приводит названия из разных сетей к единому каноническому виду `<brand>:<model>:<capacity>` с фильтрацией магазинных артикулов, SIM-тегов и диагоналей. `same_model(a, b)` сравнивает канонические ключи консервативно, без гарантии полного покрытия.
   - `ai_service.py`: `normalize_product_titles_batch` выполняет пакетную нормализацию через Gemini / OpenAI для сложных позиций с сохранением в персистентный кэш `title_canonical_cache`.
   - `database.py`: колонка и индекс `canonical_key`, ускоренный `find_market_comparisons` с прямым поиском конкурентов по индексу.
   - `web/server.py` и `index.html`: эндпоинт `/api/models/compare`, кнопка «⚖️ Сравнить цены во всех сетях» на карточках арбитража и интерактивное модальное окно сравнения цен в 17 сетях.
   - 46/46 тестов проходят.

### ⏳ Следующие проверки и ограничения
* Следующие кандидаты среди новых источников: AplTech, StarlineComp (компьютерная техника), Samsung KZ, Lenovo KZ. У Flip подтвердить регион и расширить категории.
* У HTML-парсеров без надежного признака последней страницы полнота остается неподтвержденной; такие товары выводятся из выдачи по сроку свежести.
* Строгое сопоставление намеренно может пропускать одинаковые модели с разными обозначениями.
* Полноценное сканирование других городов еще не реализовано.

### 🔧 Заметки по CI и деплою
* CI: тег `latest` публикуется только из ветки `main` (`flavor: latest=false` + условие на `refs/heads/main`). Ранее `docker/metadata-action` автоматически добавлял `latest` к каждой сборке semver-тега, из-за чего ручная пересборка тегов откатила прод на v2.8.0.
* CI: экшены обновлены до версий на Node.js 24 (checkout v7, setup-python v7, login v4, metadata v6, setup-buildx v4, build-push v7) — убраны предупреждения об устаревшем Node.js 20.
* CI: перед тестами устанавливаются зависимости из `requirements.txt` — первая сборка v3.0.0 упала на тестах (`auth.py` импортирует `aiohttp`); прод при этом оставался на v2.9.2.
* Нюанс GitHub: при пуше более 3 тегов за раз сборки по тегам не запускаются — пушить теги по одному/по три или запускать сборку тега вручную.

### 🏷 Правила версионирования
* [SemVer](https://semver.org/lang/ru/): **PATCH** — исправления, **MINOR** — новые функции, **MAJOR** — несовместимые изменения (схема БД без миграции, API).
* Каждый релиз: `version.py` → `CHANGELOG.md` → этот журнал → коммит `type(scope): описание (vX.Y.Z)` → git-тег `vX.Y.Z`.
* Тег `vX.Y.Z` при пуше собирает Docker-образ с тегом версии (`ghcr.io/molthun/kz-price-hunter:X.Y.Z`) — по нему можно откатить прод. Изменения только документации версию не повышают.

### 📊 Исторический аудит до v3.1.0 (2026-09-17; не текущий статус)
Замер по всем 11 магазинам (одна полная выгрузка локально): **20 550 товаров, ~7,5 мин** суммарно.

| Магазин | Товаров за цикл | Время | Проблема |
|---|---|---|---|
| Белый Ветер | 15 623 | 37 с | ок (официальный YML, 14k товаров за 1,7 с) |
| Мечта | 947 | 20 с | пагинация работает, но лимит 4 стр.: в категории 260 товаров вместо 72 |
| Sulpak | 681 | 25 с | лимит 3 стр. (реально 263 в категории), нет остановки по дублям |
| Moon.kz | 924 (718 уник.) | 12 с | пагинация не работает — повторяется 1-я страница |
| Эврика | 600 | 34 с | пагинация не работает (сайт понимает `?page=`) |
| Forcecom | 780 (725 уник.) | 27 с | лимит страниц |
| Технодом | 487 | **117 с** | playwright, самый медленный |
| DNS | 192 | 54 с | playwright + Cloudflare: 6 из 13 категорий дают 0 товаров |
| Kaspi | 144 (72 уник.) | **95 с** | playwright, 2 категории пустые |
| Alser | 101 | 10 с | каталог рендерится JS — со страницы видно ~10 товаров вместо сотен |
| 4mobile | 69 | 1 с | 1 категория пустая |

**Прод сильно отстает от локального запуска**: 16 712 товаров и только 3 магазина (Белый Ветер, Forcecom, Мечта — ровно первые три в порядке обхода). Сканирование обрывается, вероятно из-за перезапуска контейнера при деплое; при этом индикатор свежести смотрит на `MAX(updated_at)` по всей базе, поэтому частично обновленная база считается свежей и новый цикл не запускается 3 часа.

### 📋 План работ по базе (v3.1.x — v3.3.x)
1. ✅ **Надежность цикла** (v3.1.0 / локально v3.3.0): отметки обхода, явные результаты и отложенные повторы; отдельно различается неподтвержденная полнота.
2. ✅ **Глубокая пагинация** (v3.1.0): до 50 страниц со стопом по отсутствию новых товаров.
3. ✅ **Починены парсеры** (v3.1.0): Moon, Эврика, Forcecom, 4mobile, Мечта. Alser остается на HTML: его каталог в Астане действительно маленький (в «Ноутбуках» 7 моделей), адрес каталожного API отдается только динамическими чанками Nuxt.
4. ✅ **Скорость** (v3.1.0): магазины обходятся параллельно (4 одновременно), Технодом переведен с playwright на HTTP. На playwright остался только DNS (Cloudflare); Kaspi переведен на API в v3.2.0.
5. ✅ **Kaspi через JSON-API** (v3.2.0): 72 → 6 693 товара, 19 категорий вместо 8.
6. ✅ **Правильность данных** (локально v3.3.0): учет исчезновения по полностью обойденным источникам и срок свежести. Проверка каждой ссылки отдельным запросом пока не реализована.
7. 🟡 **Новые магазины**: Flip.kz подключен локально для электроники; остальные остаются в плане, начиная с крупных (решение владельца — крупные вперед): Halyk Market, Flip.kz, Tgrad, Планета Электроники. Затем при необходимости: ANTS, ITMag, AplTech, StarlineComp, iSpace, Samsung KZ, Lenovo KZ. Недоступны из-за антибота/DNS: jmart.kz, ozon.kz, wildberries.kz. Отдельно есть агрегатор alfa.kz — чужая выдача, а не первоисточник.
8. ✅ **Панель админа: состояние обхода по магазинам** — API и интерфейс готовы локально в v3.3.0.
9. 🔜 **Ускорение глубоких магазинов**: параллельные страницы внутри магазина (Kaspi 12 товаров на запрос, Forcecom ~2,4 с на страницу).
10. 🔜 **Массовые источники у остальных**: у 17 проверенных магазинов YML-фидов нет; искать внутренние API там, где каталог большой (Halyk Market, Flip.kz).

### ⚠️ Известные проблемы (аудит кода 2026-09-17)
* **Лимиты запросов хранятся в памяти процесса** — сбрасываются при перезапуске контейнера (для одного экземпляра достаточно).
* **История git раздута** старыми версиями `prices.db` (18 МБ за коммит) — файл убран из отслеживания в v2.6.2, но остался в истории.
* **Состояние продакшна требует отдельной проверки**; локальная v3.3.0 еще не выпускалась.
* **DNS остается на playwright**: Cloudflare отдает заглушку на обычные запросы; 173 товара, 6 из 13 категорий пустые.
* **Alser отдает мало товаров не из-за парсера**: каталог в Астане действительно маленький (в «Ноутбуках» 7 моделей).

---

## ✅ 2. ЧТО СДЕЛАНО (История реализации)

### [3.3.0] — 2026-09-18
- Результаты обхода: полный, ограниченный, частичный, неудачный. Ошибки HTTP/структуры больше не выдаются за успешный пустой каталог; повтор через 5 минут с увеличением паузы до часа. Лимит страниц и неподтвержденный конец HTML-выдачи не считаются полным обходом.
- Исчезновение предложений учитывается по источнику/категории только после полного непустого обхода. Неполные обходы сохраняют найденные товары, но не скрывают отсутствующие. Существующие предложения без привязки к источнику выводятся из выдачи по сроку свежести.
- Поиск, каталог, лента и сравнение исключают неактивные и устаревшие цены: срок — максимум из 24 часов и двух интервалов сканирования. Лента также скрывает алерт, если текущая цена изменилась.
- Сопоставление моделей стало консервативным: одинаковые значимые токены, модификации и память; нормализация GB/ГБ и TB/ТБ; сравнение только одного подтвержденного города. Возможны пропуски одинаковых товаров с разными обозначениями; неоднозначные совпадения не используются.
- Межмагазинная проверка больше не ограничена первыми 100 товарами категории; запросы вынесены из основного цикла веб-сервера.
- Алерт и персональные задания Telegram сохраняются одной транзакцией. Очередь переживает перезапуск, повторяет неудачные отправки (до 8 попыток, до 24 часов), отменяет задания при блокировке, отключении уведомлений или изменении цены. Дедупликация алертов ограничена 24 часами. При сбое после приема сообщения Telegram, но до записи успеха возможен повтор сообщения.
- Панель администратора показывает результаты по магазинам, время попытки, количество товаров, ошибки, время повтора и счетчики очереди. Есть запуск отдельного магазина; API проверяет список магазинов.
- CLI использует общий интервал и очередь; отдельная YML-кнопка теперь запускает общий защищенный обход с детекцией.
- Добавлен Flip.kz: HTML-каталог электроники, пагинация, цена отдельно от зачеркнутой и проверка наличия. Город не подтвержден: предложения доступны в «Все города», исключены из регионального арбитража. Источник: https://www.flip.kz/catalog?subsection=5319. Проверены первые две страницы — 120 уникальных товаров; полный каталог не замерялся.
- Сохранены существовавшие до этой работы правки пакетной записи и кэширования ленты; соединения SQLite теперь закрываются после транзакций.
- Проверки: 27 тестов на временной базе; двукратная миграция копии рабочей базы — 20 928 товаров сохранены, integrity_check=ok; таблица магазинов проверена в браузере на изолированном экземпляре. Реальная отправка Telegram и полный производственный обход не выполнялись.

### [3.2.0] — 2026-09-18
#### Изменено
- 🔴 **Kaspi Магазин переведен с playwright на JSON-API сайта** (`/yml/product-view/pl/results`): **72 → 6 693 товара** за 371 с без браузера. Категорий стало 19 вместо 8 (добавлены процессоры, материнские платы, телевизоры, холодильники, стиральные машины, пылесосы и роботы-пылесосы, кофемашины, кондиционеры, принтеры, проекторы), коды категорий приведены к тем, что использует сам Kaspi (прежние `laptops` и `video cards` отдавали 404).

### [3.1.0] — 2026-09-17
#### Добавлено
- 📚 **Глубокий обход категорий**: новый базовый класс `PagedScraper` листает категорию до конца выдачи (до 50 страниц) и останавливается, когда страница пустая или повторяет уже собранные товары. Жесткие лимиты 1–4 страницы из настроек убраны.
- 🔀 **Параллельное сканирование магазинов** (по 4 одновременно) — цикл больше не ограничен суммой времени всех магазинов.
- 🗂 **Отметки обхода по каждому магазину** (таблица `shop_scans`): время последнего успеха, число товаров, длительность, ошибка. Фоновый монитор догоняет только отставшие магазины, поэтому прерванный цикл (перезапуск контейнера при деплое) продолжается, а не откладывается на 3 часа.
- 🛠 **Эндпоинт `/api/admin/shops`** со сводкой обхода и `POST /api/scan/start` с выбором магазинов.

#### Изменено
- ⚡️ **Технодом переведен с playwright на прямые HTTP-запросы**: каталог берется из данных Next.js в HTML (было 487 товаров за 117 с, стало 1823 за 200 с без браузера).
- 🔷 **Эврика переведена на JSON-API `back.evrika.com`** — HTML отдавал только первую страницу категории.
- 🟦 **Белый Ветер**: только официальная YML-выгрузка (14 000 товаров за 4 с), обход HTML-категорий убран как избыточный.
- 🖥 **Консольный режим (`main.py`)** использует общий реестр магазинов из веб-сканера — расхождение CLI и панели устранено.

#### Исправлено
- 🚀 **Moon.kz**: пагинация через `PAGEN_1` (раньше повторялась первая страница) — 110 товаров в категории вместо 32.
- ⚡️ **Forcecom**: названия товаров в части категорий не читались, из-за чего категории давали ноль (Ноутбуки: 0 → 330).
- 📱 **4mobile и Alser**: падение обхода после снятия лимита страниц.
- 🟣 **Мечта**: ответ HTTP 204 (конец выдачи) больше не пишется в лог как ошибка.

#### Итог по базе
Полный локальный цикл: **20 550 → 28 767 товаров**. Рост по магазинам: Forcecom 780 → 4 779, Sulpak 681 → 3 042, Мечта 947 → 2 807, Технодом 487 → 1 823, Moon.kz 718 → 1 684.

### [3.0.0] — 2026-09-17
#### ⚠️ Несовместимые изменения
- Вход, роли и личные настройки: общий `settings.json` больше не хранит пороги, минус-слова и Telegram-чат. Эти настройки теперь у каждого пользователя в базе.
- Уведомления в Telegram приходят только пользователям, которые вошли на сайте и включили уведомления в «Настройках». Старая рассылка в один `telegram_chat_id` отключена.
- Токен бота задается переменной окружения `TELEGRAM_BOT_TOKEN` (старое поле `telegram_bot_token` в `settings.json` пока читается для совместимости). Администраторы — `ADMIN_TELEGRAM_IDS`.
- API: удалены `GET/POST /api/config` и `POST /api/test-telegram`; сканирование, YML-выгрузка и логи доступны только администратору.

#### Добавлено
- 👤 **Вход через Telegram** (Telegram Login Widget) с проверкой подписи, сессиями в HttpOnly-cookie на 30 дней и выходом из аккаунта. Регистрация открыта для всех.
- ⚙️ **Личные настройки у каждого пользователя**: пороги аномалий, минус-слова, исключение б/у, настройки поиска, магазины в ленте, Telegram-уведомления (включение, уровень, тестовое сообщение в личный чат).
- 🛡 **Раздел «Администрирование»**: пороги записи кандидатов, интервал сканирования и сканируемые магазины, статус бота, список пользователей с блокировкой.
- 🎯 **Кандидаты и персональная лента**: сканер сохраняет аномалии по мягким общим порогам; лента, счетчики и уведомления фильтруются по личным порогам. При первом входе администратор получает пороги из прежнего `settings.json`.
- 🚦 **Защита публичного сервиса**: проверка Origin для изменяющих запросов (CSRF), прямой опрос магазинов только после входа и не чаще 10 раз за 10 минут, ограничения частоты поиска и попыток входа, экранирование названий товаров в уведомлениях.
- 🧑‍💻 **Вход разработчика** для локальной разработки (`ALLOW_DEV_LOGIN=1`, только без reverse proxy и из локальной сети).

#### Исправлено
- Шапка на телефоне больше не растягивает страницу по ширине: элементы переносятся, описание скрывается, шапка закреплена только на широких экранах.

### [2.9.2] — 2026-09-17
#### Исправлено
- 🏪 **Выпадающий список магазинов перекрывался** карточкой результатов поиска: карточки с `backdrop-filter` создают собственный контекст наложения. Меню теперь отображается поверх страницы (`position: fixed`), следует за кнопкой при прокрутке и открывается вверх, если снизу не хватает места.
- 🔌 **«Прямой опрос магазинов (Live)» всегда выключен по умолчанию** — включается только вручную на время поиска. Настройка «Авто-опрос Kaspi и внешних сетей» удалена из «Настроек поиска по умолчанию».

### [2.9.1] — 2026-09-17
#### Удалено
- 🧹 **Устаревшие файлы**: `scraper.py` (старый DNS-скрапер, не запускался — импортировал несуществующий `BASE_URL`), `simulate_glitch.py` (демо-скрипт писал тестовый товар в рабочую базу; сценарий покрыт тестами), `mechta_screen.png`.
- Неработающая логика копирования seed-базы в `init_db`: в Docker-образ `*.db` не попадает (`.dockerignore`), поэтому код никогда не срабатывал.

#### Изменено
- 📖 **README переписан**: актуальные возможности, схема деплоя (GitHub Actions → GHCR → Watchtower → Synology), локальный запуск, переменные окружения, настройки, структура проекта, логотипы магазинов.

### [2.9.0] — 2026-09-17
#### Добавлено
- 🏪 **Логотипы магазинов в выпадающих списках**: фильтр «Магазин» во вкладках «Поиск лучшей цены» и «База товаров» заменен на собственный выпадающий список с логотипами (нативный `<select>` не умеет показывать картинки). Поддерживаются клик, клавиатура (↑/↓, Enter, Esc) и закрытие по клику вне списка.

#### Исправлено
- 📍 **Понятные сообщения геолокации**: вместо «Геолокация недоступна» указывается причина — страница открыта не по HTTPS (браузеры не запрашивают разрешение на `http://<ip>:8080`), доступ запрещен, службы геолокации выключены или истекло время ожидания.
- 🌐 **Определение города по IP**: сервис `ipapi.co` отвечал 429 (исчерпан бесплатный лимит); теперь по очереди используются `ipwho.is`, `geojs.io` и `ipapi.co`.
- Уведомления (тосты) больше не исчезают раньше времени, если предыдущее уведомление еще не скрылось; длинные сообщения переносятся по ширине.

### [2.8.1] — 2026-09-17
#### Изменено
- 🗂 **Перегруппировка настроек**: карточка «Telegram и периодичность сканирования» переименована в «Telegram-уведомления» и содержит только настройки Telegram. Интервал автообновления базы перенесен в карточку «Сканирование магазинов» (бывшая «Отслеживаемые магазины») вместе со списком магазинов.

### [2.8.0] — 2026-09-17
#### Добавлено
- ⏱ **Гибкий интервал автообновления базы**: вместо фиксированного списка (15 мин – 3 ч) — число и единица измерения (**минуты / часы / дни**), от 5 минут до 30 дней. Значение хранится в `scan_interval_minutes`, совместимо с прежними настройками.

#### Исправлено
- Индикатор свежести базы в шапке использовал жестко заданный порог 1 час; теперь показывает возраст базы и время до автообновления по порогу из настроек (например, «обновлена 3 мин назад • авто через 1 ч 26 мин»).
- Лог фонового монитора больше не пишет «порог 3 часа» независимо от настроек.

### [2.7.0] — 2026-09-17
#### Добавлено
- ⚙️ **Настройка «Мин. разница арбитража (%)»** (`arbitrage_min_drop_pct`) — порог был в коде, но отсутствовал в интерфейсе.
- 🔍 **Настройки поиска по умолчанию теперь применяются**: сортировка, «Исключить аксессуары» и Live-опрос подставляются во вкладку поиска при открытии панели и после сохранения (раньше только сохранялись).
- 🚫 **Минус-слова из настроек работают в поиске** при включенном «Исключить аксессуары».
- 🛡 **Проверка настроек на сервере**: неизвестные ключи отбрасываются, отрицательные числа и неверные типы отклоняются с понятной ошибкой.

#### Исправлено
- Нулевые значения порогов (например, мин. цена 0 ₸) больше не заменяются значениями по умолчанию.
- Ошибка сохранения настроек показывается в интерфейсе (раньше кнопка молча возвращалась в исходное состояние).
- Галочка «Авто-опрос Kaspi» больше не включается сама при отсутствии значения.
- Интервал автообновления вне списка (например, из `settings.json`) не теряется при сохранении.
- «Мин. цена товара» теперь действует и на межмагазинный арбитраж; подсказки порогов и уровня Telegram-алертов приведены в соответствие с реальной логикой (арбитраж сравнивается с минимальной, а не средней ценой).
- Удалены дублирующиеся ключи `detect_market_arbitrage` / `arbitrage_min_diff_kzt` в `DEFAULT_SETTINGS` с разными значениями.

### [2.6.2] — 2026-09-17
- 🐞 **Новые товары не сохранялись при обычном сканировании**: в `save_or_update_product` не была объявлена переменная `url` (`NameError`), из-за чего категории до 200 товаров пропускались целиком.
- 🚨 **Детекция в больших категориях (>200 товаров)**: история цен теперь читается из базы до пакетной перезаписи (`get_price_history_batch`), поэтому «пропущенный ноль» и обвалы цен снова обнаруживаются. Алерты из больших категорий теперь также отправляются в Telegram.
- 📨 **Telegram**: токен и Chat ID читаются при каждой отправке — изменения из веб-панели применяются без перезапуска контейнера.
- 🔒 **Параллельные сканирования**: исключен одновременный запуск двух сканирований.
- 🧪 **Тесты** работают на временной базе и фиксированных порогах, запускаются в CI перед сборкой Docker-образа.
- 📦 `prices.db` и `settings.json` удалены из git (рабочие данные хранятся в томе `DATA_DIR`).

### [2.6.1] — 2026-09-17
- 🚨 **Устранение ложных срабатываний ценовых аномалий**:
  - Удалена эвристика слепого умножения цены на 10 (`curr_price * 10`) для новых товаров. Теперь пропущенный ноль определяется **строго по реальной зафиксированной истории цен магазина или зачеркнутой цене на сайте**.
  - Фильтр уцененных товаров и витринных образцов расширен на проверку категорий, хлебных крошек и URL (отсекаются товары вроде `Процессоры (уцененный товар)` и серийники `(SN:...)`).
  - База данных очищена от 7 ложных алертов.

### [2.6.0] — 2026-09-17
- 📑 **Разделение вкладок «Аномалии цен» и «Супер-скидки»**:
  - Единая смешанная вкладка алертов разделена на 2 верхнеуровневые вкладки:
    - **🚨 Аномалии цен** (`tabAnomalies`): фильтрация чистых сбоев (`ZERO_GLITCH`, пропущенный ноль, 90% падение) с индикатором `[X сбоев]`.
    - **🔥 Супер-скидки** (`tabDiscounts`): глубокие распродажи сетей и арбитраж с быстрыми фильтрами (`Все`, `💥 Распродажи`, `⚖️ Арбитраж`).
  - В шапке KPI метрик добавлено отображение точного количества: `X аномалий • Y скидок`.
  - В `/api/alerts` внедрен query-параметр `type`, а в `/api/stats` — метрики `total_anomalies` и `total_discounts`.

### [2.5.6] — 2026-09-17
- 🎨 **Официальные логотипы магазинов во вкладке «Настройки & Telegram»**:
  - Заменены эмодзи на официальные иконки/логотипы в чекбоксах выбора магазинов для мониторинга.
  - Исправлен заголовок секции: `Отслеживаемые магазины (11 сетей Казахстана)` (вместо 10 сетей Астаны).
  - Сетка чекбоксов адаптирована под компактный адаптивный грид с поддержкой темной/светлой темы и fallback-эмодзи.

### [2.5.5] — 2026-09-17
- 🎨 **Официальные логотипы и подписи магазинов**:
  - В шапку в виджет **«Активные магазины»** добавлены интерактивные плитки с реальными официальными логотипами брендов и всплывающими подсказками (Kaspi, DNS, Мечта, Белый Ветер, Технодом, Sulpak, Alser, Эврика, Moon.kz, Forcecom, 4mobile).
  - Функция `getShopBadge()` переведена на отображение официальных мини-логотипов сетей рядом с названием магазина во всех карточках алертов, поисковой выдаче и каталоге.
  - Добавлен надежный механизм `onerror` для автоматического фолбэка на эмодзи в случае блокировок или отсутствия соединения с CDN.

### [2.5.4] — 2026-09-17
- 🎯 **Отображение магазина-конкурента в карточках арбитража (`MARKET_ARBITRAGE`)**:
  - В таблицу `alerts` добавлена колонка `competitor_shop` (с авто-миграцией в `init_db()`).
  - Выполнен бэкфилл всех 141 существующих арбитражных алертов в базе данных: для каждого товара найден точный магазин сравнения (Kaspi, Технодом, DNS, Alser, Мечта, Sulpak, Эврика и др.).
  - В карточках интерфейса (`index.html`) теперь отображается:
    - Верхний бейдж: `🎯 Арбитраж vs [Магазин]` (например: `Арбитраж vs Kaspi Магазин`, `Арбитраж vs Технодом`).
    - Специальная плашка сравнения: `⚖️ Дешевле, чем в [Магазин] -[X]%`.
    - Подпись к перечеркнутой цене: `В [Магазин]: [Цена] ₸`.
  - В `detector.py`, `database.py`, `web/server.py` и `main.py` поле `competitor_shop` сохраняется для всех новых сканирований.
- 🎯 **Отображение магазина-конкурента в карточках арбитража (`MARKET_ARBITRAGE`)**:
  - В таблицу `alerts` добавлена колонка `competitor_shop` (с авто-миграцией в `init_db()`).
  - Выполнен бэкфилл всех 141 существующих арбитражных алертов в базе данных: для каждого товара найден точный магазин сравнения (Kaspi, Технодом, DNS, Alser, Мечта, Sulpak, Эврика и др.).
  - В карточках интерфейса (`index.html`) теперь отображается:
    - Верхний бейдж: `🎯 Арбитраж vs [Магазин]` (например: `Арбитраж vs Kaspi Магазин`, `Арбитраж vs Технодом`).
    - Специальная плашка сравнения: `⚖️ Дешевле, чем в [Магазин] -[X]%`.
    - Подпись к перечеркнутой цене: `В [Магазин]: [Цена] ₸`.
  - В `detector.py`, `database.py`, `web/server.py` и `main.py` поле `competitor_shop` сохраняется для всех новых сканирований.

### [2.5.3] — 2026-09-17
- 🖼 **Исправление изображений Белого Ветра (`shop.kz`)**:
  - **Причина**: В каталоге Белого Ветра ссылки на фото передаются в виде protocol-relative адресов вида `//static.shop.kz/upload/iblock/...`. Проверка `src.startswith("/")` ошибочно конкатенировала их с базовым URL, приводя к битым ссылкам `https://shop.kz//static.shop.kz/...` (404 Not Found), из-за чего браузер отображал квадрат со знаком вопроса `[ ? ]`.
  - **Решение в скрапере**: В `scrapers/shopkz.py` (а также превентивно в `forcecom.py` и `moon.py`) добавлена корректная обработка `src.startswith("//")` с подстановкой `https:{src}`.
  - **Миграция 1 630 товаров в БД**: Все ссылки Белого Ветра в `prices.db` обновлены на чистые `https://static.shop.kz/...`.
  - **Авто-миграция в Docker**: В `init_db()` добавлена автоматическая фоновая самокоррекция ссылок при запуске контейнера на проде.
  - **Клиентская нормализация и Fallback**: В `web/templates/index.html` добавлена авто-подмена старых ссылок на лету и обработчик `onerror` с рендером аккуратной SVG-заглушки вместо системного знака вопроса.

### [2.5.2] — 2026-09-17
- 🎯 **Устранение коллизии артикулов Технодома (`technodom.py`)**:
  - **Причина**: На страницах Технодома ссылки в рекомендательных блоках содержали параметры вида `?recommended_by=dynamic&recommended_code=be191488eb8380d88c40f11d3564e9ff`. Регулярное выражение `r"-(\d+)$"` падало на query string, а фолбэк `rel_link[-15:]` брал хвост хэша `c40f11d3564e9ff`, общий для множества разных товаров. Из-за этого товар за 919 990 ₸ перезаписывался планшетом за 169 890 ₸, создавая фантомную скидку -81.3% и битую ссылку.
  - **Решение**: Реализована полная канонизация URL (отсечение query параметров и хэшей) перед извлечением ID и сохранением в БД.
  - **Ускорение парсинга в 10 раз**: Извлечение всех карточек страницы переведено на внутрибраузерный JavaScript (`page.evaluate()`) — исключены рассинхронизации DOM и сотни асинхронных RPC-вызовов Playwright.
- 🛡 **Защита межмагазинного арбитража (`MARKET_ARBITRAGE`)**:
  - В `database.py` добавлены ценовые коридоры (`0.35 * current_price <= comp_price <= 2.5 * current_price`) и алгоритмическая проверка схожести названий моделей (`difflib.SequenceMatcher >= 0.38`). Исключены ложные сравнения кабелей и БП с готовыми серверами/ПК.
- 🧹 **Очистка базы данных**:
  - Удалены 6 фантомных записей `td_c40f11d3564e9ff` и 39 некорректных алертов с аномальным расхождением > 85%.
- 🔒 **Защита других скраперов**:
  - В `forcecom.py` и `sulpak.py` устранены небезопасные срезы `[-15:]` в пользу очищенного пути и хэширования.

### [2.5.1] — 2026-09-17
- 🐛 **Багфикс отображения аномалий**: Исправлена неинициализированная переменная `newPrice` в функции `loadAlerts()` интерфейса. Теперь алерты мгновенно загружаются и отрисовываются.
- 📦 **Авто-синхронизация базы в Docker**: В `init_db()` добавлена автоматическая проверка объема БД в томе `./data/prices.db`. Если том содержит старую базу (< 5 000 товаров), система при старте автоматически накатывает полную базу на 20k+ товаров из образа.
- ⚡️ **Оптимизация пакетного сканирования**: Парсинг каталога Белого Ветра (14k позиций) переведен на батч-вставку в единой транзакции WAL (0.4 сек), устранены зависания фонового воркера на Synology.
- 🏷 **Синхронизация версии**: Версия в `version.py`, API и Web UI синхронизирована на `v2.5.0` / `v2.5.1`.

### [2.5.0] — 2026-09-17
- 🌐 **Публикация на GitHub & CI/CD**:
  - Репозиторий опубликован: [https://github.com/molthun/kz-price-hunter](https://github.com/molthun/kz-price-hunter).
  - Настроен GitHub Actions workflow `.github/workflows/docker-publish.yml` для автоматической сборки образов в `ghcr.io/molthun/kz-price-hunter:latest`.
  - Интегрирован контейнер **Watchtower** для бесшовного обновления на Synology каждые 5 минут.
  - Настроен продовый домен с поддержкой WebSocket/SSE для логов.
- 📜 **Вкладка логов в реальном времени («Логи (Live)»)**:
  - Создан `log_manager.py` с перехватом `sys.stdout`/`sys.stderr` через кольцевой буфер на 2 000 записей.
  - Терминальное окно в Web UI с фильтрами по уровням (`SCAN`, `OK`, `WARN`, `ERROR`), поиском по магазинам, паузой и экспортом в `.txt`.
- 🎯 **Межмагазинный арбитраж цен (`MARKET_ARBITRAGE`)**:
  - Алгоритм сопоставления цен на идентичные товары между 11 сетями Казахстана через SQLite FTS5.
  - Фиксация глубоких скидок при разнице цен ≥ 25% и выгоде ≥ 25 000 ₸.
- 📦 **Официальная YML выгрузка Белого Ветра (`shop.kz`)**:
  - Прямой потоковый парсер `yandex.php` через `iterparse`: 14 000 товаров скачиваются и заносятся в базу за ~2 секунды.
- 📱 **11-й магазин: 4mobile (`4mobile.pages.dev`)**:
  - Интеграция API магазина техники Apple, Dyson, DJI, WiWU, PS5.
- ⏳ **Увеличение времени жизни базы (TTL)**:
  - Интервал устаревания базы увеличен с 1 часа до 3 часов (180 минут).
- 🧠 **Сохранение контекста**:
  - Создан исчерпывающий файл `PROJECT_CONTEXT.md` в корне репозитория для передачи проекта любому разработчику или ИИ-агенту.

### [2.2.0] — 2026-09-17
- 🤖 Автономный фоновый мониторинг свежести базы данных без принудительной кнопки.
- 🔄 Интеллектуальный виджет с прогресс-баром сканирования в шапке.

### [2.1.0] — 2026-09-17
- 📍 Мульти-город (Астана, Алматы, Шымкент, Караганда и др.) и авто-геолокация.
- 👥 Многопользовательская изоляция сессий через `localStorage`.
- 🛡 Архитектура Cache-First и полнотекстовый поиск FTS5 (скорость 1–3 мс).

### [2.0.0] — 2026-09-17
- 🔴 Подключение Kaspi Магазина и расширение до 10 торговых сетей.
- 🔍 Движок кросс-поиска лучшей цены с Hero-карточкой лидера рынка.

### [1.5.0] — [1.0.0] — 2026-09-15 — 2026-09-16
- Первоначальный Web GUI Dashboard на TailwindCSS.
- Детектор ошибок цен «Пропущенный ноль» (падение цен в ~10 раз).
- База данных SQLite и оповещения в Telegram.

---

## 📋 3. ЧТО БУДЕМ ДЕЛАТЬ (Дорожная карта / Бэклог)

### 🚩 Приоритет 0 (Безопасность и техдолг):
- ✅ `main.py` синхронизирован с общим сканером; унифицирован интервал и подключена очередь Telegram.
- ✅ Каноническая нормализация моделей и устранение ложных сравнений в арбитраже реализованы в v4.0.0.
- По желанию: очистка истории git от старых снимков `prices.db` (требует force-push).

### 🥇 Приоритет 1 (Ближайшие задачи):
1. **Графики истории изменения цен (Price History Charts)**:
   - Добавить в карточку товара всплывающий график (Chart.js) динамики цены за последнюю неделю / месяц.
2. **Экспорт отчетов в Excel / CSV**:
   - Кнопка выгрузки найденных аномалий и результатов поиска цен в `.csv` или `.xlsx`.
3. **Фильтры по брендам в каталоге**:
   - Быстрые чипы брендов (Apple, Samsung, Xiaomi, ASUS, Lenovo, LG, Sony, Dyson) для моментальной фильтрации.

### 🥈 Приоритет 2 (Развитие функционала):
4. **Подключение новых магазинов Казахстана**:
   - 17 сетей уже подключены. Следующие кандидаты: AplTech, StarlineComp (компьютерные комплектующие), фирменные магазины Samsung KZ, Lenovo KZ.
5. **Web Push уведомления**:
   - Поддержка браузерных push-уведомлений на компьютере и мобильных устройствах прямо с сайта без обязательной настройки Telegram.
6. **Автоматический бэкап базы данных**:
   - Ежедневное создание снимка `prices.db` в архив `./data/backups/` с ротацией за последние 7 дней.

### 🥉 Приоритет 3 (Инфраструктура и мониторинг):
7. **Healthcheck и метрики Prometheus / Grafana**:
   - Эндпоинт `/health` и статистика аптайма сканеров по каждому магазину.
8. **Полноценное сканирование цен по другим городам Казахстана**:
   - Параллельные обходы каталогов со сменой cookie/геолокации для Алматы, Шымкента, Караганды.
