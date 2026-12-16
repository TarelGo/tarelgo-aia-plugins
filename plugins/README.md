# TarelGo AIA — Community Messenger Adapters (free pack)

> **AIA thinks. NEURO reasons. AIKI acts. You decide.**
> Три бесплатных транспортных адаптера для [TarelGo AIA](https://github.com/TarelGo/tarelgo-aia):
> HITL-подтверждения и отправка сообщений через WhatsApp, WeChat и MAX.
> Thin kernel, thick plugins — ядро не меняется, плагины реализуют контракт
> `message.send` / `hitl.request` / `chat.read`.

| Плагин | Приоритет | Платформа | Actions | Вердикты (by=) |
| --- | --- | --- | --- | --- |
| [whatsapp-adapter](whatsapp-adapter/) | P0 | WhatsApp Cloud API (`graph.facebook.com`) | `wa_send`, `wa_hitl`, `wa_chat_read` | `tarelgo:whatsapp:<wa_id>` |
| [max-adapter](max-adapter/) | P1 | MAX Bot API (`platform-api2.max.ru`) | `max_send`, `max_hitl`, `max_chat_read` | `tarelgo:max:<user_id>` |
| [wechat-adapter](wechat-adapter/) | P1 | WeChat Official/Service Account (`api.weixin.qq.com`) | `wx_send`, `wx_hitl`, `wx_chat_read` | `tarelgo:wechat:<openid>` |

Очередь работ: WhatsApp — первым (быстрее тестируется, шире рынок), MAX — вторым
(тестирование без верификации, ру-аудитория), WeChat — третьим (сложнее с
верификацией, закрывает Азию).

## Брендирование TarelGo

Каждый плагин построен вокруг **одной главной переменной — `TARELGO`**,
брендового хаба `TarelgoHub`: контекст ядра, брендовые константы, кэш входящих,
transport-состояние и вся observability. Единый нейминг по всем адаптерам:

- `TARELGO.verdict_source = "tarelgo:<platform>"` — вердикт в журнале ядра:
  `ctx.approval_resolve(id, approved, by="tarelgo:max:12345")`;
- `TARELGO.event_ns = "custom.tarelgo.<platform>"` — пространство событий bus;
- `TARELGO.log_tag = "[tarelgo:<plugin>]"` — префикс в event bell;
- payload кнопок: `tarelgo:approve:<id>` / `tarelgo:reject:<id>` / `tarelgo:custom:<id>`;
- мосты и переменные окружения: `TARELGO_BRIDGE_*`; фоновые потоки: `tarelgo-*`.

## Общее для всех трёх

- Контракт ядра: `message.send`, `hitl.request`, `chat.read` — адаптеры
  реализуют их, ядро не меняется. Имена action-узлов — без точек
  (`wa_send`, `max_hitl`, ...) — валидатор AIA допускает только `[a-z][a-z0-9_]`.
- Безопасность: fail-closed (`on_failure: fail-closed`), аудит в JSONL
  (`data/plugins/<name>/audit.jsonl`: `message_id`, `status`, `latency_ms`,
  `error_code`), секреты — только в secrets-хранилище ядра, allowlist админов
  для вердиктов (пустой allowlist = вердиктов нет ни у кого).
- Наблюдаемость: event bus `custom.tarelgo.*` (AIA v0.6.0+), лог в event bell.
- HITL: `wait_approval` с `via="whatsapp"|"wechat"|"max"` — транспорт сам
  анонсирует карточку и резолвит вердикт; тишина до TTL = REJECT (ядро).
- Зависимости: ноль для ядра плагина (весь HTTP через `ctx.http` с
  host-allowlist); fastapi+uvicorn+httpx нужны только мостам
  (`requirements-bridge.txt`) там, где платформа требует echo-верификацию
  (Meta `hub.challenge`, WeChat `echostr`). MAX в мосте не нуждается.
- Тесты: `python -m pytest tests/ -q` — полностью офлайн, на fake-контексте ядра.

## Установка

1. Скопируй папку плагина в `AIA_PLUGINS_DIR` (по умолчанию `plugins/` рядом с
   корнем репо AIA).
2. Plugins page → **Rescan** → включи плагин (**Enable**).
3. Заполни secrets и config на странице плагина (таблицы в README каждого
   адаптера).
4. Для whatsapp/wechat запусти мост: `pip install -r requirements-bridge.txt
   && python main.py serve` (env-переменные описаны в README и в docstring).
5. Прогони пример Тропы из `examples/` — карточка придёт в мессенджер.

## Состав пакета

```
community-plugins/
├── README.md                  ← этот файл
├── LICENSE                    ← MIT (правила публикации §8 PLUGIN_API)
├── INSTRUCTIONS-GITHUB.md     ← как отдать агенту push-доступ в GitHub
├── specs/                     ← исходные ТЗ (whatsapp/wechat — от заказчика, max — спека из репо)
├── whatsapp-adapter/          plugin.yaml · main.py · README · tests/ · examples/ · bridge reqs
├── wechat-adapter/            plugin.yaml · main.py · README · tests/ · examples/ · bridge reqs
└── max-adapter/               plugin.yaml · main.py · README · tests/ · examples/
```

Каждая папка готова стать отдельным репо `tarelgo-plugin-<name>` (см.
INSTRUCTIONS-GITHUB.md).

## Статус

- Код: v1.0.0, 59 офлайн-тестов, зелёные. Транспорт HITL повторяет эталон
  `telegram-approval` (poll `approvals_pending` → карточка → кнопка/команда →
  `approval_resolve`).
- Живые вызовы API каждой платформы прогоняются на тестовых аккаунтах
  (Meta test number `+1 555…`, WeChat тестовый аккаунт, MAX dev-бот) — это
  следующий шаг после подключения секретов.
