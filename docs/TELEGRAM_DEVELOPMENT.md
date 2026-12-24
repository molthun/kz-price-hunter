# ✈️ Разработка универсального сборщика цен из Telegram (v7.0.7)

**Статус:** Реализовано (TG-01–TG-20)  
**Пилотный магазин:** `4mobile` (`seller_fourmobile`), канал [`https://t.me/s/formobilekz`](https://t.me/s/formobilekz) (г. Караганда, `full_summary_enabled=1`); прямой канал `chan_fourmobile_direct` — г. Астана.

## 8. Исправления по приёмке v7.0.6 (TG-19–TG-20)
- **TG-19 (P0):** `OfferRepository._history_has_product_id()` обеспечивает совместимость `save_or_update()` и `rebind_offer_product()` как с базовой схемой (`offer_price_history` без `product_id`, `tests/sellers/test_seller_page.py`), так и с мигрированной схемой. Воспроизводимая коррекция `427 429` исторических записей оформлена идемпотентным методом `OfferRepository.sync_history_product_ids()` (на уже синхронизированной БД возвращает `0`, не изменяя строки).
- **TG-20 (P1):** в `search_first.html` изолированы состояние и рассрочка/бонусы каждого продавца, дедуплицированы и русифицированы характеристики (`color`/`storage`), исправлен контраст `.detail-condition-notice` в светлой и тёмной темах, для Telegram-источников выводится фактический домен `t.me/<handle>`, убрано дублирование сообщения об отсутствии фото.

## 7. Доработки по приёмке v7.0.5 (TG-15–TG-18)
- **TG-15 (P0):** `model_tier()` в `domain/product_options.py` выделяет `16e` (`{"e"}`), разделяя `iPhone 16` и `iPhone 16e` на всех уровнях каталога (включая `Breezy.kz`, семейства и таблицы сравнения).
- **TG-16 (P0):** `OfferRepository.save_or_update()` и `rebind_offer_product()` синхронизируют `offer_price_history.product_id` при перепривязке `offer.id`, исключая чужие цены из исторического минимума.
- **TG-17 (P1):** `SocialOfferPipeline._product_for()` использует существующий `CatalogClassifier` для заполнения `brand`, `model`, `category` у всех новых и исправленных карточек.
- **TG-18 (P1):** компактный `.detail-img-box.is-empty` для мобильного первого экрана, разделение «предложение магазина» vs «частное объявление», бейдж `✈️ Telegram`, нормализация `16e`/`GB`/цветов и контраст в светлой/тёмной темах.

## 6. Исправления по эксплуатационной приёмке v7.0.4 (TG-13–TG-14)
- **TG-13 (P0):** в `model_matching._family_key()` поддержаны суффиксы `16e` / `Air`; в `SocialOfferPipeline._is_compatible_canonical_product()` запрещена склейка с `Demo`, бандлами/подарками (`+`), несовместимыми SIM (`eSIM` vs `Dual SIM`), другими моделями и мусорными заголовками.
- **TG-14 (P1):** `offer_availability_check()` подключён в `SearchCore.get_canonical_product()` (карточка товара + страница отдельного предложения); в `search_first.html` добавлен бейдж `⚠️ Уточнить наличие` в поиске, карточке товара и таблице предложений без подмены на «цена свежая».

## 5. Доработки по приёмке v7.0.1–v7.0.2 (TG-10–TG-12)
- **TG-10 (P1):** нормализованные `inline_post_links` включены в `compute_post_content_hash()` — изменение ссылки при неизменном тексте вызывает повторную обработку поста без дублей.
- **TG-11 (P1):** безопасная проверка актуальности по полным ежедневным сводкам требует одновременно: явной настройки источника `full_summary_enabled=True`, подтверждения типа сводки по заголовку (`_FULL_SUMMARY_HEADER_RE`, с исключением маркеров частичных подборок `_PARTIAL_POST_HEADER_RE`) и `>= 10` привязанных экземпляров. Неподтверждённые предложения сохраняют `is_active=1` и историю цен, покупателю отображается **«Уточнить наличие»**, администратору — счётчик и перечень в `/admin`; повторное появление в полной сводке восстанавливает `confirmed`.
- **TG-12 (P2):** `_strip_service_emojis()` очищает служебные эмодзи и маркеры цены (`💵`, `💰`, `🔋`, `📱` и др.) из нормализованных названий (`iPhone 15 Pro 128GB 💵` → `iPhone 15 Pro 128GB`).

## 4. Исправления по независимой приёмке v7.0.0 (TG-06–TG-09)
- **TG-06 (P0):** `TelegramChannelConnector.parse_posts()` отделяет основной текст `.tgme_widget_message_text.js-message_text` от цитаты `.tgme_widget_message_reply` и извлекает `reply_to_post_id`. `SocialOfferPipeline._handle_reply_sold_event()` обрабатывает `ПРОДАНО`/`САТЫЛДЫ`/`SOLD` как событие деактивации исходного экземпляра (`is_active=0`, `OUT_OF_STOCK`), сохраняя `offer.id` и `offer_price_history`, без создания офферов из цитат и с хронологической защитой от реактивации старым прайсом.
- **TG-07 (P0):** `_extract_inline_post_links()` сохраняет ссылки на исходные объявления внутри многострочных сводок (`4275` → `4273`), объединяя одиночный пост и строку сводки в один `offer.id` через первичный `instance_id = post:<id>`. Неоднозначные Б/У строки без ссылки направляются в `moderation_items`. `IngestResult` разделяет `offers`, `sold_events` и `active_offers`.
- **TG-08 (P1):** удалено ошибочное упоминание «Алматы» у `seller_fourmobile`; убрана подстановка «Караганда» по умолчанию в форме добавления/предпросмотра Telegram-канала.
- **TG-09 (P1):** нормализация `128b` → `128GB` без дублирования; явные бейджи состояний источника (`Подключён`, `Ожидает первого сбора`, `Успешно собран`, `Ошибка`, `Отключён`); визуальная проверка светлой/тёмной тем на 390, 768, 1280 и 1920 px.

## 1. Архитектура и геопривязка (TG-01, TG-02)
- Публичные Telegram-каналы собираются через `TelegramChannelConnector` (`domain/social_connector.py`) по официальному веб-превью `https://t.me/s/<handle>` без обхода ограничений и без создания дубликатов продавцов.
- В таблице `social_sources` (`repositories/schema_v2.py`, `repositories/social_source_repo.py`) добавлено поле `city`: каждый Telegram-канал привязывается к конкретному городу.
- Для сети `4mobile` (`seller_fourmobile`):
  - `chan_fourmobile_direct` — `Астана` (новые товары);
  - `chan_fourmobile_telegram_formobilekz` (`@formobilekz`) — `Караганда` (б/у и актуальные предложения канала).
- `social_ingest.ingest_due_sources()` автоматически исключает платформу `instagram` и обрабатывает только активные Telegram-источники.

## 2. Б/У экземпляры и отметки «ПРОДАНО» (TG-03, TG-04)
- Универсальный парсер `domain/instagram_price_parser.py` (сохранён после закрытия автосбора Instagram и переиспользуется для Telegram и ручных прайсов) поддерживает:
  - раздельные строки с эмодзи (`📱`, `🔋`, `💵`, `📍`, `📞`);
  - извлечение остатка батареи (`battery_pct`, например `89%`, `72%`), косметической оценки (`cosmetic_grade`, `10/10`), опечаток памяти (`128b` → `128GB`) и цветов (`зелённый`, `cиний`);
  - различение отдельных экземпляров б/у устройств через `battery_pct`, `cosmetic_grade` и `instance_id = post:<post_id>` для одиночных Б/У постов;
  - отметки `ПРОДАНО`, `САТЫЛДЫ`, `SOLD`, `БРОНЬ`, `НЕТ В НАЛИЧИИ` → `availability = OUT_OF_STOCK`, `is_active = 0` с сохранением `offer.id` и всей истории цен в `offer_price_history`.
- Гибридный ИИ-разбор (`ai_router.py` → `social_price_parse` на `qwen3.5:9b`) с проверкой привязки цены и модерацией спорных позиций работает для Telegram автоматически через `SocialOfferPipeline.process_observation_async()`.

## 3. Админ-панель и API (TG-05)
- `POST /api/v2/admin/telegram/check` — проверка доступности публичного канала;
- `GET / POST /api/v2/admin/telegram/sources` — список и подключение канала к существующему продавцу с указанием города;
- `POST /api/v2/admin/telegram/sources/{id}/toggle` — включение/выключение;
- `POST /api/v2/admin/telegram/sources/{id}/city` — изменение города привязки;
- `POST /api/v2/admin/telegram/sources/{id}/fetch` — ручной запуск сбора;
- `POST /api/v2/admin/telegram/preview` (алиас `/api/v2/admin/price-preview`) — предпросмотр разбора текста или свежего поста с канала с опциональным ИИ.

## TG-21 (v7.0.8): Изоляция данных отдельных экземпляров Б/У

- `domain/adapter.py`: индивидуальные Б/У и частные объявления (`USED`, `OPEN_BOX`, `classifieds`, `seller_olx`) не перезаписывают `canonical_products.title`, `title_offer_id`, `category` и `image_url`, сохраняя своё фото строго в `offers.image_url`.
- `domain/search_core.py`, `offer_details.py`, `domain/seller_showcase.py`: Б/У и уценённые предложения никогда не наследуют `canonical_products.image_url`; `/offer/<id>` отображает собственные характеристики экземпляра (АКБ, цвет, память) из `raw_payload_json`.
- `web/templates/search_first.html`: скрытие `#detailPhotoStatus` при отсутствии фото устраняет дубль сообщений на мобильном экране; каноническая галерея не подмешивает фото `USED`/`OPEN_BOX` офферов.
- Регрессия: `test_tg21_used_instance_isolation_telegram_olx_telegram` в `tests/sellers/test_telegram_sources.py`.

## TG-22–TG-28 (v7.0.9): IT Барахолка KZ и универсальные фото Telegram

- **Источник и пагинация (`domain/social_connector.py`, `repositories/social_source_repo.py`):** обратносуместимые поля `social_sources.source_mode` (`store`/`classifieds`), `per_post_city`, `max_pages` (1–5); пагинация `?before=`, дедупликация между страницами, отделение служебного футера, ссылка оригинала (`t.me/itbazarkz/<id>`), запрет `full_summary_enabled` для `classifieds`, 14-дневный TTL от `published_at`.
- **Парсер барахолки (`domain/telegram_classifieds_parser.py`):** фильтр `#куплю` / услуг / подписок / рассрочек / договорных цен; город строго из тега объявления (справочник `KZ_CITIES_MAP`, `#Казахстан` не локальный); состояние только по подтверждению; изоляция комплектов ПК (`bundle:`); фолбэк на `ai_router.run("social_price_parse", ...)` (`qwen3.5:9b`) с `untrusted_block` и `_price_grounded_in_text`.
- **Универсальные фото (`domain/social_media.py`, `web/server.py`):** `TelegramMediaStore` (allowlist `.telesco.pe` / `.cdn-telegram.org`, `PublicOnlyResolver`, PIL JPEG + thumb `480px`, SHA-256 дедуп, бюджет `TELEGRAM_MEDIA_MAX_MB`, выдача `/api/media/telegram/{filename}`, `cleanup_orphans()`). При резервном копировании/откате включать каталог `$DATA_DIR/media/telegram`.
- **Тесты:** `tests/sellers/test_telegram_itbazar_media.py`, регрессии `tests/sellers/test_telegram_sources.py` (`4mobile` + `TG-21`).

## TG-29–TG-33 (v7.0.10): Исправления по аудиту Codex

- **TG-29:** единая ветка `extract_classifieds_candidates[_async]` в sync/async сборе и `preview`, строгая проверка evidence в `parse_with_ai_fallback`, защита от повторного открытия терминальных отклонений через Vision/Instagram.
- **TG-30:** `_backfill_missing_offer_media()` в `social_ingest.py` для идемпотентной догрузки фото существующих `4mobile` и retry с экспоненциальным backoff без изменения цены/TTL/истории.
- **TG-31 / TG-32:** явная очистка удалённых фото/гарантии, перепривязка модели с историей, деактивация отменённых/удалённых позиций, доверенный парсинг футера, стабильные ключи без индекса, отклонение `#обмен` с числовой ценой, модерация конфликта города.
- **TG-33:** исключение private `NEW` из магазинного `best_new_price`, идемпотентное создание площадки барахолки в `/admin`, блокировка `fcntl.flock` в `TelegramMediaStore` + регламент уборки `scripts/cleanup_telegram_media.py --dry-run/--apply` и `POST /api/v2/admin/telegram/media/cleanup`.
