"""Connector v2 must not change the 10 original MCP tools for callers that use the OLD arguments
(Claude's scheduled tasks). The expected results in ``tests/data/mcp_compat_main.json`` were recorded
by running this very scenario on ``main`` (b90286d, before v2): ``SB_RECORD_COMPAT=1 pytest tests/test_mcp_compat.py``.

Three differences are demanded by the v2 task itself and therefore kept out of this scenario (they have
their own tests in ``test_mcp_v2.py``): ``append_to_note`` writes before a trailing «🔗 …» line;
``create_note`` does not repeat an H1 / «🔗» line that ``content`` already has; ``create_note`` with a
``content`` that starts with frontmatter saves it as is (main wrapped it into a second header).
"""
import datetime
import json
import os
import re
from pathlib import Path

from django.utils import timezone

from core import mcp_server
from tests import vault_helpers as vh
from tests.test_mcp_connector import NOTE, ctx, owner, raw, real_git, remote, tool_error  # noqa: F401

SNAPSHOT = Path(__file__).parent / "data" / "mcp_compat_main.json"
WEEK = "06 - Daily/2026 by weeks/Year 2 Semester 1/Fifth week of 2nd year.md"      # has no trailing «🔗» line
FIXTURE_IDS = {"t7k2m9", "a1b2c3", "zz9yy8"}


def _normalise(value):
    """Dates of today, generated task ids and content hashes differ per run: replace them by placeholders."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    # notes are dated in the site's time zone, task lines by the machine's clock: around midnight they differ
    for today in {timezone.localdate().isoformat(), datetime.date.today().isoformat()}:
        text = text.replace(today, "<today>")
    text = re.sub(r"\b[0-9a-f]{64}\b", "<sha>", text)
    text = re.sub(r'"db-\d+"', '"db-<pk>"', text)          # tasks without 🆔 yet: the id is a database key
    ids = []
    for found in re.findall(r"🆔 (\w+)", text):
        if found not in FIXTURE_IDS and found not in ids:
            ids.append(found)
    for n, generated in enumerate(ids, 1):
        text = re.sub(rf"\b{re.escape(generated)}\b", f"<id{n}>", text)
    return json.loads(text)


def _scenario(ctx, remote, tmp_path):
    out = {}
    out["list_root"] = mcp_server.list_notes(ctx=ctx)
    out["list_folder"] = mcp_server.list_notes(ctx=ctx, folder="01 - Projects")
    recent = mcp_server.list_notes(ctx=ctx, recent=True, limit=50)
    out["list_recent"] = {"folder": recent["folder"], "paths": sorted(r["path"] for r in recent["recent"]),
                          "keys": sorted(recent["recent"][0])}
    found = mcp_server.search_notes("Аудит", ctx=ctx)
    out["search"] = {**found, "text_matches": [{k: v for k, v in m.items() if k != "modified"}
                                               for m in found["text_matches"]]}
    out["search_limit"] = len(mcp_server.search_notes("а", ctx=ctx, limit=2)["text_matches"])
    out["read"] = mcp_server.read_note(NOTE, ctx=ctx)
    out["create"] = mcp_server.create_note("Идея с телефона", ctx=ctx, folder="05 - Fleeting", content="Текст", tags=["ai"])
    out["create_minimal"] = mcp_server.create_note("Пустая", ctx=ctx)
    out["create_existing"] = tool_error(mcp_server.create_note, "Second Brain", ctx=ctx, folder="01 - Projects/🚀 Активные")
    out["create_bad_tag"] = tool_error(mcp_server.create_note, "X", ctx=ctx, tags=["nope"])
    out["append"] = mcp_server.append_to_note(WEEK, "- строка из Claude", ctx=ctx)
    out["append_missing"] = tool_error(mcp_server.append_to_note, "нет/такой.md", "x", ctx=ctx)
    week = mcp_server.read_note(WEEK, ctx=ctx)
    out["update"] = mcp_server.update_note(WEEK, week["content"] + "итог недели\n", week["sha"], ctx=ctx)
    out["update_conflict"] = tool_error(mcp_server.update_note, WEEK, "перезапись", week["sha"], ctx=ctx)
    out["update_bad_sha"] = tool_error(mcp_server.update_note, WEEK, "x", "nope", ctx=ctx)
    out["archive"] = mcp_server.archive_note("00 - Maps of content/Университет.md", ctx=ctx)
    out["archive_with_sha"] = tool_error(mcp_server.archive_note, NOTE, ctx=ctx, base_sha="0" * 64)
    out["tasks_open"] = mcp_server.tasks_list(ctx=ctx)
    out["tasks_done"] = mcp_server.tasks_list(ctx=ctx, status="done")
    out["tasks_all_limit"] = len(mcp_server.tasks_list(ctx=ctx, status="all", limit=2)["tasks"])
    added = mcp_server.task_add("Позвонить в деканат", ctx=ctx, due="2026-12-01", priority="high", tags=["university"])
    out["task_add"] = added
    out["task_add_minimal"] = mcp_server.task_add("Без срока", ctx=ctx)
    out["task_add_bad_date"] = tool_error(mcp_server.task_add, "x", ctx=ctx, due="завтра")
    out["task_complete"] = mcp_server.task_complete(added["task"]["id"], ctx=ctx)
    out["task_complete_missing"] = tool_error(mcp_server.task_complete, "nope00", ctx=ctx)
    names = vh.git(remote, "ls-tree", "-r", "--name-only", "main").stdout.splitlines()
    out["files"] = {name: vh.remote_file(remote, name, tmp_path) for name in sorted(names)}
    out["commits"] = [subject for _author, subject in vh.remote_log(remote)]
    return _normalise(out)


def test_original_tools_with_old_arguments_behave_as_on_main(owner, ctx, remote, tmp_path):
    got = _scenario(ctx, remote, tmp_path)
    if os.environ.get("SB_RECORD_COMPAT"):
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    for key in expected:
        assert got[key] == expected[key], key
    assert set(got) == set(expected)
