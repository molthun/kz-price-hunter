# KZ Price Hunter v6.99.0 — Универсальный сборщик цен из Instagram

Рабочий документ непрерывности разработки (`IG-01` → `IG-06`).
Последнее обновление: **23.12.2026** · Базовая версия: **`v6.98.1`** (`0c8744fca3`) · Репозиторий: `/home/molthun/kzph-stand` · Прод: `https://shop.bogdanets.kz`.

---

## 1. Участники и роли

| Участник | Роль |
| --- | --- |
| Николай | Владелец проекта, приоритеты, регистрация Meta App / токены, продуктовая приёмка |
| Antigravity | Исследование, реализация, тестирование, ведение документации |
| Codex | Архитектура, ревью, целостность данных, браузерная и финальная приёмка |
| Локальный ИИ | Вспомогательный разбор неструктурированных описаний (fallback без выдумывания цен) |

---

## 2. Статус этапов (v6.99.0)

| Этап | Название | Ответственный | Фактический исполнитель | Статус |
| --- | --- | --- | --- | --- |
| **IG-01** | Исследование официального доступа к Instagram (Meta Graph API / Business Discovery) | Antigravity | Antigravity | 🟡 Исследование завершено; **живой доступ открыт** (ждёт `INSTAGRAM_ACCESS_TOKEN` + `INSTAGRAM_OWN_BUSINESS_ID` от владельца) |
| **IG-02** | Универсальный интеллектуальный парсер многострочных прайсов (RU + KZ + AI fallback) | Antigravity | Antigravity | ✅ Реализовано, `95/95` тестов подтверждены Codex |
| **IG-03** | Адаптер Instagram Business Discovery + автосбор (раз в 6 ч), content_hash, лимиты | Antigravity / Codex | Antigravity | ✅ Реализовано в изоляции (моки), ждёт живого прогона с токеном |
| **IG-04** | Интеграция с каталогом (матчинг, история цен, честная свежесть, TTL без продления старых постов) | Antigravity / Codex | Antigravity | ✅ Реализовано и подтверждено изолированными тестами |
| **IG-05** | Админка `/admin` (проверка подключения, превью прайса, ручной сбор, расписание, ошибки, вкл/выкл) | Antigravity | Antigravity | 🟡 Реализовано в коде, ждёт rebuild стенда и браузерной проверки Codex |
| **IG-06** | Полное тестирование, независимая приёмка Codex, релиз `v6.99.0` | Codex / Владелец | — | 🔴 Не пройдена (открыты: rebuild + браузер `/admin` + живое чтение `@mobilnik_astana`) |

---

## 3. Пилотный магазин (существующая запись в БД, НЕ дублировать)

- **Seller ID:** `seller_self_65d8db6611`
- **Название:** `МОБИЛЬНИК-магазин сотовых` (`is_active = 0` — временно отключён)
- **Город:** `Астана` · Телефон/WhatsApp: `+77777778782`
- **Существующий Instagram-канал:** `chan_self_65d8db6611_instagram_mobilnik_astana` (`@mobilnik_astana`, `https://instagram.com/mobilnik_astana`)
- **Контрольная публикация:** `https://www.instagram.com/p/DhO_C0vqY0-/`

---

## 4. Результаты исследования IG-01 (Meta Graph API / Business Discovery)

### 4.1. Что реально технически возможно (официально и бесплатно)
- **Instagram Graph API — Business Discovery** (`GET https://graph.facebook.com/v23.0/{OWN_IG_BUSINESS_ID}?fields=business_discovery.username({target_username}){id,username,name,biography,website,media.limit(25){id,caption,media_type,media_url,permalink,timestamp,children{id,media_type,media_url}}}`):
  - Позволяет **официально, бесплатно и без личных cookies** читать публикации **любого стороннего публичного аккаунта Instagram Business или Creator** (включая `@mobilnik_astana`).
  - Отдаёт полный многострочный текст (`caption`), постоянную ссылку на пост (`permalink`), дату публикации (`timestamp`), тип медиа (`IMAGE`, `CAROUSEL_ALBUM`, `VIDEO`), фото и все кадры карусели (`children{media_url}`).
  - **Обнаружение изменений существующих постов:** Graph API не отдаёт `updated_at` на медиа, поэтому изменение текста/цен поста отслеживается детерминированно через **`content_hash = sha256(caption + media_urls)`** в сравнении с сохранённым `ContentObservation`.

### 4.2. Ограничения и лимиты
1. **Тип целевого аккаунта:** целевой магазин **должен** быть переведён в **Business** или **Creator** и быть публичным (без возрастных ограничений). Личные и закрытые аккаунты через Business Discovery недоступны (HTTP 400).
2. **Stories (сторис):** для *сторонних* аккаунтов через Business Discovery **недоступны** (только лента: посты, карусели, Reels). Сторис доступны только по собственному токену магазина (если магазин сам подключит OAuth) или через ручную/ботовую загрузку скриншота (`/partner`, `/прайс`).
3. **Видео/Reels с лицензионной музыкой или запретом скачивания:** поле `media_url` может не отдаваться, но `caption` и `permalink` приходят.
4. **Лимиты (Rate Limits):** ~200 вызовов/час на app-user (и динамический BUC-лимит). При расписании раз в 6 часов (4 запроса/день на магазин) бесплатного лимита хватает на **100+ магазинов Казахстана** с огромным запасом.
5. **App Review:** в режиме разработки (Development Mode) запросы работают для ролей приложения; для массового сбора сторонних Business-аккаунтов в Live Mode требуется бесплатный Meta App Review на `instagram_basic` + `pages_read_engagement` (и при необходимости `instagram_manage_insights`).

### 4.3. Альтернативные разрешённые способы (уже есть в проекте)
- **Бесплатные (уже реализованы):**
  1. Кабинет магазина `/partner` + Telegram-бот `/прайс` (загрузка прайса текстом, CSV, Google Таблицей или скриншотом сторис через локальный Vision `qwen3.5:9b`) — подходит для любых, включая личные/закрытые аккаунты.
  2. Публичный Telegram-канал (`t.me/s/<handle>` через `TelegramChannelConnector`) — бесплатно, без токенов.
- **Платные сторонние API-агрегаторы (Apify / RapidAPI и др.):** **НЕ подключаем** без явного согласования владельца (нарушают политику Meta и платные).

### 4.4. Пошаговая инструкция для владельца (настройка Meta Business Discovery)
1. Создать (или использовать существующий) служебный **Instagram-аккаунт проекта** (например, `@kzpricehunter`), перевести его в **Профессиональный → Бизнес** (бесплатно в настройках Instagram).
2. Привязать этот Instagram Business аккаунт к **Странице Facebook** (создаётся бесплатно в Meta Business Suite).
3. Перейти на `https://developers.facebook.com/apps/` → **Создать приложение** → тип **Бизнес (Business)** → подключить продукт **Instagram Graph API**.
4. В **Meta Business Suite → Настройки компании → Системные пользователи** создать системного пользователя, назначить ему привязанную Страницу Facebook + Instagram-аккаунт и сгенерировать **бессрочный System User Token** с правами:
   - `instagram_basic`
   - `pages_read_engagement`
   - *(опционально)* `instagram_manage_insights`
5. Узнать числовой ID своего Instagram Business аккаунта (`GET /me/accounts?fields=instagram_business_account`).
6. Прописать в окружении сервера (`.env`, НЕ в Git!):
   - `INSTAGRAM_ACCESS_TOKEN=<system_user_token>`
   - `INSTAGRAM_OWN_BUSINESS_ID=<числовой_ig_business_id>`

---

## 5. Архитектурные решения (переиспользование существующей базы 6.98.1)

Максимально переиспользуем уже имеющийся слой `social_*` без создания параллельной архитектуры каталога:
- **`domain/instagram_price_parser.py` (новый, IG-02):** универсальный парсер многострочных прайсов (наследование заголовка модели, память, цвета/группы цветов, `SIM`/`eSIM`/`2 SIM`/`Dual eSIM`, регионы `LL/A`/`KH/A`/`HK`/`JP`/`Global`/`ЕАС`, состояние `NEW`/`USED`/`OPEN_BOX`/`REFURBISHED`, форматы цен `645 000`, `645.000`, `645к`, `645 000 тг/₸/теңге`, RU + KZ, защита от ложных цен, опциональный fallback на локальный ИИ с жёсткой проверкой наличия цифр цены в исходном тексте).
- **`domain/social_connector.py` (IG-03):** расширение `InstagramConnector` поддержкой **Business Discovery** по `@username` (когда задан `INSTAGRAM_OWN_BUSINESS_ID`) + `children{id,media_type,media_url}` для каруселей + вычисление `content_hash` + `check_access(handle)` для кнопки «Проверить подключение» в `/admin`.
- **`social_ingest.py` + `repositories/social_source_repo.py` (IG-03..IG-04):**
  - Хранение расписания (`fetch_interval_hours`, по умолчанию `6`) и `content_hash` последних постов.
  - **Защита от фальшивой свежести:** если `post_id` уже есть в `content_observations` и `content_hash` НЕ изменился — наблюдение и офферы **не перезаписываются новым `observed_at`**, а продолжают стареть от `published_at` / последнего реального изменения и автоматически истекают по `expires_at` (по умолчанию 7 дней для постов прайсов).
  - Детерминированный `external_sku` включает модель + память + конфигурацию SIM/комплектацию + цвет, чтобы разные комплектации (`eSIM` vs `SIM+eSIM`) никогда не перезаписывали друг друга и не создавали ложных скидок.
- **`web/server.py` + `web/templates/admin.html` (IG-05):**
  - Эндпоинты в `/api/v2/admin/instagram/...` (проверка подключения, превью разбора прайса без записи в БД, ручной запуск сбора, настройка интервала, статус и ошибки, вкл/выкл канала).

---

## 6. Реализованные изменения и результаты тестирования

### IG-02 (реализовано 23.12.2026)
- Создан `domain/instagram_price_parser.py`:
  - `InstagramPriceItem`, `InstagramPriceParser.parse(text, default_city="Все", default_condition="NEW")`, `compute_post_content_hash(text, media_urls)`, `parse_with_ai_fallback(...)`.
  - Поддержка наследования модели из заголовка блока, нескольких моделей в одном посте, памяти (`64GB..2TB`, `12/256GB`), цветов и групп цветов (`Desert / Black / White`, `все цвета`, `барлық түстер`), SIM-конфигураций (`eSIM`, `SIM+eSIM`, `2 SIM`, `nano-SIM`), регионов/комплектаций (`LL/A`, `KH/A`, `HK`, `JP`, `Global`, `ЕАС`), состояния (`NEW`/`USED`/`OPEN_BOX`/`REFURBISHED`), RU и KZ лексики, фильтрации телефонов/дат/годов/индексов.
- Созданы изолированные тесты `tests/sellers/test_instagram_price_parser.py` (без касания рабочей БД).

---

## 7. Следующий конкретный шаг

1. **IG-03:** Расширить `InstagramConnector` в `domain/social_connector.py` (Business Discovery + `children` + `check_connection()` + `content_hash`) и добавить планировщик автосбора Instagram (интервал по умолчанию 6 ч, независимое вкл/выкл, обработка ошибок и rate-limit).
2. **IG-04:** Подключить `InstagramPriceParser` в `social_ingest.py` / `domain/social_pipeline.py` с честной свежестью (без продления неизменённых старых постов), TTL, разделением SIM-комплектаций и защитой от ложных скидок.
3. **IG-05:** Добавить UI управления Instagram-источниками в `/admin`.

---

## 8. Задачи для независимой проверки Codex (IG-06)

### Результаты первичной проверки Codex (23.12.2026)
- ✅ Подтверждено: `95/95` тестов OK в чистом контейнере, `release_gate.py secrets` = `ok: true`, код IG-02..IG-05 корректен и воспроизводим.
- 🔧 Закрыто сразу:
  1. IG-изменения выделены в чистый изолированный локальный коммит (только 11 файлов IG, без посторонних/хостовых правок; без push в `origin/main`).
  2. Живой доступ Meta Graph API (`INSTAGRAM_ACCESS_TOKEN` + `INSTAGRAM_OWN_BUSINESS_ID` и два реальных чтения `@mobilnik_astana` / `DhO_C0vqY0-`) явно зафиксирован как открытый гейт **IG-01 / IG-06**.
- ⏳ Ожидает поручения владельца:
  1. Разрешение на rebuild `kzph-stand` (`docker compose -f docker-compose.stand.yml -f docker-compose.live.yml up -d --build app`, автосбор Instagram выключен) → затем браузерная проверка `/admin` со стороны Codex.
  2. Решение по живому доступу: выпуск `INSTAGRAM_ACCESS_TOKEN` + `INSTAGRAM_OWN_BUSINESS_ID` для двух реальных чтений `@mobilnik_astana` или фиксация ручного/альтернативного режима без автоматического Graph API.

- Проверить корректность Business Discovery клиента (mocked Graph API: одиночный пост, карусель `children`, 400 личный аккаунт, 429 rate-limit, отсутствие секретов в логах/ошибках).
- Проверить `InstagramPriceParser` на реальном контрольном прайсе `DhO_C0vqY0-` и пограничных кейсах (RU/KZ, SIM/eSIM, цвета, защита от ложных цен и выдуманных характеристик).
- Проверить инварианты IG-04: повторное чтение неизменённого поста НЕ продлевает `observed_at` и `expires_at`; разные комплектации (`eSIM` vs `SIM+eSIM`) не смешиваются; нет ложных `old_price`; не создаётся дубликат `seller_self_65d8db6611`.
- Проверить UI `/admin` в браузере (проверка подключения, превью, ручной запуск, расписание, ошибки, отключение).
