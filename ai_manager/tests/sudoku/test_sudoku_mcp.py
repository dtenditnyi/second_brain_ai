"""Sudoku for Claude: three read-only MCP tools, checked over real HTTP with the official SDK client."""
import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.utils import timezone

from core import mcp_server
from core.models import ApiToken, McpCallLog
from sudoku import mcp_tools, services
from sudoku.models import SudokuAnalysis, SudokuEvent, SudokuGame, SudokuPuzzle, SudokuWeeklyReport
from tests.sudoku.conftest import EMPTY, REF_GIVENS, REF_SOLUTION, finished_game, make_puzzle, remote_files, wrong_digit
from tests.test_mcp_connector import Ctx, _session, ctx, owner, raw, real_git, remote, server_url, tool_error  # noqa: F401
from tests.vault_helpers import remote_log

NAMES = ["sudoku_game", "sudoku_games", "sudoku_stats"]
A = EMPTY[0]


def ago(days):
    return timezone.now() - timedelta(days=days)


def call(name, ctx, **arguments):
    return mcp_tools.TOOLS[name](ctx=ctx, **arguments)


@pytest.fixture
def played(owner):
    """Two analysed games (one with a mistake and a long silence, one with a hint) and an unfinished one."""
    first = finished_game(owner, ago(2), "expert", seconds=900, wrong=1, slow=200)
    second = finished_game(owner, ago(1), "easy", seconds=300, assisted=True)
    services.ensure_analyses(owner)
    make_puzzle()
    current = services.start_game(owner, "expert")
    return first, second, current


def sudoku_rows():
    return [model.objects.count() for model in (SudokuGame, SudokuEvent, SudokuAnalysis, SudokuPuzzle, SudokuWeeklyReport)]


# ---- Э5: the real server and the real client ----------------------------------------------------------------

def test_tools_over_real_http_client(server_url, raw, played):
    first, second, current = played

    async def scenario(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        return (tools, await client.call_tool("sudoku_games", {}),
                await client.call_tool("sudoku_game", {"game_id": first.pk, "include_events": True}),
                await client.call_tool("sudoku_game", {"game_id": current.pk, "include_events": True}),
                await client.call_tool("sudoku_stats", {"weeks": 2}),
                await client.call_tool("sudoku_game", {"game_id": 10 ** 6}))

    with ThreadPoolExecutor(1) as pool:                       # own thread: after a browser test the main one has a running loop
        tools, listed, one, unfinished, stats, missing = pool.submit(asyncio.run, _session(server_url, raw, scenario)).result()
    assert set(NAMES) <= set(tools) and len(tools) == 16
    for name in NAMES:
        assert tools[name].annotations.read_only_hint is True and tools[name].description
    assert not listed.is_error and not one.is_error and not unfinished.is_error and not stats.is_error

    rows = listed.structured_content["games"]
    assert [row["id"] for row in rows] == [current.pk, second.pk, first.pk]          # the open game, then newest first
    assert rows[2]["errors"] == 1 and rows[2]["stalls"] >= 1 and rows[2]["time_s"] == 900 and rows[2]["status"] == "completed"
    assert rows[1]["hints"] == {"check_board": 1} and rows[1]["assisted"] is True and rows[1]["level_name"] == "Лёгкий"

    game = one.structured_content
    assert len(game["givens"]) == 81 and len(game["solution"]) == 81 and game["final_board"] == game["solution"]
    assert game["analysis"]["metrics"]["errors"] == 1 and len(game["events"]) == SudokuEvent.objects.filter(game=first).count()
    assert game["events"][0][2] == "place" and len(game["events"][0]) == 5

    assert unfinished.structured_content["status"] == "active" and "solution" not in unfinished.structured_content
    assert stats.structured_content["all_time"]["games"] == 2 and len(stats.structured_content["weeks"]) == 2
    assert missing.is_error and "не найдена" in missing.content[0].text
    assert set(NAMES) <= set(McpCallLog.objects.filter(ok=True).values_list("tool", flat=True))


def test_tools_are_read_only(ctx, owner, played, remote):
    first, _second, current = played
    SudokuAnalysis.objects.filter(game=first).delete()            # even a missing analysis is not computed here
    before, commits, files = sudoku_rows(), remote_log(remote), remote_files(remote)
    states = list(SudokuGame.objects.order_by("pk").values_list("state", "last_seq", "status", "active_ms"))
    call("sudoku_games", ctx)
    one = call("sudoku_game", ctx, game_id=first.pk, include_events=True)
    call("sudoku_game", ctx, game_id=current.pk)
    stats = call("sudoku_stats", ctx, weeks=8)
    assert sudoku_rows() == before and remote_log(remote) == commits and remote_files(remote) == files
    assert list(SudokuGame.objects.order_by("pk").values_list("state", "last_seq", "status", "active_ms")) == states
    assert one["analysis"] is None and "разбор ещё не посчитан" in one["note"] and one["solution"]
    assert stats["all_time"]["not_analysed"] == 1 and stats["all_time"]["games"] == 2
    listed = {row["id"]: row for row in call("sudoku_games", ctx)["games"]}
    assert listed[first.pk]["errors"] is None and listed[first.pk]["analysis"] is None
    for name in NAMES:
        assert mcp_server.mcp._tool_manager.get_tool(name).annotations.read_only_hint is True


def test_finding_format(ctx, played):
    first = played[0]
    findings = call("sudoku_game", ctx, game_id=first.pk)["analysis"]["findings"]
    kinds = {f["type"] for f in findings}
    assert {"error", "stall", "miss"} <= kinds
    miss = next(f for f in findings if f["type"] == "miss")
    assert re.fullmatch(r"с[1-9]к[1-9]", miss["cell"]) and 1 <= miss["digit"] <= 9
    assert re.fullmatch(r"\d{81}", miss["position"]) and miss["waited_s"] > 60
    assert miss["technique"] and miss["technique_name"] and "предположительно" in miss["text"]
    assert re.search(r"[а-яё]{4,}", miss["text"])                 # the explanation is in Russian


# ---- an unfinished game tells nothing -------------------------------------------------------------------------

def outputs(ctx, game):
    return json.dumps([call("sudoku_games", ctx), call("sudoku_game", ctx, game_id=game.pk, include_events=True),
                       call("sudoku_stats", ctx)], ensure_ascii=False, sort_keys=True)


def test_unfinished_game_never_exposes_solution(ctx, owner):
    make_puzzle()
    game = services.start_game(owner, "expert")
    seen = []
    for digits in ([int(REF_SOLUTION[i]) for i in EMPTY[:30]], [wrong_digit(i) for i in EMPTY[:30]]):
        SudokuEvent.objects.filter(game=game).delete()
        SudokuGame.objects.filter(pk=game.pk).update(state=game.state, last_seq=0, active_ms=0, assisted=False)
        events = [{"seq": n + 1, "t_ms": 1000 * (n + 1), "type": "place", "cell": i, "digit": d, "payload": {}}
                  for n, (i, d) in enumerate(zip(EMPTY, digits))]
        events.append({"seq": 31, "t_ms": 40_000, "type": "pause", "cell": None, "digit": None, "payload": {}})
        assert services.ingest(owner, game.pk, events)[0] == 200
        seen.append(outputs(ctx, game))
    assert seen[0] == seen[1]                                    # right or wrong moves: Claude sees the same
    body = seen[0]
    assert REF_SOLUTION not in body and "solution" not in body and "events" not in body and "final_board" not in body
    assert re.findall(r"\d{81}", body) == [REF_GIVENS]           # the only grid is the puzzle itself
    one = call("sudoku_game", ctx, game_id=game.pk, include_events=True)
    assert set(one) == {"id", "level", "level_name", "status", "started_at", "givens", "note"}
    row = call("sudoku_games", ctx)["games"][0]
    assert set(row) == {"id", "level", "level_name", "status", "started_at", "note"} and row["status"] == "paused"
    stats = call("sudoku_stats", ctx)
    assert stats["all_time"]["games"] == 0 and all(week["games"] == 0 for week in stats["weeks"])


# ---- the token ------------------------------------------------------------------------------------------------

def test_requires_claude_scope_and_is_journaled(owner, raw, played):
    other = ApiToken.create_for(owner, name="bot", scopes=["read", "write"])[1]
    for name, arguments in (("sudoku_games", {}), ("sudoku_game", {"game_id": played[0].pk}), ("sudoku_stats", {})):
        assert "Unauthorized" in tool_error(mcp_tools.TOOLS[name], ctx=Ctx(other), **arguments)
        assert "Unauthorized" in tool_error(mcp_tools.TOOLS[name], ctx=Ctx(""), **arguments)
    assert not McpCallLog.objects.exists()
    call("sudoku_games", Ctx(raw), date_from="2020-01-01")
    call("sudoku_game", Ctx(raw), game_id=played[0].pk)
    call("sudoku_stats", Ctx(raw))
    assert "date_from" in tool_error(mcp_tools.TOOLS["sudoku_games"], ctx=Ctx(raw), date_from="вчера")
    log = list(McpCallLog.objects.order_by("id").values_list("tool", "ok"))
    assert log == [("sudoku_games", True), ("sudoku_game", True), ("sudoku_stats", True), ("sudoku_games", False)]
    assert McpCallLog.objects.filter(tool="sudoku_game").get().note == f"game {played[0].pk}"


def test_rate_limit_applies(owner, raw, settings):
    settings.MCP_RATE_LIMIT_PER_MINUTE = 2
    call("sudoku_stats", Ctx(raw))
    call("sudoku_stats", Ctx(raw))
    assert "Rate limit" in tool_error(mcp_tools.TOOLS["sudoku_stats"], ctx=Ctx(raw))


def test_other_users_games_invisible(ctx, owner, played, django_user_model):
    stranger = django_user_model.objects.create_user(username="stranger", password="x-Long-Pass-123")
    theirs = finished_game(stranger, ago(1), "master", seconds=77)
    services.ensure_analyses(stranger)
    assert "не найдена" in tool_error(mcp_tools.TOOLS["sudoku_game"], ctx=ctx, game_id=theirs.pk)
    assert theirs.pk not in [row["id"] for row in call("sudoku_games", ctx, limit=100)["games"]]
    stats = call("sudoku_stats", ctx)
    assert stats["all_time"]["games"] == 2 and "master" not in stats["all_time"]["clean"]["by_level"]
    assert "master" not in stats["solve_times_s_by_level"]


def test_games_filter_and_limit(ctx, owner):
    days = [finished_game(owner, ago(n), seconds=100 + n) for n in (5, 3, 1)]
    zone = services.zone()
    day = timezone.localdate(days[1].finished_at, zone).isoformat()
    assert [row["id"] for row in call("sudoku_games", ctx, date_from=day, date_to=day)["games"]] == [days[1].pk]
    assert [row["id"] for row in call("sudoku_games", ctx, date_from=day)["games"]] == [days[2].pk, days[1].pk]
    assert [row["id"] for row in call("sudoku_games", ctx, limit=1)["games"]] == [days[2].pk]
    assert call("sudoku_games", ctx, limit=10 ** 9)["count"] == 3
