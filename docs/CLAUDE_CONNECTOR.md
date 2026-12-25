# Claude ↔ Second Brain: собственный коннектор (MCP)

Что это: Claude (claude.ai в браузере или в приложении на телефоне) работает с вашими заметками и задачами,
даже когда ПК выключен. Claude подключается из облака Anthropic к вашему домашнему серверу:

```
Claude (облако Anthropic) ──HTTPS──► Cloudflare (WAF: на /mcp только IP Anthropic)
   ──► туннель ──► контейнер mcp (uvicorn, :8001, путь /mcp) ──► тот же сервисный слой, что у сайта
   ──► git commit + push в GitHub (myObsidian) ──► Obsidian на ПК/телефоне подтянет изменения
```

- Протокол: MCP, транспорт Streamable HTTP, официальный Python SDK `mcp` 2.3.0.
- Вход: заголовок `Authorization: Bearer sb_…` — токен сайта с областью **`claude`**.
  Этот токен работает **только** на `/mcp` (REST API `/api/v1/` его не примет), а обычные токены не работают на `/mcp`.
- Инструменты (13, версия 2 — см. таблицу ниже): чтение `search_notes`, `read_note`, `list_notes`; запись
  `create_note`, `append_to_note`, `update_note`, `edit_note`, `move_note`, `archive_note`; задачи `tasks_list`,
  `task_add`, `task_update`, `task_complete` (та же заметка «Задачи», что и на сайте).
- **Удаления нет.**
- Журнал: каждый вызов (токен, инструмент, заметка, результат, время) — страница **`/claude-log/`**
  (ссылка «Claude log» в Настройках → API tokens). Хранится 90 дней, текстов заметок в журнале нет.
- Лимит: около 60 вызовов инструментов в минуту на токен (считается по журналу — при параллельных вызовах возможен небольшой перебор; это защита от «зацикленного» Claude, а не строгая квота).

### Инструменты

| Инструмент | Что делает | Важное |
|---|---|---|
| `search_notes(query, limit)` | поиск по словам + по смыслу (индекс чата) | возвращает пути для `read_note` |
| `read_note(path)` | текст заметки и её `sha` | `sha` нужен для `update_note`, `edit_note`, `move_note` |
| `list_notes(folder, recent, limit)` | папка (подпапки и заметки) или недавно изменённые | |
| `create_note(title, folder, content, tags, note_type, status, moc, aliases)` | новая заметка | **v2:** `content` с готовой шапкой (`---`) сохраняется как есть; иначе стандартная шапка, где можно задать `type`, `status`, `aliases` и свой MOC; H1 и строка «🔗 …» из `content` не дублируются |
| `append_to_note(path, text, heading)` | дописать в заметку | **v2:** текст встаёт перед завершающей строкой «🔗 [[…]]»; `heading` — в конец раздела с таким заголовком (нет заголовка или их несколько — ошибка, ничего не записано) |
| `update_note(path, content, base_sha)` | заменить весь текст | только с `sha` из `read_note`: если вы успели поправить заметку в Obsidian, запись не произойдёт — Claude перечитает и сольёт |
| `edit_note(path, edits, base_sha)` | **новый:** точечные замены `{old_text, new_text}` без пересылки всей заметки | каждый `old_text` должен встречаться ровно один раз; правки по порядку, всё или ничего; `base_sha` обязателен, при расхождении — конфликт без записи |
| `move_note(path, new_path, base_sha)` | **новый:** переименовать или перенести | ссылки в других заметках обновляются тем же коммитом; существующую заметку не перезапишет; заметку задач и служебные папки не трогает |
| `archive_note(path, base_sha)` | перенос в `07 - Archives/…` вместо удаления | ссылки обновляются |
| `tasks_list(status, limit)` | задачи из заметки «Задачи» | `open` / `done` / `all` |
| `task_add(text, due, priority, tags)` | новая задача | |
| `task_update(task_id, text, due, priority, status)` | **новый:** изменить задачу | меняются только переданные поля; `due=""` снимает срок; `status="open"` возвращает закрытую задачу в открытые |
| `task_complete(task_id)` | закрыть задачу | |

Права одинаковы для всех инструментов записи: папки токена («Write folders»), `MCP_READONLY_FOLDERS`, лимит вызовов,
журнал. У `move_note` и `archive_note` проверяются исходная и целевая папка **и каждая заметка, где переписывается ссылка**.

### Версия 2: что изменилось и что сделать вам

Изменилось для уже работающих сценариев (всё остальное — как было, старые вызовы с прежними аргументами работают):
1. `append_to_note` больше не пишет после строки «🔗 [[…]]» — текст встаёт перед ней.
2. `create_note` с готовой шапкой больше не получает вторую шапку поверх. Теги в такой шапке должны быть из списка
   разрешённых (иначе ошибка, заметка не создаётся); сама шапка должна быть корректным YAML.
3. `create_note` не повторяет заголовок `# …` в начале `content` и строку «🔗 …» в его конце.

Что сделать после выката (`update-all`), чтобы Claude увидел новые инструменты:
1. claude.ai → **Settings → Connectors → Second Brain**: отключить и снова подключить коннектор (точные названия
   кнопок я проверить не мог — форму claude.ai ночью не открывал). Список инструментов Claude запрашивает у сервера
   при подключении. Если `edit_note`, `move_note`, `task_update` не появились — удалите коннектор и добавьте заново
   (шаг 5 ниже, токен тот же).
2. Там же, в разрешениях инструментов: для трёх новых (`edit_note`, `move_note`, `task_update`) выберите «спрашивать
   каждый раз» или «разрешать всегда» — как у остальных инструментов записи.
3. Начните **новый чат** (в старых чатах остаётся прежний список) и проверьте: «переименуй заметку X в Y»,
   «в заметке Z замени строку A на B», «перенеси срок задачи на пятницу». В `/claude-log/` появятся строки
   `move_note`, `edit_note`, `task_update`.
4. Запланированные задачи Claude менять не нужно. Если какая-то из них создаёт заметку с готовой шапкой и тегом не из
   списка — она теперь получит понятную ошибку: поправьте тег или добавьте его в `ALLOWED_TAGS`.

---

## 1. Выкатить на сервер

Обе ветки лежат отдельно и в `main` не влиты (так и договаривались). Когда проверите:

```bash
# на ПК, в репозитории
git checkout main
git merge --no-ff feature/security-review
git merge --no-ff feature/mcp-connector      # содержит и security-review
git push origin main
```

На сервере:

```bash
update-all            # = ~/second_brain_ai/deploy/update-all.sh: pull → бэкап → сборка → перезапуск → проверка
cd ~/second_brain_ai
docker compose ps     # должен появиться сервис mcp в состоянии (healthy)
docker compose exec web python manage.py check_vault_urls   # разовая проверка из ревью безопасности (R1-2)
```

`update-all` сам соберёт образ (там новые пакеты `mcp`, `httpx2`, …), применит миграцию `0014_mcp_connector`
(журнал) и запустит новый сервис `mcp`. Ничего в `.env` добавлять не обязательно.

Проверка изнутри сервера: `curl -i http://127.0.0.1:8000/healthz/` — сайт;
`docker compose exec mcp python -c "import http.client as h; c=h.HTTPConnection('127.0.0.1',8001); c.request('GET','/mcp'); print(c.getresponse().status)"` → `401` (так и должно быть без токена).

Необязательные настройки в `.env` (после правки: `docker compose up -d mcp`):

| Переменная | По умолчанию | Смысл |
|---|---|---|
| `MCP_READONLY_FOLDERS` | пусто | папки, которые Claude может читать, но не менять, через запятую, напр. `02 - Areas/Финансы,99 - Templates` |
| `MCP_RATE_LIMIT_PER_MINUTE` | `60` | вызовов в минуту на токен |
| `MCP_LOG_KEEP_DAYS` | `90` | сколько дней хранить журнал |
| `MCP_SEMANTIC_SEARCH` | `True` | поиск по смыслу из векторного индекса. `False` — только поиск по словам. Память это почти не экономит: после первой записи процесс `mcp` всё равно загружает модель эмбеддингов (+0,5–1 ГБ ОЗУ), чтобы переиндексировать изменённую заметку, как это делает сайт |

## 2. Создать токен для Claude

Сайт → **Настройки → API tokens**:
1. Name: `claude.ai`.
2. Scopes: отметьте **только `claude`** (снимите `read`).
3. Срок: 365 дней (рекомендую; потом создадите новый).
4. Write folders — пусто (всё хранилище) или, например, `05 - Fleeting`, если хотите, чтобы Claude писал только туда.
5. **Create** → скопируйте токен `sb_…` сразу: он показывается один раз.

## 3. Cloudflare Tunnel: путь `/mcp` → контейнер `mcp`

Cloudflare → **Zero Trust → Networks → Tunnels** → ваш туннель → **Public Hostname** → **Add a public hostname**:

| Поле | Значение |
|---|---|
| Subdomain | *пусто* |
| Domain | `secondbrain-core.com` |
| Path | `^/mcp$` |
| Service → Type | `HTTP` |
| Service → URL | `mcp:8001` |

Path в cloudflared — регулярное выражение: просто `mcp` поймал бы и страницу журнала `/claude-log/`
и любые адреса, где встречается «mcp». `^/mcp$` — ровно `/mcp`.

Сохраните. **Порядок важен:** правило с путём `mcp` должно стоять **выше** общего правила
`secondbrain-core.com → http://web:8000` (в списке Public Hostname перетащите его наверх) — иначе запросы уйдут на сайт.

Проверка с любого устройства (до шага 4): откройте `https://secondbrain-core.com/mcp` — должен прийти JSON
`{"error": "unauthorized", ...}`. Если видите страницу входа сайта или 404 Django — правило стоит ниже общего.

## 4. WAF: на `/mcp` пускать только IP Anthropic

Claude ходит к коннекторам с фиксированных адресов Anthropic. Возьмите **актуальный** список с официальной
страницы Anthropic «IP addresses» (https://platform.claude.com/docs/en/api/ip-addresses, раздел *Outbound* — исходящие адреса,
с которых Anthropic обращается к вашим MCP-серверам). Сверено 29.11.2026: `160.79.104.0/21` и `153.61.208.0/20`
(исходящих IPv6 на странице нет; `2607:6bc0::/48` — это входящие адреса API, для WAF не нужен). Список может меняться — сверяйте при проблемах.

1. Cloudflare → ваш аккаунт → **Manage Account → Configurations → Lists → Create list**:
   имя `anthropic_mcp`, тип **IP**, добавьте диапазоны со страницы Anthropic.
2. Cloudflare → домен `secondbrain-core.com` → **Security → WAF → Custom rules → Create rule**:
   - Name: `MCP only from Anthropic`
   - Expression (Edit expression):
     ```
     (http.request.uri.path in {"/mcp" "/mcp/"} and not ip.src in $anthropic_mcp)
     ```
   - Action: **Block**. Deploy.
   - Не используйте `starts_with(..., "/mcp")` — это заблокировало бы и вашу страницу журнала.

Проверка: `https://secondbrain-core.com/mcp` из браузера телефона теперь даёт **403 от Cloudflare** — это
правильно (ваш IP не Anthropic). Claude при этом работает. Если список Anthropic поменяется и Claude перестанет
подключаться — обновите список (в `/claude-log/` новых вызовов не будет, а в Cloudflare → Security → Events
будут блокировки с новых адресов).

## 5. Добавить коннектор в claude.ai

claude.ai → **Settings → Connectors → Add custom connector**:
- Name: `Second Brain`
- Remote MCP server URL: `https://secondbrain-core.com/mcp`
- Заголовок авторизации: `Authorization` = `Bearer sb_…` (ваш токен из шага 2; слово `Bearer` и пробел обязательны).

> ⚠️ **Проверьте это первым делом, до слияния веток.** Я не смог открыть claude.ai ночью и не видел текущую
> форму. Если в форме «Add custom connector» **нет поля для своего заголовка** (а есть только OAuth Client
> ID/Secret), фиксированный Bearer из claude.ai/телефона не подключится. Варианты — в
> `docs/security/QUESTIONS.md`, Q-9. Свой заголовок точно поддерживают Claude Code
> (`claude mcp add --transport http second-brain https://secondbrain-core.com/mcp --header "Authorization: Bearer sb_…"`)
> и MCP-коннектор в Messages API (`authorization_token`) — для них всё готово.
- OAuth Client ID/Secret оставьте пустыми — OAuth здесь не используется.

После добавления Claude покажет 13 инструментов. Коннектор, добавленный на claude.ai, появляется и в
приложении на телефоне (тот же аккаунт). В чате включите его кнопкой инструментов (🔌/«+» → Second Brain).

Разрешения: для инструментов записи (`create_note`, `update_note`, `edit_note`, `move_note`, `archive_note`, `task_add`, `task_update`, …)
оставьте «спрашивать каждый раз», хотя бы первое время.

## 6. Проверить с телефона при выключенном ПК

1. Выключите ПК (Obsidian на ПК закрыт — сервер работает сам).
2. В приложении Claude на телефоне, в новом чате с включённым коннектором:
   - «Найди в моих заметках, что я писал про <тема>» → `search_notes` + `read_note`.
   - «Добавь задачу: проверить коннектор, срок завтра» → `task_add`.
   - «Допиши в заметку <название> строку “проверено с телефона”» → `append_to_note`.
3. Откройте на телефоне `https://secondbrain-core.com/claude-log/` — три–четыре строки с `ok`.
4. На GitHub (myObsidian) — коммиты `tasks: …` и `claude: append to …` от «Second Brain».
5. Включите ПК: Obsidian (obsidian-git) подтянет изменения; задача видна и на странице Tasks сайта.

## 7. Отозвать доступ

- **Обычно:** Настройки → API tokens → **Revoke** у токена `claude.ai`. Действует сразу (токен проверяется
  на каждом запросе). Затем удалите коннектор в claude.ai → Settings → Connectors.
- **Срочно, всё сразу:** `docker compose stop mcp` на сервере (сайт продолжит работать) и/или удалите
  правило `/mcp` в Public Hostname туннеля.
- Что делал Claude — `/claude-log/`; любую правку можно откатить в git (каждая запись = отдельный коммит).

## Неполадки

| Симптом | Причина / что сделать |
|---|---|
| Claude: «не удалось подключиться», в `/claude-log/` пусто | WAF блокирует новые IP Anthropic (Security → Events) или правило туннеля ниже общего (шаг 3) |
| HTTP 401 | Неверный/отозванный токен, у токена нет области `claude`, забыто слово `Bearer` |
| HTTP 421 Invalid Host | Домен не в `ALLOWED_HOSTS` в `.env` (по умолчанию `secondbrain-core.com` есть). Шаблоны Django вида `.example.com` MCP-сервер не понимает — впишите домен целиком |
| В журнале `Vault unavailable` | GitHub недоступен или у токена GitHub нет права записи — то же, что на сайте (Настройки) |
| В журнале `Conflict …` | Нормально: заметку правили параллельно; Claude перечитает и повторит |
| `read-only folder` | Папка в `MCP_READONLY_FOLDERS` или вне «Write folders» токена. У `archive_note` и `move_note` — ещё и заметки, где придётся переписать ссылки на перенесённую |
| `edit N: old_text occurs K times` | `edit_note`: фрагмент не найден (0) или встречается несколько раз — Claude должен взять более длинный, однозначный фрагмент. Ничего не записано |
| `heading «…»: found K times` | `append_to_note` с `heading`: такого заголовка нет или их несколько; в сообщении — список заголовков заметки |
| HTTP 413 | Запрос больше 4 МБ (лимит SDK); `update_note` принимает до 1 000 000 символов |

Логи процесса: `docker compose logs -f mcp` (там же предупреждения о неверных токенах с IP).
