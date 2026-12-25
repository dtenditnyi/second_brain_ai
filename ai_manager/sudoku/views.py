"""Sudoku pages and JSON endpoints. Everything sits behind the site login; games of other users are 404."""
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache

from core.views.utils import get_user_config, parse_json_body

from . import pool, services
from .engine.solver import LEVEL_NAMES, LEVELS
from .models import SudokuGame

HINT_LABELS = {"check_board": "Проверить поле", "reveal_cell": "Открыть клетку", "next_step": "Следующий шаг",
               "auto_notes": "Автозаметки"}
MODE_LABELS = {"highlight_errors": "подсветка ошибок", "auto_remove_notes": "автоудаление заметок"}


def _error(status, message, **extra):
    return JsonResponse({"status": "error", "msg": message, **extra}, status=status)


def _page(request, template, **context):
    return render(request, template, {"config": get_user_config(request.user), "active_page": "sudoku", **context})


def _home(request, **context):
    free = pool.free_counts()
    games = SudokuGame.objects.filter(user=request.user).select_related("puzzle")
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
    game = get_object_or_404(SudokuGame.objects.select_related("puzzle"), pk=game_id, user=request.user)
    if game.finished:
        return redirect("sudoku_home")
    flags = services.hint_flags(request.user)
    return _page(request, "sudoku/game.html", game=game, level_name=LEVEL_NAMES[game.puzzle.level], flags=flags,
                 hint_menu=[(kind, HINT_LABELS[kind]) for kind in services.HINT_KINDS if flags[kind]],
                 modes=[label for flag, label in MODE_LABELS.items() if flags[flag]], cells=range(81), digits=range(1, 10))


@login_required(login_url='login')
@never_cache
def api_game(request, game_id):
    game = get_object_or_404(SudokuGame.objects.select_related("puzzle"), pk=game_id, user=request.user)
    return JsonResponse(services.public_game(game, services.hint_flags(request.user)))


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
