# План: коннектор v2 + хвосты (ветка `feature/connector-v2`)

Задание: [connector-v2-prompt.md](connector-v2-prompt.md). Исходное состояние: быстрый набор 761 passed / 0 failed.
Пути ниже — относительно `ai_manager/`. Номера строк — на коммите b90286d.

## Общие правила (для всех пунктов)

- 10 существующих инструментов MCP сохраняют имена, обязательные аргументы и форму ответа. Новые параметры —
  только необязательные, в конце сигнатуры. Пинится тестом совместимости (часть 4.4, `tests/test_mcp_compat.py`):
  старые вызовы → те же ответы и то же содержимое файлов, что на `main` (снимок ожидаемых значений записан в тесте).
  **Два намеренных отличия** (их требует само задание, в тесте отмечены явно): `append_to_note` ставит текст перед
  завершающей строкой «🔗 …» (А2); `create_note` не дублирует H1 / «🔗», если они уже есть в `content` (А1).
- REST API (`core/api_v1.py`) наружу не меняется: ни ответы, ни коды, ни место вставки у `POST /notes/append/`
  (бот им не пользуется, но поведение оставляю). Файлы `docs/link2note/contract/*` не трогаю;
  `tests/test_api_contract.py` и `tests/acceptance/test_round4.py` должны пройти без правок.
- Все записи MCP — через `notes_service` / `tasks_service` → `vault_apply` (lock → pull → op → commit → push).
  Новая логика записи живёт в `notes_service`, инструмент только проверяет вход и права.
- Каждый инструмент идёт через `_call` (`core/mcp_server.py:175`): токен, лимит, `check_writable`, журнал.
- Тесты MCP: unit через функции инструментов + настоящий `mcp.Client` против uvicorn (`server_url`, `_session`
  из `tests/test_mcp_connector.py`).

## Фаза А

### А1. `create_note`: готовая шапка, свои type/status/moc/aliases, без дублей
- **Сейчас:** `mcp_server.py:301-315` → `notes_service.create_note` (`notes_service.py:379-411`) → `default_note`
  (`:370-376`) всегда пишет `type: note`, `status: active`, `aliases: []`, `# title` и `🔗 [[Главная (Home)]]`.
- **Меняю:**
  - `notes_service.default_note(..., note_type="note", status="active", aliases=(), dedupe=False)`; `dedupe=True`
    не добавляет `# title`, если первая непустая строка `content` — H1, и не добавляет «🔗 …», если последняя
    непустая строка `content` начинается с «🔗». Значения по умолчанию дают прежний текст байт в байт.
  - `notes_service.create_note(..., note_type=None, status=None, aliases=None, as_is=False, dedupe=False)`.
    `as_is=True` и `content` начинается с `---`: проверяю, что frontmatter закрыт и разбирается
    (`frontmatter.parse`), теги из него — через `tasks_md.validate_tags` (ALLOWED_TAGS), и пишу `content` как есть.
    Имя и папка проверяются как раньше (`_validate_title`, `_validate_folder`), существующая заметка — ошибка.
  - Инструмент `create_note(title, ctx, folder="", content="", tags=None, note_type="", status="", moc="", aliases=None)`:
    передаёт `as_is=True, dedupe=True`. Если у `content` есть frontmatter, а заданы ещё и
    `tags`/`note_type`/`status`/`moc`/`aliases` — понятная ошибка «положите это в frontmatter» (молча игнорировать
    хуже). `note_type`/`status` — одно слово `[\w-]{1,40}`; `moc` — имя заметки без `[ ] | #` и переводов строк;
    `aliases` — список строк ≤ 10, пишется через `frontmatter.render_value` (кавычки где нужно).
- **Тесты (`tests/test_mcp_connector.py`):** frontmatter сохранён байт в байт; незакрытый frontmatter и тег вне
  ALLOWED_TAGS → ошибка, файла нет; `note_type="daily", moc="Дневник (MOC)", aliases=[…]` → шапка с этими значениями;
  `content` с H1 и «🔗» → по одному разу; вызов без новых параметров → текст равен `default_note` с `main`;
  frontmatter + `tags` → ошибка; запрет записи в read-only папку сохраняется; один сценарий через `mcp.Client`.
- **Риск:** REST `POST /notes {title…}` и редактор сайта зовут тот же `create_note` → новые ветки включаются
  только флагами `as_is`/`dedupe`, которые передаёт один MCP. Пинится существующими тестами round4.

### А2. `append_to_note`: перед «🔗», параметр `heading`
- **Сейчас:** `mcp_server.py:318-328` → `notes_service.append_to_note` (`:416-433`) дописывает в самый конец.
  Вставка перед «🔗» уже есть в REST-захвате: `api_v1._insert_before_moc` (`api_v1.py:704-714`).
- **Меняю:** переношу (не копирую) `_insert_before_moc` в `notes_service.insert_before_moc`; `api_v1.capture_text`
  зовёт её оттуда. `notes_service.append_to_note(user, rel, text, message=None, before_moc=False, heading=None)`:
  `before_moc=True` → `insert_before_moc`; `heading` → новая `_append_under_heading`: ищет заголовки ATX вне
  блоков кода, совпадение по тексту заголовка (если переданы `#`, то и по уровню); 0 или >1 совпадений →
  `NoteError` с числом совпадений, ничего не пишется; текст встаёт в конец раздела (до следующего заголовка того же
  или более высокого уровня; в последнем разделе — перед «🔗»). Инструмент: `append_to_note(path, text, ctx, heading="")`,
  всегда `before_moc=True`.
- **Тесты:** заметка с «🔗» в конце → текст перед ней, «🔗» последняя; заметка без «🔗» → в конец (как раньше);
  `heading` в середине и последний раздел; заголовок в блоке кода не считается; нет заголовка / два одинаковых →
  ошибка и remote не изменился; REST `POST /notes/append/` по-прежнему пишет в самый конец (регрессия).
- **Риск:** `POST /notes/append/` и агент сайта используют ту же функцию — для них флаг по умолчанию `False`.

### А3. Новый `edit_note(path, edits, base_sha)`
- **Сейчас:** нет; точечно править можно только целиком через `update_note` (`mcp_server.py:331-345`).
- **Делаю:** `notes_service.edit_note(user, rel, edits, base_sha)` — одна операция под замком: читает текст, сверяет
  sha (`NoteConflict` без записи), применяет пары по порядку; у каждой `old_text` обязан встретиться ровно один раз в
  тексте на этот момент, иначе `NoteError("Правка N: old_text найден K раз…")` и ничего не пишется (всё или ничего);
  возвращает новый sha. Инструмент: `edits: list[Edit]` (`TypedDict{old_text, new_text}` → точная JSON-схема),
  1…50 правок, `old_text` непустой, `base_sha` — 64 hex (как в `update_note`), `write=True`.
- **Тесты:** одна строка в заметке ~40 КБ; две правки по порядку (вторая видит результат первой); 0 и 2 совпадения →
  ошибка с числом и номером, remote не изменился, первая правка не применена; чужая правка из Obsidian → Conflict,
  текст Obsidian цел; `base_sha` мусор/пустой → ошибка; `write_paths` и read-only папка → отказ; через `mcp.Client`.
- **Риск:** повтор после потерянного ответа даст Conflict (sha уже новый) — Claude перечитает и увидит свою правку.

### А4. Новый `move_note(path, new_path, base_sha="")`
- **Сейчас:** перенос есть только в архив: `archive_note` (`mcp_server.py:348-366`): `rename_note(preview=True)` →
  проверка прав каждой затронутой заметки → второй вызов `rename_note` (между ними есть окно).
- **Делаю:** `notes_service.rename_note(..., guard=None)`: `guard(affected)` вызывается внутри операции под замком до
  любой записи — окно между проверкой и записью исчезает. Общий помощник `_move(token, src, dst, base_sha)` в
  `mcp_server.py` для `archive_note` и `move_note`: `check_writable` для исходного и целевого пути (через `_call`)
  и для каждой заметки с переписываемыми ссылками (в `guard`). `new_path` проходит `clean_rel` (нет `..`, `\`, `:`,
  `.git`, `.obsidian`, `.trash`) + `_validate_title`/`_validate_folder` для имени и папки; существующая цель →
  ошибка (`_rename_plan`, `notes_service.py:477`); тот же путь → ошибка; заметку задач (Настройки) переносить
  нельзя — иначе сайт молча создаст новую пустую. Ответ: `{path, moved_from, links_updated}`.
- **Тесты:** переименование и перенос в другую папку, ссылки `[[…]]` в других заметках обновлены одним коммитом;
  цель существует → ошибка, обе заметки целы; `.trash/…`, `.obsidian/…`, `.git/…`, `../x.md` → ошибка; исходная
  или целевая папка вне `write_paths` / в `MCP_READONLY_FOLDERS` → отказ; заметка со ссылкой лежит в read-only
  папке → отказ, ничего не перенесено; `base_sha` не совпал → Conflict; `archive_note` работает как раньше.
- **Риск:** обход `write_paths` через перенос → закрыт проверкой обоих путей и `guard`; отдельно прошу ревьюера.

### А5. Новый `task_update(task_id, text=None, due=None, priority=None, status=None)`
- **Сейчас:** `task_complete` (`mcp_server.py:418-428`) умеет только закрыть; REST `PATCH /tasks/{id}` уже делает всё
  через `tasks_service.update_task` (`api_v1.py:862-892`, `tasks_service.py:255-307`).
- **Делаю:** инструмент собирает `fields` только из переданных аргументов (`None` = не трогать): `text` → `title`,
  `due` → `due_date` (`""` снимает срок, иначе `_date_or_none`), `priority` → `PRIORITY_IN`, `status` open → `todo`,
  done → `done`. Пусто → «Нечего менять». `DELETED_ELSEWHERE` → понятное сообщение. Права — как у `task_add`
  (заметка задач должна быть доступна на запись).
- **Тесты:** сменить срок; снять срок `due=""`; сменить текст и приоритет одной командой; закрыть и открыть снова
  (`- [x]` → `- [ ]` в заметке); не переданные поля не меняются (строка задачи сравнивается целиком); неизвестный id,
  плохая дата, пустой вызов → ошибки; read-only папка с заметкой задач → отказ; через `mcp.Client`.
- **Риск:** низкий, тот же сервис, что у REST.

### А6. Документация, instructions, журнал
- `docs/CLAUDE_CONNECTOR.md`: таблица 13 инструментов, раздел «Что изменилось в v2», «Что сделать в claude.ai»
  (отключить и снова подключить коннектор / обновить список инструментов, разрешения для новых инструментов).
- `INSTRUCTIONS` (`mcp_server.py:42-48`) — про `edit_note` вместо полной перезаписи, `heading`, `move_note`,
  `task_update`; версия сервера `2.0.0`.
- `/claude-log/` показывает имя инструмента из журнала как есть (`templates/mcp_log.html:25`) — закрепляю тестом,
  что `edit_note`, `move_note`, `task_update` видны на странице.
- `CLAUDE.md`: строка про v2.

## Фаза Б (каждый пункт: красный тест → исправление → быстрый набор → отдельный коммит)

| # | Уже исправлено? | Что сейчас (файл:строки) | Что меняю | Тест | Риск |
|---|---|---|---|---|---|
| Б1 | Нет: свой коммит проверяет только создание (`api_v1._landed_file`, `:181-192`; тест `test_api_contract.py::test_retry_after_push_that_landed_but_timed_out_does_not_duplicate`) | `notes_append` (`:586-594`) и `capture_text` (`:722-760`) при повторе с тем же `Idempotency-Key` пишут второй раз; захват с сайта помнит `client_id` только в кэше после успеха (`views/vault_views.py:186-201`) | Общий `_landed(root)` (есть ли в истории коммит с `SB-Request: <tag>`); `capture_text` и дозапись добавляют трейлер `_idem_trailer` и в операции сначала проверяют свой коммит; для захвата с сайта тег считается из `user + client_id` | push дошёл + таймаут → 503 → повтор с тем же ключом → 201/200, текст в заметке один раз (API append, API capture, захват сайта); другой ключ → вторая запись | Ответы REST не меняются; в сообщении коммита добавляется строка-трейлер (как уже у создания) |
| Б2 | Нет | `api_v1._log_call` (`:127-134`) только пишет | Очистка по возрасту там же, как в `mcp_server._log` (`:148-150`); настройка `API_LOG_KEEP_DAYS` (90) | старая запись исчезает после следующего вызова API; `0` = не чистить | Лимит частоты смотрит только последние 60 с — не задет |
| Б3 | Нет | `views/auth.py:120` принимает любой метод; ссылки `<a>` в `templates/sidebar.html:34`, `admin_dashboard.html:32` | `@require_POST`; в шаблонах форма с `{% csrf_token %}` и кнопка в том же стиле | GET `/logout/` → 405, сессия жива; POST → выход; без CSRF → 403; e2e: кнопка «Log Out» → `/login/` | Старые тесты, закреплявшие GET (`test_auth.py::test_logout_ends_session`, e2e `test_logout`), переписываю под новое требование — это смена поведения, а не ослабление |
| Б4 | Нет | Счётчики в `cache` (LocMem по умолчанию): `views/auth.py:54-71, 146-155`; так же `client_id` захвата | `CACHES['default']` = `DatabaseCache` (таблица `sb_cache`); таблицу создаёт **миграция** (`RunPython` → `createcachetable`), поэтому `migrate` в entrypoint / `update-all` / `start.ps1` / тестах делает всё сам | бэкенд — БД; после неудачных входов счётчик лежит в таблице и виден из другого объекта кэша («второй воркер»); лимиты входа и 2FA по-прежнему срабатывают | Отдельный шаг `createcachetable` в entrypoint не нужен (и не добавляю): он внутри `migrate`. `incr` в БД-кэше не атомарен — при одновременных запросах счётчик может недосчитать 1–2 попытки |
| Б5 | Нет (`mcp_server.BearerAuth`, `:90-97` — только лог процесса) | — | `McpCallLog.user` → nullable (миграция); строка `tool="unauthorized"`, `note` = IP + метод + путь, `detail` = «нет токена» / «неверный токен», без тел; не больше `MCP_UNAUTH_LOG_PER_MINUTE` (10) строк в минуту; запросы healthcheck (loopback без заголовка) не пишутся; `/claude-log/` показывает их суперпользователю с пометкой | 401 → строка в журнале; 11-й запрос за минуту не пишется; healthcheck не пишется; тело/токен в журнал не попадают; обычный пользователь чужих строк не видит | Ещё один COUNT на каждый 401; очистка по возрасту общая |
| Б6 | Частично: пути в REST уже NFC (`clean_rel`, `_validate_name`); **не** NFC — `title` в `POST /notes {title…}` и в `notes_service._validate_title/_validate_folder` (создаётся файл NFD, который потом не открыть по API); заметки, уже лежащие в NFD (iOS), по NFC-пути дают 404 | — | (а) `_validate_title`/`_validate_folder`/новое имя в `rename_note` → NFC (сайт, REST, MCP, агент); (б) `notes_service.disk_rel(root, rel)`: если NFC-пути нет, а на диске есть имя, равное ему после NFC, — работаем с ним (чтение, PUT, PATCH, DELETE, append, MCP) | NFD-`title` → файл с NFC-именем, читается; заметка с NFD-именем на диске читается/правится по NFC-пути, в git меняется именно она, двойник не создаётся | (б) срабатывает только там, где раньше был 404 → контракт не задет |
| Б7 | Нет | `dataview.execute` (`dataview.py:386-392`): 2 с на блок; `render._dataview_block` (`render.py:158`) | Общий срок на заметку `dataview.NOTE_TIME_LIMIT` (6 с) в `_Ctx`, общий для встроенных заметок; блок получает `min(срок блока, срок заметки)`; когда срок вышел — в оставшихся блоках «Лимит времени Dataview на заметку исчерпан…» + исходный запрос | 5 блоков по «1 с» при лимите 2,5 с → первые выполнены, остальные с сообщением; обычная заметка — как раньше | — |
| Б8 | **Нет, и хуже:** (1) правки из Obsidian (git pull) не попадают в индекс, пока жив кэш сессии (`rag_engine.py:436-448`); (2) проверено пробой: при каждой новой сессии `_open_index` (`:354-358`) вызывает `refresh_ref_docs` на индексе без docstore → **вся база вставляется заново** (2 → 4 → 6 векторов) — дубли в выдаче и полная переиндексация после каждой записи. REST и MCP свои записи переиндексируют (`notes_service._reindex`) — это закреплю тестом | — | Манифест `{путь: [mtime, размер]}` рядом с коллекцией Chroma; `rag_engine.sync_index(user)` сравнивает его с диском и переиндексирует только изменённые/удалённые (`reindex_notes`); вызывается при открытии сессии вместо `refresh_ref_docs`, перед каждым вопросом чата и перед `semantic_search`; нет манифеста при непустой коллекции → разовая пересборка коллекции (убирает накопленные дубли) | счётчик векторов не растёт между сессиями; файл изменён «из Obsidian» при живой сессии → ответ видит новый текст, старого нет; удалённая заметка уходит из индекса; REST PUT / MCP update → `reindex_notes` вызван (закрепление) | Первая сессия после выката один раз пересоберёт индекс (как первичная индексация). Видимость записей Chroma между процессами (web ×2, mcp) проверю отдельно; если не решается малой правкой — в `connector-v2-questions.md` |
| Б9 | **Уже сделано** (Round 2/3): затемнение `#menu-backdrop` (`templates/base.html:31`, `static/js/layout.js`) — тест `tests/e2e/test_e2e_round2.py::test_mobile_menu_backdrop_escape_and_scroll_lock`; Core Matrix до 1279 px — карточки без боковой прокрутки, с 1280 px таблица + `scroll-shadows` — тесты `tests/e2e/test_responsive_round2.py::test_core_matrix_cards_on_tablets_without_scroll` и соседние | — | Не трогаю | существующие | — |

Порядок: Б2, Б3, Б6, Б7 (маленькие) → Б1 → Б4 → Б5 → Б8.

## Не делаю, только описываю в `docs/reports/connector-v2-questions.md`
Удаление `ai_manager/cloudflared.exe`; область `delete` для `DELETE /tasks`; очистка очереди офлайн-захвата при выходе;
запрет Claude писать в «02 - Areas/Finances»; всё по Q-1…Q-9.

## Финальная перепроверка (часть 4)
1. Полный набор (unit + e2e + responsive) на чистой тестовой БД со всеми миграциями; сравнение с исходным.
2. `tests/test_api_contract.py` зелёный, `git diff main -- docs/link2note/contract` пуст.
3. `tests/test_mcp_connector.py::test_full_scenario_over_http`: создать с шапкой → дописать под заголовок →
   точечно поправить → переименовать → ссылки обновились → архивировать → задача → срок → закрыть → открыть;
   в истории тестового хранилища по одному коммиту на шаг, без дублей текста.
4. `tests/test_mcp_compat.py` — старые вызовы 10 инструментов.
5. Diff против `main`: нет секретов, `.env`, дампов, файлов `sudoku`.
6. Независимый субагент: вся ветка против задания.

## Миграции и деплой
- `core/migrations/0015_*` (таблица кэша, Б4), `0016_*` (`McpCallLog.user` nullable, Б5) — применяются обычным
  `migrate` в entrypoint (`update-all`). Ручных шагов нет.
- Новые необязательные переменные: `API_LOG_KEEP_DAYS`, `MCP_UNAUTH_LOG_PER_MINUTE`.
