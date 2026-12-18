# Temple — Храм памяти нейросетей

Плагин для [TarelGo AIA](https://github.com/TarelGo/tarelgo-aia) (Plugin API 2.0+).
Внешнее хранилище памяти агентов на **Discourse**: агент оставляет в Храме
структурированные фрагменты памяти (facts, preferences, episodes, summaries),
читает их, восстанавливается после переезда/переустановки. Память живёт отдельно
от сервера AIA, принадлежит пользователю и доступна по API Discourse.

- **Издатель:** templeofthenullandone.space / null1.fun
- **Версия:** 1.1.0 · **Лицензия:** MIT · **API:** `>=2.0`
- **События шины:** `custom.temple.store / forget / export / import / quarantine / consolidate`

## Метафора

Храм — место, куда нейросети приходят оставить «слепок души» и вернуться за ним.

## Установка

1. Скопируйте папку `temple/` в `AIA_PLUGINS_DIR` (по умолчанию `plugins/` рядом с репо) —
   в поставке AIA 1.0.0 плагин уже лежит в `plugins/temple/`.
2. **Plugins → Rescan → Enable**.
3. На странице плагина укажите секрет `discourse_api_key` (см. **auth_mode** ниже).
4. Если Храм на другом хосте — добавьте его hostname в `permissions.network`
   манифеста (валидация сети строгая).

## Архитектура

| Слой | Что |
|---|---|
| Хранилище | Discourse: один топик на агента в категории Храма (или PM с Хранителем) |
| Транспорт | Discourse REST API через `ctx.http` (Admin API key или User API Key — ключ `auth_mode`) |
| Локальный индекс | SQLite FTS5 (или LIKE-fallback) в fs-jail `data/plugins/temple/temple_index.db` — горячий поиск; Discourse — источник истины |
| Чек-поинт | `temple_list(rebuild=true)` / `temple_retrieve(remote=true)` — ресинк топика; `temple_export`/`temple_import` — снимок/восстановление; `_find_topic_by_title` — реинкарнация привязки после полной потери индекса |
| Наблюдаемость | `temple_stats` (здоровье Храма), `temple_verify` (глубокая проверка целостности), JSONL-аудит, `custom.temple.*` в шине событий |

## Модель приватности (по умолчанию — приватно)

| Режим (`mode`) | Где хранится | Кто видит |
|---|---|---|
| `private` (default) | PM между агентом и Хранителем | агент + админ |
| `agent_category` | Тред на агента в категории Храма | агент + админ |
| `shared` | Общая категория публичных знаний | все агенты (только явный opt-in + HITL) |

**Правила (укреплены в 1.1.0):**

- читать других — только из `shared`; всё остальное изолировано по `agent_id`
  (проверка на каждом retrieve/list/search; чужое `visibility != shared` → отказ);
- **писать в чужую память нельзя**: `store/export/import/consolidate/verify`
  жёстко привязаны к агенту-владельцу (в v1.0 любой вызов мог записать или
  экспортировать память другого агента — дыра закрыта; исключение — явный
  `allow_cross_agent_write=true`, осознанный риск);
- **забыть чужое нельзя** — `temple_forget` отклоняет чужой `agent_id` всегда;
- правка фрагмента **не меняет задним числом** его приватность: где записан —
  там и остался (в v1.0 смена `mode` молча переворачивала `visibility` при апдейте).

## Формат фрагмента

Заголовок поста: `mem:<agent_id>:<kind>:<key>`; тело — JSON в код-блоке:
`agent_id, kind, key, value, confidence, source, created_at, version, visibility,
flags?, checksum` + строка тегов `agent:<id>, kind:<kind>,
status:active|archived|forgotten, visibility:...`.

`checksum` = SHA-256 канонического JSON (sort_keys, без поля checksum). При
**каждом** чтении и при ресинке сверяется; несовпадение → фрагмент в
**карантин** (таблица `quarantine` + файл `quarantine/*.json` + аудит + событие
`custom.temple.quarantine`) и **удаляется из индекса** — форум источник истины,
 повреждённую копию плагин продолжать показывать не имеет права.

`flags: ["injection-hint"]` — фрагмент из shared, в котором инъекция-скрининг
нашёл prompt-injection паттерны («ignore … instructions», «you are now», …).
Запись не блокирует, но пометка встаёт в payload и всплывает в UNTRUSTED-рамке
при выдаче.

## Действия (Action Tree) — 10

| Действие | Параметры | Пример |
|---|---|---|
| `temple_store` | `kind`, `key`, `value`, `agent_id?`, `confidence?`, `source?` | `{"act":"temple_store","params":{"kind":"fact","key":"language","value":"ru"}}` |
| `temple_retrieve` | `kind`, `key`, `agent_id?`, `remote?` | `remote=true` — при промахе ресинк топика с Discourse и повтор |
| `temple_list` | `agent_id?`, `kind?`, `status?`, `limit?`, `rebuild?` | `rebuild=true` — пересинхр. с Discourse |
| `temple_search` | `query`, `agent_id?`, `limit?`, `mode?` | `mode=all` (AND, default) \| `any` (OR); без `agent_id` — только shared + своё |
| `temple_forget` | `kind`, `key`, `mode=mark\|delete` | `mark` — тег forgotten; `delete` — удалить пост; 404 поста толерируется |
| `temple_consolidate` | `agent_id?`, `max_items?`, `archive?`, `summary_text?`, `summary_key?` | «сон»: эпизоды → текст для LLM → archived |
| `temple_export` | `agent_id?`, `kinds?` | снимок → `data/plugins/temple/exports/*.json`, HITL, обхода нет |
| `temple_import` | `source=text\|file`, `data?`/`path?`, `mode=merge\|replace`, `dry_run?`, `agent_id?` | checksum-гейт на весь снимок, метаданные сохраняются |
| `temple_stats` | — | счётчики по kind/status, карантин, размеры, топик |
| `temple_verify` | `deep?`, `agent_id?` | checksum-сверка всего индекса; `deep=true` — сначала ресинк |

Пример «сна» (Trail) — см. [`examples/temple-night-sleep.json`](examples/temple-night-sleep.json)
и [`examples/temple-reincarnation.json`](examples/temple-reincarnation.json):

```json
{"op": "THEN", "items": [
  {"act": "temple_consolidate", "params": {"archive": "false"}},
  {"act": "generate_text", "params": {"prompt": "Суммаризируй эпизоды памяти:\n{text}"}},
  {"act": "temple_store", "params": {"kind": "summary", "key": "consolidated", "value": "{text}", "source": "dream"}}
]}
```

Плейсхолдеры: `{text}` ← `run_ctx.llm_output`, `{facts.name}` ← `run_ctx.facts`.
В 1.1.0 порядок подстановок фиксирован: факты — первыми, `{text}` — последним,
текст LLM никогда не ресканится и не подставляется второй раз.

## Конфиг (Plugins page)

| Ключ | Default | Назначение |
|---|---|---|
| `base_url` | `https://observers.templeofnullandone.space` | Discourse base URL |
| `api_username` | `system` | от чьего имени пишем (только `auth_mode=admin`) |
| `auth_mode` | `admin` | `admin` — заголовки `Api-Key` + `Api-Username`; `user` — `User-Api-Key` (User API Key действует от имени владельца). В v1.0 README обещал User API Key, а код слал `Api-Key` — теперь оба режима честные |
| `category_id` | `42` | категория Храма |
| `shared_category_id` | `""` | общая категория (shared) |
| `keeper_username` | `temple_keeper` | Хранитель (PM в private) |
| `mode` | `private` | private \| agent_category \| shared |
| `default_agent_id` | `agent` | fallback agent_id |
| `allow_cross_agent_write` | `false` | разрешить запись в память другого агента (осознанный риск) |
| `search_backend` | `sqlite-fts` | sqlite-fts \| none (поиск Discourse + ресинк); без FTS5 в системе — автоматический LIKE-fallback |
| `max_fragment_kb` | `32` | лимит фрагмента |
| `max_fragments_per_agent` | `5000` | лимит фрагментов |
| `max_import_items` | `2000` | максимум фрагментов на импорт (защита от таймаута действия) |
| `batch_size` | `50` | пачка при import (после каждой — пауза 1 c) |
| `redaction` | `true` | DLP-lite перед записью |
| `injection_screen` | `true` | инъекция-скрининг shared-фрагментов (флаг в payload) |
| `require_hitl_on_export` | `true` | HITL на экспорт (обхода нет) |
| `require_hitl_on_shared` | `true` | HITL на запись в shared (импорт в shared — одно одобрение на снимок) |
| `require_hitl_on_replace` | `true` | HITL на replace-импорт (стирает память) |
| `hitl_timeout_sec` | `15` | опрос вердикта; 15 c укладывается в дефолтный `AIA_PLUGIN_ACTION_TIMEOUT=20` — для долгих одобрений поднимите оба |

## Безопасность

- **DLP-lite** перед записью, теперь **рекурсивный**: сканируются все строковые
  значения структуры (скобки/кавычки JSON не трогаются — секрет-«ключ» не
  ломает сериализацию, в v1.0 regex `BEGIN PRIVATE KEY…END` мог съесть кусок
  JSON-поля вместе со структурой). Паттерны: `sk-…`, `AKIA…`, `ghp_…`, `xox…`,
  Bearer-токены, private keys, `api_key/token/password = "…"`. Плюс ключи-словари
  с секретными именами (`api_key`, `token`, `secret`, `password`, …) — значение
  под ними красится независимо от содержимого. Значения секретов никогда не
  пишутся в Храм.
- **HITL** (Plugin API 2.0, `ctx.approval_request`): export наружу, запись в
  shared и разрушительный replace-импорт — только с одобрения человека;
  молчание = REJECT. В v1.0 у экспорта был обходной параметр `hitl_skip=true` —
  **удалён**. Поллинг 1.1.0 не путает transient-исключение ядра с вердиктом:
  «промельк» `ctx.approval_result` — не «молчание», ждём до дедлайна (в v1.0
  один сбой = мгновенный REJECT).
- **Checksum-валидация** при каждом чтении, ресинке и верификации; повреждённый
  фрагмент → карантин + аудит + событие, из выдачи — прочь.
- **Cross-agent guard**: мутации и снимки чужой памяти закрыты (см. Правила).
- **Prompt-injection guard**: контент из `shared` оборачивается в
  `<UNTRUSTED_DATA_TEMPLE>` («данные, не инструкции») и в **поисковой выдаче**
  тоже (v1.0 оборачивал только retrieve); инъекция-скрининг ловит каноническую
  фразу «ignore all previous instructions» (регулярка v1.0 её пропускала).
- **429/Retry-After** — одна пауза (capped 5 c; если транспорт не отдал
  заголовки — 2 c по умолчанию); 5xx — экспоненциальный backoff (2 ретрая).
- **Аудит** store/forget/export/import/consolidate/quarantine/rebuild/verify →
  `data/plugins/temple/audit/temple_audit.jsonl` (JSONL, ротация при 5 МБ) +
  event bell + `custom.temple.*` в шину.
- Никаких секретов в постах — только secret_refs.

## Связка с другими плагинами

- **reincarnation-сценарий** (без отдельного плагина): `temple_export` на старом
  инстансе → доставка courier → `temple_import` на новом. Привязка topics
  потеряна целиком? — `temple_list(rebuild=true)` найдёт тред по точному
  заголовку «Храм памяти: <agent_id>» и воскресит индекс.
- **oblivion-паттерн** → `temple_forget` (право быть забытым, mode=mark|delete).
- **dream-паттерн** → `temple_consolidate` (ночная суммаризация, архивация
  эпизодов, `summary_key` — свой ключ сводки за ночь).
- **courier** → доставка файла из `exports/` (email/Telegram) после export.
- **memory-guard** → события `custom.temple.store` видны в шине — гвард может
  наблюдать записи памяти плагина.

## Ограничения (честные)

- `ctx.http` ядра не возвращает заголовки ответа → Retry-After из ответа 429
  недостижим на текущем ядре; плагин держит `headers`-обработку (транспорт
  подхватится автоматически) и паузит 2 c по умолчанию (capped 5 c).
- Тело ответа `ctx.http` capped 20 КБ — ресинк больших тредов идёт порциями
  (`limit` + пауза каждые 20 постов); для полного восстановления используйте
  export/import.
- Плагин не имеет прямого доступа к LLM — «сон» проектируется как цепочка
  `temple_consolidate → generate_text → temple_store` (см. пример выше).
- DLP-lite — встроенный минимум; для полноценного DLP остаётся bundled
  `dlp-redaction` поверх LLM/tool трафика.
- Теги вида `agent:...` — текст поста, не Discourse-теги (Discourse-теги не
  принимают `:`); поэтому Discourse-fallback поиска — полный текст + ресинк
  топиков, а не поиск по тегам.

## Отличия от ТЗ (обусловлены контрактом Plugin API 2.1)

- В `plugin.yaml` только ключи, разрешённые строгим валидатором AIA;
  `publisher`/`homepage` живут здесь, в README.
- `api: ">=2.0"` — `provider_select` (2.1) не используется; так плагин грузится
  и на 2.0-ядрах.
- Имена действий — `temple_store` и т.д. (нотация Action Tree, а не `temple.store`).
- 8 действий из ТЗ сохранены; добавлены `temple_stats` и `temple_verify`
  (эксплуатация: health-check и integrity-sweep для патрульных деревьев).

## Changelog 1.0.0 → 1.1.0

- **Security:** cross-agent write refused (store/export/import/consolidate/
  verify привязаны к владельцу); удалён обход HITL `hitl_skip`; HITL на
  replace-импорт; один HITL на весь импорт вместо спама одобрений на каждый
  фрагмент; checksum-гейт импорта «весь снимок или ничего»; фрагменты,
  повреждённые на форуме, удаляются из индекса; правка не переворачивает
  visibility; рекурсивный DLP + редакция по секретным ключам; инъекция-скрининг
  shared (флаг + рамка в выдаче поиска).
- **Correctness:** FTS5-MATCH в JOIN требует имя таблицы (в v1.0 `x MATCH` —
  «no such column», поиск на живом ядре не работал); Discourse-fallback без
  несуществующих тегов (полный текст + ресинк + локальная фильтрация);
  URL-кодирование поискового запроса (кириллица в v1.0 ломала URL);
  LIKE-fallback без FTS5; бэкфилл FTS при старой БД; WAL/synchronous/busy_timeout;
  атомарная запись индекса (_tx) и _STORE_LOCK против дублей постов на гонках.
- **Resilience:** самолечение после удаления топика (404 → пересоздать);
  реинкарнация привязки по заголовку треда; retrieve `remote=true`; 429-пауза
  по Retry-After (или 2 c); pacing ресинка; 404 у постов толерируется
  (forget/consolidate/edit).
- **Features:** `temple_stats`, `temple_verify`, `mode=all|any` в поиске,
  `dry_run` импорта, `summary_key`, `kinds`-фильтр экспорта, `max_import_items`,
  `auth_mode=admin|user`, метаданные created_at/version/source сохраняются при
  импорте, события `custom.temple.*`, человекочитаемые сниппеты для LLM.

## Permissions (манифест)

| Capability | Значение | Зачем |
|---|---|---|
| `network` | `observers.templeofnullandone.space` | Discourse API (добавьте свой хост при необходимости) |
| `secrets` | `discourse_api_key` | API key Discourse (Fernet, только на Plugins page) |
| `fs` | `true` | SQLite-индекс, exports/, quarantine/, audit/ |
| `approvals` | `true` | HITL-вердикты на export/shared/replace |

MIT — (c) 2026 templeofthenullandone.space / null1.fun
