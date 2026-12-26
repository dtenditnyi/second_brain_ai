"""Game rules on top of the reducer: starting a game, accepting events, hints.

Light imports only (no views, no `reverse`): the scheduler and the MCP process use this module too.
The solution of a grid is read here and nowhere else leaves this module while a game is unfinished.
"""
import logging
from collections import Counter
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import analysis, pool
from .engine import solver
from .engine.grid import Grid, cell_name
from .game import Invalid, apply_event, new_state
from .models import SudokuAnalysis, SudokuEvent, SudokuGame, SudokuPuzzle, SudokuSettings

logger = logging.getLogger(__name__)

FLAGS = ("highlight_errors", "check_board", "reveal_cell", "next_step", "auto_notes")      # hints: need the main switch
# Conveniences: on by default, independent of the main switch, never make a game «с подсказками».
# name → (mark on a `place` event, label): `auto` clears the digit from the notes of its row, column and box;
# `autofill` says the digit was placed by «Заполнить остальное».
COMFORTS = {"auto_remove_notes": ("auto", "Автоудаление заметок"), "auto_complete": ("autofill", "Автозавершение")}
HINT_KINDS = ("check_board", "reveal_cell", "next_step", "auto_notes")           # the «Подсказки» menu
CLIENT_TYPES = ("place", "erase", "note_add", "note_remove", "undo", "redo", "pause", "resume", "hint", "complete",
                "abandon")
MAX_BATCH = 2000
MAX_T_MS = 10 ** 12


class PoolEmpty(Exception):
    """No free puzzle of this level: the stock is being refilled in the background."""


class Refused(Exception):
    def __init__(self, status, code, msg):
        super().__init__(msg)
        self.status, self.code, self.msg = status, code, msg


def get_settings(user):
    return SudokuSettings.objects.get_or_create(user=user)[0]


def hint_flags(user):
    """What is allowed right now: a hint needs both the main switch and its own flag, a convenience only its own.
    Read on every request."""
    row = SudokuSettings.objects.filter(user=user).first() or SudokuSettings()      # no row yet: the defaults
    return {**{flag: row.hints_enabled and getattr(row, flag) for flag in FLAGS},
            **{flag: getattr(row, flag) for flag in COMFORTS}}


def unfinished_game(user):
    return SudokuGame.objects.filter(user=user, status__in=SudokuGame.UNFINISHED).first()


def _abandon(game):
    """The only event the server adds by itself: the game is over after it, so numbering cannot clash."""
    game.last_seq += 1
    SudokuEvent.objects.create(game=game, seq=game.last_seq, t_ms=game.active_ms, type="abandon")
    game.status, game.finished_at = "abandoned", timezone.now()
    game.save()


def start_game(user, level, confirm=None):
    """A new game. An unfinished one is kept and returned unless `confirm` is its id — then it is abandoned."""
    if level not in solver.LEVELS:
        raise ValueError("Нет такого уровня.")
    for _ in range(3):
        try:
            with transaction.atomic():
                current = SudokuGame.objects.select_for_update().filter(user=user, status__in=SudokuGame.UNFINISHED).first()
                if current:
                    if str(confirm) != str(current.pk):
                        return current
                    _abandon(current)
                if not SudokuPuzzle.objects.exists():
                    pool.load_pool()
                puzzle = pool.free_puzzles().filter(level=level).order_by("?").first()
                if puzzle is None:
                    raise PoolEmpty(level)                    # rolls the abandon back: the old game stays
                return SudokuGame.objects.create(user=user, puzzle=puzzle, state=new_state(puzzle.givens),
                                                 settings=hint_flags(user))
        except IntegrityError:                                # double tap, or the puzzle went to a parallel request
            current = unfinished_game(user)
            if current and str(confirm) != str(current.pk):   # a confirmed replacement is tried again, not dropped
                return current
    raise PoolEmpty(level)


# ---- accepting events ----------------------------------------------------------------------------------

def _shape(event):
    """(type, cell, digit, hint kind) with the fields a type does not use blanked: what a resend is compared by."""
    kind = event.get("type")
    payload = event.get("payload") or {}
    hint = payload.get("kind") if kind == "hint" else None
    uses_cell = kind in ("place", "erase", "note_add", "note_remove") or hint == "reveal_cell"
    return (kind, event.get("cell") if uses_cell else None,
            event.get("digit") if kind in ("place", "note_add", "note_remove") else None, hint)


def _check_batch(events):
    def bad(msg):
        return Refused(422, "bad_batch", msg)
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_BATCH:
        raise bad("Пустая или слишком большая пачка событий.")
    for n, event in enumerate(events):
        if not isinstance(event, dict) or not isinstance(event.get("payload") or {}, dict):
            raise bad("Событие должно быть объектом.")
        seq, t_ms = event.get("seq"), event.get("t_ms")
        if type(seq) is not int or seq < 1 or type(t_ms) is not int or t_ms > MAX_T_MS:
            raise bad("У события нет номера или времени.")
        if n and seq != events[n - 1]["seq"] + 1:
            raise bad("Номера событий идут не подряд.")
        if event.get("type") == "hint" and n != len(events) - 1:
            raise bad("Подсказка — отдельный запрос: одна и последней.")


def result_of(kind, cell, payload):
    """What the browser may be told about a stored event (also on a resend, when the first answer was lost)."""
    if kind == "complete":
        return {"completed": True}
    if kind == "check_failed":
        return {"check_failed": True}
    if kind == "hint":
        result = {key: value for key, value in payload.items() if key != "kind"}
        return {"cell": cell, **result} if payload["kind"] == "reveal_cell" else result
    if kind == "place" and payload.get("checked"):
        return {"wrong": bool(payload.get("wrong"))}
    return None


def _hint(game, state, event, flags):
    """Server-built payload of a hint. Nothing the browser sends ends up in it except the kind and the stage."""
    client = event.get("payload") or {}
    kind = client.get("kind")
    if kind not in HINT_KINDS:
        raise Refused(422, "invalid", "Неизвестный вид подсказки.")
    if not flags[kind]:
        raise Refused(403, "hint_disabled", "Эта подсказка выключена в настройках.")
    values, solution = state["v"], game.puzzle.solution
    wrong = [i for i in range(81) if values[i] not in ("0", solution[i])]
    if kind == "check_board":
        return {"kind": kind, "wrong_cells": wrong}
    if kind == "reveal_cell":
        cell = event.get("cell")
        if type(cell) is not int or not 0 <= cell <= 80 or values[cell] != "0":
            raise Refused(422, "invalid", "Открыть можно только пустую клетку.")
        return {"kind": kind, "digit": int(solution[cell])}
    if kind == "auto_notes":
        return {"kind": kind, "notes": Grid.from_string(values).cands}      # the board as it is, wrong digits included
    stage = client.get("stage")
    if type(stage) is not int or stage not in (1, 2):
        raise Refused(422, "invalid", "Неизвестный шаг подсказки.")
    payload = {"kind": kind, "stage": stage}
    found = None if wrong else solver.next_placement(values)
    if wrong:
        payload.update(board_error=True, text="На поле есть ошибка.")
    elif not found:
        payload.update(no_step=True, text="Решатель не нашёл шага.")
    else:
        cell, digit, step = found
        payload.update(technique=step.technique, technique_name=solver.technique_name(step.technique), area=step.area)
        if stage == 2:
            payload.update(cell=cell, digit=digit, cell_name=cell_name(cell))
    return payload


def _accept(game, state, event, flags):
    """Validate and apply one new event; returns the row to store. Raises Refused and leaves no trace."""
    kind, cell, digit, _ = _shape(event)
    if kind not in CLIENT_TYPES:
        raise Refused(422, "invalid", "Неизвестное действие.")
    solution, payload = game.puzzle.solution, {}
    if kind == "place":
        for flag, (mark, label) in COMFORTS.items():          # the marks are taken on trust: nothing is computed from them here
            if (event.get("payload") or {}).get(mark):
                if not flags[flag]:
                    raise Refused(403, "hint_disabled", f"{label} выключено в настройках.")
                payload[mark] = True
    elif kind == "hint":
        payload = _hint(game, state, event, flags)
    elif kind == "complete":
        if "0" in state["v"]:
            raise Refused(422, "invalid", "Сетка ещё не заполнена.")
        if state["v"] != solution:
            kind = "check_failed"
    try:
        apply_event(game.puzzle.givens, state, {"type": kind, "cell": cell, "digit": digit, "payload": payload})
    except Invalid as error:
        raise Refused(422, "invalid", str(error))
    if kind == "place":
        if str(digit) != solution[cell]:
            payload["wrong"] = True                           # the mistake is recorded; the browser is not told
        if flags["highlight_errors"]:
            payload["checked"] = True                         # …unless the highlight is on
    if kind == "hint" or payload.get("checked"):
        game.assisted = True
    if kind in ("pause", "resume"):
        game.status = "paused" if kind == "pause" else "active"
    elif kind in ("complete", "abandon"):
        game.status, game.finished_at = ("completed" if kind == "complete" else "abandoned"), timezone.now()
    game.active_ms = max(game.active_ms, event["t_ms"])
    game.last_seq = event["seq"]
    return SudokuEvent(game=game, seq=game.last_seq, t_ms=game.active_ms, type=kind, cell=cell, digit=digit, payload=payload)


def ingest(user, game_id, events):
    """Accept a batch of events. Returns (http status, json body); None when the game is not the user's."""
    try:
        with transaction.atomic():
            game = (SudokuGame.objects.select_for_update().select_related("puzzle")
                    .filter(pk=game_id, user=user).first())
            if game is None:
                return None
            return _ingest(game, events, hint_flags(user))
    except IntegrityError:                                    # two requests raced for the same seq
        last = SudokuGame.objects.filter(pk=game_id).values_list("last_seq", flat=True).first()
        return _error(Refused(409, "resync", "Партия изменилась в другом окне."), last)


def _error(refused, last_seq, **extra):
    return refused.status, {"status": "error", "code": refused.code, "msg": refused.msg, "last_seq": last_seq, **extra}


def _ingest(game, events, flags):
    try:
        _check_batch(events)
        old = [event["seq"] for event in events if event["seq"] <= game.last_seq]
        saved = {row.seq: row for row in game.events.filter(seq__in=old)} if old else {}
        if events[-1]["seq"] > game.last_seq and events[0]["seq"] > game.last_seq + 1:
            raise Refused(409, "resync", "Пропущены ходы: партия изменилась в другом окне.")
    except Refused as refused:
        return _error(refused, game.last_seq)
    state, rows, results, stop = game.state, [], {}, None
    for event in events:
        seq = event["seq"]
        if seq <= game.last_seq:
            row = saved.get(seq)
            ours = _shape(_event_dict(row)) if row else None
            if row and row.type == "check_failed":            # the browser only knows it as `complete`
                ours = ("complete",) + ours[1:]
            if ours != _shape(event):
                return _error(Refused(409, "resync", "Партия изменилась в другом окне."), game.last_seq)
            result = result_of(row.type, row.cell, row.payload)
        else:
            if game.finished:
                stop = Refused(409, "game_finished", "Партия уже закончена.")
                break
            try:
                row = _accept(game, state, event, flags)
            except Refused as refused:
                stop = refused
                break
            rows.append(row)
            result = result_of(row.type, row.cell, row.payload)
        if result is not None:
            results[str(seq)] = result
    if rows:
        SudokuEvent.objects.bulk_create(rows)
        game.state = state
        game.save()
    body = {"last_seq": game.last_seq, "game_status": game.status, "assisted": game.assisted, "results": results}
    if stop is None:
        return 200, {"status": "ok", **body}
    if stop.code == "game_finished":
        return _error(stop, game.last_seq)
    return stop.status, {"status": "error", "code": stop.code, "msg": stop.msg, **body,
                         "rejected": {"seq": event["seq"], "code": stop.code}}


# ---- what the browser may see ----------------------------------------------------------------------------

def _event_dict(row):
    return {"type": row.type, "cell": row.cell, "digit": row.digit, "payload": row.payload}


def shown_wrong(game):
    """Cells whose current digit the highlight has already shown as wrong.

    Not a check of the board against the solution: turning the highlight on in the middle of a game and
    reloading the page tells nothing about digits placed before. Undo/redo do not bring a mark back.
    """
    givens = game.puzzle.givens
    state, marks = new_state(givens), {}
    for row in game.events.all():
        apply_event(givens, state, _event_dict(row))
        if row.type == "place" and row.payload.get("checked") and row.payload.get("wrong"):
            marks[row.cell] = str(row.digit)
        marks = {cell: digit for cell, digit in marks.items() if state["v"][cell] == digit}
    return sorted(marks)


def public_game(game, flags):
    """The game as the browser loads it. No solution, no right/wrong marks beyond what a hint already showed."""
    data = {"status": "ok", "game_status": game.status, "level": game.puzzle.level,
            "level_name": solver.LEVEL_NAMES[game.puzzle.level], "givens": game.puzzle.givens, "state": game.state,
            "last_seq": game.last_seq, "active_ms": game.active_ms, "hints": flags, "assisted": game.assisted}
    if flags["highlight_errors"]:
        data["wrong_cells"] = shown_wrong(game)
    return data


def hints_used(game):
    """{kind: times} — the one source for history, statistics, the weekly report and MCP."""
    used = Counter()
    for row in game.events.filter(type__in=("hint", "place")):
        if row.type == "hint":
            used[row.payload.get("kind")] += 1
        elif row.payload.get("checked"):
            used["highlight_errors"] += 1
    return dict(used)


# ---- after the game: analysis, replay, export -------------------------------------------------------------

def zone():
    return ZoneInfo(settings.SUDOKU_TZ)


def _events(game):
    return [{"seq": row.seq, "t_ms": row.t_ms, **_event_dict(row)} for row in game.events.all()]


def ensure_analysis(game):
    """The analysis of a finished game, computed now if there is none of the current version. None while it is played."""
    if not game.finished:
        return None
    row = SudokuAnalysis.objects.filter(game=game).first()
    if row and row.version == analysis.VERSION:
        return row
    result = analysis.analyze(game.puzzle.givens, game.puzzle.solution, _events(game), settings.SUDOKU_ANALYSIS)
    return SudokuAnalysis.objects.update_or_create(game=game, defaults={
        "version": analysis.VERSION, "metrics": result["metrics"], "findings": result["findings"]})[0]


def analysis_or_none(game):
    """`ensure_analysis` for lists and totals: one game it cannot analyse is logged and skipped, the rest go on."""
    try:
        return ensure_analysis(game)
    except Exception:
        logger.exception("sudoku: analysis of game %s failed", game.pk)
        return None


def ensure_analyses(user=None, limit=50):
    """Analyse finished games that still wait for it (newest first). Called by the pages that show it and by the tick."""
    games = SudokuGame.objects.exclude(status__in=SudokuGame.UNFINISHED).exclude(analysis__version=analysis.VERSION)
    if user is not None:
        games = games.filter(user=user)
    for game in games.select_related("puzzle").order_by("-finished_at")[:limit]:
        analysis_or_none(game)


def frames(game):
    """The board after every event of a finished game: frame 0 is the start, frame k follows event k.

    `w` lists the cells whose digit differs from the solution — the game is over, so this may be shown.
    """
    givens, solution = game.puzzle.givens, game.puzzle.solution
    state = new_state(givens)
    out = [{"seq": 0, "t_ms": 0, "type": "start", "cell": None, "label": "начало партии", "v": state["v"],
            "n": list(state["n"]), "w": []}]
    for event in _events(game):
        try:
            apply_event(givens, state, event)
        except Invalid:
            pass                                               # every stored event was accepted once; a replay never stops
        out.append({"seq": event["seq"], "t_ms": event["t_ms"], "type": event["type"], "cell": event["cell"],
                    "label": _label(event), "v": state["v"], "n": list(state["n"]),
                    "w": [i for i, ch in enumerate(state["v"]) if ch != "0" and ch != solution[i]]})
    return out


EVENT_LABELS = {"undo": "отмена", "redo": "возврат", "pause": "пауза", "resume": "продолжение", "complete": "решено",
                "check_failed": "поле заполнено, есть ошибка", "abandon": "партия брошена"}


def _label(event):
    """What happened, in words, for the line under the replay board."""
    kind, digit = event["type"], event["digit"]
    where = cell_name(event["cell"]) if event["cell"] is not None else ""
    if kind == "hint":
        name = analysis.HINT_NAMES.get(event["payload"].get("kind"), "")
        return f"подсказка «{name}»" + (f": {where}" if where else "")
    if kind == "place" and event["payload"].get("autofill"):
        return f"{where} = {digit} (автозавершение)"
    return {"place": f"{where} = {digit}", "erase": f"стёрто в {where}", "note_add": f"заметка {digit} в {where}",
            "note_remove": f"убрана заметка {digit} в {where}"}.get(kind) or EVENT_LABELS.get(kind, kind)


def marks(findings, frame_times):
    """Findings with the frame each belongs to: the last frame that is not later than the finding."""
    return [{**finding, "frame": sum(1 for t in frame_times[1:] if t <= finding["t_ms"])} for finding in findings]


def export_game(game):
    """Everything about a finished game, the solution included."""
    row = ensure_analysis(game)
    return {"id": game.pk, "level": game.puzzle.level, "status": game.status, "assisted": game.assisted,
            "started_at": game.started_at.isoformat(), "finished_at": game.finished_at.isoformat(),
            "active_ms": game.active_ms, "givens": game.puzzle.givens, "solution": game.puzzle.solution,
            "events": _events(game),
            "analysis": {"version": row.version, "metrics": row.metrics, "findings": row.findings}}


def finished_between(user, first_day, last_day):
    """Finished games of the user whose local (SUDOKU_TZ) day of finishing is within the two dates, oldest first."""
    first_day, last_day = max(first_day, date(2000, 1, 1)), min(last_day, date(2100, 1, 1))   # year 1 or 9999 overflow in UTC
    start = datetime.combine(first_day, time.min, zone())
    end = datetime.combine(last_day, time.max, zone())
    return (SudokuGame.objects.filter(user=user, finished_at__range=(start, end))
            .exclude(status__in=SudokuGame.UNFINISHED).select_related("puzzle").order_by("finished_at"))
