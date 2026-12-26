# Second Brain AI — notes for Claude

Django 6.1 app (single app `core`) in `ai_manager/`. Production DB: PostgreSQL (docker-compose `db`).
Frontend: Django templates + vanilla JS (`ai_manager/static/js/*.js`) + Tailwind v4 CLI (`static/css/input.css` → `styles.css`).
AI: `core/rag_engine.py` (LlamaIndex + Chroma + HuggingFace embeddings; Ollama local / Gemini cloud). Git vault sync: `core/git_sync.py`.

## Launcher (repo root) — main way to start
- `start.bat` (→ `start.ps1`): env checks → DB copy (only if missing) → `check` + `migrate` (settings_local)
  → `npm run build` → fast tests → `runserver` + browser. Switches: `-Install`, `-FullTests`, `-SkipTests`,
  `-Force` (start even if tests fail), `-Port N`, `-Watch`, `-Tunnel`, `-Docker` (prod compose!), `-NoBrowser`, `-NoServer`.
- Logs: `logs/runs/run_*.log` (last 30 kept, git-ignored) + `logs/runs/history.csv`. Never reads `.env`.
- AI env vars (see `.env.example`): `GEMINI_MODEL_DEFAULT/SMART`, `GEMINI_FALLBACK_MODELS`, `OLLAMA_HOST`,
  `CHAT_HISTORY_MESSAGES`, `PROMPT_TOKEN_BUDGET_*`; labels/limits in `core/ai_models.py`.
  `scripts/list_gemini_models.py` lists the key's models (owner runs it; it calls Google).

## Production / tasks (Round 3)
- Prod: `Dockerfile` (multi-stage), `docker-compose.yml` (db, web, scheduler, tunnel), `docker/entrypoint.sh`,
  scripts in `deploy/` (bash, LF via `.gitattributes`); step-by-step guide: `docs/DEPLOY.md` (Russian). `/healthz/` = probe.
  Compose check without the real `.env`: `ENV_FILE=.env.test.example docker compose --env-file .env.test.example config --quiet`.
- Tasks: one Obsidian note is the source of truth (`docs/TASKS_FORMAT.md`); `core/tasks_md.py` (pure parser),
  `core/vault_writer.py` (THE only way to write to a vault: lock → pull → op → commit → push, retry),
  `core/tasks_service.py` (cache + outbox); `manage.py sync_tasks`, `export_tasks_to_note`.
  Tests use local bare repos (`tests/vault_helpers.py`); conftest blocks real git unless a test patches `Repo`.

## Round 4 (editor, agent, API)
- Notes editor: `core/notes_service.py` (save with SHA conflicts, offline outbox, rename with link update, per-note re-index),
  `core/views/notes_api.py`, `static/js/note_editor.js` + bundled CodeMirror `static/vendor/sb-editor.js`.
- AI: `core/ai_providers.py` (Gemini chain / Ollama / Claude, one `chat()`), `core/agent.py` (tools → overlay →
  `AgentBatch`, apply/reject/revert; never writes without confirmation), chat UI `static/js/agent_chat.js`.
- REST API: `core/api_v1.py` (+ `url_normalize.py`, `frontmatter.py`), docs `docs/API.md`; the Link2Note contract
  `docs/link2note/API_CONTRACT.md` + `contract/*.json` is checked by `tests/test_api_contract.py`. Allowed tags: ONE setting `ALLOWED_TAGS`.
- Tests: `settings_test` adds `tests/serial_middleware.py` (live_server + in-memory SQLite → one request at a time).

## Round 5 (web vault, PWA, 2FA)
- Read-only index of the user's clone: `core/vault_index.py` (search, tags, mentions, graph, tasks; cached scan);
  server render `core/render.py` (callouts, checkboxes → `notes_service.set_task_status`, embeds, raw HTML escaped);
  Dataview-lite `core/dataview.py` (own parser, sandboxed); weekly notes `core/weekly.py`; views `core/views/vault_views.py`.
- PWA: `/manifest.webmanifest`, `/sw.js` (`static/js/sw.js`, `pwa.js` = offline banner + capture queue); 2FA: `core/twofa.py`,
  `views/security.py`, second login step in `views/auth.py`. Ctrl+K switcher `static/js/vault_nav.js`; graph `static/js/graph.js`.
- Obsidian in the browser: compose service `obsidian` (profile, off by default); Access/2FA/Obsidian docs: `docs/DEPLOY.md` §13–14.

## MCP connector + security review (night 2026-11-29)
- `core/mcp_server.py` (SDK `mcp` 2.x `MCPServer`, stateless JSON Streamable HTTP at `/mcp`), served by a SEPARATE
  uvicorn process `ai_manager/mcp_asgi.py` (compose service `mcp`, :8001, entrypoint role `mcp`). Token scope `claude`,
  `BearerAuth` ASGI wrapper + per-tool re-auth from `ctx.headers`; writes only via notes_service/tasks_service.
  Journal `McpCallLog` → `/claude-log/`. Guide: `docs/CLAUDE_CONNECTOR.md`. Tests: `tests/test_mcp_connector.py` (real uvicorn + `mcp.Client`).
- Connector v2 (2026-12-25): 13 note/task tools (+ `edit_note`, `move_note`, `task_update`; `create_note` keeps ready frontmatter,
  `append_to_note` before «🔗» / under `heading`). Write logic stays in `notes_service` behind flags (`as_is`, `dedupe`,
  `before_moc`, `heading`) so REST/editor keep their output; names resolve like Obsidian for everyone
  (`notes_service.disk_rel`: NFC + case-insensitive against the directory listing). Tests: `tests/test_mcp_v2.py`; old calls are pinned
  by `tests/test_mcp_compat.py` + `tests/data/mcp_compat_main.json` (recorded on main — do not re-record casually).
- Rights are checked twice: by the tool on the request, and in `vault_writer.vault_apply` on the paths really changed
  (`CHANGE_GUARD`, set in `mcp_server._call`). Refused `/mcp` requests are journaled (`log_unauthorized`, user = NULL).
- Tails (same night): cache = database table `sb_cache` (migration `core.0015`; tests keep LocMem, use the `db_cache`
  fixture); `notes_service.disk_rel` finds notes stored under NFD names; logout is POST-only; RAG index sync =
  `rag_engine.sync_index` + manifest `chroma_db/<collection>.manifest.json` (generation counter: a process re-opens
  its Chroma client when another process wrote). Tests: `tests/test_v2_tails.py`, `tests/test_rag_sync.py`.
- Async test code must go through `tests.test_mcp_connector.run_async` (Playwright leaves a loop in the main thread).
- Security: `docs/security/REVIEW.md` / `QUESTIONS.md`; CSP via Django `SECURE_CSP` (inline scripts need `nonce="{{ csp_nonce }}"`),
  `REGISTRATION_OPEN`, login throttling, `VAULT_GIT_PROTOCOLS`, `manage.py check_vault_urls`.

## Sudoku (app `sudoku`, `/sudoku/`)
- Spec/plan/report: `docs/specs/sudoku.md`, `sudoku-plan.md`, `docs/reports/sudoku-summary.md`. Second Django app, same login.
- `sudoku/engine/` (pure: grid, 18-technique logic solver, generator; no Django/AI), `sudoku/pool.py` + `data/pool.json`
  (200 bundled puzzles; `manage.py sudoku_load_pool [--replace]` / `sudoku_fill_pool`). Levels = hardest technique AND the
  number of givens (`generator.GIVENS`: easy 36–40, medium 32–35, hard 28–31; `generator.fits`).
- Game is event-sourced: `sudoku/game.py` reducer == the one in `static/js/sudoku_game.js` (shared cases
  `tests/sudoku/reducer_cases.json`); `sudoku/services.py` (start, `ingest` of client-numbered events, hints, analysis cache,
  replay frames, export). The solution NEVER goes to the browser or MCP before the game ends; hints are off by default
  (`SudokuSettings`, block in site settings) and the server refuses a disabled kind (`tests/sudoku/test_sudoku_leaks.py`).
- Conveniences (`services.COMFORTS`: `auto_remove_notes` → `place` mark `auto`, `auto_complete` → mark `autofill`, button
  «Заполнить остальное») are on by default, independent of the hints switch, never make a game «assisted».
- `sudoku/analysis.py` (mistakes/misses/stalls, no AI; a miss counts idle time only — `SUDOKU_IDLE_S`), `sudoku/reports.py` (weekly note via `vault_writer.vault_apply`, keeps
  everything under `## 🤖 Разбор Claude`), `manage.py sudoku_tick` (compose service `sudoku-scheduler`),
  `sudoku/mcp_tools.py` (read-only `sudoku_games/game/stats`, registered at the end of `core/mcp_server.py` through its
  `_call` wrapper → 16 MCP tools in all; the list is pinned in `tests/test_mcp_v2.py::TOOLS`, `test_mcp_connector.py`, `sudoku/test_sudoku_mcp.py`,
  `INSTRUCTIONS` and the table in `docs/CLAUDE_CONNECTOR.md`).
- `services`, `reports`, `mcp_tools`, `sudoku_tick` must stay light: no import of `sudoku.views` / `core.views` (torch).
- Tests: `tests/sudoku/` (e2e in `test_sudoku_e2e.py`; its `one_connection` fixture serialises DB access with the live server).
- Page shell height: `.h-app` / `.min-h-app` (100dvh) — never `h-screen` (100vh hides the page bottom under Android's
  address bar); pinned by `tests/test_viewport_height.py`. Sudoku times are shown in `SUDOKU_TZ` (`sdk_local` filter).

## Commands (run from `ai_manager/`, Windows venv at `../venv`)
- Local server on a SQLite **copy** of the DB (never the prod DB). On a fresh checkout create the copy first
  (only if missing): `cp db.sqlite3 audit_copy_db.sqlite3` (path override: env `AUDIT_SQLITE_PATH`). Default port 8000.
  `.env` is optional for local start (SECRET_KEY falls back to a dev key; AI needs GEMINI_API_KEY/OLLAMA_HOST).
  `../venv/Scripts/python.exe manage.py migrate --settings=ai_manager.settings_local`
  `../venv/Scripts/python.exe manage.py runserver --settings=ai_manager.settings_local`
  (first import of `core.rag_engine` loads the HF embedding model — slow, needs network once)
- Tailwind (in `ai_manager/`, where package.json is; styles.css is committed so not needed to start): `npm run build` (one-off) / `npm run dev` (watch)
- Tests (all, incl. Playwright E2E via installed MS Edge): `../venv/Scripts/python.exe -m pytest`
  - only unit/integration: `-m "not e2e and not responsive"`; responsive only: `-m responsive`
  - screenshots (11 sizes, `responsive_helpers.SHOT_SIZES`): `SCREENSHOT_DIR=../docs/audit/responsive/round2/after ../venv/Scripts/python.exe -m pytest tests/e2e/test_screenshots.py`
  - design system: tokens + components (`.btn`, `.field`, `.badge`, `.modal-overlay`, `.empty-state`, …) in `static/css/input.css`; use `text-fg/text-soft/text-muted`, `bg-accent/10`, not `opacity-*` on text
  - after editing templates/CSS: `npx @tailwindcss/cli -i ./static/css/input.css -o ./static/css/styles.css --minify` (Tailwind v4: use `bg-x/20`, not `bg-opacity-20`)
  - settings: `ai_manager/settings_test.py` (in-memory SQLite, logs to null)
- Docker/prod: `docker compose up` (gunicorn, Postgres, cloudflared).

## Structure
- `core/models.py` UserSettings (1:1 User, encrypted GitHub token), Task, ChatMessage
- `core/views/{auth,pages,api,admin}.py`, routes in `core/urls.py`
- `templates/` base.html + sidebar.html shell; pages extend base.html
- `tests/` pytest suite; `tests/e2e/` Playwright
- Audit docs: `docs/SITE_MAP.md`, `docs/TEST_PLAN.md`, `docs/BUGS.md`, `docs/audit/*`

## Rules
- Never read/commit `.env`; external APIs (Gemini, Ollama, GitHub, HF) are always mocked in tests.
- **Pushing `main` deploys it.** The server checks `origin/main` every 2 minutes (`deploy/autodeploy.sh`, timer
  `secondbrain-autodeploy`, docs/DEPLOY.md §16) and runs `deploy/update.sh` on a new commit. Push `main` only with the
  full suite green; keep unfinished work in a branch. One-off server commands still need the owner (the timer runs only `update.sh`).
