# ✈️ Разработка универсального сборщика цен из Telegram (v7.0.0)

**Статус:** Реализовано (TG-01–TG-05)  
**Пилотный магазин:** `4mobile` (`seller_fourmobile`), канал [`https://t.me/s/formobilekz`](https://t.me/s/formobilekz) (г. Караганда)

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
