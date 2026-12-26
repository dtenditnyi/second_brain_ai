"""Numbers over finished games: the statistics page, the weekly note for Obsidian, the summary for MCP.

Light imports only (the scheduler runs this every minute): no views, no URL resolving, no AI.
The note is written through `core.vault_writer.vault_apply` (lock → pull → write → commit → push) and nothing else.
A week is Monday–Sunday by the clock of SUDOKU_TZ; a game belongs to the week it was finished in.
"""
from collections import Counter
from datetime import datetime, time, timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone

from core.models import UserSettings
from core.notes_service import note_on_disk
from core.paths import get_user_paths
from core.tasks_md import validate_tags
from core.vault_writer import vault_apply

from . import services
from .engine.solver import LEVEL_NAMES, LEVELS, technique_name
from .models import SudokuAnalysis, SudokuGame, SudokuWeeklyReport

HEADING = "## 🤖 Разбор Claude"
MOC = "🔗 [[Игры (MOC)]]"
RETRY_AFTER = timedelta(minutes=15)
COUNTED = ("errors", "slips", "misses", "stalls", "note_errors", "unexplained")
QUALITY = (*COUNTED, "no_error_games")       # kept per group: games without hints / games with hints
_failed = {}                         # user id → when the vault last refused: no retry every minute


def _now():
    return timezone.now()


def clock(seconds):
    """Seconds → «12:05» / «1:02:05»; «—» when there is nothing to show."""
    if seconds is None:
        return "—"
    hours, minutes, seconds = int(seconds) // 3600, int(seconds) % 3600 // 60, int(seconds) % 60
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


# ---- weeks ------------------------------------------------------------------------------------------------

def week_start(moment):
    """The Monday (a date) of the local week of an aware datetime."""
    day = moment.astimezone(services.zone()).date()
    return day - timedelta(days=day.weekday())


def week_label(monday):
    year, week, _ = monday.isocalendar()                       # the ISO year: 01.01.2027 is still 2026-W53
    return f"{year}-W{week:02d}"


def note_path(monday):
    return f"{settings.SUDOKU_REPORT_FOLDER.strip('/')}/Судоку — неделя {week_label(monday)}.md"


def finished_games(user):
    return (SudokuGame.objects.filter(user=user).exclude(status__in=SudokuGame.UNFINISHED)
            .select_related("puzzle").order_by("finished_at"))


def week_games(user, monday):
    return services.finished_between(user, monday, monday + timedelta(days=6))


# ---- numbers ----------------------------------------------------------------------------------------------

def _times(seconds):
    return {"avg_s": round(sum(seconds) / len(seconds)) if seconds else None, "best_s": min(seconds, default=None)}


def summarize(games, compute=True):
    """Numbers of a set of finished games. Games without hints and games with hints are counted apart:
    the mistakes, misses, stalls and techniques at the top level are of the games WITHOUT hints; the games
    with hints have their own counts in `assisted`.

    `compute=False` (MCP: read only) takes the analyses that exist; games still waiting for one are counted
    in `not_analysed` and add nothing to the mistakes, misses and techniques.
    """
    out = {"games": 0, "completed": 0, "abandoned": 0}
    if not compute:
        out["not_analysed"] = 0
    groups = {name: {"games": 0, "completed": 0, "times": [], "levels": {}, **dict.fromkeys(QUALITY, 0)}
              for name in ("clean", "assisted")}
    hints, techniques, stuck, misses, rows = Counter(), Counter(), Counter(), [], []
    for game in games:
        row = services.analysis_or_none(game) if compute else SudokuAnalysis.objects.filter(
            game=game, version=services.analysis.VERSION).first()
        if row is None:
            out["not_analysed"] = out.get("not_analysed", 0) + 1     # waiting (MCP) or the analysis failed on this game
        metrics = row.metrics if row else {**dict.fromkeys(COUNTED, 0), "hints": {}, "techniques": {}, "stuck_techniques": {}}
        findings = row.findings if row else []
        done, level, seconds = game.status == "completed", game.puzzle.level, game.active_ms // 1000
        out["games"] += 1
        out["completed" if done else "abandoned"] += 1
        group = groups["assisted" if game.assisted else "clean"]
        per_level = group["levels"].setdefault(level, {"games": 0, "completed": 0, "times": []})
        for bucket in (group, per_level):
            bucket["games"] += 1
            bucket["completed"] += done
            if done:
                bucket["times"].append(seconds)
        for key in COUNTED:
            group[key] += metrics[key]
        group["no_error_games"] += bool(done and row and not metrics["errors"])
        hints.update(metrics["hints"])
        if not game.assisted:
            techniques.update(metrics["techniques"])
            stuck.update(metrics["stuck_techniques"])
            misses += [{"game": game.pk, **{key: f.get(key) for key in ("cell", "digit", "technique", "waited_s", "position")}}
                       for f in findings if f["type"] == "miss"]
        stall = max((f["waited_s"] for f in findings if f["type"] == "stall"), default=0)
        rows.append({"game": game.pk, "level": level, "seconds": seconds, "errors": metrics["errors"], "stall": stall,
                     "clean_win": done and not game.assisted})
    for name, group in groups.items():
        out[name] = {"games": group["games"], "completed": group["completed"], **_times(group["times"]),
                     **{key: group[key] for key in QUALITY},
                     "by_level": {level: {"games": g["games"], "completed": g["completed"], **_times(g["times"])}
                                  for level in LEVELS if (g := group["levels"].get(level))}}
    out.update({key: groups["clean"][key] for key in QUALITY})
    out.update(hints=dict(hints), techniques=dict(techniques.most_common()), stuck_techniques=dict(stuck.most_common()),
               top_misses=sorted(misses, key=lambda m: -m["waited_s"])[:5], interesting=_interesting(rows))
    return out


def _interesting(rows):
    """Up to three games worth opening: the fastest clean one, the one with most mistakes, the longest stall."""
    picks = [(min((r for r in rows if r["clean_win"]), key=lambda r: r["seconds"], default=None), "самая быстрая без подсказок"),
             (max((r for r in rows if r["errors"]), key=lambda r: r["errors"], default=None), "больше всего ошибок"),
             (max((r for r in rows if r["stall"]), key=lambda r: r["stall"], default=None), "самый долгий затуп")]
    out = []
    for row, why in picks:
        if row and row["game"] not in [item["game"] for item in out]:
            out.append({"game": row["game"], "level": row["level"], "seconds": row["seconds"], "why": why})
    return out


def week_metrics(user, monday, compute=True):
    return {"week": week_label(monday), "from": monday.isoformat(), "to": (monday + timedelta(days=6)).isoformat(),
            **summarize(week_games(user, monday), compute)}


def stats(user, weeks=4, compute=True):
    """All-time numbers, the last `weeks` weeks (newest first) and the times of solved clean games per level."""
    games = list(finished_games(user))
    chart = {level: [g.active_ms // 1000 for g in games
                     if g.puzzle.level == level and g.status == "completed" and not g.assisted][-20:] for level in LEVELS}
    this = week_start(_now())
    return {"all": summarize(games, compute), "chart": {level: times for level, times in chart.items() if times},
            "weeks": [week_metrics(user, this - timedelta(days=7 * n), compute) for n in range(weeks)]}


# ---- the note ---------------------------------------------------------------------------------------------

def replay_link(game_id, text):
    """A link to the replay page; without the site address — the path as plain text (no URL resolving here)."""
    path = f"/sudoku/game/{game_id}/replay/"
    return f"[{text}]({settings.SUDOKU_SITE_URL}{path})" if settings.SUDOKU_SITE_URL else f"{text} ({path})"


def _counted(counter, limit=8):
    return ", ".join(f"{technique_name(name)} ×{count}" for name, count in list(counter.items())[:limit]) or "—"


def render_report(monday, m, previous, average4):
    """The note without its last section (Claude's text is kept by `write_weekly_report`)."""
    sunday = monday + timedelta(days=6)
    enough = m["games"] >= 3
    clean, assisted = m["clean"], m["assisted"]
    lines = ["---", "tags: [games]", "type: report", "status: active", f"date: {sunday.isoformat()}", "aliases: []", "---",
             f"# 🔢 Судоку — неделя {m['week']} ({monday:%d.%m}–{sunday:%d.%m})", ""]
    if not enough:
        lines += [f"> [!info] Мало данных: за неделю законченных партий — {m['games']}. Выводов о прогрессе нет.", ""]
    lines += ["## 1. Партии", f"- Всего: {m['games']} (решено {m['completed']}, брошено {m['abandoned']})",
              f"- Без подсказок: {clean['games']} · С подсказками: {assisted['games']}", "",
              "| Уровень | Без подсказок | С подсказками |", "|---|---|---|"]
    lines += [f"| {LEVEL_NAMES[level]} | {clean['by_level'].get(level, {}).get('games', 0)} | "
              f"{assisted['by_level'].get(level, {}).get('games', 0)} |"
              for level in LEVELS if level in clean["by_level"] or level in assisted["by_level"]]
    lines += ["", "## 2. Время", "Только решённые партии.",
              f"- Без подсказок — Среднее: {clock(clean['avg_s'])} · Лучшее: {clock(clean['best_s'])}",
              f"- С подсказками — Среднее: {clock(assisted['avg_s'])} · Лучшее: {clock(assisted['best_s'])}"]
    lines += [f"- {LEVEL_NAMES[level]} (без подсказок): среднее {clock(row['avg_s'])}, лучшее {clock(row['best_s'])}"
              for level, row in clean["by_level"].items() if row["completed"]]
    if enough:
        before = previous["clean"]["avg_s"]
        lines.append(f"- Сравнение с прошлой неделей (среднее без подсказок): {clock(before)} → {clock(clean['avg_s'])}"
                     if before and clean["avg_s"] else "- Сравнение с прошлой неделей: сравнивать не с чем.")
        lines.append(f"- Среднее за 4 недели до этой: {clock(average4)}" if average4
                     else "- Среднее за 4 недели до этой: данных нет.")
    lines += ["", "## 3. Ошибки и пропуски", "По партиям без подсказок.",
              f"- Ошибок: {m['errors']} · промахов пальцем: {m['slips']} · ошибок в заметках: {m['note_errors']}",
              f"- Пропусков: {m['misses']} · затупов: {m['stalls']} · ходов без обоснования: {m['unexplained']}",
              f"- Партий без ошибок: {m['no_error_games']} из {clean['completed']} решённых"]
    if assisted["games"]:
        lines.append(f"- С подсказками (отдельно): ошибок {assisted['errors']} · пропусков {assisted['misses']} · "
                     f"затупов {assisted['stalls']} · партий без ошибок {assisted['no_error_games']} из {assisted['completed']} решённых")
    if m["hints"]:
        names = {**services.analysis.HINT_NAMES, "highlight_errors": "Подсветка ошибок"}
        lines.append("- Подсказки: " + ", ".join(f"{names.get(kind, kind)} ×{count}" for kind, count in m["hints"].items()))
    lines += ["", "## 4. Техники", "По партиям без подсказок. Техники названы предположительно: это самое простое объяснение хода.",
              f"- Применял: {_counted(m['techniques'])}", f"- Застревал на: {_counted(m['stuck_techniques'])}",
              "", "## 5. Главные пропуски"]
    lines += [f"- {miss['cell']} = {miss['digit']} — {technique_name(miss['technique'])} (предположительно), "
              f"был доступен {miss['waited_s']:g} с · `{miss['position']}` · {replay_link(miss['game'], 'партия ' + str(miss['game']))}"
              for miss in m["top_misses"]] or ["Пропусков не найдено."]
    lines += ["", "## 6. Интересные партии"]
    lines += [f"- {replay_link(item['game'], 'Партия ' + str(item['game']))} — {LEVEL_NAMES[item['level']]}, "
              f"{clock(item['seconds'])}: {item['why']}" for item in m["interesting"]] or ["—"]
    return "\n".join(lines) + "\n\n"


def has_vault(user):
    return UserSettings.objects.filter(user=user).exclude(github_repo_url="").exists()


def write_weekly_report(user, monday, metrics=None):
    """Create or refresh the note of that week. → its path; None when there is no vault or no finished game."""
    metrics = metrics or week_metrics(user, monday)
    if not metrics["games"] or not has_vault(user):
        return None
    validate_tags(["games"])
    before = [week_metrics(user, monday - timedelta(days=7 * n))["clean"]["avg_s"] for n in range(1, 5)]
    known = [seconds for seconds in before if seconds]
    body = render_report(monday, metrics, {"clean": {"avg_s": before[0]}}, round(sum(known) / len(known)) if known else None)
    rel = note_path(monday)

    def operation(root):
        # Read inside the operation: after a push conflict it runs again on the freshly pulled file.
        real, path = note_on_disk(root, rel)      # the folder as spelled in the vault: no «Games» next to «games»
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        tail = old.split(HEADING, 1)[1] if HEADING in old else ""
        tail = "\n".join(line for line in tail.splitlines() if line.strip() != MOC).strip()
        text = f"{body}{HEADING}\n\n{tail + chr(10) * 2 if tail else ''}{MOC}\n"     # the link is always the last line
        if text == old:
            return [], rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return [real], rel

    vault_apply(user, operation, f"sudoku: weekly report {week_label(monday)}")
    SudokuWeeklyReport.objects.update_or_create(user=user, week_start=monday, defaults={"metrics": metrics, "note_path": rel})
    return rel


# ---- the scheduler's part ---------------------------------------------------------------------------------

def due_weeks(now):
    """Weeks whose note may exist by now: the previous one, and this one from Sunday 20:00 local time."""
    this = week_start(now)
    evening = datetime.combine(this + timedelta(days=6), time(20), services.zone())
    return [this - timedelta(days=7)] + ([this] if now >= evening else [])


def _link_is_last(user, monday):
    """False when text stands after the link in the local clone: Claude added its review with append_to_note."""
    path = note_on_disk(get_user_paths(user)["notes_dir"], note_path(monday))[1]      # a read of the clone: no lock, no pull
    return not path.exists() or path.read_text(encoding="utf-8").rstrip().endswith(MOC)


def run_reports(complain=print):
    """Write the notes that are due and differ from what was written before. → how many were written."""
    now, written = _now(), 0
    ids = UserSettings.objects.exclude(github_repo_url="").values_list("user_id", flat=True)
    for user in User.objects.filter(id__in=ids).order_by("id"):
        if user.pk in _failed and now - _failed[user.pk] < RETRY_AFTER:
            continue
        try:
            for monday in due_weeks(now):
                metrics = week_metrics(user, monday)
                row = SudokuWeeklyReport.objects.filter(user=user, week_start=monday).first()
                # the vault is touched only for news: new numbers, or a review to move above the link
                if metrics["games"] and not (row and row.metrics == metrics and _link_is_last(user, monday)):
                    write_weekly_report(user, monday, metrics)
                    written += 1
        except Exception as error:                             # one user's vault never stops the others
            _failed[user.pk] = now
            complain(f"sudoku report for {user.username} failed: {type(error).__name__}: {error}")
    return written
