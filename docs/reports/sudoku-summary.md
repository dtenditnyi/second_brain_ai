# Судоку на сайте Second Brain — итоговый отчёт

Ветка `feature/sudoku`, работа ночью 25–26 декабря 2026 (ночью ПК перезагрузился; утром работа продолжена с того же места).
Подробный ход работы и все решения — в `docs/reports/sudoku-log.md`. План и таблица приёмки — `docs/specs/sudoku-plan.md`.

**Pull request:** не открыт — на ПК нет `gh`, а плагин GitHub не подключился. Открыть одним нажатием:
<https://github.com/dtenditnyi/second_brain_ai/compare/main...feature/sudoku>.
В `main` ничего не пушилось и не вливалось (`main` = `origin/main` = b90286d, как в начале ночи). На сервер не ходил, ничего не выкладывал.

## 1. Что сделано

Все пять этапов закоммичены и запушены.

| Этап | Что появилось | Коммит |
|---|---|---|
| 1. Решатель и генератор | Чистый Python без Django: решатель на 18 техниках, генератор с оценкой уровня по самой сложной технике, запас из 200 сеток в репозитории (по 40 на уровень), команды `sudoku_load_pool`, `sudoku_fill_pool` | 35fdfbb, f452af0 |
| 2. Игра | `/sudoku/` (5 уровней на самой странице), страница партии (телефон 390×844 без прокрутки, потом ПК), заметки 3×3, отмена/возврат, пауза, запись каждого действия, работа при обрыве сети и перезагрузке, шесть видов подсказок за настройками (по умолчанию выключены), блок «Судоку» в Настройках, пункт в меню | 75c71bb, e92568d |
| 3. Разбор и повтор | Анализ законченной партии (ошибки, промахи пальцем, пропуски, затупы, ошибки в заметках, техники — «предположительно», темп), страница повтора с ползунком и отметками, выгрузка JSON | 30a8ef9 |
| 4. Отчёт и статистика | Недельная заметка в Obsidian (через `vault_writer`, разбор Claude при перезаписи сохраняется), команда `sudoku_tick` и контейнер `sudoku-scheduler`, страница `/sudoku/stats/` | 1af6368 |
| 5. Claude через MCP | Три инструмента только для чтения: `sudoku_games`, `sudoku_game`, `sudoku_stats` (всего в коннекторе стало 13) | 95287fd, e4ce37e |
| Финал | Правки по независимому ревью всей ветки, тест всего пути на локальной копии, этот отчёт | последний коммит ветки |

По «Главному, что я хочу»:

1. Обычное судоку, пять уровней (Лёгкий, Средний, Сложный, Эксперт, Мастер), уровень выбирается на `/sudoku/`.
2. Заметки как на образце: кнопка режима, мелкие серые цифры 3×3 на своих местах, режим виден («Заметки ВКЛ», `aria-pressed`).
3. Подсказки выключены. В Настройках — блок «Судоку»: главный переключатель и шесть галочек. Вид выключен → кнопки нет
   и сервер отказывает (403). На экране одна кнопка «Подсказки» с меню, в стороне от «Заметки / Стереть / Отменить».
   Каждое использование — событие в журнале партии. Партии с подсказками а–д помечены «с подсказками» и считаются отдельно
   (время, ошибки, пропуски, затупы, техники).
4. Нет сердечек, жизней, лимита ошибок, монет, магазина, бомб, рекламы, серий и уведомлений.
5. Ходы сверяет сервер и записывает ошибку. Без подсветки ошибки не показываются; полная неверная сетка → «Есть ошибка» без места.
   Все ошибки видны в разборе после партии.
6. Записывается каждое действие (что, где, когда); поле и заметки восстанавливаются на любой момент (страница повтора).
7. Цвета, шрифты и рамки — из темы сайта, светлая и тёмная; с образца взято только расположение.
8. Сначала телефон (390×844 и 360×640 без прокрутки), потом ПК.
9. Партии — в базе сайта; в Obsidian уходит только недельная сводка; Claude читает партии через коннектор сайта.

Решение сетки не попадает ни в браузер, ни в MCP до конца партии — это проверяют тесты `test_sudoku_leaks.py`,
`test_sudoku_mcp.py` и отдельный перебор независимого ревьюера (40 прогонов с двумя разными решениями одной сетки:
ответы сервера и MCP совпали байт в байт; около 3000 испорченных запросов — ни одной ошибки 500 и ни одной утечки).

## 2. Что не сделано и что важно знать

- **Pull request не открыт** (нет `gh`) — ссылка выше.
- **Вживую на сервере раздел не запускался** (деплой запрещён заданием). Проверено тестами и на локальном сервере с копией базы.
- **С настоящего телефона не проверялось** — только браузер Edge в размерах 390×844 и 360×640. Чек-лист — в разделе 8.
- **Два старых теста падают, если запускать весь набор одним процессом** (`python -m pytest` без `-m`):
  `tests/test_mcp_connector.py::test_real_sdk_client_over_http` и `::test_non_http_scopes_are_refused` —
  `asyncio.run() cannot be called from a running event loop`. Это не от судоку: то же самое даёт
  `pytest tests/e2e/test_e2e_flows.py tests/test_mcp_connector.py` на файлах из `main`
  (после любого браузерного теста в главном потоке остаётся цикл событий Playwright). Чужие тесты менять нельзя, поэтому
  не тронуто. Починка — одна строка в каждом: запускать `asyncio.run` в отдельном потоке (так уже сделано в `test_sudoku_mcp.py`).
  По отдельности (быстрый набор и e2e, как снималось исходное состояние) всё зелёное.
- **Ревью этапов 3 и 4 отдельными субагентами не было**: ревьюер этапа 3 оборвался при перезагрузке ПК. Вместо них —
  одно независимое ревью всей ветки в финале; его замечания исправлены (раздел 5).
- **Пропущенная неделя старше прошлой не догоняется.** Планировщик пишет заметку за текущую неделю (после воскресенья 20:00)
  и проверяет прошлую. Если контейнер `sudoku-scheduler` простоит больше недели, заметку за более старую неделю можно
  создать вручную: `manage.py shell` → `reports.write_weekly_report(user, monday)`.
- **История на главной показывает 30 последних партий**, без листания. Более старые открываются по адресу повтора и есть в выгрузке JSON.
- **`deploy/restore.sh` не знает про новый контейнер** (скрипты `deploy/` менять было нельзя): перед восстановлением бэкапа
  выполните `docker compose stop sudoku-scheduler`. Записано в `docs/DEPLOY.md` §15.
- **Найдено, но не моё:** очень глубоко вложенный JSON в теле запроса даёт ошибку 500 (`RecursionError` в `core/views/utils.py`).
  Было и до ветки, файл вне разрешённых правок. Наружу ничего не утекает, но стоит починить отдельно.
- Мелочь: если верную цифру стереть и поставить заново, в разборе она считается как два хода (число ходов и техник чуть завышается).

## 3. Таблица приёмки

Отметки: **выполнен / частично / не выполнен**. Тесты — в `ai_manager/tests/sudoku/`. Итог: 72 строки выполнены, 1 частично (П8 — нет pull request).

| № | Требование | Отметка | Проверка |
|---|---|---|---|
| G1 | `/sudoku/`: пять уровней, выбор на самой странице | **выполнен** | `test_sudoku_pages.py::test_home_offers_five_levels`, `::test_level_is_not_in_site_settings`; e2e `test_full_game` |
| G2 | Заметки 3×3 на своих местах, серые; режим заметок хорошо виден | **выполнен** | e2e `test_notes_mode` (позиция цифры в клетке, `aria-pressed`, метка «ВКЛ»); скриншоты |
| G3а | Подсказки выключены по умолчанию | **выполнен** | `test_sudoku_models.py::test_settings_default_all_off` |
| G3б | Блок «Судоку» в настройках: главный переключатель + 6 галочек, других настроек нет | **выполнен** | `test_sudoku_hints.py::test_settings_block_on_settings_page`, `::test_settings_save_roundtrip`, `::test_settings_block_has_only_hint_options` |
| G3в | Вид выключен → нет кнопки и сервер отказывает (проверка на сервере) | **выполнен** | `test_sudoku_hints.py::test_hint_disabled_is_refused[вид]` (6 видов), `::test_master_switch_off_overrides_kinds`, `::test_hint_controls_absent_when_disabled` |
| G3г | Вид включён → работает, пишет событие | **выполнен** | `test_sudoku_hints.py::test_hint_enabled_works_and_is_logged[вид]`, `::test_next_step_two_stages`, `::test_reveal_cell_returns_single_digit`; e2e `test_each_hint_from_menu` |
| G3д | Одна кнопка «Подсказки» с меню, отдельно от «Заметки / Стереть / Отменить» | **выполнен** | e2e `test_hints_button_is_separate_from_action_row` (нет в строке действий; расстояние до кнопки «Заметки» ≥ 150 px на 390×844) |
| G3е | Партия с подсказкой а–д помечена, автоудаление не помечает; в статистике и отчётах отдельно | **выполнен** — после финального ревью ошибки, пропуски, затупы и техники тоже считаются раздельно; `test_sudoku_stats.py::test_mistakes_of_hinted_games_stay_out_of_clean_numbers`, `test_sudoku_report.py::test_hinted_games_do_not_mix_into_mistakes_and_misses` | `test_sudoku_hints.py::test_assisted_flag[вид]`, `::test_auto_remove_notes_does_not_mark_assisted`; `test_sudoku_stats.py::test_clean_and_assisted_are_separate`; `test_sudoku_report.py::test_assisted_games_reported_separately` |
| G4 | Нет сердечек, жизней, лимита ошибок, монет, магазина, бомб, рекламы, серий, уведомлений | **выполнен** | `test_sudoku_pages.py::test_no_lives_coins_ads_streaks` (поиск по шаблонам и JS); `test_sudoku_api.py::test_many_mistakes_do_not_end_game` |
| G5а | Сервер сверяет ходы с решением и записывает ошибку | **выполнен** | `test_sudoku_api.py::test_wrong_digit_is_recorded_server_side` |
| G5б | Без подсветки сайт ошибок не показывает; полная неверная сетка → «Есть ошибка» без места | **выполнен** | `test_sudoku_leaks.py::test_wrong_and_right_answers_identical[набор включённых видов без подсветки]`, `test_sudoku_api.py::test_full_wrong_grid_says_error_without_place`; e2e `test_wrong_full_grid_message`, `test_no_visual_error_cue_when_hints_off` (неверная цифра и дубль исходной имеют те же классы и цвета, что верная; счётчик остатка не меняет цвет) |
| G5в | Все ошибки видны в разборе после партии | **выполнен** | `test_sudoku_analysis.py::test_wrong_digit_error_with_contradiction_and_fix_time`; `test_sudoku_replay.py::test_replay_shows_errors` |
| G6а | Записывается каждое действие: цифра, стирание, заметка, отмена, возврат, пауза, подсказка — что, где, когда | **выполнен** | `test_sudoku_api.py::test_every_action_type_is_recorded`; e2e `test_full_game` (число событий в базе) |
| G6б | По событиям восстанавливается поле и заметки на любой момент | **выполнен** | `test_sudoku_reducer.py::test_replay_equals_state` (случайные последовательности, hypothesis), `::test_state_at_any_moment`, `::test_shared_cases`; e2e `test_js_reducer_matches_python` |
| G7 | Вид в теме сайта, светлая и тёмная; со скриншота только расположение | **выполнен** | e2e `test_light_and_dark_theme` (контраст исходных и своих цифр ≥ 4,5, заметок ≥ 3 — на обычной и подсвеченной клетке, в обеих темах), `test_layout_order_matches_reference` (уровень/таймер/пауза выше поля, поле выше строки кнопок, она выше цифр; остаток под цифрой); `test_sudoku_pages.py::test_css_uses_theme_tokens_only` (в блоке `.sdk-*` нет жёстких цветов); скриншоты + сравнение глазами, запись в журнале |
| G8 | Сначала телефон 390×844 без прокрутки, потом ПК | **выполнен** | e2e `test_no_scroll_on_phone` (нет вертикальной и горизонтальной прокрутки, `overflowing == []`), весь e2e-набор на 390×844 и 1440×900 |
| G9 | Партии в базе; в Obsidian только недельная сводка; Claude читает через MCP | **выполнен** | `test_sudoku_report.py::test_only_weekly_note_is_written` (в хранилище один новый файл); `test_sudoku_mcp.py::test_tools_over_real_http_client` |
| С4-1 | «Продолжить», история, статистика на главном экране | **выполнен** | `test_sudoku_pages.py::test_home_continue_history_stats_links` |
| С4-2 | Ввод: клетка → цифра; ПК: стрелки, 1–9, N, Backspace, Ctrl+Z | **выполнен** | e2e `test_keyboard_controls` |
| С4-3 | Подсветка строки/столбца/квадрата и одинаковых цифр; остаток под цифрой | **выполнен** | e2e `test_highlights_and_remaining_counts` |
| С4-4 | Исходные и мои цифры разного цвета; исходные менять нельзя | **выполнен** | e2e `test_given_cells_locked_and_styled`; `test_sudoku_reducer.py::test_given_cells_cannot_change` |
| С4-5 | Кнопки: заметки, стереть, отменить, вернуть, пауза; рядом нет опасного | **выполнен** | e2e `test_undo_redo`, `test_action_row_has_only_safe_buttons` |
| С4-6 | «Сдаться» и «Новая игра» в меню, с подтверждением | **выполнен** | e2e `test_give_up_needs_confirmation`; `test_sudoku_api.py::test_new_game_requires_confirm_when_unfinished` |
| С4-7 | Пауза скрывает поле; автопауза при уходе со вкладки | **выполнен** | e2e `test_pause_hides_board`, `test_autopause_on_hidden_tab` |
| С4-8 | Обновил страницу / пропала сеть / закрыл браузер — партия с того же места | **выполнен** | e2e `test_reload_mid_game_keeps_state`, `test_offline_moves_are_sent_after_reconnect`, `test_unsent_queue_survives_reload` |
| С4-9 | Ходы сначала в localStorage, потом пачкой; повтор без дублей | **выполнен** | `test_sudoku_api.py::test_batch_resend_creates_no_duplicates`, `::test_seq_gap_returns_409`; e2e `test_offline_…` |
| С4-10 | Решение не отправляется в браузер; правильность проверяет сервер | **выполнен** | `test_sudoku_leaks.py::test_no_solution_in_any_response_while_unfinished` (все адреса и все типы ответов), `::test_page_html_and_js_have_no_solution` |
| С4-12 | Одна подсказка на запрос; поля `payload` от браузера не принимаются; без сети подсказки нет | **выполнен** | `test_sudoku_hints.py::test_batch_with_two_hints_is_rejected`, `::test_client_payload_fields_are_ignored`; e2e `test_hint_unavailable_offline` |
| С4-13 | Протокол не теряет ходы молча и не заклинивает | **выполнен** | `test_sudoku_api.py::test_stale_client_gets_diverged_not_silent_skip`, `::test_rejected_event_does_not_block_queue`, `::test_complete_on_partial_grid_is_422`, `::test_same_seq_different_content_is_409`, `::test_resend_of_failed_complete_is_not_resync`, `::test_resend_returns_stored_results`, `::test_finished_game_rejects_events`; e2e `test_two_tabs_resync`, `test_reload_after_lost_response_no_double_apply`, `test_lost_hint_response_resyncs`, `test_expired_session_message` |
| С4-14 | Подсказки не дают бесплатных «оракулов» | **выполнен** | `test_sudoku_leaks.py::test_highlight_enabled_midgame_reveals_nothing_on_reload`, `test_sudoku_hints.py::test_next_step_with_error_is_logged_and_assisted`, `::test_auto_notes_do_not_reveal_wrong_digits` |
| С4-15 | Сводки не выдают ход незаконченной партии | **выполнен** | `test_sudoku_leaks.py::test_active_game_views_identical_for_right_and_wrong_move` (главная, статистика, API, экспорт; на этапе 5 — три MCP-инструмента; на этапе 4 — отчёт), `::test_responses_have_only_allowed_keys` |
| С4-16 | Вход и чужие партии | **выполнен** | `test_sudoku_api.py::test_all_sudoku_urls_require_login` (обход `sudoku.urls.urlpatterns`), `::test_other_users_game_is_404` (страница, GET, events, replay, export), `::test_json_endpoints_enforce_csrf` |
| С4-17 | Нет прокрутки и на низком телефоне | **выполнен** | e2e `test_no_scroll_on_phone[360x640]` |
| С4-18 | Двойное нажатие на уровень не даёт 500 | **выполнен** | `test_sudoku_api.py::test_double_new_game_redirects_to_existing` |
| С4-11 | «Открыть клетку» — одна цифра одним запросом | **выполнен** | `test_sudoku_hints.py::test_reveal_cell_returns_single_digit` |
| С5-1 | Решатель и генератор — чистый Python без Django | **выполнен** | `test_sudoku_engine_purity.py` |
| С5-2 | Сетка: ровно одно решение; решается логикой, иначе выбросить | **выполнен** | `test_sudoku_engine_pool.py`, `test_sudoku_engine_generator.py` |
| С5-3 | Уровень = самая сложная техника (+ сколько раз), не число пустых клеток | **выполнен** | `test_sudoku_engine_solver.py::test_grade_reports_level_by_hardest_technique`, `::test_technique_table_matches_the_spec_levels`; `test_sudoku_engine_pool.py::test_rating_grows_with_how_often_the_hardest_technique_is_needed`, `::test_level_does_not_follow_the_number_of_empty_cells` |
| С5-4 | Шаг решателя: техника, клетки, цифра, исключения, пояснение по-русски | **выполнен** | `test_sudoku_engine_solver.py::test_step_format_and_russian_explanation` |
| С5-5 | Запас ≥ 30 на уровень, `sudoku_fill_pool`, планировщик пополняет; игра стартует сразу | **выполнен** | `test_sudoku_pool_commands.py::test_load_pool_is_idempotent`, `::test_fill_pool_reaches_minimum`; `test_sudoku_tick.py::test_tick_fills_pool`; `test_sudoku_api.py::test_new_game_loads_pool_file_when_db_empty`, `::test_exhausted_level_says_so` |
| С5-6 | Одна сетка не выдаётся дважды | **выполнен** | `test_sudoku_api.py::test_same_puzzle_not_given_twice` |
| С5-7 | Проверочная сетка: три варианта + с3к7 = 9 | **выполнен** | `test_sudoku_engine_reference.py` (4 теста, см. этап 1) |
| С6-1 | Таблицы и поля раздела 6; `givens` уникально; `(game, seq)` уникально; одна незаконченная партия | **выполнен** | `test_sudoku_models.py` |
| С6-2 | Типы событий раздела 6 | **выполнен** | `test_sudoku_api.py::test_every_action_type_is_recorded`, `::test_check_failed_and_complete_events` |
| С6-3 | `t_ms` без пауз; промахи и отмены сохраняются, ничего не удаляется | **выполнен** | e2e `test_timer_stops_on_pause`; `test_sudoku_api.py::test_undo_keeps_original_events` |
| С6-4 | Выгрузка партии и диапазона дат в JSON | **выполнен** | `test_sudoku_replay.py::test_export_game_and_date_range`, `::test_export_excludes_unfinished` |
| С7-1 | Пропуски, затупы, ошибки, ошибки в заметках, промахи, техники, необъяснённые, темп, подсказки | **выполнен** — добавлены `test_pause_does_not_cut_a_stall_in_two`, `test_wrong_digit_brought_back_by_redo_is_an_error`, `test_erase_that_wipes_the_right_note_is_a_note_error` | `test_sudoku_analysis.py` (по тесту на каждую строку таблицы раздела 7) |
| С7-2 | Пороги в настройках | **выполнен** | `test_sudoku_analysis.py::test_thresholds_come_from_settings` |
| С7-4 | Техника названа «предположительно»; анализ пересчитывается при новой версии | **выполнен** | `test_sudoku_analysis.py::test_technique_wording_is_tentative`, `::test_fast_clean_game_has_no_misses`; `test_sudoku_replay.py::test_analysis_recomputed_on_new_version` |
| С7-3 | Страница партии только после окончания | **выполнен** | `test_sudoku_replay.py::test_replay_forbidden_until_finished` |
| С7-5 | Повтор: ползунок по времени, шаги, отметки ошибок и пропусков | **выполнен** | e2e `test_replay_slider_and_markers`; `test_sudoku_replay.py::test_replay_frames_match_events` |
| С8-1 | Воскресенье 20:00 по Бухаресту, неделя пн–вс | **выполнен** — неделя старше прошлой сама не догоняется (см. «Что не сделано») | `test_sudoku_tick.py::test_report_due_only_after_sunday_20_bucharest`, `::test_missed_sunday_report_is_created_later`, `::test_tick_does_not_touch_vault_when_unchanged`, `::test_one_users_failure_does_not_stop_others`; `test_sudoku_report.py::test_week_is_monday_to_sunday_in_bucharest`, `::test_week_label_uses_iso_year`, `::test_game_belongs_to_week_of_finish` |
| С8-2 | Запись через сервисный слой, не прямой git | **выполнен** | `test_sudoku_report.py::test_report_goes_through_vault_writer`; `test_sudoku_engine_purity.py::test_app_has_no_direct_git_or_ai` |
| С8-3 | Путь, `SUDOKU_REPORT_FOLDER`, тег `games`, `🔗 [[Игры (MOC)]]` | **выполнен** — ссылка возвращается в конец и после разбора Claude: `test_sudoku_tick.py::test_tick_puts_the_link_back_under_claudes_text` | `test_sudoku_report.py::test_report_created_in_temp_vault`, `::test_report_folder_setting` |
| С8-4 | 7 разделов заметки, до ~8 КБ | **выполнен** | `test_sudoku_report.py::test_report_sections_and_size` |
| С8-5 | < 3 партий → «мало данных»; 0 → нет заметки; повтор не стирает разбор | **выполнен** — раздел разбора теперь действительно пустой (строка-заглушка убрана) | `test_sudoku_report.py::test_less_than_three_games`, `::test_zero_games_creates_no_note`, `::test_rerun_keeps_claude_section` |
| С9 | Статистика: по уровням, график, доля без ошибок, пропуски на партию, техники; без очков и достижений | **выполнен** — числа по партиям без подсказок, с подсказками — отдельной строкой | `test_sudoku_stats.py` |
| С11-1 | Нет подсказок, пока выключены: ни кнопки, ни запроса, ни «показать ошибку» | **выполнен** | G3в + `test_sudoku_leaks.py` + поиск по коду в финальной перепроверке |
| С11-2 | Без React, сборщиков JS, Celery, Redis; без ИИ в игре, решателе, анализе | **выполнен** | `test_sudoku_engine_purity.py::test_app_has_no_direct_git_or_ai`; `git diff main -- requirements.txt ai_manager/package.json` пуст |
| С11-3 | Правки существующих разделов только разрешённые | **выполнен** | финальная проверка: `git diff --stat main...feature/sudoku` по списку разрешённых путей |
| Э1 | Проверочная сетка; 200 сеток с одним решением без угадывания; запас заполняется | **выполнен** | С5-2, С5-5, С5-7; замер времени в журнале |
| Э2 | Партия на 390×844; обновление и обрыв сети; replay = state; нет решения в ответах; подсказки выкл/вкл | **выполнен** | G8, С4-8, G6б, С4-10, G3в, G3г |
| Э3 | Анализ находит с3к7 = 9; отсутствие заметки не ошибка | **выполнен** | `test_sudoku_analysis.py::test_missed_nine_r3c7_is_found_and_only_it`, `::test_missing_note_is_not_error`, `::test_unexplained_move_is_neutral`, `::test_hinted_moves_are_not_my_finds` |
| Э4 | Отчёт на тестовых данных; повтор не стирает; пустая неделя без заметки | **выполнен** | С8-3, С8-5; `test_sudoku_tick.py::test_tick_is_idempotent` |
| Э5 | Три инструмента через настоящий MCP-клиент, только чтение, без решения незаконченной партии | **выполнен** | `test_sudoku_mcp.py::test_tools_over_real_http_client`, `::test_tools_are_read_only`, `::test_unfinished_game_never_exposes_solution`, `::test_requires_claude_scope_and_is_journaled`, `::test_other_users_games_invisible` |
| П1 | Не трогать `.env`, рабочую базу, настоящее хранилище | **выполнен** | тесты — на SQLite в памяти и временных bare-репозиториях; локальный сервер — `settings_local` |
| П2 | CSP: без inline-обработчиков и внешних ресурсов | **выполнен** | e2e `test_no_csp_violations_on_sudoku_pages`; `test_sudoku_pages.py::test_inline_scripts_have_nonce` |
| П3 | Service worker не кэширует запросы игры | **выполнен** | e2e `test_service_worker_does_not_cache_game` (в `caches` нет адресов `/sudoku/`) |
| П4 | Старые тесты зелёные, новых падений нет | **выполнен** — быстрый набор и e2e + responsive, как в исходном состоянии, — без падений; два старых теста падают только при запуске всего одним процессом (было и до ветки, см. «Тесты») | полный набор до и после (исходное состояние — в журнале) |
| П5 | Планировщик: идемпотентная команда, минимальная правка compose | **выполнен** | `test_sudoku_tick.py::test_tick_is_idempotent`, `::test_loop_runs_in_one_process`, `::test_light_imports` (подпроцесс импортирует `sudoku_tick`, `reports`, `services`, `mcp_tools`; в `sys.modules` нет `torch`, `core.rag_engine`, `core.views`, `sudoku.views`; в этих файлах нет `reverse(` и `django.urls`), `::test_vault_failure_backs_off`, `::test_compose_has_sudoku_scheduler`; существующий тест `docker compose config` |
| П6 | В `main` не пушить, не вливать, не деплоить | **выполнен** | проверка `git log origin/main` в финале |
| П7 | Финальная перепроверка (часть 5 промпта) | **выполнен** — `tests/sudoku/test_sudoku_local.py::test_whole_path_on_local_copy` — 1 passed на локальном сервере | полный набор с нуля; e2e `test_whole_path_on_local_copy` (вход → уровни → партия до конца → повтор → статистика → подсказки вкл/выкл) на сервере `settings_local` — запускается только по переменной окружения, под временным пользователем, созданным в копии базы и удалённым после прохода; независимый субагент по всей ветке; поиск по коду и адресам; `git diff --stat main...` — только разрешённые пути, нет секретов, баз и больших файлов кроме скриншотов |
| П8 | Обязательные результаты | **частично** — всё есть, кроме самого pull request: `gh` не установлен — дана ссылка, PR открывается одним нажатием | `docs/reports/sudoku-log.md`, `docs/reports/sudoku-summary.md`, скриншоты светлой и тёмной темы на 390×844 и 1440×900 в `docs/reports/sudoku/`, раздел в `CLAUDE.md`, таблица в `docs/CLAUDE_CONNECTOR.md`, переменные в `docs/DEPLOY.md`, ссылка на pull request — проверяются по списку в финале |

## 4. Решения и отклонения от спецификации

Полный список из 18 отклонений с причинами — в `docs/specs/sudoku-plan.md`, раздел «Отклонения от спецификации». Главное:

- Шаблоны и JS лежат в общих папках сайта (`templates/sudoku/`, `static/js/sudoku_*.js`), а не в папке приложения:
  Tailwind и сборка образа видят только их, а `Dockerfile` менять нельзя.
- Номера событий ведёт браузер (нужно для игры без сети); сервер принимает пачку, повтор пачки дублей не создаёт.
- Подсветка ошибок не пишет отдельное событие на каждую цифру — отметка «проверено» стоит в самом событии хода.
- Подсказка — всегда отдельный запрос, одна за раз; без сети подсказок нет (иначе одной пачкой можно было бы вытянуть всё решение).
- «Следующий шаг» при ошибке на поле отвечает «На поле есть ошибка» (без места) и шага не даёт. Это тоже подсказка:
  пишется в события, партия помечается «с подсказками».
- Планировщик — новый контейнер `sudoku-scheduler` на существующей роли `scheduler`; `entrypoint.sh` и команда задач не тронуты.
- В `tests/test_mcp_connector.py` в закреплённый список инструментов добавлены три имени — единственная правка чужого теста,
  отдельным коммитом (e4ce37e). Тест не ослаблен.
- `.env.example` не менялся: все новые переменные имеют значения по умолчанию и описаны в `docs/DEPLOY.md` §15.
- «Простой ход» для пропусков — три вида одиночек; пропуск засчитывается, только если за время его доступности
  игрок дольше 60 с не ставил ни одной цифры (иначе на лёгких сетках пропуском была бы почти каждая одиночка).
- Линтера в проекте нет; «линтер» = `manage.py check`, `makemigrations --check`, `compileall`. Новых зависимостей нет.
- Локальная проверка шла не на `audit_copy_db.sqlite3`, а на её временной копии (удалена после проверки), чтобы не менять даже локальную копию.
- Новое после финального ревью: версия анализа поднята до 2 (старые разборы пересчитаются сами); в недельной заметке раздел
  «Разбор Claude» изначально пустой, а ссылка `🔗 [[Игры (MOC)]]` возвращается в конец после того, как Claude допишет разбор.

## 5. Независимое ревью всей ветки (часть 5, пункт 6)

Субагент с чистым контекстом: блокирующих замечаний нет, утечек решения и подсказок не найдено, правки вне разрешённых мест
не найдены (`styles.css` пересобран им заново — совпал с закоммиченным байт в байт). Замечания и что сделано:

| Замечание | Что сделано |
|---|---|
| Существенное: ошибки, пропуски, затупы и техники считались по всем партиям вместе, раздельно были только число партий и время | Исправлено: верхние числа — только по партиям без подсказок, у партий с подсказками свои (`assisted`); отчёт, статистика и MCP показывают их отдельной строкой. 2 новых теста |
| После того как Claude допишет разбор, ссылка на MOC оказывалась не последней строкой | Исправлено: планировщик один раз переставляет её в конец; строка-заглушка в пустом разделе убрана. Новый тест |
| Пауза разрезала затуп на два коротких | Исправлено, новый тест |
| Неверная цифра, возвращённая кнопкой «Вернуть», не считалась ошибкой | Исправлено, новый тест |
| «Стереть» на клетке с верной заметкой не считалось ошибкой в заметках | Исправлено, новый тест |
| Сбой анализа одной партии ронял бы главную, статистику и планировщик (реального сбоя не найдено) | Исправлено: такая партия записывается в журнал и пропускается. 2 новых теста |
| Дата года 0001 в выгрузке и в MCP давала ошибку 500 | Исправлено, новый тест |
| Тест полей таблиц не проверял таблицы разбора и недельного отчёта | Дополнен |
| Неделя старше прошлой не догоняется; история на главной — 30 партий; `restore.sh` не останавливает новый контейнер | Не менял, описано в разделе 2 |

Ревью этапа 1 (6 мелких замечаний) и этапа 2 (12 замечаний, 10 исправлено, 2 оставлены с объяснением) — в журнале.

## 6. Тесты

| Что | Исходное состояние (main) | Сейчас |
|---|---|---|
| Быстрый набор (`-m "not e2e and not responsive"`) | 761 passed | **1079 passed** (761 старых + 318 судоку), 0 failed |
| e2e + responsive (`-m "e2e or responsive"`) | 438 passed, 1 skipped, 1 failed (нестабильный `test_task_checkbox_reverts_on_server_error`) | 482 passed, 3 skipped, 1 failed — тот же нестабильный старый тест `test_task_checkbox_reverts_on_server_error` (страница задач; отдельно проходит 3 раза из 3, в предыдущем полном прогоне этого же утра прошёл: 483 passed, 0 failed) |
| `manage.py check`, `makemigrations --check`, `compileall` | чисто | чисто |
| Миграции с нуля на пустой базе | — | все подряд, `sudoku` 0001–0004 OK |
| Весь путь в браузере на локальном сервере (копия базы) | — | 1 passed: вход → 5 уровней → партия до конца → повтор → статистика → подсказки вкл. (все шесть работают) → выкл. (кнопки нет, сервер отвечает 403); в журнале сервера ни одной ошибки 500 |
| `docker compose config` с `.env.test.example` | — | без ошибок |

Новых падений нет. Тестов судоку: 318 быстрых и 46 браузерных (`ai_manager/tests/sudoku/`). Пропущенные тесты (3): один старый,
скриншоты (запускаются по `SCREENSHOT_DIR`) и тест всего пути (запускается по `SUDOKU_LOCAL_URL`, см. ниже).
Весь набор одним процессом: падают только два старых теста коннектора, описанные в разделе 2.

Как повторить проход всего пути (из `ai_manager/`, сервер на копии базы, пользователь — любой тестовый из этой копии):

```bash
../venv/Scripts/python.exe manage.py runserver 127.0.0.1:8791 --noreload --settings=ai_manager.settings_local
SUDOKU_LOCAL_URL=http://127.0.0.1:8791 SUDOKU_LOCAL_USER=<логин> SUDOKU_LOCAL_PASSWORD=<пароль> \
  ../venv/Scripts/python.exe -m pytest tests/sudoku/test_sudoku_local.py
```

Тест начинает и бросает партии этого пользователя и меняет его настройки подсказок — запускайте под отдельным пользователем.

## 7. Время генерации сеток

Один процесс, одна сетка: Лёгкий 0,04 с · Средний 0,05 с · Сложный 0,22 с · Эксперт ≈ 6–8 с · Мастер 0,16 с.
Запас собран заранее и лежит в репозитории (`ai_manager/sudoku/data/pool.json`, 200 сеток, по 40 на уровень), поэтому партия
любого уровня стартует сразу. На сервере `sudoku-scheduler` догенерирует уровень, когда свободных сеток меньше 30
(не дольше 10 с за проход). Проверка генератора: 3759 живых генераций — ни одной сетки с неединственным решением или неверным уровнем.

## 8. Чек-лист ручной проверки с телефона

После выкладки, с телефона (портрет):

1. Меню сайта → «Судоку». Видны пять уровней, «Статистика», история.
2. Начать «Лёгкий». Поле, кнопки и цифры помещаются без прокрутки; под каждой цифрой — сколько её осталось.
3. Нажать клетку, потом цифру. Включить «Заметки» — кнопка явно показывает «ВКЛ»; заметки мелкие, серые, на своих местах 3×3.
4. «Отменить», «Вернуть», «Стереть». Исходные цифры не меняются и отличаются цветом.
5. Кнопки «Подсказки» нет (подсказки выключены). Поставить заведомо неверную цифру — никакой подсветки.
6. Пауза: поле скрыто, таймер стоит. Свернуть браузер и вернуться — партия на паузе.
7. Включить режим полёта, сделать 3–4 хода (появится «не отправлено: N»), выключить — значок исчезает.
8. Обновить страницу посреди партии — всё на месте, таймер не сбросился.
9. Меню партии (⋮) → «Сдаться» спрашивает подтверждение.
10. Решить партию до конца → «Решено!» → «Разбор партии»: ползунок двигает поле, отметки находок кликаются.
11. «Статистика»: таблица по уровням, ничего не вылезает за экран.
12. Настройки сайта → блок «Судоку» → включить главный переключатель и, например, «Открыть клетку» → в новой партии появилась
    кнопка «Подсказки» с одним пунктом; после использования партия помечена «с подсказками». Выключить — кнопка пропала.
13. Светлая и тёмная тема: всё читается в обеих.
14. Старые разделы (заметки, задачи, чат) открываются как раньше.
15. В воскресенье после 20:00 (если на неделе были законченные партии) — в хранилище появилась заметка
    `02 - Areas/Games/Sudoku/Судоку — неделя ГГГГ-WНН.md`.

Скриншоты (светлая и тёмная тема, 390×844 и 1440×900): `docs/reports/sudoku/`.

## 9. Миграции, переменные `.env`, команды для деплоя

- **Миграции:** `sudoku` 0001 (сетки), 0002 (партии, события, настройки), 0003 (разборы), 0004 (недельные отчёты).
  Применяются сами при старте контейнера `web`. Существующие таблицы не меняются.
- **Переменные `.env`** — все необязательны:

  | Переменная | По умолчанию | Что это |
  |---|---|---|
  | `SUDOKU_TZ` | `Europe/Bucharest` | Часовой пояс недель и отчёта |
  | `SUDOKU_REPORT_FOLDER` | `02 - Areas/Games/Sudoku` | Папка хранилища для недельных заметок |
  | `SUDOKU_SITE_URL` | первый из `CSRF_TRUSTED_ORIGINS` | Адрес сайта для ссылок на повтор партии |
  | `SUDOKU_STALL_S` / `SUDOKU_MISS_S` / `SUDOKU_SLIP_S` | `45` / `60` / `3` | Пороги анализа: затуп, пропуск, промах пальцем (секунды) |

- **Деплой** (после того как вы сами вольёте ветку в `main`), на сервере:

  ```bash
  cd ~/second_brain_ai
  deploy/update.sh                      # git pull → бэкап → сборка → перезапуск (миграции сами) → проверка /healthz/
  docker compose ps                     # должен появиться контейнер sudoku-scheduler
  docker compose logs --tail 20 sudoku-scheduler   # «sudoku: loaded 200 bundled puzzles» при первом запуске
  ```

  Вручную (обычно не нужно): `docker compose exec web python manage.py sudoku_load_pool`,
  `… sudoku_fill_pool --min 30 --seconds 600`, `… sudoku_tick`. Подробно — `docs/DEPLOY.md` §15.
- Новых зависимостей (Python и Node) нет; `Dockerfile`, `entrypoint.sh` и service worker не менялись.

## 10. Как добавить новые инструменты в коннектор claude.ai

Новый токен не нужен — у инструментов судоку та же область `claude`.

1. Выложить ветку (контейнер `mcp` пересоберётся вместе с остальными).
2. claude.ai → Settings → Connectors → Second Brain → отключить и подключить заново (или удалить и добавить с тем же адресом
   и тем же токеном): Claude запоминает список инструментов при подключении.
3. В списке должно стать 13 инструментов. Для `sudoku_games`, `sudoku_game`, `sudoku_stats` можно сразу поставить
   «разрешать всегда» — они только читают.
4. Проверка: в чате «Покажи мои последние партии в судоку» → на сайте в `/claude-log/` строка `sudoku_games` со статусом `ok`.

У незаконченной партии Claude видит только номер, уровень, статус, время начала и условие — ни ходов, ни решения, ни разбора.
Таблица инструментов и параметров — `docs/CLAUDE_CONNECTOR.md`.
