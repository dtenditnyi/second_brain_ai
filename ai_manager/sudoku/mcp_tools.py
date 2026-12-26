"""Three read-only MCP tools over the sudoku games of the token's owner (registered from core/mcp_server.py).

They only read: no analysis is computed here and nothing is written to the sudoku tables.
An unfinished game shows its id, level, status, start time and the given digits — never the solution,
the moves, or anything that tells a right digit from a wrong one.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from django.conf import settings
from django.utils import timezone
from mcp.server.mcpserver import Context

from . import analysis, reports, services
from .engine.solver import LEVEL_NAMES
from .models import SudokuAnalysis, SudokuGame

NOT_ANALYSED = "разбор ещё не посчитан: он появится в течение минуты или после открытия партии на сайте"
TOOLS = {}                            # name → the registered function (tests call them directly)


def _replay_url(game):
    return f"{settings.SUDOKU_SITE_URL}/sudoku/game/{game.pk}/replay/"


def _analysis(game):
    return SudokuAnalysis.objects.filter(game=game, version=analysis.VERSION).first()


def _local(moment):
    return timezone.localtime(moment, services.zone()).isoformat(timespec="minutes")


def _unfinished(game):
    return {"id": game.pk, "level": game.puzzle.level, "level_name": LEVEL_NAMES[game.puzzle.level], "status": game.status,
            "started_at": _local(game.started_at), "givens": game.puzzle.givens,
            "note": "партия не закончена: ходы, решение и разбор недоступны до конца партии"}


def _day(value, name):
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        raise ValueError(f"{name}: нужна дата ГГГГ-ММ-ДД.") from None


def games(user, date_from="", date_to="", limit=20):
    """Finished games (newest first) of a period; the unfinished one, if any, comes first with its bare facts."""
    first, last = _day(date_from, "date_from") or date(2000, 1, 1), _day(date_to, "date_to") or date(2100, 1, 1)
    limit = max(1, min(100, int(limit)))
    found = list(services.finished_between(user, first, last).order_by("-finished_at")[:limit])
    current = services.unfinished_game(user)
    out = [{key: value for key, value in _unfinished(current).items() if key != "givens"}] if current else []
    for game in found:
        row = _analysis(game)
        metrics = row.metrics if row else {}
        out.append({"id": game.pk, "date": _local(game.finished_at), "level": game.puzzle.level,
                    "level_name": LEVEL_NAMES[game.puzzle.level], "status": game.status, "time_s": game.active_ms // 1000,
                    "assisted": game.assisted, "errors": metrics.get("errors"), "misses": metrics.get("misses"),
                    "stalls": metrics.get("stalls"), "hints": services.hints_used(game),
                    **({} if row else {"analysis": None, "note": NOT_ANALYSED})})
    return {"games": out, "count": len(out)}


def game(user, game_id, include_events=False):
    """One game: the puzzle, the result, the metrics and the findings of the analysis; events on request."""
    found = SudokuGame.objects.filter(user=user, pk=game_id).select_related("puzzle").first()
    if found is None:
        raise ValueError("Партия не найдена.")
    if not found.finished:
        return _unfinished(found)
    row = _analysis(found)
    out = {"id": found.pk, "level": found.puzzle.level, "level_name": LEVEL_NAMES[found.puzzle.level], "status": found.status,
           "assisted": found.assisted, "started_at": _local(found.started_at), "finished_at": _local(found.finished_at),
           "time_s": found.active_ms // 1000, "givens": found.puzzle.givens, "solution": found.puzzle.solution,
           "final_board": found.state["v"], "hints": services.hints_used(found), "replay_url": _replay_url(found),
           "analysis": {"metrics": row.metrics, "findings": row.findings} if row else None}
    if row is None:
        out["note"] = NOT_ANALYSED
    if include_events:
        out["events_format"] = ["seq", "t_ms", "type", "cell (0..80, row by row)", "digit"]
        out["events"] = [[e.seq, e.t_ms, e.type, e.cell, e.digit] for e in found.events.all()]
    return out


def stats(user, weeks=4):
    """All-time numbers and the last weeks (newest first) — finished games only, clean and assisted apart."""
    data = reports.stats(user, max(1, min(26, int(weeks))), compute=False)
    return {"all_time": data["all"], "weeks": data["weeks"], "solve_times_s_by_level": data["chart"],
            "levels": LEVEL_NAMES, "technique_note": "техники названы предположительно"}


def register(mcp, call, READ):
    """Add the tools to the site's MCP server; `call` is its wrapper (token scope, rate limit, journal)."""
    @mcp.tool(annotations=READ)
    def sudoku_games(ctx: Context, date_from: str = "", date_to: str = "", limit: int = 20) -> dict[str, Any]:
        """Sudoku games played on the site, newest first: id, date, level, status, time, mistakes, misses,
        stalls, hints used. date_from / date_to: YYYY-MM-DD (optional). Use sudoku_game for one game."""
        return call(ctx, "sudoku_games", f"{date_from}..{date_to}", lambda token: games(token.user, date_from, date_to, limit))

    @mcp.tool(annotations=READ)
    def sudoku_game(game_id: int, ctx: Context, include_events: bool = False) -> dict[str, Any]:
        """One sudoku game: the puzzle (81 characters, 0 = empty), the result, metrics and the findings of the
        analysis — each with the position (81 characters), the cell («с3к7» = row 3, column 7), the digit, the
        technique (an assumption), seconds waited and an explanation in Russian. include_events=true adds every
        action as [seq, t_ms, type, cell, digit]. An unfinished game shows only its level, status and givens."""
        return call(ctx, "sudoku_game", f"game {game_id}", lambda token: game(token.user, game_id, include_events))

    @mcp.tool(annotations=READ)
    def sudoku_stats(ctx: Context, weeks: int = 4) -> dict[str, Any]:
        """Sudoku statistics: all-time numbers by level and the last weeks (newest first) to compare —
        games, times, mistakes, misses, stalls, techniques the player got stuck on. The top-level mistakes,
        misses, stalls and techniques are of games WITHOUT hints; games with hints have their own numbers in `assisted`."""
        return call(ctx, "sudoku_stats", f"{weeks} weeks", lambda token: stats(token.user, weeks))

    TOOLS.update(sudoku_games=sudoku_games, sudoku_game=sudoku_game, sudoku_stats=sudoku_stats)
