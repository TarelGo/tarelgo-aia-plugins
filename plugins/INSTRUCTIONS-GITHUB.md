# Как дать агенту доступ к GitHub для публикации плагинов (на следующий раз)

Плагины из этого пакета уже разложены по правилам публикации TarelGo AIA
(docs/PLUGIN_API.md, §8 Publishing): каждая папка — готовый репозиторий
`tarelgo-plugin-<name>`: `plugin.yaml` + entry-модуль + README с таблицей
permissions + MIT LICENSE + тесты.

## 1. Куда публиковать — два варианта

**Вариант A (рекомендуется по правилам репо): отдельные репо.**
- `tarelgo-plugin-whatsapp-adapter`
- `tarelgo-plugin-max-adapter`
- `tarelgo-plugin-wechat-adapter`
Каждая папка пакета = содержимое одного репо.

**Вариант B: одно монорепо комьюнити-плагинов** (твой вариант «репо с плагинами
комьюнити»), например `tarelgo-plugins-community`:
```
plugins/
  whatsapp-adapter/
  max-adapter/
  wechat-adapter/
PLUGINS.md   ← общий каталог
```
Кладёшь папки как есть в `plugins/` монорепо.

## 2. Создание доступа (Fine-grained Personal Access Token)

1. GitHub → **Settings → Developer settings → Personal access tokens →
   Fine-grained tokens → Generate new token**.
2. **Repository access → Only select repositories** — выбери ТОЛЬКО репо(и)
   плагинов (не всю учётку, не другие репо).
3. **Permissions → Repository permissions → Contents: Read and write**
   (это всё, что нужно для push; Metadata Read-only проставится сам;
   остальное — No access).
4. Срок жизни: 7–30 дней. После публикации — отозвать (Revoke).

## 3. Как передать токен агенту БЕЗОПАСНО

Важно: не вставляй токен открытым текстом в чат.

- **Способ 1 (проще):** прикрепи файлом, например `github-token.txt`, к
  сообщению — файл попадает в `upload/` песочницы, агент прочитает его один
  раз для `git push`, не логирует и не сохраняет в код.
- **Способ 2 (правильнее):** положи токен в secrets-хранилище (например,
  в свой AIA как секрет `tarelgo_github_token`) и скажи агенту, что секрет
  там лежит.
- В обоих случаях агент после пуша попросит отозвать токен — или отзови сам.

## 4. Что агент сделает после получения доступа

```bash
git clone https://x-access-token:<TOKEN>@github.com/<ты>/tarelgo-plugin-max-adapter.git
cp -r max-adapter/* tarelgo-plugin-max-adapter/
cd tarelgo-plugin-max-adapter
git add -A && git commit -m "tarelgo: initial community release v1.0.0"
git tag v1.0.0 && git push origin main --tags
```
(для монорепо — то же, но одной папкой `plugins/`; плюс заполненный PLUGINS.md)

Плюс: создаст GitHub Release с zip того же пакета, заполнит описание репо
(коротко: контракт, permissions, приоритет) и добавит бейдж тестов, если
заодно попросишь настроить Actions (`python -m pytest tests/ -q` — тесты
офлайн, CI соберётся без секретов).

## 5. Чек-лист безопасности

- [ ] Токен fine-grained, только на репо(и) плагинов, только Contents RW
- [ ] TTL 7–30 дней
- [ ] Токен передан файлом/секретом, не текстом в чате
- [ ] После релиза токен отозван
- [ ] В коде нет ни одного секрета платформ (токены ботов только в AIA secrets)
