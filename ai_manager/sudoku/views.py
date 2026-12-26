"""Sudoku pages and JSON endpoints. Everything sits behind the site login; games of other users are 404."""
import json
from datetime import date

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from core.views.utils import get_user_config, parse_json_body

from . import pool, reports, services
from .engine.solver import LEVEL_NAMES, LEVELS, technique_name
from .models import SudokuGame

HINT_LABELS = {"check_board": "Проверить поле", "reveal_cell": "Открыть клетку", "next_step": "Следующий шаг",
               "auto_notes": "Автозаметки"}
MODE_LABELS = {"highlight_errors": "подсветка ошибок", "auto_remove_notes": "автоудаление заметок"}


def _error(status, message, **extra):
    return JsonResponse({"status": "error", "msg": message, **extra}, status=status)


def _page(request, template, **context):
    return render(request, template, {"config": get_user_config(request.user), "active_page": "sudoku", **context})


def _game(request, game_id):
    return get_object_or_404(SudokuGame.objects.select_related("puzzle"), pk=game_id, user=request.user)


def _home(request, **context):
    services.ensure_analyses(request.user)
    free = pool.free_counts()
    games = SudokuGame.objects.filter(user=request.user).select_related("puzzle", "analysis")
    return _page(request, "sudoku/home.html", current=services.unfinished_game(request.user),
                 levels=[{"id": level, "name": LEVEL_NAMES[level], "free": free[level]} for level in LEVELS],
                 history=games.exclude(status__in=SudokuGame.UNFINISHED).order_by("-finished_at")[:30], **context)


@login_required(login_url='login')
@never_cache
def home(request):
    return _home(request)


@login_required(login_url='login')
def new_game(request):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    level = request.POST.get("level")
    if level not in LEVELS:
        return HttpResponseBadRequest("Нет такого уровня.")
    try:
        game = services.start_game(request.user, level, confirm=request.POST.get("confirm"))
    except services.PoolEmpty:
        return _home(request, error=f"Сетки уровня «{LEVEL_NAMES[level]}» закончились — запас пополняется, "
                                    "попробуйте позже или выберите другой уровень.")
    return redirect("sudoku_game", game_id=game.pk)


@login_required(login_url='login')
@never_cache
def game_page(request, game_id):
    game = _game(request, game_id)
    if game.finished:
        return redirect("sudoku_replay", game_id=game.pk)
    flags = services.hint_flags(request.user)
    return _page(request, "sudoku/game.html", game=game, level_name=LEVEL_NAMES[game.puzzle.level], flags=flags,
                 hint_menu=[(kind, HINT_LABELS[kind]) for kind in services.HINT_KINDS if flags[kind]],
                 modes=[label for flag, label in MODE_LABELS.items() if flags[flag]], cells=range(81), digits=range(1, 10))


@login_required(login_url='login')
@never_cache
def api_game(request, game_id):
    return JsonResponse(services.public_game(_game(request, game_id), services.hint_flags(request.user)))


@login_required(login_url='login')
def replay_page(request, game_id):
    """The game move by move with the findings of the analysis. Only after the game: the solution is on this page."""
    game = _game(request, game_id)
    if not game.finished:
        return redirect("sudoku_game", game_id=game.pk)
    row, frames = services.ensure_analysis(game), services.frames(game)
    return _page(request, "sudoku/replay.html", game=game, level_name=LEVEL_NAMES[game.puzzle.level], frames=frames,
                 frames_json=json.dumps(frames, ensure_ascii=False, separators=(",", ":")), last_frame=len(frames) - 1,
                 findings=services.marks(row.findings, [frame["t_ms"] for frame in frames]), metrics=row.metrics,
                 cells=range(81))


@login_required(login_url='login')
def api_export(request):
    """Finished games as JSON: `?game=<id>` or `?from=YYYY-MM-DD&to=YYYY-MM-DD` (days of SUDOKU_TZ)."""
    try:
        if "game" in request.GET:
            game = _game(request, int(request.GET["game"]))
            if not game.finished:
                return _error(403, "Партия ещё не закончена.")
            games, name = [game], f"sudoku-game-{game.pk}"
        else:
            first, last = (date.fromisoformat(request.GET[key]) for key in ("from", "to"))
            if first > last:
                raise ValueError("from > to")
            games, name = services.finished_between(request.user, first, last), f"sudoku-{first}-{last}"
    except (KeyError, ValueError):
        return _error(400, "Нужно ?game=<номер> или ?from=ГГГГ-ММ-ДД&to=ГГГГ-ММ-ДД.")
    response = JsonResponse({"status": "ok", "games": [services.export_game(game) for game in games]})
    response["Content-Disposition"] = f'attachment; filename="{name}.json"'
    return response


@login_required(login_url='login')
def api_events(request, game_id):
    if request.method != "POST":
        return _error(405, "POST only.")
    data = parse_json_body(request)
    if data is None:
        return _error(400, "Malformed JSON body.")
    answer = services.ingest(request.user, game_id, data.get("events"))
    if answer is None:
        return _error(404, "Партия не найдена.")
    return JsonResponse(answer[1], status=answer[0])


@login_required(login_url='login')
def api_settings(request):
    if request.method != "POST":
        return _error(405, "POST only.")
    data = parse_json_body(request)
    names = ("hints_enabled", *services.FLAGS)
    if data is None or any(type(data[name]) is not bool for name in names if name in data):
        return _error(400, "Ожидаются флажки true/false.")
    row = services.get_settings(request.user)
    for name in names:
        if name in data:
            setattr(row, name, data[name])
    row.save()
    return JsonResponse({"status": "ok", "settings": {name: getattr(row, name) for name in names}})


def _spark(times):
    """Points of the little time chart of a level: x by order, y by time (the fastest is at the bottom)."""
    low, high = min(times), max(times)
    return [{"x": round(50 if len(times) == 1 else 4 + 92 * n / (len(times) - 1), 1),
             "y": round(15 if high == low else 26 - 22 * (t - low) / (high - low), 1), "time": reports.clock(t)}
            for n, t in enumerate(times)]


@login_required(login_url='login')
@never_cache
def stats_page(request):
    """Numbers over finished games; games with hints stand apart. No scores, no awards."""
    services.ensure_analyses(request.user, limit=500)
    data = reports.stats(request.user)
    total, empty = data["all"], {"games": 0, "completed": 0, "avg_s": None, "best_s": None}
    levels = []
    for level in LEVELS:
        clean, assisted = (total[group]["by_level"].get(level) for group in ("clean", "assisted"))
        if clean or assisted:
            points = _spark(data["chart"][level]) if level in data["chart"] else []
            levels.append({"name": LEVEL_NAMES[level], "clean": clean or empty, "assisted": assisted or empty,
                           "points": points, "line": " ".join(f"{p['x']},{p['y']}" for p in points)})
    first = reports.finished_games(request.user).first()
    named = lambda counter: [(technique_name(name), count) for name, count in list(counter.items())[:6]]   # noqa: E731
    return _page(request, "sudoku/stats.html", total=total, levels=levels, weeks=data["weeks"],
                 # mistakes, misses and techniques: games without hints only (those with hints are shown apart)
                 no_error_share=round(100 * total["no_error_games"] / total["clean"]["completed"]) if total["clean"]["completed"] else None,
                 misses_per_game=f"{total['misses'] / total['clean']['games']:.1f}".replace(".", ",") if total["clean"]["games"] else "—",
                 stuck=named(total["stuck_techniques"]), used=named(total["techniques"]),
                 export_from=timezone.localdate(first.finished_at, services.zone()) if first else None,
                 export_to=timezone.localdate(timezone=services.zone()))
