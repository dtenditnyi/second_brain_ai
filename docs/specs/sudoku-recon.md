# Разведка проекта для раздела «Судоку»

Дата: 2026-12-25. Только чтение. Пути — от корня репозитория. Сначала выводы по пунктам части 1
промпта (каждый со ссылкой на файл и строки), ниже — два подробных приложения: А (бэкенд) и Б (фронтенд и
браузерные тесты), собранные субагентами.

## Выводы

### 1. Как подключить приложение `sudoku`, почти не трогая `core`
- `ai_manager/ai_manager/settings.py:134-142` — `INSTALLED_APPS`; добавить `'sudoku'` после `'core'` (строка 141).
  `settings_local.py` и `settings_test.py` делают `from .settings import *`, отдельной правки не нужно.
- `ai_manager/ai_manager/urls.py:26` — рядом с `path('', include('core.urls'))` добавить
  `path('sudoku/', include('sudoku.urls'))`. В `core/urls.py` (плоский список, строки 8-107) ничего на `sudoku/` нет.
- Новые настройки (`SUDOKU_REPORT_FOLDER` и др.) — отдельным блоком в конце `settings.py`, по образцу
  `settings.py:312` (`TASKS_NOTE_PATH = os.getenv(...) or '…'`) и `settings.py:331` (`WEEKLY_ROOT`).
- Миграции — свои: `ai_manager/sudoku/migrations/0001_initial.py`; применяются входной точкой web
  (`docker/entrypoint.sh:38`) и `start.ps1:261`.
- **Шаблоны и JS — в общих папках проекта, а не в папке приложения:** `ai_manager/templates/sudoku/`
  и `ai_manager/static/js/sudoku_*.js`. Причина: Tailwind (`static/css/input.css:3-5`) и CSS-стадия
  `Dockerfile:13-15` видят только `static`, `templates`, `core`; `Dockerfile` менять нельзя.
- Тесты — только в `ai_manager/tests/` (`pytest.ini`: `testpaths = tests`; `.dockerignore` исключает эту папку).
- `DEFAULT_AUTO_FIELD = BigAutoField` (`settings.py:254`); `JSONField` работает и на Postgres, и на SQLite.

### 2. Вход и ограничение доступа
- Глобального middleware нет: каждая закрытая страница и JSON-адрес помечены
  `@login_required(login_url='login')` (пример: `core/views/vault_views.py:228-233`). Аноним получает 302 на `/login/?next=…`.
- 2FA: второй шаг в `core/views/auth.py:77-162`; `login()` вызывается только после него, поэтому `login_required` достаточно.
- JSON: тело читает `parse_json_body` (`core/views/utils.py:19-29`); ответы `{"status":"ok",…}` /
  `{"status":"error","msg":…}` (`core/views/notes_api.py:10-11`). Готового 403 нет — для отказа в подсказке
  подходит тот же формат со статусом 403.
- **Тяжёлый импорт:** `core.views.*` тянет `core.rag_engine` (llama_index, chromadb). В сервисах судоку,
  MCP-инструментах и команде планировщика импортировать только лёгкие модули: `core.models`, `core.paths`,
  `core.vault_writer`, `core.notes_service`, `core.tasks_service`, `core.frontmatter`.
  Во view страниц судоку `core.views.utils.get_user_config` использовать можно (веб-процесс и так всё загрузил).

### 3. Layout, sidebar, темы, компоненты, JS
- `templates/base.html` — блоки только `title` (12), `mobile_title` (38), `content` (42-43); блока для скриптов нет,
  скрипт страницы ставится в конец `content`. Тема берётся из переменной `config`, которую **каждый view
  передаёт сам** (`base.html:2`, `core/views/utils.py:7`) вместе с `active_page`.
- Тело не прокручивается (`base.html:25`), прокрутка — в `#main-content` (`base.html:33`, flex-колонка).
  Страница на всю высоту без прокрутки — как чат: `<main class="flex-1 min-h-0 overflow-hidden …">` (`ai-chat.html:13`).
- Мобильная шапка (`base.html:34-39`) — 73 px; на 390×844 под игру остаётся ≈ 771 px.
- Sidebar: `templates/sidebar.html:17` (общие классы `base/on/off`), пункт-образец — строка 23 (Tasks);
  «Судоку» вставить между 23 и 24 с `active == 'sudoku'`.
- Темы: `data-theme` / `data-accent` на `<html>`; `cyberpunk` (тёмная, `input.css:20-60`) и `light` (`input.css:63-80`);
  акценты `input.css:83-106`. Токены Tailwind — `input.css:108-125` (`text-fg`, `text-soft`, `text-muted`,
  `bg-accent/10`, `border-line`, `text-danger` …).
- Компоненты: `.btn` и варианты `input.css:238-302`, `.icon-btn` 303-316, `.badge` 319-338, `.alert` 341-349,
  `.modal-overlay` / `.modal-panel` 352-384, `.glass-card` 176-186, `.empty-state` 387-403. Переключателя,
  выпадающего меню, общего toast и табов **нет**. Иконки — эмодзи и текстовые символы, шрифт — системный.
- JS: обычные скрипты без модулей; `window.jsonHeaders()` и `window.getCsrfToken()` — `static/js/csrf.js:6-16`;
  образец `postJson` — `static/js/weekly.js:8-13`; данные в JS — через `json_script` (`vault/weekly.html:65`).
  Ключи localStorage — с префиксом `sb-` и id пользователя из `body[data-uid]`.
- Глобальные клавиши: только Ctrl/⌘+K (`vault_nav.js:93-98`) и Esc при открытом меню (`layout.js:53-55`) —
  с цифрами, стрелками, N, Backspace, Ctrl+Z не конфликтуют.

### 4. Страница настроек
- Рендер: `settings_view` (`core/views/pages.py:200-216`), сохранение основного блока — один JSON POST на
  `/api/save-settings/` (`core/views/api.py:60-183`, `static/js/settings.js:47-101`). Через него судоку не сохранять.
- Независимые блоки уже есть: API tokens (`templates/settings.html:165-214`) и 2FA (`217-246`) — у каждого
  свой JS и свои адреса. Блок «Судоку» — третьим `<section>` во второй сетке, после строки 246;
  скрипт — рядом со строкой 253.
- Чтобы не менять `core/views/pages.py`, начальное состояние блока отдаёт тег шаблона приложения
  (`sudoku/templatetags/`), сохранение — `POST /sudoku/api/settings/`, хранение — своя модель `SudokuSettings`.
- Чекбоксы: образец с описанием — `settings.html:142-146` (`label.flex.items-start.gap-3.min-h-11`).
  Страница настроек входит в общие тесты переполнения, зон касания 44 px и контраста — новые метки должны им соответствовать.
  `tests/e2e/test_e2e_errors.py:21` берёт последнюю кнопку в `.settings-container` — в первую сетку кнопок не добавлять.

### 5. Планировщик
- `docker-compose.yml:78-86` — сервис `scheduler`: `command: ["scheduler", "sync_tasks", "--all", "--if-stale"]`.
- `docker/entrypoint.sh:51-59` — роль `scheduler` запускает **одну** команду и дописывает `--loop $TASKS_SYNC_INTERVAL` (60 с).
- Минимальная правка: второй сервис compose на той же роли (`command: ["scheduler", "sudoku_tick"]`),
  `entrypoint.sh` не меняется. Команда должна принимать `--loop SECONDS`; цикл — по образцу
  `core/management/commands/sync_tasks.py:32-47`.
- Тесты, которые это держат: `tests/acceptance/test_round3.py:709-726` (у сервисов есть `restart` и `logging`,
  в команде `scheduler` остаётся `sync_tasks`), `:907-917` (`docker compose config --quiet`),
  `tests/test_round3_regressions.py:189-196` (команда планировщика не импортирует torch / rag_engine) — такой же
  тест нужен для `sudoku_tick`.

### 6. Запись в Obsidian
- Единственный путь: `core/vault_writer.py:284-310` `vault_apply(user, operation, message)` — блокировка → pull →
  операция → `safe_path` → commit → push, повтор при конфликте (операция должна быть идемпотентной).
- Готовой функции «создать или обновить заметку» нет; образец своей операции — `core/weekly.py:199-216`,
  `core/tasks_service.py:60-84`. Путь проверяет `notes_service.md_path` (`core/notes_service.py:63-70`).
- Хранилище не подключено → `tasks_service.vault_configured(user)` (`core/tasks_service.py:44-45`) проверить заранее.
- Теги: `tasks_md.validate_tags` (`core/tasks_md.py:220-230`), список — `settings.py:333-335`; **`games` в списке уже есть**.
- Переиндексация (`notes_service._reindex`) в процессе планировщика не вызывается: она грузит модель эмбеддингов
  (+0,5–1 ГБ ОЗУ, `docs/CLAUDE_CONNECTOR.md:60`). Чат подхватит заметку при следующем обновлении индекса.
- Стандартный frontmatter — `core/notes_service.py:372-373`.

### 7. MCP
- `core/mcp_server.py:50` — объект `mcp`; аннотации `READ` (52-54); обёртка `_call(ctx, tool, note, fn, write=False)`
  (175-203): авторизация по заголовку (область `claude`), лимит по `McpCallLog` (114-121), журнал (143-153).
  Образец инструмента чтения — `read_note` (261-268). Ошибки: `ToolError` / `ValueError` доходят до клиента текстом.
- Регистрация судоку — одной строкой перед `build_app` (`core/mcp_server.py:431`).
- Тесты: `tests/test_mcp_connector.py:237-262` — настоящий uvicorn + `mcp.Client`.
- **Существующий тест закрепляет точный список из 10 инструментов** (`tests/test_mcp_connector.py:276-277`):
  после регистрации трёх `sudoku_*` список нужно дополнить (см. «Отклонения» в плане).
- В `docs/CLAUDE_CONNECTOR.md` таблицы инструментов нет: перечень — абзацем в строках 15-18, «10 инструментов» — строка 130.
- В соседней папке `second_brain_ai-b` идёт ветка `feature/connector-v2` — правки в `core/mcp_server.py`,
  `tests/test_mcp_connector.py`, `docs/CLAUDE_CONNECTOR.md` держать минимальными, чтобы слияние было простым.

### 8. Тесты
- `ai_manager/pytest.ini`: `settings_test` (SQLite в памяти), маркеры `e2e`, `responsive`; Edge через `--browser-channel msedge`.
- `tests/conftest.py`: автофикстуры `isolated_vault` (37-50) и `no_external_network` (53-75, git заблокирован);
  `user`, `auth_client`, `post_json` (101-134).
- Хранилище в тестах: `tests/vault_helpers.py:61-103` (bare-репозиторий во временной папке) + фикстура `real_git`
  в самом модуле теста (образец `tests/acceptance/test_round4.py:29-57`).
- E2E: `tests/e2e/conftest.py` — `e2e_user`, `logged_page`, `login()`, `browser_errors` (ловит любые ответы ≥ 400);
  переиспользование в другой папке — `tests/acceptance/conftest.py:2`. Отключение сети —
  `page.context.set_offline(True)` (`tests/acceptance/test_round5.py:152-165`).
- Скриншоты: `tests/e2e/test_screenshots.py` + `responsive_helpers.SHOT_SIZES` — только для страниц из общего
  списка `PAGES`. Страницы судоку в `PAGES` не добавляются (поле 9×9 не может иметь клетки 44 px на телефоне),
  у них свои тесты и свои скриншоты в `docs/reports/sudoku/`. Метрики — `METRICS_JS` (`responsive_helpers.py:70-112`).
- Все списки страниц в тестах явные — `/sudoku/` сам никуда не попадёт; пункт меню и блок настроек проверяются
  существующими тестами автоматически.
- `tests/acceptance/test_round3.py:769-777` — `manage.py check --deploy` без предупреждений: новое приложение не должно их добавить.

### 9. CSP, CSRF, service worker
- CSP: `settings.py:353-368` — `script-src 'self' + nonce`, `connect-src 'self'`, `style-src 'self' 'unsafe-inline'`.
  Inline-обработчики запрещены; `json_script` nonce не требует.
- CSRF на JSON-адресах включён: заголовок `X-CSRFToken` из `window.jsonHeaders()`.
- Service worker (`static/js/sw.js:86-98`): не-GET не трогает; перехватывает только `/static/*`
  (stale-while-revalidate), `/api/get-note/` и переходы на `/`, `/notes/`, `/weekly/`, `/tasks/`.
  **`/sudoku/…` и `/sudoku/api/…` не кэшируются** — править `sw.js` не нужно. Единственная тонкость: после деплоя
  изменённый JS один раз отдаётся старым; решается версией в адресе скрипта (`?v=N`), без правки `sw.js`.
- Плашка «Нет сети» (`base.html:47-49`, `input.css:866`) ложится поверх низа экрана — на странице игры её нужно
  учитывать (там цифровая панель).

### 10. Линтер и форматтер
- **Нет никаких**: ни конфигов (pyproject, flake8, ruff, eslint, prettier), ни установленных инструментов, ни CI.
- «Линтер зелёный» в этой работе = `manage.py check`, `manage.py check --deploy` (есть тест),
  `python -m compileall` по новому коду и `makemigrations --check`. Новые зависимости ради линтера не ставлю.

### 11. Прочее, что влияет на план
- `TIME_ZONE='UTC'` (`settings.py:220-226`), контейнеры живут в `Europe/Bucharest`. «Воскресенье 20:00 по Бухаресту»
  и границы недели считаются через явную зону (`zoneinfo`), а не через `timezone.localdate()`.
- Кэш Django — на процесс (нет `CACHES`), воркеров gunicorn два: состояние партии хранить только в базе.
- `core/admin.py` пуст — модели в админке не регистрируются, образца нет.
- Обязательный 44-пиксельный минимум у `.btn` на телефонах (`input.css:565-574`, `617-622`) — кнопки цифровой панели
  делаются своим классом, не `.btn`.

---

# Приложение А. Бэкенд (отчёт субагента)

# Backend reconnaissance for the `sudoku` app — Second Brain AI

Repo root: `<корень репозитория>`. All paths below are relative to it; Django code is in `ai_manager\`. Nothing was modified, no tests were run, `.env` was not read.

## 0. Things to decide before coding

1. **One existing test breaks when MCP tools are added.** `ai_manager/tests/test_mcp_connector.py:276-277` asserts the exact sorted list of 10 tool names from `client.list_tools()`. Any new tool on the shared `mcp` object fails it. Extending the expected list is unavoidable, but it conflicts with "don't change other sections' tests".
2. **Tailwind and Docker only see `ai_manager/templates`, `ai_manager/static/js` and `ai_manager/core`.**
   - `ai_manager/static/css/input.css:3-5` has `@source "../../templates"; "../../core/templates"; "../js"`.
   - The Dockerfile CSS stage copies only `static`, `templates`, `core` (`Dockerfile:13-15`) and overwrites the committed `styles.css` (`Dockerfile:52`).
   - Put sudoku templates in `ai_manager/templates/sudoku/` and JS in `ai_manager/static/js/`. From `ai_manager/sudoku/templates|static`, utility classes used only there would be missing in the prod CSS, and `Dockerfile` is not on the allowed-to-edit list.
3. **No linter exists** (§9). "Linter green" can only mean `manage.py check`, `check --deploy` and compile.
4. **There is no create-or-update-note function.** Use `vault_writer.vault_apply` with your own operation closure (§5).
5. **The scheduler entrypoint runs exactly one command and appends `--loop N`.** The cheapest hook is a second compose service reusing the `scheduler` role (§4).
6. **`UserSettings` lives in `core/models.py`,** which is not on the allowed list. Sudoku prefs need their own model in the sudoku app.
7. **A second worktree exists:** `../second_brain_ai-b` on `feature/connector-v2`. So far it has only docs commits, but the name suggests it will touch `core/mcp_server.py`, `tests/test_mcp_connector.py` and `docs/CLAUDE_CONNECTOR.md`. Keep the sudoku diff in those files to a couple of lines.
8. **The working tree already has an uncommitted change** in `ai_manager/static/css/styles.css` (1 line), present before any sudoku work.

## 1. App wiring

### Settings modules
There are three: `ai_manager/ai_manager/settings.py` (prod), `settings_local.py`, `settings_test.py`. Both of the others do `from .settings import *`, so a change in `settings.py` propagates.

| Item | Location | Value |
|---|---|---|
| `INSTALLED_APPS` | `settings.py:134-142` | Django contrib apps + `'core'`. Add `'sudoku',` after line 141. |
| `MIDDLEWARE` | `settings.py:145-154` | Security, WhiteNoise, Session, Common, Csrf, Auth, Messages, XFrame |
| CSP middleware | `settings.py:371` | `MIDDLEWARE.insert(1,'django.middleware.csp.ContentSecurityPolicyMiddleware')` |
| Test middleware | `settings_test.py:42` | prepends `tests.serial_middleware.SerialRequestsMiddleware` |
| `TEMPLATES` | `settings.py:159-173` | `'DIRS': [os.path.join(BASE_DIR, 'templates')]`, `'APP_DIRS': True` |
| Extra context processors | `settings.py:372-373` | `django.template.context_processors.csp` (gives `{{ csp_nonce }}`), `core.views.utils.registration_context` |
| Static | `settings.py:232-249` | `STATIC_URL='static/'`, `STATIC_ROOT=BASE_DIR/'staticfiles'`, `STATICFILES_DIRS=[BASE_DIR/'static']`, storage `whitenoise.storage.CompressedStaticFilesStorage` (no manifest or hashing) |
| WhiteNoise | `settings.py:256, 259` | `WHITENOISE_MANIFEST_STRICT=False`, `WHITENOISE_MAX_AGE` default 60 s |
| `DATABASES` | `settings.py:181-195` | PostgreSQL from env; `DB_ENGINE=sqlite` switches to in-memory SQLite |
| Local DB | `settings_local.py:24-29` | SQLite file `audit_copy_db.sqlite3`, `DEBUG=True` (line 22) |
| Test DB | `settings_test.py:14-19` | SQLite `:memory:` |
| Locale | `settings.py:220-226` | `LANGUAGE_CODE='en-us'`, `TIME_ZONE='UTC'`, `USE_I18N=True`, `USE_TZ=True` |
| Auto field | `settings.py:254` | `DEFAULT_AUTO_FIELD='django.db.models.BigAutoField'` |

Not set anywhere: `LOGIN_URL`, `CACHES` (so default per-process LocMemCache), `STATICFILES_FINDERS` (so defaults, including `AppDirectoriesFinder`).

`settings_test.py` also sets MD5 hasher (33), null logging (21-31), `SECURE_SSL_REDIRECT=False` (36), `VAULT_GIT_PROTOCOLS='https:file'` (45), `REGISTRATION_OPEN=True` (47). `DEBUG` stays False in tests.

### Env helpers and where a new setting goes
- `load_dotenv()` at `settings.py:18,21`.
- `_env_list(name, default)` at `settings.py:105-109` (comma list).
- `_env_int(name, default)` at `settings.py:266-270`.
- Strings use `os.getenv('X') or 'default'`; bools use `os.getenv('X', 'False') == 'True'`.
- Convention for `SUDOKU_REPORT_FOLDER`: a new commented block at the end of `settings.py` (after line 384), written like `settings.py:312` (`TASKS_NOTE_PATH = os.getenv('TASKS_NOTE_PATH') or '01 - Projects/…'`) or `settings.py:331` (`WEEKLY_ROOT = os.getenv('WEEKLY_ROOT') or '06 - Daily'`).
- Env vars are documented in `.env.example` (e.g. lines 74-78, 96-98, 116-120). That file is tracked and is not `.env`, but it is not explicitly on your allowed-to-edit list.

### `ALLOWED_TAGS`
- Defined at `settings.py:333-335`; the default list includes `games`.
- Pushed into the pure parser at app start: `core/apps.py:9-13` calls `tasks_md.configure_allowed_tags(...)` (`core/tasks_md.py:31-34`), which rebinds the module global `tasks_md.ALLOWED_TAGS` (`tasks_md.py:28`). Always read it as `tasks_md.ALLOWED_TAGS`, never `from core.tasks_md import ALLOWED_TAGS`.
- Validator: `tasks_md.validate_tags(tags)` at `core/tasks_md.py:220-230`. It strips `#`, de-duplicates, and raises `ValueError("Тег «x» не разрешён…")`.
- Callers: `notes_service.create_note` (`core/notes_service.py:383`), `tasks_service.add_task` / `update_task` (`core/tasks_service.py:231, 277`), `api_v1.check_content` for digest notes only (`core/api_v1.py:393-396`), tasks page context (`core/views/pages.py:177`), agent prompt (`core/agent.py:74`).
- Tags are not validated on raw writes (`vault_apply`, `notes_service.create_raw`, `save_note`). A report note written that way must use an allowed tag by convention, or call `validate_tags` itself.

### URLs
- Root `ai_manager/ai_manager/urls.py:20-27`:
  ```python
  urlpatterns = [
      path('admin/login/', admin_login_redirect),
      path('admin/', admin.site.urls),
      path('', include('core.urls')),          # line 26
  ]
  ```
  Add `path('sudoku/', include('sudoku.urls')),` next to line 26. `include` is already imported at line 6. Order does not matter: `core/urls.py` has no catch-all outside `api/v1/notes/…`.
- `ai_manager/core/urls.py:8-107` is a flat list with no `app_name`; names are global (`'home'`, `'settings'`, `'weekly'`). The sidebar uses `{% url 'home' %}`.
- Free prefixes: nothing in core starts with `sudoku/`. Session JSON APIs live under `api/...`, token REST under `api/v1/...`.

### Migrations
- `ai_manager/core/migrations/0001_initial.py … 0014_mcp_connector.py`, linear, named per round. The header of `0014` says "Generated by Django 6.1".
- A new app gets its own `ai_manager/sudoku/migrations/0001_initial.py`.
- Applied by the entrypoint web role (`docker/entrypoint.sh:38`) and by `start.ps1:261` on the local SQLite copy.
- No test runs `makemigrations --check`.

### Templates and static
- **Templates:** existing ones are all in `ai_manager/templates/` (`base.html`, `sidebar.html`, pages, `vault/`, `partials/`, `registration/`). App-dir templates and templatetags would load because `APP_DIRS=True`, but see §0 item 2.
- **Static in an app's `static/` dir:**
  - Local `runserver` and pytest `live_server`: found via the default `AppDirectoriesFinder`. This is inferred from the default finders and `test_debug_static.py:37-48`; I did not run it.
  - Prod: `collectstatic --noinput` (`docker/entrypoint.sh:39`) collects it, since `COPY ai_manager ./ai_manager` (`Dockerfile:51`) ships the whole tree.
  - Plain Django test client: `/static/…` is served only from `STATIC_ROOT`.
  - So app static works technically; only Tailwind scanning argues for `ai_manager/static/js/`.
- `.dockerignore` excludes `ai_manager/tests/`. `pytest.ini` has `testpaths = tests`, so sudoku tests must live in `ai_manager/tests/` (e.g. `tests/test_sudoku_*.py`); tests placed in `ai_manager/sudoku/tests/` would not be collected and would ship in the image.

## 2. Auth and access

- **No global login middleware.** Every private view has `@login_required(login_url='login')`. Anonymous requests get 302 to `/login/?next=…`, JSON endpoints included (`tests/test_pages.py:18-22`).
- **2FA:** `core/views/auth.py:77-115`. With `totp_enabled`, the password step only stores `request.session['sb_2fa_pending']` (lines 95-99); `login()` happens in `login_2fa_view` (136-162). `login_required` is therefore sufficient.
- **Admin-only:** `@user_passes_test(lambda u: u.is_superuser, login_url='login')` (`core/views/admin.py:12`).
- **Typical page view** (`core/views/vault_views.py:206-207, 228-233`):
  ```python
  def _page(request, template, active, **extra):
      return render(request, template, {"active_page": active, "config": get_user_config(request.user), **extra})

  @login_required(login_url='login')
  def weekly_page(request): ...
  ```
  `base.html` needs `config` (`base.html:2`, theme/accent) and `active_page` (`base.html:29`, passed to the sidebar as `active`).
- **Typical JSON view** (`core/views/notes_api.py`):
  ```python
  def _error(status, message, **extra):                       # :10-11
      return JsonResponse({"status": "error", "msg": message, **extra}, status=status)
  def _post(request):                                         # :28-34 → (data, None) | (None, 405/400 response)
  @login_required(login_url='login')
  def notes_save(request):                                    # :55-61
      data, error = _post(request)
      if error: return error
      return _handle(lambda: JsonResponse({"status": "ok", **notes_service.save_note(...)}))
  ```
  `_handle(fn)` (`notes_api.py:14-25`) maps `NoteConflict` to 409, `NoteError` to its status, `ValueError` to 400, `VaultError` to 503 (offline) or 409. `core/views/security.py:7` and `vault_views.py:20` reuse `_error` / `_post` by import.
- **Error format:** session APIs return `{"status": "error", "msg": "…"}` with 400/404/405/409/503; success is `{"status": "ok", …}`. `error_response` exists only in `core/api_v1.py:57-62` for the token REST API (`{"error": {"code","message","retryable"}}`); it is not for session endpoints. No 403 helper exists; for a refused hint, `_error(403, "…")` fits the convention.
- **JSON body:** `parse_json_body(request)` at `core/views/utils.py:19-29` returns a dict, or `None` for malformed or non-object bodies.
- **CSRF:** enforced on session JSON endpoints.
  - `<meta name="csrf-token">` is at `templates/base.html:13`.
  - `window.jsonHeaders()` at `static/js/csrf.js:14-16` sends `X-CSRFToken`.
  - `@csrf_exempt` appears only in `core/api_v1.py:273`.
  - The Django test client does not enforce CSRF unless `Client(enforce_csrf_checks=True)` (example: `tests/test_admin_matrix.py:90-95`).
- **Rate limiting:** no generic helper for session views. Existing ones:
  - login throttling via cache (`core/views/auth.py:47-71`);
  - REST `_rate_limit(token)` via `ApiCallLog` (`core/api_v1.py:90-101`);
  - MCP `_rate_limit(token)` via `McpCallLog` (`core/mcp_server.py:114-121`).

## 3. Settings page (backend)

- **Render:** `settings_view` at `core/views/pages.py:200-216`, GET only. Context: `config` (the `UserSettings` row), `has_github_token`, `default_tasks_note_path`, `models`, `claude_models`, `claude_available`, `default_claude_model`, `api_tokens`, `token_scopes`. There is no `<form>`.
- **Save:** fetch JSON POST to `/api/save-settings/` from `static/js/settings.js:47-75`, handled by `api_save_settings` (`core/views/api.py:60-183`, `@transaction.atomic`).
  - It reads a fixed set of keys (`settings.js:54-68`); unknown keys are ignored.
  - It validates everything first, then `settings.save()` (line 174), and always calls `rag_engine.reset_chat_engine` (line 181).
  - Do not route sudoku prefs through it.
- **Template layout** (`templates/settings.html`):
  - First grid: Profile (20-35), Appearance (38-70), AI (73-156), then status and "Save System Configuration" button (158-159).
  - Second grid (163-247): API tokens (165-214) and 2FA (217-246). These are independent blocks, each saved by its own JS and endpoints: `api_tokens.js` → `/api/tokens/*`, `twofa.js` → `/api/2fa/*`.
  - Scripts at 251-253.
- **Existing pattern for an independent block:** `<section … id="twofa-section" data-enabled="{{ config.totp_enabled|yesno:'1,0' }}">` (`settings.html:217`), an IIFE in `static/js/twofa.js:2-13` with a local `call(url, body)` using `window.jsonHeaders()`, and views in `core/views/security.py`.
- **Smallest «Судоку» block:**
  1. A new `<section>` inside the second grid (after `settings.html:246`).
  2. A `<script src="{% static 'js/sudoku_settings.js' %}">` after line 253.
  3. Initial state without touching `core/views/pages.py`: either an inclusion or simple tag from `sudoku/templatetags/` (its template under `ai_manager/templates/sudoku/`), or a JS GET to a sudoku endpoint on load.
  4. Save through a sudoku endpoint, e.g. `POST /sudoku/api/settings/`.
  5. Storage in a sudoku-owned model (OneToOne to `User`, lazy `get_or_create`).
- **`UserSettings`** (`core/models.py:51-95`): `user` (OneToOne, `related_name='settings'`), `display_name`, `theme`, `accent_color`, `ai_strategy`, `temperature`, `github_repo_url`, `github_token` (encrypted), `last_model_used`, `last_model_at`, `tasks_note_path`, `tasks_last_sync`, `tasks_sync_error`, `cloud_provider`, `claude_model`, `agent_auto_apply_additions`, `totp_enabled`, `totp_secret` (encrypted), `totp_backup_codes` (JSON), `totp_last_step`, `favorite_notes` (JSON).

## 4. Scheduler

- **Compose** (`docker-compose.yml:78-86`):
  ```yaml
  scheduler:
    <<: *app
    command: ["scheduler", "sync_tasks", "--all", "--if-stale"]
    depends_on: { db: service_healthy, web: service_healthy }
  ```
  The `x-app` anchor (lines 17-37) supplies image, env_file, `TZ: Europe/Bucharest`, volumes, `restart: unless-stopped`, logging.
- **Entrypoint roles** (`docker/entrypoint.sh:35-63`): `web` (migrate, collectstatic, gunicorn), `mcp` (uvicorn), `scheduler`, anything else is `exec "$@"`. The scheduler branch (51-59):
  ```bash
  scheduler)
      shift
      wait_for_db
      interval="${TASKS_SYNC_INTERVAL:-60}"
      ...
      exec python manage.py "$@" --loop "$interval"
  ```
  It runs one management command as one long-lived process and always appends `--loop <TASKS_SYNC_INTERVAL>`. Env vars: `TASKS_SYNC_INTERVAL` (default 60, also `settings.py:313`) and `DB_WAIT_SECONDS` (line 12, default 120).
- **Minimal hook, no entrypoint change:** add a service after `docker-compose.yml:86`:
  ```yaml
  sudoku-scheduler:
    <<: *app
    command: ["scheduler", "<sudoku_command>", "--all"]
    depends_on: (same as scheduler)
  ```
  The command must accept `--loop SECONDS` and wakes every `TASKS_SYNC_INTERVAL` seconds, so each round must be cheap and idempotent (e.g. "is there a finished week without a report?"). Copy the loop from `sync_tasks.py:32-47`.
- **Alternative:** edit `entrypoint.sh:58`. `.gitattributes` forces LF for `docker/*`. Pinned by tests:
  - `tests/acceptance/test_round3.py:729-734`: needs `set -euo pipefail`, `migrate --noinput`, `collectstatic --noinput`, `gunicorn`, in that order.
  - `test_round3.py:709-726`: services `db/web/scheduler/tunnel` need `restart` and `logging`; `"sync_tasks"` must stay in the scheduler command; no service named `tailwind`.
  - `test_round3.py:907-917`: runs `docker compose … config --quiet` when a docker CLI is on PATH. Docker Desktop is on PATH on this machine, so the compose file must stay valid.
- **Management commands** (`ai_manager/core/management/commands/`):
  - `sync_tasks.py`: options `--user` | `--all`, `--if-stale`, `--loop SECONDS`, hidden `--max-iterations` (`help=argparse_suppress()`, lines 15-16, 30). The loop calls `close_old_connections()`, wraps `_once` in try/except writing to `self.stderr`, then `time.sleep` (32-47). Users are picked with `UserSettings.objects.exclude(github_repo_url="")` (56-57).
  - `export_tasks_to_note.py`: `--user` required, `--dry-run`; raises `CommandError`.
  - `check_vault_urls.py`: `--fix`.
  - Style: plain `BaseCommand`, module docstring with usage, `self.stdout.write` / `self.stderr.write`.
- **Tests to mirror:** `tests/test_round3_regressions.py:199-213` (loop with `--max-iterations`, `time.sleep` monkeypatched) and `:189-196` (a subprocess asserts the scheduler command imports neither `torch`, `llama_index.core` nor `core.rag_engine`).

## 5. Writing to the Obsidian vault

### `core/vault_writer.py`
- **`VaultError(kind, message)`** (40-49). Kinds: `offline | permission | conflict | locked | unsafe | git`. Attributes `.kind`, `.message`. `UnsafePath(VaultError)` (52-54).
- **`safe_path(root, rel) -> Path`** (57-89) rejects: empty or non-string, NUL, trailing slash, absolute or drive paths, `..`, any `:` or control character, parts ending in dot or space, `.git` / `.obsidian` / `.trash` (casefold), Windows reserved names, and symlink escapes. A note name cannot contain a colon.
- **`vault_lock(local_dir, timeout=120)`** (151-153): inter-process file lock on `<notes_dir>.lock`; raises `VaultError("locked")`.
- **`vault_read(user, reader)`** (276-281): lock, pull, `reader(root)`.
- **`vault_apply(user, operation, message, retries=None, with_commit=False)`** (284-310):
  - `operation(root) -> (changed_rel_paths, result)`.
  - Flow: lock, then for up to `VAULT_PUSH_RETRIES`+1 attempts (default 4, `settings.py:314`): pull, run operation, `safe_path` each changed path, commit, push.
  - It retries only on kind `conflict`, re-running the same operation on the fresh state, so the operation must be idempotent.
  - An empty `changed` list means no commit.
  - Returns `result`, or `(result, sha)` with `with_commit=True`.
- **`vault_revert(user, sha)`** (313-340).
- **Pull** (218-249): clone if missing, fetch, `checkout -f -B`, `reset --hard origin/<branch>`, `clean -fd`. The local clone is only a cache.
- Commits are authored as "Second Brain" (30-31).
- **No vault configured:** `_user_repo` (267-273) raises `VaultError("git", "Хранилище не подключено: укажите репозиторий GitHub в Настройках.")`. The kind is the generic `"git"`, so check up front with `tasks_service.vault_configured(user)` (`core/tasks_service.py:44-45`).

### User config and paths
- `get_user_settings(user)` at `core/models.py:319-333` returns the row (recreated if missing). `.github_repo_url` and `.github_token` are decrypted transparently.
- `get_user_paths(user)` at `core/paths.py:11-17` returns `{"notes_dir": <ai_manager>/obsidian_data/user_<id>, "collection_name": "collection_user_<id>"}`. This module is light, with no AI imports.
- `get_user_config(user)` at `core/views/utils.py:7-17` is the template wrapper (settings row, or a guest dict).

### `core/notes_service.py`
- Exceptions: `NoteError(message, status=400)` (39-44), `NoteConflict(current_content, current_sha, diff)` (47-50).
- Helpers: `sha(text)` (53), `md_path(root, rel)` (63-70; `.md` only, wraps `UnsafePath`), `_read(path)` (77), `_norm`.
- `read_note(user, rel)` (156-168) returns `{"path","content","sha"}`; 404 `NoteError` if missing.
- `save_note(user, rel, content, base_sha, queue_offline=True)` (186-220):
  - Conflict check at line 178: `(base_sha or None) != current_sha`.
  - `base_sha=None` creates a missing file; identical content is a no-op.
  - Offline with `queue_offline=True` queues into `VaultOutbox` (kind `"note"`), flushed later by `flush_outbox` (237-276). That is called from task sync (`tasks_service.py:184-186`), i.e. by the scheduler.
  - Commit message is fixed: `"notes: edit {rel} via site"`.
- `create_raw(user, rel, content, message)` (316-326): create only; `NoteError("Такая заметка уже есть.")` if it exists.
- `create_note(user, folder, title, template=None, tags=None, moc=None, content="", today=None)` (379-411): validates title, folder and tags; builds standard frontmatter via `default_note` (370-376); fails if the note exists.
- `append_to_note(user, rel, text, message=None)` (416-433): 404 if missing.
- Also `delete_note`, `rename_note`, `set_task_status`.
- `_reindex(user, changed=(), removed=())` (81-87): lazy `rag_engine.reindex_notes`, never raises.

### Recommended call for a server-side job
There is no ready-made create-or-update. Follow the pattern used by `weekly.this_week` (`core/weekly.py:199-216`), `api_v1.capture_text` (`core/api_v1.py:747-758`) and `tasks_service._note_operation` (`core/tasks_service.py:60-84`):

```python
from core import notes_service
from core.vault_writer import vault_apply, VaultError

def operation(root):
    path = notes_service.md_path(root, rel)
    if notes_service._read(path) == content:
        return [], rel                      # unchanged → no commit
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))
    return [rel], rel

vault_apply(user, operation, "sudoku: weekly report …")   # raises VaultError(kind=…)
```

- Commit-message convention is `"<area>: …"` (`tasks:`, `notes:`, `weekly:`, `claude:`, `site:`, `api:`).
- **Re-indexing:** writers usually follow with `notes_service._reindex(user, changed=[rel])`. In the scheduler process that would import `core.rag_engine` (llama_index, chromadb, embedding model). `docs/CLAUDE_CONNECTOR.md:60` puts the cost at +0.5–1 GB RAM, and the B-38 test guards against it for `sync_tasks`. If skipped, the chat picks the note up on its next index open (`refresh_ref_docs` over the whole vault, `core/rag_engine.py:354-358`). When exactly a chat session is rebuilt was not traced.
- **Offline:** `vault_apply` raises `VaultError("offline")`. A job with its own DB state can simply retry next round.

### Other modules
- **`core/tasks_service.py`:** `tasks_note_path(user)` (40-41), `vault_configured(user)` (44-45), `sync_tasks(user, force=False)` (213-221) returning a status dict (`local|fresh|ok|offline|error`), `add_task`, `update_task`, `delete_task`, `TaskSyncError`.
- **`core/frontmatter.py`:** `split(text)` (46-51), `parse(text)` returns dict or `None` (54-81), `tags_of(meta)` (84-90), `render_value` (93-106), `set_fields(text, values)` (109-131; raises `FrontmatterError(ValueError)` when there is no frontmatter).
- **Standard frontmatter** (`notes_service.py:372-373`): `---\ntags: [a, b]\ntype: note\nstatus: active\ndate: YYYY-MM-DD\naliases: []\n---\n# Title\n\n…\n🔗 [[Главная (Home)]]\n`.
- **`core/weekly.py`** handles the vault's weekly notes under `WEEKLY_ROOT`, not generic calendar utilities.
  - Useful: `monday(day)` (121-122), `week_start(meta)` (67-86), `current_week_note(user, today)` (113-118), `this_week(user, today)` (192-220, find or create), `calendar(user)` (324-331).
  - ISO week is computed inline as `day.isocalendar()[1]`; "today" is `timezone.localdate()`.
  - `api_v1.capture_text(user, text, target="weekly")` (`core/api_v1.py:722-760`) appends a line to the current weekly note.

## 6. MCP connector

File: `ai_manager/core/mcp_server.py`.
- **Server object:** `mcp = MCPServer("Second Brain", instructions=INSTRUCTIONS, version="1.0.0")` (line 50). `INSTRUCTIONS` is at 42-48.
- **Annotations** (52-54):
  ```python
  READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
  WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
  EDIT = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)
  ```
- **Auth:**
  - `token_from_header(header)` (59-67) calls `ApiToken.authenticate` and requires scope `"claude"`.
  - The ASGI wrapper `BearerAuth` (74-98) answers 401 JSON before the SDK sees the request.
  - Each tool re-authenticates inside `_call` from `(ctx.headers or {}).get("authorization", "")` (line 180).
- **`_call(ctx, tool, note, fn, write=False)`** (175-203): closes old DB connections, authenticates, runs `_rate_limit(token)` (114-121; `MCP_RATE_LIMIT_PER_MINUTE`, default 60, counted from `McpCallLog`), checks `check_writable` when `write=True`, runs `fn(token)`, journals via `_log` (143-153), returns the result.
- **Errors:** any exception inside `fn` goes through `_message(error)` (156-172).
  - Passed through as text: `ToolError`, `NoteConflict`, `ApiError`, `NoteError`, `TaskSyncError`, `ValueError`, `VaultError`.
  - Anything else is logged with a traceback and becomes `"Internal error."`.
  - It is re-raised as `ToolError(message)`, which the client sees as `is_error=True`.
  - For sudoku, raise `ToolError` or `ValueError` with a message Claude can act on.
- **Journal model `McpCallLog`** (`core/models.py:274-286`): `token` (FK `ApiToken`, SET_NULL), `user` (FK), `tool` (CharField 40), `note` (CharField 300), `ok`, `detail` (CharField 300), `duration_ms`, `created_at` (indexed); ordering `-id`. Shown at `/claude-log/` (`core/views/pages.py:218-224`). Keep tool names at 40 characters or fewer.
- **Full read-only example** (261-268):
  ```python
  @mcp.tool(annotations=READ)
  def read_note(path: str, ctx: Context) -> dict[str, Any]:
      """Read one note (vault-relative path ending in .md). Returns its Markdown and sha (needed by update_note)."""
      def run(token):
          from . import notes_service
          rel = _clean(path)
          return notes_service.read_note(token.user, rel)
      return _call(ctx, "read_note", path, run)
  ```
- **Pattern rules:**
  - Sync function decorated with `@mcp.tool(annotations=READ)`.
  - The docstring is the tool description.
  - A `ctx: Context` parameter (from `mcp.server.mcpserver`, line 32); typed params with defaults, `Literal[...]` for enums (example line 377).
  - Returns `dict[str, Any]`.
  - Service imports are lazy, inside `run`.
  - Clamp numbers with `_limit(value, low, high)` (227-231).
  - The decorator returns a plain callable: unit tests call `mcp_server.read_note(NOTE, ctx=Ctx(raw))` directly.
- **Registering from another module:** the smallest edit is one import or registration line in `core/mcp_server.py` placed after `_call`, `READ` and `mcp` are defined (e.g. just above `build_app`, line 431). The module has `from __future__ import annotations` (line 15). Whether the SDK resolves the `Context` annotation correctly for tools defined in another module was not verified.
- **App:** `build_app()` (433-441) builds `TransportSecuritySettings` (hosts from `ALLOWED_HOSTS`, origins from `MCP_ALLOWED_ORIGINS`), then `mcp.streamable_http_app(streamable_http_path="/mcp", json_response=True, stateless_http=True, …)` wrapped in `BearerAuth`.
- **`ai_manager/ai_manager/mcp_asgi.py`** (11 lines): `django.setup()`, then `from core.mcp_server import build_app; app = build_app()`. It is a separate process: compose service `mcp` (`docker-compose.yml:91-114`, `DB_CONN_MAX_AGE: "0"`), entrypoint `uvicorn ai_manager.mcp_asgi:app --port 8001 --workers 1` (`docker/entrypoint.sh:49`).
- **`docs/CLAUDE_CONNECTOR.md` has no tool table.** Tools are a prose bullet at lines 15-18. "Claude покажет 10 инструментов" is at line 130; the write-tool permission advice at 133-134; the env table at 55-60; the troubleshooting table at 157-165. The doc does not say how to make claude.ai pick up newly added tools on an existing connector — unknown from the repo.

## 7. Tests

- **`ai_manager/pytest.ini`** (11 lines): `DJANGO_SETTINGS_MODULE = ai_manager.settings_test`, `testpaths = tests`, `python_files = test_*.py`, `addopts = -p no:cacheprovider --browser-channel msedge` (needs pytest-playwright installed), markers `e2e`, `responsive`, `characterization`.

- **`tests/conftest.py` fixtures:**

  | Fixture | Lines | Purpose |
  |---|---|---|
  | (module level) | 17-32 | sets `DJANGO_ALLOW_ASYNC_UNSAFE`; stubs `llama_index.embeddings.huggingface` before Django imports views |
  | `isolated_vault` (autouse) | 37-50 | points `rag_engine.BASE_DIR`, `paths.BASE_DIR`, `rag_engine.DB_DIR` at `tmp_path/app`; returns that base. Imports `core.rag_engine` for every test. |
  | `no_external_network` (autouse) | 53-75 | replaces `git_sync.Repo` and `vault_writer.Repo` with a class that raises; `rag_engine.requests.get` raises `ConnectionError` |
  | `write_note` / `note_writer` | 78-90 | writes `<name>.md` into the temp vault, no git |
  | `password` | 93-98 | `PASSWORD = "Str0ng-Pass-123!"` |
  | `user`, `other_user`, `superuser` | 101-113 | alice, bob, root |
  | `auth_client`, `admin_client_` | 116-125 | `force_login` clients |
  | `post_json` | 128-134 | `post_json(client, url, payload=None, raw=None)` |

- **`tests/vault_helpers.py`:**
  - `FIXTURE_VAULT` (20-52) is a small PARA vault including `TASKS_NOTE`, a weekly note under `06 - Daily/2026 by weeks/…`, `99 - Templates/Template_Weekly.md` and `.obsidian/app.json`.
  - `make_remote(tmp_path, files=None, name="remote.git")` (61-75) builds a bare repo on branch `main` with one seed commit.
  - `clone(remote, dest)` (78-80); `commit_and_push(repo, rel, text, message=…)` (83-90).
  - `remote_file(remote, rel, tmp_path)` (93-97) reads content at `main`; `remote_log(remote)` (100-103) returns `[author, subject]` pairs.
  - Attaching to a user is done per test module, not in conftest: a `real_git` fixture restores `git.Repo` on both modules, then `user.settings.github_repo_url = str(remote); save()`. Examples: `tests/acceptance/test_round4.py:29-57` (`real_git`, `remote`, `vuser`, `vclient`, `post`; re-imported by `tests/test_round5_units.py:13`), `tests/acceptance/test_round3.py:33-53`, `tests/test_mcp_connector.py:24-42`.

- **`tests/test_mcp_connector.py`:** unit tests call tools with a fake `Ctx` (19-21) and `tool_error(fn, …)` (55-58). Fixtures: `owner` uses `transactional_db` (37-42); `raw` (45-47) is `ApiToken.create_for(owner, name="claude", scopes=["claude"])[1]`; `ctx` (50-52). The real-server fixture (237-252):
  ```python
  @pytest.fixture
  def server_url(owner):
      import uvicorn
      port = _free_port()
      server = uvicorn.Server(uvicorn.Config(mcp_server.build_app(), host="127.0.0.1", port=port, log_level="warning",
                                             lifespan="on"))
      thread = threading.Thread(target=server.run, daemon=True)
      thread.start()
      for _ in range(100):
          if server.started:
              break
          time.sleep(0.05)
      assert server.started
      yield f"http://127.0.0.1:{port}/mcp"
      server.should_exit = True
      thread.join(timeout=10)
  ```
  The client helper `_session(url, raw, action)` (255-262) uses `httpx2.AsyncClient(headers=…)` with `mcp.Client(streamable_http_client(url, http_client=http))`. One test (265-284):
  ```python
  def test_real_sdk_client_over_http(server_url, raw, remote, tmp_path):
      async def scenario(client):
          names = sorted(t.name for t in (await client.list_tools()).tools)
          read = await client.call_tool("read_note", {"path": NOTE})
          ...
      names, read, bad, made, tasks = asyncio.run(_session(server_url, raw, scenario))
      assert names == sorted(["search_notes", "read_note", "list_notes", "create_note", "append_to_note", "update_note",
                              "archive_note", "tasks_list", "task_add", "task_complete"])
      assert not read.is_error and "Second Brain" in read.structured_content["content"]
      assert bad.is_error
  ```

- **`tests/serial_middleware.py`** (15 lines): a global `RLock` around every request, because `live_server` shares one in-memory SQLite connection.

- **E2E:** `tests/e2e/conftest.py` has `e2e_user`, `e2e_admin`, `browser_errors` (collects console errors and every HTTP ≥ 400 response), `login(page, live_server, username)`, `logged_page`. `tests/acceptance/conftest.py` re-exports them.

- **Tests that can break:**

  | Test | What it pins | Risk |
  |---|---|---|
  | `tests/test_mcp_connector.py:276-277` | exact MCP tool-name list | **will fail** once sudoku tools are registered |
  | `tests/acceptance/test_round3.py:709-726` | compose services and scheduler command | breaks if `sync_tasks` leaves the scheduler command or a service lacks restart/logging |
  | `tests/acceptance/test_round3.py:729-734` | entrypoint strings and order | breaks on careless entrypoint edits |
  | `tests/acceptance/test_round3.py:769-777` | `manage.py check --deploy --fail-level WARNING` on prod settings with `DB_ENGINE=sqlite` | the new app, urls and models must add no system-check warnings |
  | `tests/acceptance/test_round3.py:907-917` | `docker compose config --quiet` | runs here (docker on PATH); compose must validate |
  | `tests/acceptance/test_round3.py:694-706`, `tests/test_round3_regressions.py:166-184` | Dockerfile and `.dockerignore` content | only if those files change |
  | `tests/acceptance/test_round3.py:780-785` | `.env.example` variable list | only checks existing vars stay |
  | `tests/test_debug_static.py:37-48` | real `collectstatic` into tmp | static name collisions |
  | `tests/test_round5_units.py:204-207`, `tests/acceptance/test_round5.py:139-143` | `/sw.js` must keep `request.method !== 'GET'`, `sb-clear-cache`, `response.redirected`, no `__STATIC__` | only if `sw.js` is edited |
  | `tests/e2e/test_responsive*.py` (via `responsive_helpers.py:18-33`) | sidebar and layout metrics on existing pages | a new sidebar item must keep the same `{{ base }}` classes (`templates/sidebar.html:17-24`, `min-h-11`) |
  | `tests/test_pages.py:237-298`, `tests/acceptance/test_round4.py:452, 759` | settings-page content | a new section is safe if existing ids and texts stay |

  Fixed lists that will not cover `/sudoku/` automatically: `tests/test_pages.py:13-15, 30-36`, `tests/e2e/test_e2e_csp.py:6`, `tests/e2e/responsive_helpers.py:18-33`, `tests/e2e/test_e2e_flows.py:34`. `tests/test_admin_matrix.py` uses a fixed four-table Core Matrix, so new models do not affect it. No test enumerates the URL resolver, `INSTALLED_APPS`, all models, all management commands, or migration state (grep found none). `tests/test_rag_engine.py:337-341` scans only `core/**/*.py` and `ai_manager/*.py`.

## 8. Models and DB

- **`core/models.py`:**

  | Model | Lines | Key fields |
  |---|---|---|
  | `EncryptedCharField` | 24-47 | Fernet key derived from `SECRET_KEY` (`get_fernet`, 16-22); encrypts in `get_prep_value`, decrypts in `from_db_value` |
  | `UserSettings` | 51-95 | see §3 |
  | `Task` | 97-136 | user FK, title, status, priority, due_date, tags (CSV string), created_at, vault_id, vault_line, section, position, synced |
  | `VaultOutbox` | 138-151 | user, kind, `op` JSON, attempts, last_error |
  | `AgentBatch` | 154-168 | `changes` JSON, `commits` JSON, status |
  | `ApiToken` | 171-229 | `SCOPES = ('read','write','delete','ai','claude')`, `token_hash`, `scopes` / `write_paths` / `delete_paths` JSON; `create_for(...)` returns `(obj, raw)`; `authenticate(raw)`; `touch()` |
  | `IdempotencyRecord` | 250-261 | has a UniqueConstraint |
  | `ApiCallLog` | 264-271 | token, method, path, status, duration_ms, created_at |
  | `McpCallLog` | 274-286 | see §6 |
  | `ChatMessage` | 289-301 | user, role, content, created_at |

- **JSONField** is used widely with `default=list` (`totp_backup_codes`, `favorite_notes`, `VaultOutbox.op`, `AgentBatch.changes`, `ApiToken.scopes`). It works on both Postgres (prod) and SQLite (local and tests). Avoid Postgres-only fields, since tests run on SQLite.
- **Per-user rows:** a `post_save` receiver on `User` creates `UserSettings` (`models.py:305-317`), with the lazy fallback `get_user_settings(user)` (319-333). All FKs point to `django.contrib.auth.models.User` directly, with `related_name`.
- **Admin:** `ai_manager/core/admin.py` is empty (0 bytes). No `ModelAdmin` is registered and there is no pattern to follow. The custom Core Matrix (`core/views/admin.py`) hard-codes Users, Settings, Tasks, Messages.

## 9. Linter, formatter, CI

- **None exists.** No `pyproject.toml`, `setup.cfg`, `.flake8`, `tox.ini`, `.pre-commit-config.yaml`, `ruff.toml`, `mypy.ini`, eslint or prettier config, `.editorconfig`, and no `.github/` directory, either on disk or in `git ls-files`.
- The venv has no ruff, flake8, black, isort, mypy or pylint (`pip list`); none is on PATH.
- `ai_manager/package.json` has only `dev` and `build` scripts (Tailwind CLI).
- Code carries ad-hoc `# noqa: E402/F401/F403/BLE001` comments (`settings.py:351`, `mcp_asgi.py:9`, `notes_service.py:204`) and lines up to about 150 characters.
- **`start.ps1` checks:**
  - step 1 (176-207): environment (venv python ≥ 3.10, node/npx/git; `.env` existence only);
  - step 4 (258-263): `manage.py check` and `migrate` with `settings_local`;
  - step 5 (268-270): `npm run build`;
  - then `pytest -q -p no:warnings -m "not e2e and not responsive"` (282-284); everything with `-FullTests`.
- **`shellcheck-py`** (`requirements-dev.txt`, installed in the venv) is used only by `tests/acceptance/test_round3.py:852-860` (`test_b2_shellcheck_clean`). It runs `shellcheck -S warning` on `deploy/*.sh` (the `SCRIPTS` list at line 823) and skips if the binary is missing. It does not check `docker/entrypoint.sh`.

## 10. Surprises for a newcomer

1. **Heavy import chain.**
   - `core/urls.py` imports `core.views`, and `core/views/pages.py:12` and `api.py:13` do `from .. import rag_engine` (llama_index, chromadb).
   - Importing anything from `core.views` (including `core.views.utils`) pulls this in.
   - That is fine in web views. For sudoku services, MCP tools and the scheduler command, import only light modules: `core.models`, `core.paths`, `core.vault_writer`, `core.notes_service`, `core.tasks_service`, `core.frontmatter`.
2. **The real `.env` is loaded implicitly.** `load_dotenv()` (`settings.py:21`) should find the repo-root `.env` in every process, tests included, by python-dotenv's default search. I did not read it or run anything to confirm.
3. **`TIME_ZONE='UTC'` while containers set `TZ=Europe/Bucharest`.** `timezone.localdate()` / `localtime()`, which the existing code uses (`core/weekly.py:114`, `core/notes_service.py:384`), follow Django's `TIME_ZONE`. "Today" and week boundaries are therefore UTC, 2–3 hours behind Bucharest. This matters for a weekly report cut-off.
4. **CSP** (`settings.py:353-368`):
   ```python
   SECURE_CSP = {
       'default-src': [CSP.SELF], 'script-src': [CSP.SELF, CSP.NONCE], 'style-src': [CSP.SELF, CSP.UNSAFE_INLINE],
       'img-src': [CSP.SELF, 'data:', 'blob:', 'https:'], 'font-src': [CSP.SELF, 'data:'], 'media-src': [CSP.SELF, 'blob:'],
       'connect-src': [CSP.SELF], 'worker-src': [CSP.SELF], 'manifest-src': [CSP.SELF], 'frame-src': [CSP.SELF],
       'object-src': [CSP.NONE], 'base-uri': [CSP.SELF], 'form-action': [CSP.SELF], 'frame-ancestors': [CSP.NONE],
   }
   ```
   - Inline `<script>` needs `nonce="{{ csp_nonce }}"` (example `templates/sidebar.html:67`).
   - Inline event handlers (`onclick=`) and `eval` are blocked.
   - Inline `style=""` is allowed.
   - `SECURE_CSP_AI_PAGES` (`settings.py:370`) is applied with `csp_override` only to the home and chat pages (`core/views/pages.py:18`).
5. **Service worker.**
   - Route `sw.js` at `core/urls.py:69`; view `core/views/pwa.py:34-40`; source `static/js/sw.js`.
   - Its fetch handler (`sw.js:86-98`) ignores non-GET requests. It handles only static files (stale-while-revalidate), `/api/get-note/`, and navigations to `PAGES = ['/', '/notes/', '/weekly/', '/tasks/']` (`sw.js:15`).
   - `/sudoku/` and `/sudoku/api/*` are not intercepted, so no SW change is needed for game-state correctness.
   - One caveat: static JS and CSS are served stale-first, so a redeployed `sudoku.js` shows the old copy on first load. `VERSION = 'r5-1'` (`sw.js:10`) controls cache names.
6. **Cache is per process.** With no `CACHES` setting and 2 gunicorn workers (`docker/entrypoint.sh:42`), do not keep game state or cross-request locks in the Django cache.
7. **Vault tests need a per-module `real_git` fixture.** Because of the autouse `no_external_network`, any vault test must add its own `real_git` plus `vh.make_remote`. Without it you get `RuntimeError("network: git repo access attempted in tests")`.
8. **Every test imports `core.rag_engine`,** even pure sudoku unit tests, through the autouse `isolated_vault`.
9. **Language is mixed.** `LANGUAGE_CODE='en-us'`, `<html lang="en">` (`templates/base.html:2`); older pages are English, newer ones Russian.
10. **`browser_errors` records every HTTP ≥ 400 response** (`tests/e2e/conftest.py:19-25`). A sudoku E2E test that expects a 403 for a disabled hint will trip it if it uses that fixture.

Not checked: frontend CSS/JS beyond what the backend touches, `docs/specs/sudoku.md`, `core/agent.py`, `render.py`, `dataview.py`, `twofa.py`, and MCP SDK internals.
Risk: the python-dotenv search path and the Django `TIME_ZONE` behaviour in items 2–3 are stated from library knowledge, not from running code.

---

# Приложение Б. Фронтенд и браузерные тесты (отчёт субагента)

# Frontend + browser-test reconnaissance for «Судоку»

Root: `` — every path below is relative to it (key absolute paths are listed at the end). Nothing was modified; no tests or builds were run. All numbers such as header height are derived from the CSS, not measured in a browser.

**Three things to know first**
- **Tap-target test vs. the board:** the generic responsive tests fail any visible `a, button, input, select, textarea` smaller than 43.5 px in either dimension below 1024 px. A 9×9 board of `<button>` cells, or a one-row 9-digit pad of `<button>`s, cannot pass on a phone (9 × 44 = 396 px > 320/375/390). See §8 and §10.
- **`config` is per-view:** `base.html` takes the theme from a `config` context variable that each view passes itself. A sudoku view that omits it renders dark/cyan for a light-theme user.
- **Stale static after deploy:** the service worker serves `/static/*` stale-while-revalidate and file names are not hashed, so a changed `sudoku.js` is served old on the first load. See §7.

---

## 1. Layout shell

### `ai_manager/templates/base.html` (68 lines)

**Blocks — only three exist:**
- `{% block title %}` — `base.html:12`
- `{% block mobile_title %}` — `base.html:38` (text in the mobile top bar)
- `{% block content %}` — `base.html:42-43`

There is no `head`, `scripts` or `extra_css` block. Page scripts go at the end of `{% block content %}`, after `</main>`.

**Head:**
- `base.html:2` — `<html lang="en" data-theme="{{ config.theme|default:'cyberpunk' }}" data-accent="{{ config.accent_color|default:'cyan' }}">`
- `base.html:9` — viewport: `width=device-width, initial-scale=1.0, viewport-fit=cover, interactive-widget=resizes-content`. Zoom is not disabled.
- `base.html:10-11` — `color-scheme` and `theme-color` metas depend on `config.theme`.
- `base.html:13` — `<meta name="csrf-token" content="{{ csrf_token }}">`
- `base.html:15` — inline `<style>html{background:…}</style>` (no-flash background; allowed by `style-src 'unsafe-inline'`).
- `base.html:16` — `<link rel="stylesheet" href="{% static 'css/styles.css' %}">` (the only stylesheet).
- `base.html:23` — `<script src="{% static 'js/csrf.js' %}"></script>` in `<head>`, synchronous.

**End of body (`base.html:63-65`), plain scripts, no defer/module:**
- `js/layout.js`
- `js/pwa.js`
- `js/vault_nav.js` (authenticated users only)

They load after the page's own scripts. So `window.lockScroll`, `window.SBCapture` and `window.SBSwitcher` do not exist while a page script is being parsed; use them inside `DOMContentLoaded` or event handlers. Precedents: `home.html:160` comment, `tasks.js:83` `window.lockScroll && window.lockScroll(open)`.

**`config` and `active_page` come from each view, not a context processor.**
- Context processors are only the Django defaults plus `csp` and `registration_context` (`ai_manager/ai_manager/settings.py:165-170`, `:372-373`).
- Every view passes `'active_page': '…', 'config': get_user_config(request.user)` — e.g. `core/views/pages.py:172-173`, `core/views/vault_views.py:207`; helper at `core/views/utils.py:7`.

**Wrappers:**
- `base.html:25` — `<body class="bg-base text-soft font-sans h-screen h-dvh overflow-hidden" data-uid="{{ request.user.pk|default:'' }}">`. The body never scrolls.
- `base.html:28` — `<div id="app-wrapper" class="flex h-full w-full min-h-0 overflow-hidden">`
- `base.html:33` — `<div id="main-content" class="scroll-container flex-1 flex flex-col h-full min-h-0 min-w-0 overflow-y-auto relative" tabindex="-1">`. This is the only page scroller, and it is a flex column.
- `base.html:26` — skip link "Skip to content".

**Mobile top bar (`base.html:34-39`):**
- `<header class="mobile-header lg:hidden sticky top-0 flex items-center gap-3 px-3 pb-3 pt-safe border-b border-line bg-[var(--bg-sidebar)] backdrop-blur-md z-40 shadow-md" style="padding-left:max(0.75rem,var(--safe-left));padding-right:max(0.75rem,var(--safe-right))">`
- Shown below 1024 px. Contains the hamburger `#mobile-menu-open` (`.icon-btn`, 44×44) and the `mobile_title` text.
- There is no bottom nav.
- Height without a notch: 16 (`.pt-safe`, `input.css:656`) + 44 + 12 (`pb-3`) + 1 (border) = **73 px**. With a notch: `safe-top + 57`.
- Short landscape (`max-height:480px` and `<1024`, `input.css:625-630`): 4 + 44 + 4 + 1 = **53 px**.
- It is sticky inside `#main-content`, so it takes flow space.

**Resulting content area:**

| Viewport | Height for the page | Width |
|---|---|---|
| 320×568 | ≈ 495 px | 320 |
| 390×844 | ≈ 771 px | 390 |
| 667×375 (landscape phone) | ≈ 322 px | 667 — board and controls must sit side by side |
| ≥ 1024 | full 100dvh, no header | viewport − 288 px sidebar (`w-72`) |

**Safe areas:**
- Variables `--safe-top/right/bottom/left` — `input.css:56-59`.
- Helpers `.pt-safe/.pb-safe/.px-safe` — `input.css:656-658`.
- Bottom-padding precedent: `ai-chat.html:90` `style="padding-bottom:max(0.75rem,var(--safe-bottom))"`.

**Full height without page scroll** — the chat page is the precedent:
- `ai-chat.html:13` — `<main class="flex-1 min-h-0 overflow-hidden flex flex-col lg:flex-row relative p-2 sm:p-4 lg:p-8 gap-2 sm:gap-4 lg:gap-6">`
- It works because `#main-content` is `flex flex-col h-full min-h-0`; the header takes its height and `flex-1 min-h-0` takes the rest.
- Existing check to copy: `tests/e2e/test_responsive_round2.py:52-53` asserts `.scroll-container` `scrollHeight <= clientHeight + 1`.

**Other shell elements:**
- `#menu-backdrop` — `base.html:31`
- `#offline-banner` — `base.html:47-49`
- Quick switcher modal `#quick-switcher` — `base.html:52-60`

### `ai_manager/templates/sidebar.html` (87 lines)

**Container (`sidebar.html:2`):** `<aside id="main-sidebar" … class="fixed inset-y-0 left-0 w-72 max-w-[85vw] … z-50 transform -translate-x-full transition-transform duration-300 ease-in-out lg:relative lg:translate-x-0 …">`
- Below 1024 px it is an off-canvas drawer; from `lg` it is a static 288 px column.
- Drawer behaviour is in `static/js/layout.js:19-70`: opens from `#mobile-menu-open`; closes on ×, backdrop, Esc or a link click; sets `inert` while closed; locks scroll.

**Shared classes (`sidebar.html:17`):**
```
{% with base="flex items-center gap-3 min-h-11 px-4 py-2.5 rounded-lg transition-colors duration-200 border" on="bg-accent/10 text-fg border-accent shadow-[var(--glow-active)] font-semibold" off="border-transparent text-soft hover:text-fg hover:bg-surface" %}
```

**One item, in full (`sidebar.html:23`):**
```
<li><a href="{% url 'tasks' %}" class="{{ base }} {% if active == 'tasks' %}{{ on }}{% else %}{{ off }}{% endif %}"{% if active == 'tasks' %} aria-current="page"{% endif %}><span aria-hidden="true">✅</span> Tasks</a></li>
```

- **Active item:** `active` comes from `{% include "sidebar.html" with active=active_page %}` (`base.html:29`). It gets the `on` classes plus `aria-current="page"`.
- **Current order (`sidebar.html:18-24`):** Home, Notes, Эта неделя, Поиск (button `data-open-switcher`), AI Chat, Tasks, Settings. Then Core Matrix for superusers (26-32) and Log Out (33-37).
- **Where «Судоку» goes:** between line 23 (Tasks) and line 24 (Settings), inside the `{% with %}` block. Use the same pattern with `active == 'sudoku'`; the view must pass `active_page='sudoku'`.
- **Inline script:** the sidebar's nonce'd script fetches `/api/sidebar-stats/` on every page (`sidebar.html:67-84`).
- **Existing tests that touch the sidebar:**
  - `tests/e2e/test_responsive.py:82,94` — `get_by_role("link", name="Tasks")` must be in the viewport at 360×780 and 1024×768. One more row above it still fits.
  - `tests/e2e/test_responsive.py:142` — `aside nav a` with text "Home".
  - `tests/test_pages.py:43-45`.

---

## 2. Themes

**Switching:**
- Server-side attributes on `<html>` — `base.html:2`; metas at `:10-11`; inline background at `:15`.
- Stored in `UserSettings.theme` / `accent_color`.
- Client-side live preview only on the settings page — `static/js/settings.js:22-31` sets `data-theme`, `data-accent` and the color-scheme meta. It is persisted by the Save button.
- There is no localStorage theme and no `prefers-color-scheme` handling.

**Themes:**
- `cyberpunk` — the default dark theme, the `:root` values (`input.css:20-60`).
- `light` — `[data-theme="light"]` (`input.css:63-80`).

**Accents:**
- `cyan` (default), `purple`, `green` — `input.css:83-96`.
- Light-theme accent overrides — `input.css:98-106`: `#0E7490`, `#7E22CE`, `#15803D`, with `--accent-contrast:#FFFFFF` and no glow.

**CSS variables (`ai_manager/static/css/input.css`):**

| Line(s) | Variable | Dark → light |
|---|---|---|
| 23 | `--bg-base` | `#0D0D12` → `#F8FAFC` |
| 24 | `--bg-sidebar` | |
| 25 | `--bg-glass` | |
| 26 | `--bg-elevated` | `#15151F` → `#FFFFFF` |
| 27 | `--bg-input` | |
| 28 | `--text-primary` | `#FFFFFF` → `#0F172A` |
| 29 | `--text-secondary` | `#A0A0B0` → `#475569` |
| 30 | `--text-muted` | `#8B8B9B` → `#5B6B80` |
| 32-35 | `--neon-cyan/purple/green/red` | |
| 36 | `--danger` | `#F87171` → `#B91C1C` |
| 37 | `--warning` | `#FBBF24` → `#92400E` |
| 38 | `--success` | `#4ADE80` → `#15803D` |
| 39 | `--info` | `#60A5FA` → `#1D4ED8` |
| 41 | `--border-glass` | 10% white → 12% slate |
| 42 | `--border-strong` | 22% → 25% |
| 44 | `--active-accent` | |
| 45 | `--accent-contrast` | |
| 46 | `--glow-active` | |
| 48-51 | `--radius-sm/md/lg/xl` | .5 / .75 / 1 / 1.25 rem |
| 52-53 | `--shadow-card`, `--shadow-modal` | |
| 54 | `--focus-ring` | |
| 56-59 | `--safe-*` | |

**Tailwind names (`@theme inline`, `input.css:108-125`):**

| Name | Source | Typical utilities |
|---|---|---|
| `accent` | `--active-accent` | `text-accent`, `bg-accent/10`, `border-accent` |
| `accent-contrast` | `--accent-contrast` | `text-accent-contrast` |
| `fg` | `--text-primary` | `text-fg` |
| `soft` | `--text-secondary` | `text-soft` |
| `muted` | `--text-muted` | `text-muted` |
| `base` | `--bg-base` | `bg-base` |
| `surface` | `--bg-glass` | `bg-surface` |
| `elevated` | `--bg-elevated` | `bg-elevated` |
| `line` | `--border-glass` | `border-line` |
| `line-strong` | `--border-strong` | `border-line-strong` |
| `danger`, `warning`, `success`, `info` | same-named variables | `text-danger`, `bg-danger/10`, … |
| `--radius-card`, `--shadow-card` | | `rounded-card`, `shadow-card` |

Rule from CLAUDE.md: use `text-fg/text-soft/text-muted` and `bg-x/20`; never `opacity-*` on text or `bg-opacity-*`.

**Theme tests:**
- `tests/test_pages.py:243` and `tests/acceptance/test_round3.py:218` — attributes rendered server-side.
- `tests/e2e/test_responsive_round2.py:178-188` — all 8 tokens must be ≥ 4.5:1 against `--bg-base` in 2 themes × 3 accents. New sudoku colours should be built from tokens, e.g. `color-mix(in srgb, var(--active-accent) 15%, transparent)`.
- `tests/e2e/test_responsive_round2.py:257-268` — rendered-text contrast on `home, tasks, settings, chat, notes` in all 6 theme/accent combinations. The new sidebar item and the new settings block are covered by it automatically.

---

## 3. Components (`ai_manager/static/css/input.css`, `@layer components` 175-466)

| Class | Lines | Usage |
|---|---|---|
| `.glass-card` | 176-186 | translucent blurred panel with border; hover strengthens the border. Usual combo: `glass-card card p-5 sm:p-6` or `glass-card rounded-xl` |
| `.card` | 187-189 | only `border-radius: var(--radius-lg)` |
| `.input-field` | 192-220 | inputs/selects/textarea; min-height 2.5rem (44 px below 1024). Usual: `input-field rounded-lg px-4 py-2 w-full` |
| `.field`, `.field-label`, `.field-hint` | 221-235 | column wrapper + label + muted hint |
| `.btn` | 238-260 | base button; min-height 2.5rem, `user-select:none`, `:active` translateY(1px), `:disabled` opacity .5 and no pointer events |
| `.btn-sm` | 261-265 | smaller button (2.25rem, text .75rem) |
| `.btn-primary` | 266-276 | accent outline, fills on hover/focus-visible |
| `.btn-solid` | 277-285 | filled accent |
| `.btn-ghost` | 286-294 | neutral outline |
| `.btn-danger` | 295-302 | danger outline |
| `.icon-btn` | 303-316 | 2.75rem square icon button |
| `.badge` + `.badge-accent/danger/warning/info/success/muted` | 319-338; light tweaks 610-614 | e.g. `<span class="badge badge-warning">…</span>` |
| `.alert` + `.alert-danger/warning/success` | 341-349 | inline notices |
| `.modal-overlay` | 352-367 | fixed, z-60, flex-centred, safe-area padding, `overscroll-behavior: contain`; `.modal-overlay.hidden{display:none}` |
| `.modal-panel` | 368-384 | the dialog box, with `modal-in` animation. There is no `.modal` class |
| `.empty-state`, `.empty-icon` | 387-403 | dashed placeholder box |
| `.spinner` | 406-414 | 1rem spinner (`@keyframes spin` is present in the built CSS) |
| `.typing-dots` | 415-432 | chat typing indicator |
| `.skeleton` | 433-442 | shimmer placeholder |
| `.chat-bubble`, `.chat-feed` | 445-456 | chat only |
| `.status-select` | 459-464 | compact select on task cards |
| `.scroll-shadows` | 491-499 | edge shadows for horizontal scrollers |
| `.responsive-table` | 504-562 | table → stacked cards below 1280 px. Opt-in class; plain `<table>` is unaffected |
| `.tap-zone` | 584-592 | 44×44 inline-flex wrapper with −0.625rem margin around a checkbox |
| `.touch-44` | 619 | min-height 44 px under `(pointer: coarse)` |
| `.menu-backdrop`, `body.scroll-locked` | 633-653 | drawer backdrop; `window.lockScroll` toggles `scroll-locked`, which also sets `.scroll-container{overflow:hidden!important}` |
| `.note-tabs [role="tab"]` | 788-791 | the only tab styling; note-editor specific, hidden from `lg` |
| `.agent-view-switch [aria-pressed="true"]` | 818-819 | pressed-button look: accent border + 12% accent background |
| `.qs-option[aria-selected="true"]` | 867 | switcher option highlight |
| `.graph-canvas` | 868 | the only `touch-action:none` in the project |
| `.week-cell` | 869 | 2.75rem minimum cell |

**Example markup:**
- Modal: `<div id="x" class="modal-overlay hidden" role="dialog" aria-modal="true" aria-labelledby="…"><div class="modal-panel max-w-md p-6 sm:p-8 overflow-y-auto">…` (`tasks.html:98-99`). Close button: `<button type="button" class="icon-btn text-2xl leading-none -mr-2 -mt-2" aria-label="Close">&times;</button>` (`tasks.html:102`).
- Field: `<div class="field"><label for=… class="field-label">…</label><input class="input-field rounded-lg px-4 py-2 w-full"><p class="field-hint">…</p></div>`
- Empty state: `<div class="empty-state"><span class="empty-icon" aria-hidden="true">🎉</span>…</div>`

**Touch sizing rules (outside the components layer):**
- Below 1024 px, `.input-field, .btn, .btn-sm` and `.status-select` get `min-height:44px` — `input.css:565-574`.
- Under `(pointer: coarse)`, `.btn, .btn-sm, .input-field, .status-select, .icon-btn, .save-row-btn, .delete-row-btn, .tab-btn, .touch-44` get `min-height:44px` — `input.css:617-622`.
- Checkboxes and radios globally: `accent-color: var(--active-accent)`, 1.25rem, 1.5rem below 1024 px — `input.css:577-583`, `593-599`.

**Does not exist (would be new CSS):**
- toggle/switch component
- dropdown/popover menu
- shared toast (the one ad-hoc toast is in `tasks.js:22-35`)
- generic tabs or segmented control
- tooltip
- game or grid styles

**Icons:**
- No icon set or font.
- Emoji in `<span aria-hidden="true">🏠</span>` — sidebar and headings.
- Text glyphs: `&times;`, `‹ ›`, `＋ －`, `➤`, `↻`, `✏️`, `🗑`.
- Exactly one inline SVG: the hamburger, `base.html:36` (`<svg class="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true">`).
- Icon-only buttons carry `aria-label`.

**Fonts:**
- `font-sans` on body (`base.html:25`) is the Tailwind default system stack.
- Nothing is loaded or self-hosted: no `@font-face`, no `static/fonts` (static has `css, icons, js, vendor`).
- Monospace is hardcoded `ui-monospace, SFMono-Regular, Menlo…`.
- CSP `font-src 'self' data:`.

**Tailwind build:**
- `input.css:1-5` — `@import "tailwindcss"; @source "../../templates"; @source "../../core/templates"; @source "../js";`
- Automatic detection also scans the whole `ai_manager/` cwd. Evidence: the rebuilt `styles.css` contains `.top-5`, whose only occurrence is a docstring in `core/rag_engine.py:124`.
- So templates in a new app folder under `ai_manager/` and class strings in `static/js/*.js` are picked up. Dynamically concatenated class names are not.
- Build: `npm run build` in `ai_manager/` (`package.json:8`), Tailwind 4.3.0.
- `ai_manager/static/css/styles.css` is already modified in the working tree before any sudoku work. It is a fresh rebuild that only adds `.align-top` and `.top-5`; the committed build was slightly stale. It will ride along with the first CSS commit.

---

## 4. JS conventions

**Files in `ai_manager/static/js/` — vanilla, no modules, each either `document.addEventListener('DOMContentLoaded', …)` or an IIFE:**

| File | Lines | Role |
|---|---|---|
| `csrf.js` | 26 | `window.getCsrfToken`, `window.jsonHeaders`, `window.escapeHtml` (loaded in `<head>`) |
| `layout.js` | 70 | mobile drawer; `window.lockScroll(on)` (counter-based, `:10-13`); `window.prefersReducedMotion()` (`:14-16`) |
| `pwa.js` | 110 | service-worker registration, offline banner, `window.SBCapture` queue, `window.SBClearOfflineCache` |
| `vault_nav.js` | 112 | Ctrl/⌘+K quick switcher, `window.SBSwitcher` |
| `sw.js` | 98 | service worker source, served at `/sw.js` by `core/views/pwa.py:34-40` with `__STATIC__` replaced |
| `settings.js` | 102 | settings page: preview + one JSON save |
| `api_tokens.js` | 44 | settings: token create/revoke |
| `twofa.js` | 62 | settings: 2FA block |
| `tasks.js` | 195 | tasks page and home board; modal; toast |
| `home.js` | 70 | dashboard search/report |
| `chat.js` | 268 | chat page |
| `agent_chat.js` | 147 | chat agent mode |
| `markdown.js` | 219 | marked + DOMPurify renderer |
| `notes.js` | 352 | note explorer (`window.SBNotes`) |
| `note_render.js` | 103 | note view hydration |
| `note_editor.js` | 477 | CodeMirror editor |
| `weekly.js` | 101 | weekly page |
| `graph.js` | 192 | SVG graph (`window.SBGraph`) |
| `admin.js` | 127 | Core Matrix |

**Attaching a page script:**
- `<script src="{% static 'js/tasks.js' %}"></script>` as the last thing inside `{% block content %}` (`tasks.html:142`, `weekly.html:66`, `settings.html:251-253`).
- No `defer`, except `notes.html:182,186`.
- Inline bootstrap scripts need the nonce: `<script nonce="{{ csp_nonce }}">` (`graph.html:31`, `home.html:159`, `sidebar.html:67`).

**Template → JS data:**
- `{{ calendar.weeks|json_script:"weeks-data" }}` + `JSON.parse(document.getElementById('weeks-data').textContent || '[]')` — `weekly.html:65`, `weekly.js:3`.
- Data attributes — `graph.html:21` `data-focus`, `settings.html:217` `data-enabled="{{ …|yesno:'1,0' }}"`, `tasks.html:48-49` card `data-*`, `<body data-uid>` (`base.html:25`).
- Initial fetch — `graph.html:36`.

**Fetch + CSRF:**
- There is no shared fetch wrapper.
- `window.getCsrfToken()` — `csrf.js:6-11`. Reads `<meta name="csrf-token">`, falls back to the `csrftoken` cookie.
- `window.jsonHeaders()` — `csrf.js:14-16`. Returns `{ 'Content-Type': 'application/json', 'X-CSRFToken': … }`.
- Each file defines a local helper. The cleanest to copy is `weekly.js:8-13`:
  ```js
  async function postJson(url, body) {
      const res = await fetch(url, { method: 'POST', headers: window.jsonHeaders(), body: JSON.stringify(body) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.msg || 'HTTP ' + res.status);
      return data;
  }
  ```
  Similar ones: `twofa.js:8-13`, `api_tokens.js:13-18`.
- Response convention: `{status:'ok', …}` or `{status:'error', msg:'…'}` with an HTTP 4xx.
- Server-side body parsing helper: `core/views/utils.py:19-29` `parse_json_body`.

**HTML escaping:** `window.escapeHtml(text)` — `csrf.js:19-26`. Used whenever `innerHTML` is built.

**Toast / notify:** no shared helper.
- Local toast in `tasks.js:22-35`: `div.alert.alert-danger.fixed.z-[70].left-1/2.-translate-x-1/2`, bottom `max(1rem, env(safe-area-inset-bottom))`, removed after 5 s.
- Elsewhere, inline status elements: `<p id="…" aria-live="polite">` (`weekly.html:18`) or `<p class="alert hidden" role="status">` (`settings.html:158`).

**Confirm dialog:** native `window.confirm(...)` — `tasks.js:116`, `api_tokens.js:39`, `note_editor.js:357`, `admin.js:97`. Playwright precedent: `page.once("dialog", lambda d: d.accept())` (`tests/e2e/test_e2e_flows.py:162`).

**Modal open/close:** no shared helper. The pattern is `tasks.js:79-91` + `149-155` (same in `chat.js:86-99`, `111`, `127-129`):
- toggle `hidden` on `.modal-overlay`
- `window.lockScroll(open)`
- remember and restore focus
- a click on the overlay itself closes
- a document-level Esc closes

**Storage keys:**
- localStorage `sb-capture-queue:<uid|anon>` — `pwa.js:12`
- localStorage `sb-note-draft:<path>` — `note_editor.js:15`
- localStorage `sb-tree-open` — `notes.js:188`
- sessionStorage `pending_ai_query` — `home.js:16`, `chat.js:136`
- Convention: `sb-` prefix, access wrapped in try/catch, per-user suffix from `document.body.dataset.uid`.
- CacheStorage names `sb-static-…`, `sb-notes-…`, `sb-pages-…` are wiped on logout (`pwa.js:14-23`, `core/views/auth.py:125`). localStorage is not wiped on logout.

**Global key handlers that would be active on `/sudoku/`:**
- `layout.js:53-55` — Esc closes the mobile drawer, only when it is open and width < 1024.
- `vault_nav.js:93-98` — only Ctrl/⌘+K (no Alt): `preventDefault` and toggle the switcher. Nothing else is swallowed.
- Everything else is page-specific and not loaded: `chat.js:127`, `tasks.js:152`, `note_editor.js:454` (the last closes any open `.modal-overlay` on Esc and handles Ctrl+S, notes page only).

**Conclusion for sudoku keys:** digits, arrows, N, Backspace/Delete and Ctrl+Z/Y do not conflict with anything. The sudoku handler must itself ignore keys when:
- `e.target` is an input/textarea/select — the switcher input `#qs-input` bubbles its keydowns to `document`; `vault_nav.js:101-106` does not stop propagation;
- `#quick-switcher` or any `.modal-overlay:not(.hidden)` is open;
- the mobile drawer is open;
- Ctrl/Meta/Alt is held with a digit (browser tab shortcuts) or with K.

---

## 5. Settings page (frontend)

Template: `ai_manager/templates/settings.html` (255 lines). Wrapper: `<main class="px-4 py-6 sm:p-8 lg:p-12 max-w-5xl mx-auto w-full">` (`:11`).

**Two grids:**

1. **`settings.html:17-161`** — `<div class="grid grid-cols-1 gap-6 lg:gap-8 settings-container">`
   - Sections: Profile (20-35), Appearance (38-70), AI Assistant & Vault Sync (73-156).
   - Then `<p id="settings-status" class="alert hidden" role="status">` (158) and one button `#save-settings-button` (159).
   - Saved by `static/js/settings.js:47-101`: it collects values by element id and sends one JSON POST to `/api/save-settings/` (`core/views/api.py:62-183`).
   - That endpoint reads only its known keys; unknown keys are ignored.
   - There is no `<form>` and no page reload.

2. **`settings.html:163-247`** — `<div class="grid grid-cols-1 gap-6 lg:gap-8 mt-6 lg:mt-8">`
   - Independent blocks with their own JS and endpoints: API tokens (165-214, `api_tokens.js`) and 2FA (217-246, `twofa.js`).
   - Scripts are included at `settings.html:251-253`.

**One complete small block (`settings.html:20-35`):**
```html
<section class="glass-card card p-5 sm:p-6" aria-labelledby="profile-title">
  <h2 id="profile-title" class="text-xl font-semibold text-fg mb-6 flex items-center gap-2">
    <span aria-hidden="true">👤</span> Profile
  </h2>
  <div class="grid grid-cols-1 md:grid-cols-2 gap-6">
    <div class="field">
      <label for="display-name" class="field-label">Display name</label>
      <input type="text" id="display-name" name="display_name" maxlength="100" autocomplete="nickname" class="input-field rounded-lg px-4 py-2 w-full" value="{{ config.display_name|default:request.user.username }}" />
      <p class="field-hint">Shown in the app. Your login stays <strong class="text-soft">{{ request.user.username }}</strong>.</p>
    </div>
    …
  </div>
</section>
```

**Checkbox patterns (there is no switch component):**
- With a description (`settings.html:142-146`):
  ```html
  <label class="flex items-start gap-3 min-h-11 cursor-pointer">
    <input type="checkbox" id="agent-auto-apply" class="mt-1 h-5 w-5 accent-[var(--active-accent)]" {% if config.agent_auto_apply_additions %}checked{% endif %} />
    <span><span class="text-fg font-medium">Agent: apply additions without confirmation</span>
      <span class="field-hint block">Only appends, … Off by default.</span></span>
  </label>
  ```
- Compact (`settings.html:196`): `<label class="flex items-center gap-2 min-h-11 cursor-pointer"><span class="tap-zone"><input type="checkbox" name="token-scope" value="…"></span>{{ scope }}</label>`
- Group wrapper (`settings.html:52-53`, `193-194`): `<fieldset class="field"><legend class="field-label">…</legend>…`

**Where to insert «Судоку»:**
- Recommended: in the second grid as an independent `<section class="glass-card card p-5 sm:p-6" aria-labelledby="sudoku-title" id="sudoku-settings">`.
- Position: after line 246 (the end of the 2FA section, before the `</div>` at 247), or right after line 163 if it should be above API tokens.
- Its own script tag goes next to `settings.html:253`.

**How it could save itself:**
- Follow the `twofa.js` / `api_tokens.js` pattern.
- A new small JS file that, on each `change`, POSTs the seven booleans with `window.jsonHeaders()` to a new sudoku endpoint and writes the result into an `aria-live` `<p>`.
- The six checkboxes are disabled while the master is off.
- This keeps `settings.js` and `api_save_settings` untouched; those are outside the allowed-change list.

**Constraints from existing tests:**
- `tests/e2e/test_e2e_errors.py:21` uses `.settings-container button` `.last` and expects the Save button. Do not add a button after it inside the first grid.
- `tests/e2e/test_responsive.py:26` — KEY selectors `#display-name, #theme-select, #ai-temperature`.
- The settings page is in the generic overflow (11 sizes), tap-target (7 mobile sizes + touch 1024) and rendered-contrast (6 theme/accent combos) tests. Each new checkbox's wrapping `<label>` must be ≥ 44×44 px (`min-h-11`, and wide enough). All text must use the tokens.

---

## 6. CSP & security

**`ai_manager/ai_manager/settings.py:353-368`:**
```python
SECURE_CSP = {
    'default-src': [CSP.SELF],
    'script-src': [CSP.SELF, CSP.NONCE],
    'style-src': [CSP.SELF, CSP.UNSAFE_INLINE],
    'img-src': [CSP.SELF, 'data:', 'blob:', 'https:'],
    'font-src': [CSP.SELF, 'data:'],
    'media-src': [CSP.SELF, 'blob:'],
    'connect-src': [CSP.SELF],
    'worker-src': [CSP.SELF],
    'manifest-src': [CSP.SELF],
    'frame-src': [CSP.SELF],
    'object-src': [CSP.NONE],
    'base-uri': [CSP.SELF],
    'form-action': [CSP.SELF],
    'frame-ancestors': [CSP.NONE],
}
```

- `settings.py:370` — `SECURE_CSP_AI_PAGES` is the same without `https:` in `img-src`. It is applied by `csp_override` to home and chat only (`core/views/pages.py:18,20,94`).
- `settings.py:371` — the middleware is inserted.
- `settings.py:372` — context processor `django.template.context_processors.csp` exposes `{{ csp_nonce }}`.

**Forbidden:**
- inline event handlers (`onclick=`, `onsubmit=`)
- inline `<script>` without `nonce="{{ csp_nonce }}"`
- `eval` / `new Function`
- external scripts or CDNs
- `fetch` or WebSocket to other origins
- framing

**Allowed:**
- `style="…"` attributes, `el.style.x = …`, and inline `<style>` — `style-src 'unsafe-inline'` (comment at `settings.py:350`)
- `data:` and `blob:` images
- same-origin workers

`json_script` output (`type="application/json"`) is not executed and needs no nonce.

**Tests:**
- `tests/test_security_hardening.py:104-118` — on `/`, every inline `<script>` must carry the nonce; no `onsubmit=` on `/chat/`.
- `tests/e2e/test_e2e_csp.py` — see §8.

**Auth and CSRF:**
- Pages use `@login_required(login_url='login')`.
- JSON endpoints are CSRF-protected (no `csrf_exempt`; `csrf.js:2-4` comment), so `X-CSRFToken` is mandatory.

---

## 7. PWA / service worker

### `ai_manager/static/js/sw.js`
Served at `/sw.js`, scope `/`, `Cache-Control: no-cache`, by `core/views/pwa.py:34-40`, which replaces `__STATIC__` with `static("")` = `/static/`.

**Versioning and caches:**
- `VERSION = 'r5-1'` — `sw.js:10`.
- Caches `sb-static-r5-1`, `sb-notes-r5-1`, `sb-pages-r5-1` — `sw.js:11-13`.
- `activate` deletes every `sb-*` cache that does not end with VERSION, then `clients.claim()` — `sw.js:23-27`.
- `install` precaches `SHELL` and calls `skipWaiting()` — `sw.js:19-21`.
- Message `'sb-clear-cache'` deletes all `sb-*` caches — `sw.js:29-33`.

**Precache list (`sw.js:16-17`):** `css/styles.css, js/csrf.js, js/layout.js, js/pwa.js, js/vault_nav.js, js/notes.js, js/home.js, js/tasks.js, icons/icon-192.png`.

**Fetch handler (`sw.js:86-98`):**
- Non-GET requests return immediately; POST/PUT are never intercepted or cached (`:88`).
- Cross-origin requests are ignored (`:90`).
- `/static/*` → `staleWhileRevalidate` (`sw.js:62-70`): the cached copy is returned immediately if present, and the network refreshes the cache in the background.
- `/api/get-note/` exactly → network-first into `sb-notes` (max 40), offline fallback JSON 503 (`sw.js:72-76`, `:93-94`).
- Navigations to exactly `/`, `/notes/`, `/weekly/`, `/tasks/` (`PAGES`, `sw.js:15`, `:95-96`) → network-first into `sb-pages`, fallback is an inline "Нет сети" HTML 503 (`sw.js:78-84`).
- Everything else is not intercepted and goes straight to the network.
- `cacheable()` (`sw.js:35-37`) accepts only `ok && !redirected && type==='basic'`.

**Consequences for sudoku:**
- `GET /sudoku/` (HTML): not in `PAGES`, so not intercepted. Always network, never stale. Offline gives the browser's own error page.
- `GET /sudoku/api/…`: not intercepted, never cached, never stale.
- `POST /sudoku/api/…`: never touched.
- `/static/js/sudoku*.js` and `/static/css/styles.css`: **stale-while-revalidate**.
  - Static names are not hashed: `CompressedStaticFilesStorage` (`settings.py:234-245`), `WHITENOISE_MAX_AGE` 60 s (`settings.py:257-259`).
  - After a deploy, the first page load gets the old JS/CSS from `sb-static-r5-1` together with the new HTML. The second load is correct.
  - This is the one way the game can be cached wrongly.
  - Fix without touching `sw.js`: a version query on the script URL (`sudoku.js?v=N`), since the cache key includes the query string.
  - Fix with `sw.js`: bump `VERSION` at `sw.js:10`.
  - `styles.css` has the same one-load lag, so a first visit after deploy could show the new board markup with old CSS.

**Tests pinning `sw.js`:**
- `tests/test_round5_units.py:204-207` — the body must contain `request.method !== 'GET'`, `sb-clear-cache`, `response.redirected`, and no `__STATIC__`.
- `tests/acceptance/test_round5.py:139-143`.

### `ai_manager/static/js/pwa.js`
- **Registration:** registers `/sw.js` on window `load`, only when `body[data-uid]` is set (`:25-29`). The worker is therefore also active in Playwright tests on the live server.
- **Offline banner:**
  - `#offline-banner` (`base.html:47-49`) is toggled by `navigator.onLine` on `online`/`offline` events (`pwa.js:32-38`).
  - CSS: fixed, bottom-centred, `z-index:90` (`input.css:866`).
  - Fixed text: «📡 Нет сети — показываю сохранённые заметки (только чтение). Быстрые записи отправятся позже.»
  - It appears on every page, including `/sudoku/`, and sits over the bottom of the screen — exactly where a digit pad would be.
- **Capture queue `window.SBCapture = { send, flush, pending, onChange }` (`pwa.js:107`):**
  - localStorage array under `sb-capture-queue:<uid>`.
  - Each item is `{id: crypto.randomUUID(), text, target, at}`.
  - `send()` posts immediately; it queues when offline, on a network error, or on 5xx/429 (`:87-105`).
  - `flush()` runs on `online` and 500 ms after load; it sends in order, stops on a retryable failure, and drops items on 4xx (`:65-85`, `:108-109`).
  - The server dedupes by `client_id` for a day.
  - **Not reusable as-is for other JSON POSTs:** the URL `/api/capture/` and the payload shape are hardcoded in `post()` (`pwa.js:53-63`).
  - The pattern is small (~50 lines) and copyable: per-uid key, a client-generated id for idempotency, flush on `online`.
- **Offline in tests:** `page.context.set_offline(True)` … `set_offline(False)` — the only precedent is `tests/acceptance/test_round5.py:152-165`.

---

## 8. E2E tests

**Runner (`ai_manager/pytest.ini`):**
- `DJANGO_SETTINGS_MODULE = ai_manager.settings_test`
- `addopts = -p no:cacheprovider --browser-channel msedge`
- markers `e2e`, `responsive`, `characterization`
- Run from `ai_manager/`: `../venv/Scripts/python.exe -m pytest`. Non-browser only: `-m "not e2e and not responsive"`.

**Test settings (`ai_manager/ai_manager/settings_test.py`):**
- in-memory SQLite
- `tests.serial_middleware.SerialRequestsMiddleware` — one request at a time (`:42`, `tests/serial_middleware.py`)
- `REGISTRATION_OPEN = True`
- `DEBUG` is off

**Global fixtures (`ai_manager/tests/conftest.py`):**
- `DJANGO_ALLOW_ASYNC_UNSAFE=true` (`:17`) — ORM calls are allowed in Playwright tests.
- autouse `isolated_vault` (`:37-50`) and `no_external_network` (`:53-75`).
- `PASSWORD = "Str0ng-Pass-123!"` (`:93`)
- `user`, `auth_client`, `post_json` (`:102-134`)
- `write_note` (`:78`)

**`ai_manager/tests/e2e/conftest.py`:**
- `e2e_user(transactional_db, django_user_model)` → user `e2e` (`:8-10`)
- `e2e_admin` → superuser `e2eroot` (`:13-15`)
- `browser_errors(page)` (`:18-25`) — a list that collects:
  - `console.error` (ignoring text with "favicon" or "404 (Not Found)")
  - `pageerror`
  - every response with status ≥ 400 (except favicon)
  
  Tests assert `browser_errors == []`. A sudoku test that deliberately triggers a 403 (a disabled hint) will see both `HTTP 403 …` and a `console.error` in this list; filter them, or make the request from Python.
- `login(page, live_server, username, password=PASSWORD)` (`:28-33`) — fills `#id_username` / `#id_password`, clicks `button[type=submit]`, then `page.wait_for_url(f"{live_server.url}/")`.
- `logged_page(page, live_server, e2e_user)` (`:36-39`)
- `tests/acceptance/conftest.py:2` re-exports these fixtures.
- `page` and `browser` come from pytest-playwright; `live_server` from pytest-django.

**Viewport:**
- `page.set_viewport_size({"width": 390, "height": 844})` — `tests/e2e/test_e2e_flows.py:171`
- `browser.new_context(viewport={…}, **context_options)` — `tests/e2e/test_responsive.py:44`
- touch tablet: `has_touch=True, is_mobile=False` — `tests/e2e/test_responsive_round2.py:210`
- `reduced_motion="reduce"` — `tests/e2e/test_responsive_round2.py:152`

**Theme in tests:** `UserSettings.objects.filter(user=seeded).update(theme=theme, accent_color=accent)` before opening the page — `tests/e2e/test_responsive_round2.py:181,194,262`.

**Network mocking:** `p.route("**/api/…", lambda route: route.fulfill(status=…, body=…))` — `tests/e2e/test_e2e_errors.py:41,88`.

### `ai_manager/tests/e2e/responsive_helpers.py`
- `WIDTHS = [360, 390, 768, 1024, 1440]`; `HEIGHT = {360: 780, 390: 844, 768: 1024, 1024: 768, 1440: 900}` (`:5-6`)
- `SHOT_SIZES` (`:10-15`): `("320",320,568) ("375",375,667) ("390",390,844) ("414",414,896) ("768",768,1024) ("834",834,1194) ("1024",1024,768) ("1280",1280,800) ("1440",1440,900) ("1920",1920,1080) ("667x375",667,375)`
- `PAGES` (`:18-34`) — a dict `name -> (path, role None|"user"|"admin", action)` with 14 entries: login, register, home, chat, chat-modal, notes, tasks, tasks-modal, settings, system-matrix, system-matrix-tasks, tags, graph, weekly.
- `seed(user, vault)` (`:37-55`)
- `run_action(page, action)` (`:58-67`)
- `METRICS_JS` (`:70-112`) — a JS function that returns `{vw, docScroll, bodyScroll, overflowing[], smallTargets[], tinyText, scrollers[]}`:
  - `overflowing`: visible elements whose `right > vw + 1` and that are not inside a horizontally scrolling ancestor.
  - `smallTargets`: visible `a, button, input:not([type=hidden]), select, textarea` with a hit box < 43.5 px in either dimension. A checkbox or radio is measured through its closest `<label>`. Inline links inside `.markdown-body, .field-hint, .empty-state, p` are exempt.
  - `tinyText`: number of elements with text below 12 px. It is only recorded; nothing asserts it. The 3×3 note digits are therefore not blocked by an existing test.
- There are no Python assertion helpers. The checks are inline in the tests:
  - `assert m["docScroll"] <= m["vw"]` and `assert m["overflowing"] == []` — `test_responsive.py:63-64`
  - `assert m["smallTargets"] == []` — `test_responsive_round2.py:29`

### `ai_manager/tests/e2e/test_responsive.py`
- `KEY` dict (`:17-33`) — must have an entry for every `PAGES` name.
- `seeded` fixture (`:36-39`).
- `open_page(browser, live_server, name, width, height=None, **context_options)` (`:42-52`) — looks the name up in `PAGES`, logs in, navigates, waits for networkidle, runs the action, returns `(ctx, page)`.
- `test_no_horizontal_overflow_and_key_elements_visible` (`:55-72`) — every `PAGES` name × 11 sizes.
- Others: menu, desktop sidebar, chat feed, admin table, auth pages, badges, modals above the header, long words.

### `ai_manager/tests/e2e/test_responsive_round2.py`
- `test_tap_targets_at_least_44px_below_desktop` (`:22-31`) — every `PAGES` name × the 7 sizes below 1024.
- `test_tap_targets_on_touch_tablet_landscape` (`:207-216`) — every `PAGES` name at 1024×768 with touch.
- `test_inputs_are_16px_on_phones` (`:34-44`)
- `test_chat_composer_stays_on_screen` (`:47-62`)
- `test_modals_fit_small_screens` (`:65-80`)
- `test_keyboard_focus_ring_is_visible` (`:123-131`)
- `test_reduced_motion_disables_transitions` (`:151-157`)
- `test_text_tokens_meet_wcag_aa` (`:178-188`)
- `test_rendered_text_contrast_meets_aa` (`:257-268`) — explicit list `home, tasks, settings, chat, notes`.

### `ai_manager/tests/e2e/test_screenshots.py`
- Skipped unless the `SCREENSHOT_DIR` env var is set (`:15-17`).
- One test, `test_capture_all` (`:20-53`): for every `PAGES` entry × `SHOT_SIZES` it writes `<SCREENSHOT_DIR>/<page>_<label>.png` (viewport only) and `metrics.json`.
- Filters: `SHOT_PAGES=home,tags` and `SHOT_SIZES=375,1024`.
- Command from CLAUDE.md: `SCREENSHOT_DIR=../docs/audit/responsive/round2/after ../venv/Scripts/python.exe -m pytest tests/e2e/test_screenshots.py`
- Screenshot folders already in git (491 PNGs): `docs/audit/responsive/{before,after}`, `docs/audit/responsive/round2/{before,after}`, `docs/audit/round3/responsive`, `docs/audit/round5/responsive`. They are docker-ignored (`.dockerignore:25-26`).

### `ai_manager/tests/e2e/test_e2e_csp.py`
- Explicit list `PAGES = ["/", "/chat/", "/notes/", "/tasks/", "/settings/", "/notes/tags/", "/notes/graph/", "/weekly/", "/claude-log/"]` (`:6`).
- `test_no_csp_violations_on_main_pages` (`:9-16`) visits each with `logged_page` and asserts that no console message contains "Content Security Policy" or "Content-Security-Policy".
- A second test covers `/login/`.

### Would anything hit `/sudoku/` automatically?
**No.** No test walks sidebar links or the URLconf. Every page list is explicit:
- `responsive_helpers.py:18` — `PAGES`
- `test_e2e_csp.py:6`
- `tests/test_pages.py:13` — `PRIVATE_PAGES = ["/", "/chat/", "/notes/", "/tasks/", "/settings/"]` (anonymous-redirect and render checks)
- `tests/e2e/test_e2e_flows.py:34` — a parametrised list of 5 paths
- `test_responsive_round2.py:259`

So the sudoku page needs its own tests for: anonymous redirect, CSP, browser errors, overflow, tap targets, both themes.

**What is exercised automatically** is the new sidebar item (on every page) and the new settings block, through the settings entries of the overflow, tap-target and contrast tests.

**If "sudoku" were added to `PAGES`:**
- it also needs a `KEY` entry;
- it gets overflow × 11 sizes and tap targets × 8 configurations for free;
- the tap-target test fails for `<button>` cells and a one-row digit pad (see top of report);
- `open_page` cannot be reused for a path outside `PAGES`; a new sudoku test file would build its own context and use `login()` and `METRICS_JS`.

---

## 9. Existing pages to imitate

**Regular scrolling page — `ai_manager/templates/vault/weekly.html`** (the cleanest: header row, cards, modal, `json_script`, one JS file):
```
{% extends 'base.html' %}
{% load static %}
{% block title %}Second Brain - Недели{% endblock %}
{% block mobile_title %}Недели{% endblock %}
{% block content %}
<main data-r5-page="weekly" class="px-4 py-6 sm:p-8 lg:p-12 max-w-6xl mx-auto w-full">
    <header class="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div class="min-w-0">
            <h1 class="text-2xl sm:text-3xl font-bold text-fg mb-1">…</h1>
            <p class="text-soft text-sm">…</p>
        </div>
        <div class="flex flex-wrap gap-2"> <button type="button" id="…" class="btn btn-primary min-h-11">…</button> … </div>
    </header>
    <p id="weekly-status" class="text-sm text-soft mb-4 min-h-6" aria-live="polite">…</p>
    <section class="glass-card card p-4 sm:p-5 min-w-0" aria-labelledby="…">…</section>
    <div id="carry-modal" class="modal-overlay hidden" role="dialog" aria-modal="true" aria-labelledby="carry-title">
        <div class="modal-panel max-w-3xl p-5 sm:p-6 overflow-y-auto">…</div>
    </div>
</main>
{{ calendar.weeks|json_script:"weeks-data" }}
<script src="{% static 'js/weekly.js' %}"></script>
{% endblock %}
```
- Its view: `core/views/vault_views.py:207` — `render(request, template, {"active_page": active, "config": get_user_config(request.user), **extra})`.
- Its JS: `static/js/weekly.js` (IIFE, `postJson`, status line, modal).
- Notes: the modal lives inside `<main>`. The `data-r5-page="…"` attribute is a Round-5 convention used as a test hook (`test_responsive.py:30`).

**Full-height interactive page — `ai_manager/templates/ai-chat.html`:**
- `:13` — `<main class="flex-1 min-h-0 overflow-hidden flex flex-col lg:flex-row relative p-2 sm:p-4 lg:p-8 gap-2 sm:gap-4 lg:gap-6">`
- On phones the `<h1>` header is hidden (`hidden lg:block`, `:16`); the mobile top bar title replaces it.
- The inner region is `flex-1 min-h-0 overflow-y-auto` (`:56`).
- The bottom bar has safe-area padding (`:90`).
- A responsive variant keyed on short landscape exists: `[@media(max-height:480px)]:w-auto` (`:30`).

**Touch-interactive element — `ai_manager/templates/vault/graph.html` + `static/js/graph.js`:** fixed-height box `h-[60vh] min-h-[320px]` with `.graph-canvas{touch-action:none}`, plus a `<details>` list as the keyboard and screen-reader alternative (`graph.html:21-28`).

---

## 10. Gotchas for a full-screen interactive page

1. **Tap-target metric** (`responsive_helpers.py:98-104`).
   - It applies automatically only to pages in `PAGES`. The sudoku page's own tests can choose what to assert.
   - The sidebar item and the settings checkboxes are measured by the existing tests.
   - Board cells as `div role="gridcell"` / `td` are not matched by the selector.

2. **Automatic 44 px minimum heights.**
   - `.btn/.btn-sm/.input-field` get `min-height:44px` below 1024 px (`input.css:565-570`).
   - Under `(pointer: coarse)` the same applies to `.icon-btn`, `.touch-44`, `.tab-btn` (`input.css:617-622`).
   - Digit-pad or tool buttons using `.btn` cannot be made shorter on phones without an override.
   - `.btn` also has `padding: .5rem 1.25rem` (40 px of horizontal padding) and `:active` translateY(1px).

3. **No global `touch-action`, `-webkit-tap-highlight-color`, `overscroll-behavior` or `user-select`.**
   - Only `.btn` has `user-select:none` (`input.css:252`).
   - `.modal-overlay` and `.chat-feed` have `overscroll-behavior: contain` (`input.css:363,455`).
   - `.graph-canvas` has `touch-action:none` (`input.css:868`).
   - The viewport meta allows zoom (`base.html:9`).
   - The game container therefore needs its own `touch-action: manipulation` (double-tap zoom and tap delay), `user-select: none` (long-press selection on digits) and `overscroll-behavior: none/contain`.

4. **Pull-to-refresh.**
   - `<body>` is `overflow-hidden` (`base.html:25`); the scroller is `#main-content` (`base.html:33`) with no overscroll rule.
   - A downward drag at the top can still chain to the browser's pull-to-refresh on Android.
   - A non-scrolling `<main class="flex-1 min-h-0 overflow-hidden">` plus `overscroll-behavior` on the game container (or on `#main-content` via a page-scoped rule) avoids it.
   - There is no hook for per-page classes on `<body>` or `#main-content` — `base.html` has no such block.

5. **Focus ring** (`input.css:138-142`): global `:focus-visible { outline: 2px solid accent; outline-offset: 2px; border-radius: 4px }`.
   - The `border-radius: 4px` applies to any focused element, so a focused cell or button gets rounded corners while focused.
   - Outlines of cells inside an `overflow-hidden` grid get clipped; use a negative `outline-offset`.
   - `tests/e2e/test_responsive_round2.py:123-131` expects a visible focus style (settings page only).

6. **Reduced motion** (`input.css:156-163`): all animations and transitions are forced to 0.01 ms with `!important`. Do not drive logic from `transitionend` / `animationend`. `window.prefersReducedMotion()` exists (`layout.js:14-16`).

7. **iOS input zoom rule** (`input.css:166-172`): every `input` (except checkbox/radio/range), `select` and `textarea` is forced to `font-size:16px !important` below 1024 px or on coarse pointers.
   - A hidden `<input>` used for keyboard capture would be affected.
   - A `<select>` for difficulty is forced to 16 px, which is fine.

8. **Global checkbox/radio size** (`input.css:577-599`): 1.25rem, 1.5rem below 1024 px, `accent-color` set. This affects any checkbox-based toggle on the sudoku or settings page.

9. **Table → cards rules** only apply to `.responsive-table` (`input.css:504-562`). A plain `<table>` board is safe. `.markdown-body table{display:block}` only applies inside `.markdown-body`.

10. **z-index map.**
    - mobile header 40 (`base.html:34`)
    - menu backdrop 45 (`input.css:636`)
    - sidebar 50 (`sidebar.html:2`)
    - `.modal-overlay` 60 (`input.css:355`)
    - tasks toast 70 (`tasks.js:28`)
    - offline banner 90 (`input.css:866`)
    - skip link 100 (`base.html:26`)
    
    A hints popover or menu must be above 40 if it overlaps the top bar. A modal built on `.modal-overlay` already is.

11. **Offline banner covers the bottom of the screen** on every page when `navigator.onLine` is false (§7).

12. **Short landscape phone (667×375):** only ~322 px of height under the top bar. This size is in `SHOT_SIZES`. Existing pages use `@media (max-height: 480px)` variants (`input.css:625`, `ai-chat.html:30`).

13. **Key handling:** see §4. Only Ctrl/⌘+K and Esc-while-drawer-open are global. The switcher input bubbles keydowns to `document`.

14. **`lockScroll` is a counter** (`layout.js:9-13`). Unbalanced `lockScroll(true)` calls leave `.scroll-container` at `overflow:hidden!important` (`input.css:651-653`). `tasks.js:81` guards against double toggles.

15. **Script order:** page scripts run before `layout.js`, `pwa.js` and `vault_nav.js` (§1).

16. **`lang="en"`** on `<html>` (`base.html:2`) although much of the UI is Russian. It affects hyphenation and screen readers only.

17. **Service worker serves stale static for one load after a deploy** (§7).

18. **`browser_errors` treats every ≥ 400 response and console error as a failure** (§8). Server refusals for disabled hints are 4xx by design.

19. **Serial middleware in tests** (`settings_test.py:42`): requests are processed one at a time. Many rapid parallel `fetch` calls (one per move) are serialised and slow, and `wait_for_load_state("networkidle")` waits for them. A polling timer on the page would keep `networkidle` from settling.

20. **Sidebar stats fetch.** `/api/sidebar-stats/` fires on every page load (`sidebar.html:70`). Request-count or network-idle assertions on the sudoku page will see it.

---

## Not checked
- No browser was opened and no test was run. Header heights, available board space and the pull-to-refresh behaviour are derived from the CSS and should be confirmed in the first Playwright run.
- Whether pull-to-refresh actually fires on Android Chrome with this shell is unknown (no device).
- Backend items were not inspected: the `UserSettings` model fields, the MCP server, the scheduler, and `ai_manager/ai_manager/urls.py` beyond the `include('core.urls')` at `:26`.
- `notes.html`, `home.html`, `admin_dashboard.html`, `chat.js`, `notes.js`, `note_editor.js`, `markdown.js` and `graph.js` were only partially read (skeleton lines, key handlers, storage keys).

## Key absolute paths
- `ai_manager\templates\base.html`
- `ai_manager\templates\sidebar.html`
- `ai_manager\templates\settings.html`
- `ai_manager\templates\ai-chat.html`
- `ai_manager\templates\vault\weekly.html`
- `ai_manager\templates\vault\graph.html`
- `ai_manager\static\css\input.css`
- `ai_manager\static\css\styles.css`
- `ai_manager\static\js\csrf.js`
- `ai_manager\static\js\layout.js`
- `ai_manager\static\js\pwa.js`
- `ai_manager\static\js\sw.js`
- `ai_manager\static\js\vault_nav.js`
- `ai_manager\static\js\settings.js`
- `ai_manager\static\js\twofa.js`
- `ai_manager\static\js\weekly.js`
- `ai_manager\static\js\tasks.js`
- `ai_manager\ai_manager\settings.py`
- `ai_manager\ai_manager\settings_test.py`
- `ai_manager\core\views\pages.py`
- `ai_manager\core\views\pwa.py`
- `ai_manager\core\views\utils.py`
- `ai_manager\core\views\api.py`
- `ai_manager\core\urls.py`
- `ai_manager\pytest.ini`
- `ai_manager\tests\conftest.py`
- `ai_manager\tests\e2e\conftest.py`
- `ai_manager\tests\e2e\responsive_helpers.py`
- `ai_manager\tests\e2e\test_responsive.py`
- `ai_manager\tests\e2e\test_responsive_round2.py`
- `ai_manager\tests\e2e\test_screenshots.py`
- `ai_manager\tests\e2e\test_e2e_csp.py`
- `ai_manager\tests\e2e\test_e2e_errors.py`
- `ai_manager\tests\acceptance\test_round5.py`
- `ai_manager\tests\test_security_hardening.py`
- `ai_manager\tests\test_pages.py`

Skipped: any live browser measurement and all backend files beyond the views that feed these templates. Main risks: the 44 px tap-target test against `<button>` cells or a one-row digit pad, and one stale load of `sudoku.js`/`styles.css` from the service worker after each deploy.