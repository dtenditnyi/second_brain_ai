# План: раздел «Судоку»

Источники: `docs/specs/sudoku-prompt.md` (главный), `docs/specs/sudoku.md` (спецификация),
`docs/specs/sudoku-recon.md` (разведка по коду). Если они расходятся — верен промпт, затем проект,
затем спецификация; каждое расхождение записано в разделе «Отклонения».

## Этап 1. Решатель и генератор (чистый Python, без Django)

Пакет `ai_manager/sudoku/engine/` — ни одного импорта Django, тесты не трогают базу.

| Файл | Что в нём |
|---|---|
| `engine/grid.py` | Константы (`UNITS`, `PEERS`, `BOX_OF` …), `Grid` (значения + кандидаты битовой маской), `Step`, `cell_name(i)` → «с3к7», разбор строки из 81 символа |
| `engine/brute.py` | Перебор с возвратом: `solve(givens)`, `count_solutions(givens, limit=2)` — только для проверки единственности и для генератора, игроку и анализу не показывается |
| `engine/singles.py` | `hidden_single_box`, `hidden_single_line`, `naked_single` |
| `engine/intersections.py` | `locked_candidates` (pointing и claiming) |
| `engine/subsets.py` | `naked_pair/triple/quad`, `hidden_pair/triple/quad` |
| `engine/fish.py` | `x_wing`, `swordfish`, `skyscraper` |
| `engine/wings.py` | `xy_wing`, `xyz_wing`, `w_wing` |
| `engine/chains.py` | `simple_coloring`, `xy_chain` |
| `engine/solver.py` | Порядок техник, `TECHNIQUES` (id → функция, уровень, вес, русское название), `solve_logic(givens, techniques=None)`, `next_step(grid)`, `direct_singles(values)`, `justify(values, cell, digit)` |
| `engine/rating.py` | `grade(givens)` → уровень, рейтинг, самая сложная техника, счётчики |
| `engine/generator.py` | `generate(level, rng, deadline)`, `fill(target_per_level, …)` |
| `sudoku/data/pool.json` | Готовый запас: 40 сеток на уровень (200 всего) |

**Формат шага** (`Step`, dataclass): `technique` (id), `digits`, `cells` (клетки узора), `area`
(по-русски: «квадрат 3», «строка 1», «столбец 5»), `placements` [(клетка, цифра)],
`eliminations` [(клетка, цифра)], `explanation` (по-русски). Каждая техника — отдельная функция
`find(grid) -> Step | None`; возвращает только шаг, который что-то меняет.

**Порядок и уровни** (таблица из спецификации, раздел 5):

| Уровень | Техники (в порядке применения) |
|---|---|
| Лёгкий | `hidden_single_box` |
| Средний | `hidden_single_line`, `naked_single` |
| Сложный | `locked_candidates`, `naked_pair`, `hidden_pair` |
| Эксперт | `naked_triple`, `hidden_triple`, `naked_quad`, `hidden_quad`, `x_wing` |
| Мастер | `swordfish`, `skyscraper`, `xy_wing`, `w_wing`, `xyz_wing`, `simple_coloring`, `xy_chain` |

- Уровень сетки = уровень самой сложной техники, которая понадобилась решателю, идущему от простых
  техник к сложным. `rating` = сумма весов всех шагов (учитывает, сколько раз техника нужна);
  число пустых клеток в оценку не входит.
- `solve_logic(…, techniques=…)` принимает набор техник: это нужно и проверочной сетке
  («без W-Wing останавливается»), и анализу.
- Сетка без единственного решения или не решаемая логикой до конца — выбрасывается.

**Генератор.** Полная случайная сетка (перебор со случайным порядком) → убираем цифры по одной,
пока решение единственное.
- Лёгкий и Средний: цифра убирается, только если сетка остаётся решаемой техниками своего уровня
  (иначе случайная минимальная сетка почти никогда не будет «только одиночки в квадрате»).
- Сложный, Эксперт, Мастер: копаем до минимальной сетки, оцениваем, кладём в запас того уровня,
  который получился (ни одна решаемая сетка не пропадает).
- Запас в репозитории: `sudoku/data/pool.json`. Загрузка: команда `sudoku_load_pool` (идемпотентна)
  и автоматически при первой новой партии, если в базе нет свободной сетки уровня — на сервере игра
  работает сразу после деплоя без ручных шагов.
- `sudoku_fill_pool [--min 30] [--seconds N]` — догенерировать до запаса (её же зовёт планировщик).
  Минимум — константа `POOL_MIN = 30` в коде, не переменная окружения.
- Свободных сеток уровня нет и в файле: одна попытка сгенерировать на месте (лимит 5 с); не вышло —
  страница пишет «Запас сеток этого уровня закончился, пополнится в течение часа».
- `hidden_pair/triple/quad` — одна общая функция с размером группы, отдельного кода на тройки и четвёрки нет.

**Тесты этапа 1** (`tests/sudoku/`, имена файлов уникальны по всему каталогу `tests/` — там нет `__init__.py`):

| Тест | Что проверяет |
|---|---|
| `test_sudoku_engine_grid.py` | разбор строки, имена клеток «с1к1…с9к9», соседи, кандидаты после `place` |
| `test_sudoku_engine_brute.py` | проверочная сетка: одно решение и оно равно строке из спецификации; сетка с двумя решениями → 2; противоречивая → 0 |
| `test_sudoku_engine_singles.py`, `…_intersections.py`, `…_subsets.py`, `…_fish.py`, `…_wings.py`, `…_chains.py` | каждая техника на маленькой позиции: находит нужный шаг (клетки, цифра, исключения) и возвращает `None`, где узора нет |
| `test_sudoku_engine_reference.py::test_reference_is_solved_by_logic` | проверочная сетка решается логикой, итог = решение из спецификации |
| `test_sudoku_engine_reference.py::test_reference_without_w_wing_stops_at_spec_position` | набор «одиночки, locked candidates, naked-группы до 4, X-Wing, Swordfish» останавливается ровно на позиции из спецификации (36 пустых) |
| `test_sudoku_engine_reference.py::test_reference_w_wing_gives_r1c6_4` | из этой позиции W-Wing (с1к6 и с4к4 = {4,7}, семёрки столбца 5) убирает 4 из с1к4, следующий ход — с1к6 = 4; с W-Wing набор решает сетку до конца |
| `test_sudoku_engine_reference.py::test_missed_nine_is_box_hidden_single` | с3к7 = 9 — скрытая одиночка в правом верхнем квадрате в подходящей позиции |
| `test_sudoku_engine_soundness.py` | на всех сетках запаса: ни один шаг ни одной техники не ставит цифру, отличную от решения, и не исключает цифру решения |
| `test_sudoku_engine_pool.py` | файл запаса: ≥ 30 сеток на уровень, всего 200; у каждой одно решение, решается без угадывания, уровень и самая сложная техника соответствуют таблице; повторов нет |
| `test_sudoku_engine_generator.py` | генератор с фиксированным зерном даёт сетку нужного уровня (Лёгкий, Средний — быстро); сетка проходит те же проверки, что и запас |
| `test_sudoku_engine_solver.py` | формат шага и русское пояснение; `next_placement` (цепочка до постановки цифры); `justify`; `direct_singles` |
| `test_sudoku_engine_rating.py` | уровень по самой сложной технике; рейтинг растёт с числом применений; число пустых клеток на уровень не влияет |
| `test_sudoku_pool_commands.py` | `sudoku_load_pool` идемпотентна; `sudoku_fill_pool` доводит запас до минимума |
| `test_sudoku_engine_purity.py` | в `sudoku/engine/` нет импортов `django`, `core`, сетевых и ИИ-библиотек; во всём приложении нет прямого git и вызовов ИИ |

Бюджет времени: все быстрые тесты судоку вместе — не дольше ~40 с (их гоняет `start.ps1` при каждом запуске);
если проверка 200 сеток не укладывается — ускоряется перебор, тесты не урезаются.

Время генерации по уровням замеряется скриптом при сборке запаса и записывается в журнал и отчёт.

Приложение Django создаётся уже на этапе 1 (минимум): `sudoku/apps.py`, модель `SudokuPuzzle`,
миграция `0001`, команды `sudoku_load_pool` и `sudoku_fill_pool`, подключение в `INSTALLED_APPS`.
Страниц на этапе 1 нет.

## Этап 2. Игра, запись ходов, подсказки

### Файлы

| Файл | Что в нём |
|---|---|
| `sudoku/models.py` | `SudokuPuzzle`, `SudokuGame`, `SudokuSettings`, `SudokuEvent` (миграция `0002`) |
| `sudoku/game.py` | Чистый «редуктор»: `new_state(givens)`, `apply_event(state, event)`, `replay(givens, events, upto=None)`. Без Django и без решения сетки |
| `sudoku/services.py` | `start_game(user, level)`, `pick_puzzle`, `ingest(game, events)`, подсказки, `hint_flags(user)`, сериализация для браузера (`public_game`) |
| `sudoku/views.py`, `sudoku/urls.py` | Страницы и JSON-адреса (все `@login_required(login_url='login')`) |
| `sudoku/templatetags/sudoku_tags.py` | `{% sudoku_settings_block %}` — блок для страницы настроек без правки `core/views` |
| `templates/sudoku/home.html`, `game.html`, `_settings_block.html` | Шаблоны (в общей папке — см. «Отклонения») |
| `static/js/sudoku_game.js`, `sudoku_settings.js` | Поле и блок настроек, обычный JS без сборки |
| `static/css/input.css` | Блок `.sdk-*` (поле, клетка, заметки 3×3, цифровая панель) на токенах темы; пересборка `styles.css` |
| Правки существующего | `settings.py` (INSTALLED_APPS, блок `SUDOKU_*`), `ai_manager/urls.py` (+1 строка), `templates/sidebar.html` (+1 пункт), `templates/settings.html` (тег блока + скрипт) |

### Модели

- `SudokuPuzzle`: `givens` (81, unique), `solution` (81), `level`, `rating`, `hardest_technique`,
  `technique_counts` (JSON), `created_at`.
- `SudokuGame`: `user`, `puzzle`, `status` (`active`/`paused`/`completed`/`abandoned`), `started_at`,
  `finished_at`, `active_ms`, `state` (JSON), `settings` (JSON — снимок настроек подсказок на старте),
  `assisted`, `last_seq`. Ограничение базы: не больше одной партии со статусом `active`/`paused` на пользователя
  (`UniqueConstraint` с условием).
- `SudokuSettings`: `user` (1:1), `hints_enabled`, `highlight_errors`, `check_board`, `reveal_cell`,
  `next_step`, `auto_notes`, `auto_remove_notes` — все `False` по умолчанию. Вид действует, только если
  включён и главный переключатель, и его галочка.
- `SudokuEvent`: `game`, `seq`, `t_ms`, `type`, `cell` (0–80, null), `digit` (null), `payload` (JSON),
  `created_at`; уникально `(game, seq)`; строки только добавляются.

`state` = `{"v": "81 символ", "n": [81 маска заметок], "u": [стек отмены], "r": [стек возврата]}`.
Запись стека — **список изменений клеток** `[[клетка, цифра_до, заметки_до, цифра_после, заметки_после], …]`
(одно действие может менять много клеток: `place` с автоудалением — до 21, `auto_notes` — до 81).
`reveal_cell` и `auto_notes` тоже кладут запись в стек, их можно отменить (партия при этом остаётся «с подсказками»).

### События и правила редуктора (одни и те же в Python и в JS)

| Тип | Поля | Что делает с полем |
|---|---|---|
| `place` | `cell`, `digit`, `payload.auto` | ставит цифру, очищает заметки клетки; при `auto` убирает эту цифру из заметок строки, столбца и квадрата. Та же цифра, что уже стоит, — ничего не меняет и в стек не идёт (браузер такое событие не шлёт) |
| `erase` | `cell` | убирает цифру; если цифры нет — очищает заметки клетки |
| `note_add` / `note_remove` | `cell`, `digit` | ставит / снимает заметку (только в пустой клетке) |
| `undo` / `redo` | — | берёт запись из стека отмены / возврата |
| `pause` / `resume` | — | поле не меняют, меняют статус партии. После автопаузы игра продолжается только по нажатию «Продолжить» |
| `hint` | `payload.kind`, `cell`, результат в `payload` | `reveal_cell` ставит цифру из `payload.digit`; `auto_notes` записывает заметки из `payload.notes`; остальные поле не меняют |
| `complete` / `check_failed` | — | поле не меняют. Браузер присылает `complete`, когда сетка заполнена; сервер сверяет с решением и сохраняет событие как `complete` или как `check_failed` |
| `abandon` | — | партия брошена |

- Исходные цифры менять нельзя; событие на исходную клетку, с цифрой вне 1–9 или неизвестного типа —
  сервер отвечает 422 и браузер перечитывает состояние с сервера.
- `t_ms` — активное время от начала партии без пауз (считает браузер, сервер не даёт ему убывать).
- Сервер при приёме `place` сверяет цифру с решением и пишет в `payload` события `wrong: true`
  (это и есть «программа записала ошибку»). В ответ браузеру это не попадает.
- От браузера в `payload` читаются только `kind`, `stage` (у `hint`) и `auto` (у `place`). Всё остальное
  (`digit`, `notes`, `wrong`, `checked`, `wrong_cells` …) строит сервер; присланное браузером отбрасывается.
- Каждое событие проходит через `apply_event`; `state` партии всегда равно `replay(givens, все события)`.
- Приём пачки: `transaction.atomic` + `select_for_update()` по строке партии; событие, `state` и `last_seq`
  пишутся в одной транзакции (воркеров gunicorn два).

### Адреса

| Адрес | Метод | Что делает |
|---|---|---|
| `/sudoku/` | GET | Главная: «Продолжить», пять уровней, история партий, ссылка на статистику |
| `/sudoku/new/` | POST (форма) | `level`; если есть незаконченная партия — нужен `confirm=1`, старая получает событие `abandon`; → редирект на партию. Двойное нажатие (`IntegrityError` по ограничению) → редирект на уже созданную партию |
| `/sudoku/game/<id>/` | GET | Страница игры (законченная партия → редирект на разбор) |
| `/sudoku/api/games/<id>/` | GET | Состояние для загрузки: `{status, level, givens, state, last_seq, active_ms, hints, wrong_cells?}` |
| `/sudoku/api/games/<id>/events/` | POST | Пачка событий |
| `/sudoku/api/settings/` | POST | Сохранить 7 флажков блока «Судоку» |

Пачка: `{"events": [{"seq": 12, "t_ms": 83400, "type": "place", "cell": 24, "digit": 9, "payload": {}}, …]}`.
Ответ: `{"status": "ok", "last_seq": 14, "game_status": "active", "results": {"13": {…}}}`.
- `seq` ≤ уже принятого: сервер сверяет `(type, cell, digit, t_ms)` с сохранённым событием. Совпало —
  пропуск (повторная отправка не создаёт дублей). Не совпало — 409 `diverged` (устаревшая вкладка или другое
  устройство), ничего не сохраняется.
- Пропуск в нумерации → 409 `gap` и `last_seq`.
- Пачка обрабатывается по порядку; принятая часть сохраняется. Если событие отклонено (403 подсказка выключена,
  422 недопустимое событие), ответ содержит `last_seq` и `rejected: {seq, code}`.
- `results` — только то, что разрешено показать: `{"completed": true}`, `{"check_failed": true}`
  («Есть ошибка», без места), а при включённых подсказках — их результат.
- `complete` на незаполненной сетке → 422 без сверки с решением. Каждый `check_failed` сохраняется.
- Партия закончена → 409 `game_finished`. Чужая партия → 404.
- **Одно правило браузера на `diverged`, `gap` без нужных событий в очереди, `rejected` и 422:** выбросить
  локальную очередь, перечитать состояние и флаги подсказок с сервера, показать заметное сообщение
  «Партия обновлена с сервера». Очередь не может заклинить.
- Браузер отправляет одну пачку за раз; из очереди событие удаляется только после подтверждения; ответ не-JSON
  (редирект на вход при истёкшей сессии) и 5xx очередь не трогают — повтор позже.
- Ответы на события, пока подсказки выключены, одинаковы для верной и неверной цифры (кроме номеров).

**Подсказки** идут тем же адресом, но как отдельный синхронный запрос:
`{"type": "hint", "cell": 40, "payload": {"kind": "reveal_cell"}}`.
- В пачке не больше **одного** события `hint`, и оно последнее; иначе 422 для всей пачки. Одним запросом
  нельзя получить больше одной подсказки.
- Браузер сначала досылает очередь, блокирует ввод до ответа и только потом применяет результат. Без сети
  пункты меню подсказок неактивны («Нет сети») — подсказка в офлайн-очередь не кладётся.
- Любое обращение к подсказке, вернувшее хоть что-то (включая «На поле есть ошибка»), сохраняется событием
  `hint` с результатом в `payload` и в той же транзакции ставит `assisted`.

| Вид (`kind`) | Настройка | Ответ в `results[seq]` | Что пишется в событие | «С подсказками» |
|---|---|---|---|---|
| подсветка ошибок | `highlight_errors` | на каждый `place`: `{"wrong": true/false}` | в `place`: `checked: true`, `wrong` | да, с первой проверенной цифры |
| `check_board` | `check_board` | `{"wrong_cells": […]}` | `wrong_cells` | да |
| `reveal_cell` | `reveal_cell` | `{"cell": 40, "digit": 7}` — одна цифра одним запросом | `digit` | да |
| `next_step` | `next_step` | `stage: 1` → техника и область; `stage: 2` → клетка и цифра | `stage`, техника, область, на втором шаге клетка и цифра | да |
| `auto_notes` | `auto_notes` | `{"notes": [81 маска]}` | `notes` | да |
| автоудаление заметок | `auto_remove_notes` | — (`place` с `payload.auto: true`) | `auto: true` | нет |

- Вид выключен (или выключен главный переключатель) → сервер отвечает 403 `hint_disabled`, событие не
  сохраняется; `place` с `auto: true` при выключенном автоудалении — тоже 403. Проверка — по текущим
  `SudokuSettings` в базе при каждом запросе, а не по тому, что пришло от браузера.
- В HTML страницы кнопка «Подсказки» и пункты меню рендерятся сервером только для включённых видов;
  в JS нет адресов и кода, которые отдали бы подсказку в обход сервера.
- Кнопка «Подсказки» — в верхней строке (рядом с уровнем), отдельно от строки
  «Отменить · Вернуть · Стереть · Заметки»; открывает меню, то есть подсказка всегда требует двух нажатий.
- `next_step` всегда доводит до постановки цифры: решатель применяет исключающие техники, пока не появится
  одиночка; первый шаг называет самую сложную технику этой цепочки и её область, второй — клетку и цифру
  (та же функция, что обосновывает ходы в анализе). Ветки «что исключить» нет.
- `next_step` при неверной цифре на поле отвечает «На поле есть ошибка» и шага не даёт — это тоже событие
  `hint` и пометка «с подсказками».
- `auto_notes` считает кандидатов по полю как есть (неверные цифры не «прозрачны» — иначе заметки выдали бы,
  какие цифры неверны).
- `wrong_cells` в `GET /api/games/<id>/` — только при включённой сейчас подсветке и только клетки, где стоящая
  цифра поставлена событием `place` с `checked: true, wrong: true`. Сверки всего поля с решением там нет:
  включить подсветку посреди партии и обновить страницу — не способ проверить поле. `undo`/`redo` признак не возвращают.
- Пока включены только пассивные виды (подсветка, автоудаление), кнопки «Подсказки» нет; на странице видна
  метка включённых режимов. Как только партия стала «с подсказками», на странице игры появляется метка
  «с подсказками» — чистой партия молча быть не перестаёт.
- Одна функция `hints_used(game)` (события `hint` + `place` с `checked`) — источник для истории, статистики,
  отчёта и MCP.
- Снимок `SudokuGame.settings` — только запись для истории: по нему не авторизуют и не рисуют интерфейс.
- **Правило для всех сводок:** главная, история, статистика, недельный отчёт, экспорт и MCP берут ошибки,
  пропуски, затупы, подсказки, `rating`, `hardest_technique`, `technique_counts` только у партий
  `completed`/`abandoned`. Для незаконченной партии этих полей в ответах нет (или `null`).

### Интерфейс (сначала 390×844, без прокрутки)

Сверху вниз: строка «уровень · [Подсказки] · таймер · пауза · меню ⋮» → поле 9×9 → строка
«Отменить · Вернуть · Стереть · Заметки» → цифры 1–9 с остатком под каждой. На ПК — поле слева,
управление справа; клавиши: стрелки, 1–9, `N`, `Backspace`/`Delete`, `Ctrl+Z`, `Ctrl+Y`.
- Заметки: в клетке сетка 3×3, цифра `d` всегда на своём месте, серым (`text-muted`).
  Режим заметок: кнопка залита акцентом, метка «ВКЛ», `aria-pressed="true"`, рамка цифровой панели меняется.
- Подсветка строки, столбца, квадрата и одинаковых цифр; исходные цифры `text-fg`, мои — `text-accent`.
- Пауза закрывает поле заглушкой; `visibilitychange` (ушёл со вкладки, погас экран) → автопауза.
- «Сдаться» и «Новая игра» — в меню ⋮, с подтверждением (`window.confirm`, как на остальных страницах).
- Надёжность: каждое действие сразу применяется локально и кладётся в очередь
  `localStorage["sb-sudoku:<uid>:<game>"]`; очередь отправляется пачкой (после действия, по событию `online`,
  по таймеру, при уходе со страницы — `fetch(..., {keepalive: true})`). При загрузке страницы состояние берётся
  с сервера, поверх применяются неотправленные события из очереди.
- После завершения или «Сдаться» ключ `sb-sudoku:<uid>:<game>` удаляется.
- Скрипты подключаются с версией в адресе (`?v=<хеш файла>`, считает тег шаблона): service worker отдаёт
  статику из кэша, без версии после деплоя один раз пришёл бы старый JS.
- Классы Tailwind пишутся только в шаблонах и `static/js` (CSS-стадия `Dockerfile` не видит `ai_manager/sudoku/`).
- Даты и время в интерфейсе, отчёте и MCP — в зоне `SUDOKU_TZ`.
- Цвета, шрифт, кнопки — только токены и компоненты `input.css`; со скриншота взято только расположение.
- Нет и не появляется: сердечки, жизни, лимит ошибок, монеты, магазин, бомбы, реклама, серии, уведомления.

### Тесты этапа 2 (`tests/sudoku/`)

Перечислены в таблице приёмки. Файлы: `test_sudoku_models.py`, `test_sudoku_reducer.py`,
`test_sudoku_api.py`, `test_sudoku_leaks.py`, `test_sudoku_hints.py`, `test_sudoku_pages.py`,
`test_sudoku_e2e.py` (маркер `e2e`), `tests/sudoku/conftest.py` (реэкспорт e2e-фикстур, как
`tests/acceptance/conftest.py:2`), общий файл случаев `tests/sudoku/reducer_cases.json`
(одни и те же последовательности событий проверяются и на Python, и на JS в браузере; среди случаев —
отмена после `place` с автоудалением, отмена после `auto_notes` и `reveal_cell`, повтор той же цифры).
Скриншоты в `docs/reports/sudoku/` пишутся только при заданной переменной `SCREENSHOT_DIR`
(как в `tests/e2e/test_screenshots.py`), обычный прогон дерево не пачкает.

## Этап 3. Анализ и повтор

| Файл | Что в нём |
|---|---|
| `sudoku/analysis.py` | `analyze(givens, solution, events, thresholds)` → `metrics`, `findings`; без Django-моделей внутри и без ИИ |
| `sudoku/models.py` | `SudokuAnalysis`: `game` (1:1), `version`, `metrics`, `findings` (миграция `0003`) |
| `sudoku/services.py` | `ensure_analysis(game)` — считается при завершении партии; пересчитывается, если версия анализатора новее |
| `sudoku/views.py` | `/sudoku/game/<id>/replay/` (страница), `/sudoku/api/export/` (JSON) |
| `templates/sudoku/replay.html`, `static/js/sudoku_replay.js` | Ползунок по событиям, шаг вперёд/назад, отметки находок |

- Позиция для решателя — поле игрока, где неверные цифры считаются пустыми; кандидаты считаются заново
  из цифр (заметки игрока в расчёт не идут: они неполные специально).
- **Пропуск**: ход, доступный простой техникой (одиночки: `hidden_single_box`, `hidden_single_line`,
  `naked_single`), пока он был доступен, игрок не поставил **ни одной цифры** дольше `miss_s` (60 с)
  активного времени. Записывается клетка, цифра, техника, сколько ждал (от момента, когда ход стал доступен,
  до постановки), позиция (81 символ) на момент, когда ход стал доступен. Без условия «ни одной цифры»
  на лёгкой сетке пропуском стала бы почти каждая одиночка: их доступно два десятка сразу, а ставятся они по очереди.
- **Затуп**: больше `stall_s` (45 с) без событий; что было доступно (простые ходы; если их нет —
  следующий шаг решателя и его техника).
- **Ошибка**: неверная цифра — когда, что ей противоречило (та же цифра в строке/столбце/квадрате либо
  «не совпадает с решением»), через сколько исправлена.
- **Промах пальцем**: цифра убрана быстрее `slip_s` (3 с) — считается отдельно, не ошибкой логики.
- **Ошибка в заметках**: снята заметка с верной цифрой клетки. Не записанная заметка ошибкой не считается.
- **Техника хода**: если ход — прямая одиночка, её вид; иначе применяются только исключающие техники
  (от простых к сложным), пока ход не станет одиночкой, — берётся самая сложная из них.
  Формулировка в отчёте: «предположительно».
- **Необъяснённый ход**: верная цифра, которую так вывести не удалось → «решатель не нашёл обоснования»
  (слова «угадал» в коде и текстах нет).
- **Подсказки**: какие и когда; цифра, поставленная `reveal_cell`, и ход, совпавший с показанным
  `next_step`, помечаются `by_hint` и в «мои находки» и в статистику техник не идут.
- **Темп**: время до первой цифры, время по третям партии, самая долгая пауза между действиями.
- Пороги — настройка `SUDOKU_ANALYSIS = {"stall_s": 45, "miss_s": 60, "slip_s": 3}` в `settings.py`.
- Формат находки: `{type, t_ms, cell: "с3к7", digit, technique, technique_name, waited_s, position, text}`.
- Страница повтора: кадры (поле и заметки после каждого события) считает сервер через `replay`; до конца
  партии страница и экспорт недоступны (редирект на игру / 403). После конца партии решение показывать можно.
- Когда считается анализ: событие `complete`/`abandon` сначала фиксируется в базе, затем — вне транзакции —
  считается анализ; сбой или долгий расчёт партию не ломают. Если анализа нет или версия устарела, его
  досчитывает страница повтора при открытии и `sudoku_tick`. MCP сам анализ не считает (только чтение):
  отдаёт `analysis: null` и пометку «разбор ещё не посчитан».
- В тексте находок и отчёта техника называется «предположительно».
- Экспорт: `/sudoku/api/export/?game=<id>` или `?from=ГГГГ-ММ-ДД&to=ГГГГ-ММ-ДД` → JSON
  (сетка, решение, все события, анализ); только законченные партии.

Тесты: `test_sudoku_analysis.py`, `test_sudoku_replay.py`, e2e-тест повтора.

## Этап 4. Недельный отчёт и статистика

| Файл | Что в нём |
|---|---|
| `sudoku/reports.py` | `week_start(dt)`, `week_metrics(user, week)`, `stats(user, weeks)`, `render_report(...)`, `write_weekly_report(user, week)` |
| `sudoku/models.py` | `SudokuWeeklyReport`: `user`, `week_start`, `metrics`, `note_path`, `created_at`, `updated_at`; уникально `(user, week_start)` (миграция `0004`) |
| `sudoku/management/commands/sudoku_tick.py` | Идемпотентный запуск: загрузить запас из файла, если база пуста → догенерировать до 30 свободных на уровень (с лимитом времени) → досчитать анализы → отчёт за неделю, если пора. `--loop SECONDS` как у `sync_tasks` |
| `sudoku/views.py`, `templates/sudoku/stats.html` | `/sudoku/stats/` |
| `docker-compose.yml` | Новый сервис `sudoku-scheduler` на существующей роли `scheduler`: `command: ["scheduler", "sudoku_tick"]`. `entrypoint.sh` не меняется |
| `settings.py` | `SUDOKU_REPORT_FOLDER` (по умолчанию `02 - Areas/Games/Sudoku`), `SUDOKU_TZ` (`Europe/Bucharest`), `SUDOKU_SITE_URL` (по умолчанию первый адрес из `CSRF_TRUSTED_ORIGINS`; пусто → в заметке путь текстом), `SUDOKU_ANALYSIS` |

- Запись заметки: только `core.vault_writer.vault_apply` (блокировка → pull → запись → commit → push) с путём
  через `notes_service.md_path`; тег проверяется `tasks_md.validate_tags(["games"])`. Прямого git нет.
  Переиндексация в процессе планировщика не вызывается (она грузит модель эмбеддингов).
- Путь: `<SUDOKU_REPORT_FOLDER>/Судоку — неделя ГГГГ-WНН.md` (ISO-неделя, пн–вс по `SUDOKU_TZ`).
- Неделя партии — по `finished_at` в зоне `SUDOKU_TZ`; год в названии — ISO-год (`isocalendar()`):
  01.01.2027 → `2026-W53`.
- «Пора» = наступило воскресенье 20:00 по `SUDOKU_TZ` текущей недели. За прошлую неделю отчёт создаётся,
  если его нет (сервер был выключен в воскресенье), и дообновляется, если после отчёта доигрывались партии.
- Тик идёт каждую минуту, поэтому сначала свежие цифры сравниваются с `SudokuWeeklyReport.metrics` в базе;
  в хранилище (блокировка, `git pull`) команда идёт, только если они отличаются. Строка в базе сохраняется
  после успешной записи.
- По каким пользователям: у кого подключено хранилище и есть законченные партии за неделю. Сбой у одного
  пользователя не останавливает остальных.
- Содержимое (до ~8 КБ): 1) партии — всего, по уровням, завершено, брошено, чистые и с подсказками отдельно;
  2) время — среднее, лучшее, сравнение с прошлой неделей и со средним за 4 недели; 3) ошибки, промахи,
  пропуски, затупы; 4) техники — какие применял, на каких застревал; 5) топ-5 пропусков с позицией;
  6) до 3 интересных партий со ссылками на повтор; 7) раздел `## 🤖 Разбор Claude`; последней строкой
  `🔗 [[Игры (MOC)]]`.
- Меньше 3 законченных партий → «мало данных», без выводов о прогрессе. 0 партий → заметка не создаётся.
- Повторный запуск: существующий файл читается **внутри** операции `vault_apply` (иначе повтор при конфликте
  затёр бы разбор); текст ниже заголовка `## 🤖 Разбор Claude` сохраняется, строка `🔗 [[Игры (MOC)]]`
  вырезается, где бы она ни стояла, и ставится последней (`append_to_note` дописывает разбор в самый конец
  файла, то есть после неё).
- Команда `sudoku_tick`: `requires_system_checks = []` (иначе системные проверки импортируют URLconf →
  `core.views` → `rag_engine`); `sudoku.services`, `reports`, `mcp_tools` не импортируют `sudoku.views` и `core.views`.
- Хранилище не подключено или сеть недоступна → запись пропускается, следующий запуск повторит.
- Статистика на сайте: партии и время по уровням, график времени (inline SVG, без библиотек), доля партий
  без ошибок, пропуски на партию, самые частые техники застревания; чистые и с подсказками — раздельно.

Тесты: `test_sudoku_report.py`, `test_sudoku_tick.py`, `test_sudoku_stats.py`. Разбор в тесте «повтор не стирает» дописывается настоящим `notes_service.append_to_note`.

## Этап 5. Доступ для Claude через MCP

| Файл | Что в нём |
|---|---|
| `sudoku/mcp_tools.py` | Логика трёх инструментов и `register(mcp, call, READ)` |
| `core/mcp_server.py` | Две строки перед `build_app`: импорт и `register(...)` |
| `docs/CLAUDE_CONNECTOR.md` | Таблица инструментов `sudoku_*`, «10 инструментов» → 13, как обновить коннектор |
| `tests/test_mcp_connector.py:276-277` | В закреплённый список имён добавляются три новых (см. «Отклонения») |

- `sudoku_games(date_from="", date_to="", limit=20)` → список: `id`, дата, уровень, статус, время, ошибки,
  пропуски, затупы, использованные подсказки.
- `sudoku_game(game_id, include_events=False)` → исходная сетка, итог, метрики, находки анализа
  (позиция 81 символ, клетка «с3к7», цифра, техника, сколько секунд ждал, пояснение по-русски);
  при `include_events=True` — компактный список событий `[seq, t_ms, type, cell, digit]`.
- `sudoku_stats(weeks=4)` → сводка по неделям и уровням, техники застревания, сравнение с прошлыми неделями.
- Все три: аннотация `READ`, обёртка `_call` (область токена `claude`, лимит, журнал `McpCallLog`), в базу
  ничего не пишут, видят только партии владельца токена.
- **Незаконченная партия:** ни решения, ни находок, ни признаков верно/неверно, ни событий (даже при
  `include_events=True`), ни ошибок/пропусков/затупов/подсказок в списке и сводке — только
  `id`, уровень, статус, время начала, исходная сетка.
- Три инструмента регистрируются отдельным коммитом; в `tests/test_mcp_connector.py` — ровно три имени в списке.

Тесты: `test_sudoku_mcp.py` — настоящий uvicorn + `mcp.Client`, как в `tests/test_mcp_connector.py:237-284`.

## Таблица приёмки

Обозначения: `G` — «Главное, что я хочу» (промпт), `С` — спецификация (раздел), `Э` — «Готово, когда»
по этапам, `П` — правила промпта. Тесты — в `ai_manager/tests/sudoku/`.

| № | Требование | Проверка |
|---|---|---|
| G1 | `/sudoku/`: пять уровней, выбор на самой странице | `test_sudoku_pages.py::test_home_offers_five_levels`, `::test_level_is_not_in_site_settings`; e2e `test_full_game` |
| G2 | Заметки 3×3 на своих местах, серые; режим заметок хорошо виден | e2e `test_notes_mode` (позиция цифры в клетке, `aria-pressed`, метка «ВКЛ»); скриншоты |
| G3а | Подсказки выключены по умолчанию | `test_sudoku_models.py::test_settings_default_all_off` |
| G3б | Блок «Судоку» в настройках: главный переключатель + 6 галочек, других настроек нет | `test_sudoku_hints.py::test_settings_block_on_settings_page`, `::test_settings_save_roundtrip`, `::test_settings_block_has_only_hint_options` |
| G3в | Вид выключен → нет кнопки и сервер отказывает (проверка на сервере) | `test_sudoku_hints.py::test_hint_disabled_is_refused[вид]` (6 видов), `::test_master_switch_off_overrides_kinds`, `::test_hint_controls_absent_when_disabled` |
| G3г | Вид включён → работает, пишет событие | `test_sudoku_hints.py::test_hint_enabled_works_and_is_logged[вид]`, `::test_next_step_two_stages`, `::test_reveal_cell_returns_single_digit`; e2e `test_each_hint_from_menu` |
| G3д | Одна кнопка «Подсказки» с меню, отдельно от «Заметки / Стереть / Отменить» | e2e `test_hints_button_is_separate_from_action_row` (нет в строке действий; расстояние до кнопки «Заметки» ≥ 150 px на 390×844) |
| G3е | Партия с подсказкой а–д помечена, автоудаление не помечает; в статистике и отчётах отдельно | `test_sudoku_hints.py::test_assisted_flag[вид]`, `::test_auto_remove_notes_does_not_mark_assisted`; `test_sudoku_stats.py::test_clean_and_assisted_are_separate`; `test_sudoku_report.py::test_assisted_games_reported_separately` |
| G4 | Нет сердечек, жизней, лимита ошибок, монет, магазина, бомб, рекламы, серий, уведомлений | `test_sudoku_pages.py::test_no_lives_coins_ads_streaks` (поиск по шаблонам и JS); `test_sudoku_api.py::test_many_mistakes_do_not_end_game` |
| G5а | Сервер сверяет ходы с решением и записывает ошибку | `test_sudoku_api.py::test_wrong_digit_is_recorded_server_side` |
| G5б | Без подсветки сайт ошибок не показывает; полная неверная сетка → «Есть ошибка» без места | `test_sudoku_leaks.py::test_wrong_and_right_answers_identical_when_hints_off`, `test_sudoku_api.py::test_full_wrong_grid_says_error_without_place`; e2e `test_wrong_full_grid_message` |
| G5в | Все ошибки видны в разборе после партии | `test_sudoku_analysis.py::test_wrong_digit_error_with_contradiction_and_fix_time`; `test_sudoku_replay.py::test_replay_shows_errors` |
| G6а | Записывается каждое действие: цифра, стирание, заметка, отмена, возврат, пауза, подсказка — что, где, когда | `test_sudoku_api.py::test_every_action_type_is_recorded`; e2e `test_full_game` (число событий в базе) |
| G6б | По событиям восстанавливается поле и заметки на любой момент | `test_sudoku_reducer.py::test_replay_equals_state` (случайные последовательности, hypothesis), `::test_state_at_any_moment`, `::test_shared_cases`; e2e `test_js_reducer_matches_python` |
| G7 | Вид в теме сайта, светлая и тёмная; со скриншота только расположение | e2e `test_light_and_dark_theme`, `test_layout_order_matches_reference` (уровень/таймер/пауза выше поля, поле выше строки кнопок, она выше цифр; остаток под цифрой); `test_sudoku_pages.py::test_css_uses_theme_tokens_only` (в блоке `.sdk-*` нет жёстких цветов); скриншоты + сравнение глазами, запись в журнале |
| G8 | Сначала телефон 390×844 без прокрутки, потом ПК | e2e `test_no_scroll_on_phone` (нет вертикальной и горизонтальной прокрутки, `overflowing == []`), весь e2e-набор на 390×844 и 1440×900 |
| G9 | Партии в базе; в Obsidian только недельная сводка; Claude читает через MCP | `test_sudoku_report.py::test_only_weekly_note_is_written` (в хранилище один новый файл); `test_sudoku_mcp.py::test_tools_over_real_http_client` |
| С4-1 | «Продолжить», история, статистика на главном экране | `test_sudoku_pages.py::test_home_continue_history_stats_links` |
| С4-2 | Ввод: клетка → цифра; ПК: стрелки, 1–9, N, Backspace, Ctrl+Z | e2e `test_keyboard_controls` |
| С4-3 | Подсветка строки/столбца/квадрата и одинаковых цифр; остаток под цифрой | e2e `test_highlights_and_remaining_counts` |
| С4-4 | Исходные и мои цифры разного цвета; исходные менять нельзя | e2e `test_given_cells_locked_and_styled`; `test_sudoku_reducer.py::test_given_cells_cannot_change` |
| С4-5 | Кнопки: заметки, стереть, отменить, вернуть, пауза; рядом нет опасного | e2e `test_undo_redo`, `test_action_row_has_only_safe_buttons` |
| С4-6 | «Сдаться» и «Новая игра» в меню, с подтверждением | e2e `test_give_up_needs_confirmation`; `test_sudoku_api.py::test_new_game_requires_confirm_when_unfinished` |
| С4-7 | Пауза скрывает поле; автопауза при уходе со вкладки | e2e `test_pause_hides_board`, `test_autopause_on_hidden_tab` |
| С4-8 | Обновил страницу / пропала сеть / закрыл браузер — партия с того же места | e2e `test_reload_mid_game_keeps_state`, `test_offline_moves_are_sent_after_reconnect`, `test_unsent_queue_survives_reload` |
| С4-9 | Ходы сначала в localStorage, потом пачкой; повтор без дублей | `test_sudoku_api.py::test_batch_resend_creates_no_duplicates`, `::test_seq_gap_returns_409`; e2e `test_offline_…` |
| С4-10 | Решение не отправляется в браузер; правильность проверяет сервер | `test_sudoku_leaks.py::test_no_solution_in_any_response_while_unfinished` (все адреса и все типы ответов), `::test_page_html_and_js_have_no_solution` |
| С4-12 | Одна подсказка на запрос; поля `payload` от браузера не принимаются; без сети подсказки нет | `test_sudoku_hints.py::test_batch_with_two_hints_is_rejected`, `::test_client_payload_fields_are_ignored`; e2e `test_hint_unavailable_offline` |
| С4-13 | Протокол не теряет ходы молча и не заклинивает | `test_sudoku_api.py::test_stale_client_gets_diverged_not_silent_skip`, `::test_rejected_event_does_not_block_queue`, `::test_complete_on_partial_grid_is_422`, `::test_parallel_batches_keep_state_equal_replay`; e2e `test_two_tabs_resync` |
| С4-14 | Подсказки не дают бесплатных «оракулов» | `test_sudoku_leaks.py::test_highlight_enabled_midgame_reveals_nothing_on_reload`, `test_sudoku_hints.py::test_next_step_with_error_is_logged_and_assisted`, `::test_auto_notes_do_not_reveal_wrong_digits` |
| С4-15 | Сводки не выдают ход незаконченной партии | `test_sudoku_leaks.py::test_active_game_views_identical_for_right_and_wrong_move` (главная, статистика, API, экспорт; на этапе 5 — три MCP-инструмента; на этапе 4 — отчёт), `::test_responses_have_only_allowed_keys` |
| С4-16 | Вход и чужие партии | `test_sudoku_api.py::test_all_sudoku_urls_require_login` (обход `sudoku.urls.urlpatterns`), `::test_other_users_game_is_404` (страница, GET, events, replay, export), `::test_json_endpoints_enforce_csrf` |
| С4-17 | Нет прокрутки и на низком телефоне | e2e `test_no_scroll_on_phone[360x640]` |
| С4-18 | Двойное нажатие на уровень не даёт 500 | `test_sudoku_api.py::test_double_new_game_redirects_to_existing` |
| С4-11 | «Открыть клетку» — одна цифра одним запросом | `test_sudoku_hints.py::test_reveal_cell_returns_single_digit` |
| С5-1 | Решатель и генератор — чистый Python без Django | `test_sudoku_engine_purity.py` |
| С5-2 | Сетка: ровно одно решение; решается логикой, иначе выбросить | `test_sudoku_engine_pool.py`, `test_sudoku_engine_generator.py` |
| С5-3 | Уровень = самая сложная техника (+ сколько раз), не число пустых клеток | `test_sudoku_engine_rating.py::test_level_by_hardest_technique`, `::test_rating_counts_repeats`, `::test_empty_cells_do_not_set_level` |
| С5-4 | Шаг решателя: техника, клетки, цифра, исключения, пояснение по-русски | `test_sudoku_engine_solver.py::test_step_format_and_russian_explanation` |
| С5-5 | Запас ≥ 30 на уровень, `sudoku_fill_pool`, планировщик пополняет; игра стартует сразу | `test_sudoku_pool_commands.py::test_load_pool_idempotent`, `::test_fill_pool_reaches_minimum`; `test_sudoku_tick.py::test_tick_fills_pool`; `test_sudoku_api.py::test_new_game_loads_pool_file_when_db_empty`, `::test_exhausted_level_generates_or_says_so` |
| С5-6 | Одна сетка не выдаётся дважды | `test_sudoku_api.py::test_same_puzzle_not_given_twice` |
| С5-7 | Проверочная сетка: три варианта + с3к7 = 9 | `test_sudoku_engine_reference.py` (4 теста, см. этап 1) |
| С6-1 | Таблицы и поля раздела 6; `givens` уникально; `(game, seq)` уникально; одна незаконченная партия | `test_sudoku_models.py` |
| С6-2 | Типы событий раздела 6 | `test_sudoku_api.py::test_every_action_type_is_recorded`, `::test_check_failed_and_complete_events` |
| С6-3 | `t_ms` без пауз; промахи и отмены сохраняются, ничего не удаляется | e2e `test_timer_stops_on_pause`; `test_sudoku_api.py::test_undo_keeps_original_events` |
| С6-4 | Выгрузка партии и диапазона дат в JSON | `test_sudoku_replay.py::test_export_game_and_date_range`, `::test_export_excludes_unfinished` |
| С7-1 | Пропуски, затупы, ошибки, ошибки в заметках, промахи, техники, необъяснённые, темп, подсказки | `test_sudoku_analysis.py` (по тесту на каждую строку таблицы раздела 7) |
| С7-2 | Пороги в настройках | `test_sudoku_analysis.py::test_thresholds_come_from_settings` |
| С7-4 | Техника названа «предположительно»; анализ пересчитывается при новой версии | `test_sudoku_analysis.py::test_technique_wording_is_tentative`, `::test_analysis_recomputed_on_new_version`, `::test_fast_clean_game_has_no_misses` |
| С7-3 | Страница партии только после окончания | `test_sudoku_replay.py::test_replay_forbidden_until_finished` |
| С8-1 | Воскресенье 20:00 по Бухаресту, неделя пн–вс | `test_sudoku_tick.py::test_report_due_only_after_sunday_20_bucharest`, `::test_missed_sunday_report_is_created_later`, `::test_tick_does_not_touch_vault_when_unchanged`, `::test_one_users_failure_does_not_stop_others`; `test_sudoku_report.py::test_week_is_monday_to_sunday_in_bucharest`, `::test_week_label_uses_iso_year`, `::test_game_belongs_to_week_of_finish` |
| С8-2 | Запись через сервисный слой, не прямой git | `test_sudoku_report.py::test_report_goes_through_vault_writer`; `test_sudoku_engine_purity.py::test_app_has_no_direct_git_or_ai` |
| С8-3 | Путь, `SUDOKU_REPORT_FOLDER`, тег `games`, `🔗 [[Игры (MOC)]]` | `test_sudoku_report.py::test_report_created_in_temp_vault`, `::test_report_folder_setting` |
| С8-4 | 7 разделов заметки, до ~8 КБ | `test_sudoku_report.py::test_report_sections_and_size` |
| С8-5 | < 3 партий → «мало данных»; 0 → нет заметки; повтор не стирает разбор | `test_sudoku_report.py::test_less_than_three_games`, `::test_zero_games_creates_no_note`, `::test_rerun_keeps_claude_section` |
| С9 | Статистика: по уровням, график, доля без ошибок, пропуски на партию, техники; без очков и достижений | `test_sudoku_stats.py` |
| С11-1 | Нет подсказок, пока выключены: ни кнопки, ни запроса, ни «показать ошибку» | G3в + `test_sudoku_leaks.py` + поиск по коду в финальной перепроверке |
| С11-2 | Без React, сборщиков JS, Celery, Redis; без ИИ в игре, решателе, анализе | `test_sudoku_engine_purity.py::test_app_has_no_direct_git_or_ai`; `git diff main -- requirements.txt ai_manager/package.json` пуст |
| С11-3 | Правки существующих разделов только разрешённые | финальная проверка: `git diff --stat main...feature/sudoku` по списку разрешённых путей |
| Э1 | Проверочная сетка; 200 сеток с одним решением без угадывания; запас заполняется | С5-2, С5-5, С5-7; замер времени в журнале |
| Э2 | Партия на 390×844; обновление и обрыв сети; replay = state; нет решения в ответах; подсказки выкл/вкл | G8, С4-8, G6б, С4-10, G3в, G3г |
| Э3 | Анализ находит с3к7 = 9; отсутствие заметки не ошибка | `test_sudoku_analysis.py::test_missed_nine_r3c7_is_found_and_only_it`, `::test_missing_note_is_not_error`, `::test_unexplained_move_is_neutral`, `::test_hinted_moves_are_not_my_finds` |
| Э4 | Отчёт на тестовых данных; повтор не стирает; пустая неделя без заметки | С8-3, С8-5; `test_sudoku_tick.py::test_tick_is_idempotent` |
| Э5 | Три инструмента через настоящий MCP-клиент, только чтение, без решения незаконченной партии | `test_sudoku_mcp.py::test_tools_over_real_http_client`, `::test_tools_are_read_only`, `::test_unfinished_game_never_exposes_solution`, `::test_requires_claude_scope_and_is_journaled`, `::test_other_users_games_invisible` |
| П1 | Не трогать `.env`, рабочую базу, настоящее хранилище | тесты — на SQLite в памяти и временных bare-репозиториях; локальный сервер — `settings_local` |
| П2 | CSP: без inline-обработчиков и внешних ресурсов | e2e `test_no_csp_violations_on_sudoku_pages`; `test_sudoku_pages.py::test_inline_scripts_have_nonce` |
| П3 | Service worker не кэширует запросы игры | e2e `test_service_worker_does_not_cache_game` (в `caches` нет адресов `/sudoku/`) |
| П4 | Старые тесты зелёные, новых падений нет | полный набор до и после (исходное состояние — в журнале) |
| П5 | Планировщик: идемпотентная команда, минимальная правка compose | `test_sudoku_tick.py::test_tick_is_idempotent`, `::test_loop_runs_in_one_process`, `::test_command_does_not_import_torch`, `::test_compose_has_sudoku_scheduler`; существующий тест `docker compose config` |
| П6 | В `main` не пушить, не вливать, не деплоить | проверка `git log origin/main` в финале |
| П7 | Финальная перепроверка (часть 5 промпта) | полный набор с нуля; e2e `test_whole_path_on_local_copy` (вход → уровни → партия до конца → повтор → статистика → подсказки вкл/выкл) на сервере `settings_local`; поиск по коду и адресам; `git diff --stat main...` — только разрешённые пути, нет секретов, баз и больших файлов кроме скриншотов |
| П8 | Обязательные результаты | `docs/reports/sudoku-log.md`, `docs/reports/sudoku-summary.md`, раздел в `CLAUDE.md`, таблица в `docs/CLAUDE_CONNECTOR.md`, переменные в `docs/DEPLOY.md`, ссылка на pull request — проверяются по списку в финале |

## Отклонения от спецификации

| № | Что | Почему |
|---|---|---|
| 1 | Шаблоны в `ai_manager/templates/sudoku/`, JS в `ai_manager/static/js/sudoku_*.js`, а не в папке приложения | Tailwind и CSS-стадия `Dockerfile` видят только общие папки; `Dockerfile` менять нельзя |
| 2 | `SudokuWeeklyReport` и ограничение «одна запись на неделю» — с полем `user` | На сайте несколько пользователей; отчёт пишется в хранилище конкретного пользователя |
| 3 | У `SudokuGame` добавлено поле `last_seq` | Быстрая проверка повторной отправки пачки без запроса к событиям |
| 4 | `complete` присылает браузер, сервер сохраняет его как `complete` или `check_failed` | Номера событий ведёт браузер (нужно для работы без сети); серверные вставки в середину нумерации дали бы дубли |
| 5 | Подсветка ошибок не создаёт отдельное событие `hint` на каждую цифру: отметка `checked` пишется в само событие `place` | Иначе число событий удвоится; что именно было показано, в журнале всё равно есть |
| 6 | Планировщик: новый сервис compose `sudoku-scheduler` на той же роли `scheduler`, а не правка существующего | Роль запускает ровно одну команду; команда `sync_tasks` принадлежит `core`, менять её нельзя |
| 7 | Правится существующий тест `tests/test_mcp_connector.py:276-277` — в список добавляются три имени | Тест закрепляет точный список инструментов; регистрация новых без этого невозможна. Тест не ослабляется, а дополняется |
| 8 | В `docs/CLAUDE_CONNECTOR.md` таблица инструментов создаётся (её там нет) | Перечень сейчас идёт абзацем |
| 9 | Линтер = `manage.py check`, `check --deploy`, `compileall`, `makemigrations --check` | В проекте нет ни одного линтера; ставить новый ради этой задачи — лишняя зависимость |
| 10 | Страницы судоку не добавляются в общий список `PAGES` responsive-тестов; у них свои тесты | Общий тест требует 44 px у каждой кнопки; девять цифр в ряд на 390 px дают 40 px. Минимумы для судоку: клетка ≥ 36 px, цифра ≥ 36×48 px, кнопки действий ≥ 44 px |
| 11 | `.env.example` не меняется; новые переменные описаны в `docs/DEPLOY.md` и итоговом отчёте | Файла нет в списке разрешённых правок; у всех переменных есть значения по умолчанию |
| 12 | Время «воскресенье 20:00» и границы недели считаются через `SUDOKU_TZ`, а не `timezone.localdate()` | В проекте `TIME_ZONE='UTC'` |
| 13 | Экспорт JSON и MCP отдают решение и анализ только для законченных партий | Правило «решение не попадает в браузер и в MCP до конца партии» |
| 14 | Переиндексация заметки отчёта для чата не вызывается из планировщика | Она загружает модель эмбеддингов (+0,5–1 ГБ ОЗУ) в ещё один процесс |
| 15 | «Простой ход» для пропусков = три вида одиночек; пропуск засчитывается, только если за время его доступности игрок не ставил цифр дольше `miss_s` | Спецификация не уточняет, какие ходы простые. Буквальное «доступен дольше 60 с» на лёгких сетках пометило бы почти каждую одиночку — метрика и топ-5 потеряли бы смысл |
| 18 | Подсказка — отдельный запрос: одна на пачку, без сети недоступна | Иначе 81 `reveal_cell` в одной пачке отдал бы всё решение одним ответом |
| 19 | `next_step` на втором нажатии всегда называет клетку и цифру, исключения не показывает | Так написано в промпте; решатель считает кандидатов заново и иначе повторял бы одно и то же исключение |
| 20 | Минимум запаса — константа в коде, не переменная окружения | Лишняя настройка |
| 16 | Кадры повтора считает сервер, JS только показывает | Один источник правды для восстановления поля; меньше кода в браузере |
| 17 | Модели судоку в админке Django не регистрируются | `core/admin.py` пуст, админка в проекте не используется |

## Риски и запасные варианты

| Риск | Что делаю |
|---|---|
| Генератор «Мастер» (и «Эксперт») медленный | Запас в репозитории (40 на уровень) собирается один раз ночью; на сервере пополняется фоном в `sudoku_tick` с лимитом времени на запуск. Если за разумное время 40 сеток «Мастер» не набирается — в запасе остаётся минимум 30, время записывается в отчёт |
| Мой набор техник остановится не на позиции из спецификации | Позиция — проверочный факт: сверяю по шагам, какая техника продвинулась дальше или не сработала; правлю реализацию техники (не тест). 3 попытки, затем запись в журнал |
| Редукторы JS и Python разойдутся | Общий файл случаев `reducer_cases.json` для обоих + e2e-сравнение поля в браузере с `state` в базе |
| Последовательная обработка запросов в тестах (`serial_middleware`) замедлит e2e | События уходят пачками с задержкой, а не по одному запросу на ход |
| Анализ партии долгий (решатель на каждой позиции) | Полный набор техник запускается только для ходов, которые не являются прямыми одиночками; замер на проверочной партии; расчёт в `try` — сбой анализа не мешает завершить партию, досчитает `sudoku_tick` |
| Вторая ночная сессия меняет `core/mcp_server.py` и тест коннектора | Мои правки там — две строки и три имени в списке, отдельным коммитом |
| SDK `mcp` не разберёт `ctx: Context` у функций из другого модуля | Запасной вариант: три тонкие обёртки с `@mcp.tool` в `core/mcp_server.py`, логика остаётся в `sudoku/mcp_tools.py` |
| После деплоя `styles.css` один раз придёт старым из кэша service worker | Версия в адресе скриптов судоку; для CSS — пункт в чек-листе ручной проверки «обновить страницу один раз» |
| Токен Claude не имеет права записи в папку отчёта | В итоговом отчёте: проверить «Write folders» токена и `MCP_READONLY_FOLDERS`, иначе `append_to_note` откажет |
| Плашка «Нет сети» закрывает цифровую панель | На странице игры плашка поднимается над панелью правилом в блоке `.sdk-*` |
| Не хватит ночи | Этапы закрываются по порядку и каждый пушится; финальная перепроверка и отчёт делаются в любом случае |

## Что параллельно, что последовательно

- **Последовательно:** ядро решателя (`grid.py`, `brute.py`, `singles.py`, `solver.py`, формат шага) → коммит →
  только потом техники. Этапы 1 → 2 → 3 → 4 → 5 строго по порядку. Внутри этапа 2: модели → редуктор → сервис →
  адреса → страница и JS → e2e.
- **Параллельно субагентами (после коммита ядра, каждый в своих файлах):**
  `subsets.py` + `intersections.py`; `fish.py`; `wings.py` + `chains.py` — каждый со своим файлом тестов.
  Я в это время пишу `generator.py` и `rating.py`.
- **Субагенты-ревьюеры:** после каждого этапа — независимая проверка diff этапа (до 3 кругов);
  в финале — проверка всей ветки по таблице приёмки.

## Итог проверки плана

### Круг 1 (независимый субагент, чистый контекст; 25 замечаний)

Блокирующие — исправлены в тексте выше:
1. **Все подсказки одной пачкой отдавали бы всё решение одним запросом.** Теперь подсказка — отдельный запрос:
   не больше одной на пачку, последней; поля результата строит только сервер; без сети подсказки нет.
2. **Протокол номеров событий мог молча терять ходы (вторая вкладка) и заклинить очередь после отказа.**
   Теперь повтор сверяется по содержимому (`diverged`), отказ возвращает `rejected`, а браузер на любую такую
   ситуацию перечитывает состояние с сервера.

Существенные — исправлены: бесплатные «оракулы» (`wrong_cells` при перезагрузке, `next_step` с ошибкой на поле,
`auto_notes`, `complete` на неполной сетке); сводки только по законченным партиям; запись стека отмены на много
клеток; `next_step` без ветки «что исключить»; тесты входа, чужих партий и CSRF; недельный отчёт (сравнение в базе
до обращения к git, ISO-год, неделя по `finished_at`, пропущенное воскресенье, строка MOC и `append_to_note`,
перечень пользователей); определение пропуска; блокировка строки партии и одна отправка за раз.

Мелкие — приняты: анализ вне транзакции; единые имена тестов и недостающие строки таблицы приёмки; скриншоты
только по переменной окружения; `requires_system_checks = []`; `SUDOKU_SITE_URL`; проверка 360×640; бюджет
времени быстрых тестов; `hints_used` и метка «с подсказками»; запасной вариант регистрации MCP; даты в `SUDOKU_TZ`;
двойное нажатие на уровень; версия в адресе скриптов; `POOL_MIN` константой.

Не принято: убрать `hidden_triple`/`hidden_quad` — в спецификации «тройки, четвёрки» без уточнения вида, а
скрытые группы — та же функция с другим размером, отдельного кода нет.
