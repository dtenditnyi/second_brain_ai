"""MCP connector for claude.ai (core/mcp_server.py, docs/CLAUDE_CONNECTOR.md).

Unit tests call the tool functions with a fake request context; the integration test starts the real
ASGI app under uvicorn and talks to it with the official SDK client (``mcp.Client``) over HTTP.
Vaults are local bare git repositories (tests/vault_helpers.py), never GitHub.
"""
import asyncio
import socket
import threading
import time

import pytest

from core import mcp_server, notes_service
from core.models import ApiToken, McpCallLog
from tests import vault_helpers as vh


class Ctx:
    def __init__(self, raw):
        self.headers = {"authorization": f"Bearer {raw}"} if raw else {}


@pytest.fixture
def real_git(monkeypatch):
    import git
    from core import git_sync, vault_writer
    monkeypatch.setattr(git_sync, "Repo", git.Repo)
    monkeypatch.setattr(vault_writer, "Repo", git.Repo)


@pytest.fixture
def remote(tmp_path):
    return vh.make_remote(tmp_path)


@pytest.fixture
def owner(transactional_db, django_user_model, remote, real_git, isolated_vault):
    user = django_user_model.objects.create_user(username="owner", password="x-Long-Pass-123")
    user.settings.github_repo_url = str(remote)
    user.settings.save()
    return user


@pytest.fixture
def raw(owner):
    return ApiToken.create_for(owner, name="claude", scopes=["claude"])[1]


@pytest.fixture
def ctx(raw):
    return Ctx(raw)


def run_async(coroutine):
    """``asyncio.run`` in a thread of its own: in a full run Playwright's sync API (e2e tests) leaves an
    event loop running in the main thread, where ``asyncio.run`` refuses to start."""
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coroutine).result()


def tool_error(fn, *args, **kwargs):
    with pytest.raises(mcp_server.ToolError) as info:
        fn(*args, **kwargs)
    return str(info.value)


NOTE = "01 - Projects/🚀 Активные/Second Brain.md"


# --------------------------------------------------------------------------- auth & rights

def test_token_needs_claude_scope(owner):
    other = ApiToken.create_for(owner, name="bot", scopes=["read", "write"])[1]
    assert mcp_server.token_from_header(f"Bearer {other}") is None
    assert "Unauthorized" in tool_error(mcp_server.read_note, NOTE, ctx=Ctx(other))
    assert "Unauthorized" in tool_error(mcp_server.read_note, NOTE, ctx=Ctx(""))


def test_revoked_and_garbage_tokens_rejected(owner, raw):
    from django.utils import timezone
    assert mcp_server.token_from_header(f"Bearer {raw}") is not None
    assert mcp_server.token_from_header(f"Bearer {raw}x") is None
    assert mcp_server.token_from_header(raw) is None                        # no "Bearer "
    ApiToken.objects.update(revoked_at=timezone.now())
    assert mcp_server.token_from_header(f"Bearer {raw}") is None


def test_token_hash_compared_in_constant_time(owner, raw, monkeypatch):
    import hmac
    calls = []
    real = hmac.compare_digest
    monkeypatch.setattr(hmac, "compare_digest", lambda a, b: calls.append(1) or real(a, b))
    assert ApiToken.authenticate(raw) is not None
    assert calls


def test_claude_token_cannot_use_rest_api(client, raw):
    r = client.get("/api/v1/notes", HTTP_AUTHORIZATION=f"Bearer {raw}")
    assert r.status_code == 403


def test_readonly_folders_block_writes(owner, ctx, settings, remote, tmp_path):
    settings.MCP_READONLY_FOLDERS = ["01 - Projects"]
    msg = tool_error(mcp_server.append_to_note, NOTE, "x", ctx=ctx)
    assert "read-only" in msg
    assert "read-only" in tool_error(mcp_server.task_add, "новая", ctx=ctx)   # the tasks note is inside
    assert "read-only" in tool_error(mcp_server.create_note, "N", ctx=ctx, folder="01 - projects/x")
    assert mcp_server.read_note(NOTE, ctx=ctx)["content"]                   # reading is still fine
    log = McpCallLog.objects.filter(tool="append_to_note").get()
    assert not log.ok and "read-only" in log.detail


def test_token_write_paths_respected(owner):
    raw = ApiToken.create_for(owner, name="c", scopes=["claude"], write_paths=["05 - Fleeting"])[1]
    assert "outside" in tool_error(mcp_server.append_to_note, NOTE, "x", ctx=Ctx(raw))


def test_rate_limit(owner, ctx, settings):
    settings.MCP_RATE_LIMIT_PER_MINUTE = 2
    mcp_server.list_notes(ctx=ctx)
    mcp_server.list_notes(ctx=ctx)
    assert "Rate limit" in tool_error(mcp_server.list_notes, ctx=ctx)
    assert McpCallLog.objects.filter(detail="rate_limited").count() == 1


def test_bad_paths_rejected(ctx):
    for bad in ["../etc/passwd.md", ".git/config.md", "/abs.md", ".obsidian/app.json"]:
        assert tool_error(mcp_server.read_note, bad, ctx=ctx)


# --------------------------------------------------------------------------- read tools

def test_read_list_search(owner, ctx):
    note = mcp_server.read_note(NOTE, ctx=ctx)
    assert "Second Brain" in note["content"] and len(note["sha"]) == 64
    root = mcp_server.list_notes(ctx=ctx)
    assert "01 - Projects" in root["folders"] and ".obsidian" not in root["folders"]
    recent = mcp_server.list_notes(ctx=ctx, recent=True, limit=3)
    assert len(recent["recent"]) == 3
    found = mcp_server.search_notes("Аудит", ctx=ctx)
    assert found["text_matches"][0]["path"] == NOTE
    assert "<mark>" not in found["text_matches"][0]["snippet"]
    log = McpCallLog.objects.filter(tool="read_note").get()
    assert log.ok and log.note == NOTE and log.user == owner


def test_search_uses_semantic_index(owner, ctx, monkeypatch):
    from core import rag_engine
    monkeypatch.setattr(rag_engine, "semantic_search", lambda user, q, top_k: [{"path": "x.md", "title": "x", "snippet": "s"}])
    assert mcp_server.search_notes("смысл", ctx=ctx)["semantic_matches"][0]["path"] == "x.md"

    def broken(*a, **k):
        raise RuntimeError("no model")
    monkeypatch.setattr(rag_engine, "semantic_search", broken)
    assert mcp_server.search_notes("Аудит", ctx=ctx)["semantic_matches"] == []   # text results still come


# --------------------------------------------------------------------------- write tools

def test_create_append_update_with_conflict_check(owner, ctx, remote, tmp_path):
    made = mcp_server.create_note("Идея с телефона", ctx=ctx, folder="05 - Fleeting", content="Текст", tags=["ai"])
    rel = made["path"]
    assert vh.remote_file(remote, rel, tmp_path).count("Текст") == 1
    mcp_server.append_to_note(rel, "- ещё строка", ctx=ctx)
    note = mcp_server.read_note(rel, ctx=ctx)
    # connector v2 (А2): appended text goes before the closing «🔗 …» line, which stays last
    assert note["content"].endswith("Текст\n- ещё строка\n\n🔗 [[Главная (Home)]]\n")

    # meanwhile the owner edits the note in Obsidian (another clone pushes)
    phone = vh.clone(remote, tmp_path / "phone")
    vh.commit_and_push(phone, rel, note["content"] + "правка из Obsidian\n")
    msg = tool_error(mcp_server.update_note, rel, "перезапись", note["sha"], ctx=ctx)
    assert "Conflict" in msg
    assert "правка из Obsidian" in vh.remote_file(remote, rel, tmp_path)   # nothing overwritten

    fresh = mcp_server.read_note(rel, ctx=ctx)
    saved = mcp_server.update_note(rel, fresh["content"] + "слияние\n", fresh["sha"], ctx=ctx)
    assert saved["saved"] and "слияние" in vh.remote_file(remote, rel, tmp_path)
    assert "base_sha" in tool_error(mcp_server.update_note, rel, "x", "nope", ctx=ctx)
    subjects = [s for _a, s in vh.remote_log(remote)]
    assert any(s.startswith("claude: append to") for s in subjects)


def test_create_existing_note_fails(owner, ctx):
    assert "уже есть" in tool_error(mcp_server.create_note, "Second Brain", ctx=ctx, folder="01 - Projects/🚀 Активные")


def test_archive_moves_instead_of_delete(owner, ctx, remote, tmp_path):
    out = mcp_server.archive_note(NOTE, ctx=ctx)
    assert out["path"] == f"07 - Archives/{NOTE}"
    assert "Second Brain" in vh.remote_file(remote, out["path"], tmp_path)
    with pytest.raises(Exception):
        vh.remote_file(remote, NOTE, tmp_path)
    assert "already" in tool_error(mcp_server.archive_note, out["path"], ctx=ctx)
    assert not hasattr(mcp_server, "delete_note")


def test_tasks_through_the_tasks_note(owner, ctx, remote, tmp_path):
    listed = mcp_server.tasks_list(ctx=ctx)
    assert listed["tasks_note"] == vh.TASKS_NOTE
    assert any(t["id"] == "t7k2m9" for t in listed["tasks"])
    assert all(t["status"] == "open" for t in listed["tasks"])
    added = mcp_server.task_add("Позвонить в деканат", ctx=ctx, due="2026-12-01", priority="high", tags=["university"])
    assert "Позвонить в деканат" in vh.remote_file(remote, vh.TASKS_NOTE, tmp_path)
    done = mcp_server.task_complete(added["task"]["id"], ctx=ctx)
    assert done["task"]["status"] == "done"
    text = vh.remote_file(remote, vh.TASKS_NOTE, tmp_path)
    assert "- [x] Позвонить в деканат" in text and "Личный текст владельца — не трогать." in text
    assert "YYYY-MM-DD" in tool_error(mcp_server.task_add, "x", ctx=ctx, due="завтра")
    assert "nope00" in tool_error(mcp_server.task_complete, "nope00", ctx=ctx)


# --------------------------------------------------------------------------- journal page

def test_mcp_log_page_shows_own_calls_only(owner, ctx, client, django_user_model):
    mcp_server.read_note(NOTE, ctx=ctx)
    client.force_login(owner)
    html = client.get("/claude-log/").content.decode()
    assert "read_note" in html and NOTE in html
    stranger = django_user_model.objects.create_user(username="stranger", password="x-Long-Pass-123")
    client.force_login(stranger)
    assert NOTE not in client.get("/claude-log/").content.decode()
    client.logout()
    assert client.get("/claude-log/").status_code == 302


def test_log_retention(owner, ctx, settings):
    from django.utils import timezone
    token = ApiToken.objects.get()
    old = McpCallLog.objects.create(token=token, user=owner, tool="read_note")
    McpCallLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timezone.timedelta(days=200))
    mcp_server.list_notes(ctx=ctx)
    assert not McpCallLog.objects.filter(pk=old.pk).exists()


# --------------------------------------------------------------------------- real server + SDK client

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server_url(owner):
    import uvicorn
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(mcp_server.build_app(), host="127.0.0.1", port=port, log_level="warning",
                                           lifespan="on"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(timeout=10)


async def _session(url, raw, action):
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client
    headers = {"Authorization": f"Bearer {raw}"} if raw else {}
    async with httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30.0, read=120.0)) as http:
        async with Client(streamable_http_client(url, http_client=http)) as client:
            return await action(client)


def test_real_sdk_client_over_http(server_url, raw, remote, tmp_path):
    async def scenario(client):
        names = sorted(t.name for t in (await client.list_tools()).tools)
        read = await client.call_tool("read_note", {"path": NOTE})
        bad = await client.call_tool("read_note", {"path": "../x.md"})
        made = await client.call_tool("create_note", {"title": "Из Claude", "folder": "05 - Fleeting",
                                                      "content": "привет"})
        tasks = await client.call_tool("tasks_list", {})
        return names, read, bad, made, tasks

    names, read, bad, made, tasks = run_async(_session(server_url, raw, scenario))
    assert names == sorted(["search_notes", "read_note", "list_notes", "create_note", "append_to_note", "update_note",
                            "archive_note", "tasks_list", "task_add", "task_complete",
                            "edit_note", "move_note", "task_update",             # connector v2
                            "sudoku_games", "sudoku_game", "sudoku_stats"])      # sudoku section
    assert not read.is_error and "Second Brain" in read.structured_content["content"]
    assert bad.is_error
    assert not made.is_error
    assert "привет" in vh.remote_file(remote, made.structured_content["path"], tmp_path)
    assert any(t["id"] == "t7k2m9" for t in tasks.structured_content["tasks"])
    tools = set(McpCallLog.objects.values_list("tool", flat=True))
    assert {"read_note", "create_note", "tasks_list"} <= tools


@pytest.mark.parametrize("token", ["", "sb_wrong", "read-scope"])
def test_real_http_rejects_bad_tokens(server_url, owner, token):
    import httpx2
    if token == "read-scope":
        token = ApiToken.create_for(owner, name="bot", scopes=["read"])[1]
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = httpx2.post(server_url, headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Bearer")


def test_real_http_rejects_foreign_host_and_origin(server_url, raw):
    import httpx2
    headers = {"Authorization": f"Bearer {raw}", "Accept": "application/json, text/event-stream",
               "Content-Type": "application/json"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert httpx2.post(server_url, headers={**headers, "Host": "evil.example"}, json=body).status_code == 421
    assert httpx2.post(server_url, headers={**headers, "Origin": "https://evil.example"}, json=body).status_code == 403


def test_archive_refuses_to_relink_notes_in_readonly_folders(owner, ctx, settings, remote, tmp_path):
    phone = vh.clone(remote, tmp_path / "phone2")
    vh.commit_and_push(phone, "02 - Areas/Финансы/Бюджет.md", "# Бюджет\n\nсм. [[05 - Fleeting/Черновик]]\n")
    vh.commit_and_push(phone, "05 - Fleeting/Черновик.md", "# Черновик\n")
    settings.MCP_READONLY_FOLDERS = ["02 - Areas/Финансы"]
    assert "read-only" in tool_error(mcp_server.archive_note, "05 - Fleeting/Черновик.md", ctx=ctx)
    assert "[[05 - Fleeting/Черновик]]" in vh.remote_file(remote, "02 - Areas/Финансы/Бюджет.md", tmp_path)
    vh.remote_file(remote, "05 - Fleeting/Черновик.md", tmp_path)          # not moved


def test_empty_search_is_journaled(owner, ctx):
    assert "empty" in tool_error(mcp_server.search_notes, "  ", ctx=ctx)
    assert McpCallLog.objects.filter(tool="search_notes", ok=False).exists()


def test_non_http_scopes_are_refused():
    sent = []

    async def inner(scope, receive, send):
        sent.append("inner")

    async def send(message):
        sent.append(message["type"])

    app = mcp_server.BearerAuth(inner)
    run_async(app({"type": "websocket", "headers": []}, None, send))
    assert sent == ["websocket.close"]
    run_async(app({"type": "lifespan"}, None, send))
    assert sent[-1] == "inner"
