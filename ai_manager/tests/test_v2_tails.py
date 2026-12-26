"""Phase Б of docs/specs/connector-v2-prompt.md: leftovers of the security review
(docs/security/REVIEW.md) and of the audit report (docs/audit/REPORT.md, R4.5 / R5.5)."""
import datetime
import unicodedata

import pytest
from django.test import Client
from django.utils import timezone

from core import dataview, render, vault_index
from core.models import ApiCallLog, ApiToken
from tests import vault_helpers as vh
from tests.acceptance.test_round4 import post, real_git, remote, vclient, vuser  # noqa: F401
from tests.test_api_contract import Api, bot, note_url  # noqa: F401
from tests.test_mcp_connector import owner, raw, server_url  # noqa: F401


def notes_from(files):
    return [vault_index.parse_note(k, v) for k, v in files.items() if k.endswith(".md")]


# --------------------------------------------------------------------------- Б2 ApiCallLog retention

def _old_call(token, days):
    row = ApiCallLog.objects.create(token=token, method="GET", path="/api/v1/tasks", status=200)
    ApiCallLog.objects.filter(pk=row.pk).update(created_at=timezone.now() - datetime.timedelta(days=days))
    return row.pk


def test_api_call_log_is_purged_by_age(bot, settings):
    token = ApiToken.objects.get(name="link2note")
    old, recent = _old_call(token, 200), _old_call(token, 10)
    assert Api(bot)("get", "/api/v1/sync/").status_code == 200
    assert not ApiCallLog.objects.filter(pk=old).exists()
    assert ApiCallLog.objects.filter(pk=recent).exists()
    assert ApiCallLog.objects.filter(path="/api/v1/sync/").count() == 1           # the call itself is journaled
    settings.API_LOG_KEEP_DAYS = 0                                               # 0 = keep everything
    kept = _old_call(token, 200)
    Api(bot)("get", "/api/v1/sync/")
    assert ApiCallLog.objects.filter(pk=kept).exists()


# --------------------------------------------------------------------------- Б4 login / 2FA counters in a shared cache

DB_CACHE = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "sb_cache",
                        "OPTIONS": {"MAX_ENTRIES": 100000}}}


@pytest.fixture
def db_cache(db, settings):
    """The production cache (the test settings keep an in-memory one for the tests that run without a database)."""
    from django.core.cache import cache
    settings.CACHES = DB_CACHE
    cache.clear()
    return cache


def _cache_rows(part):
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("SELECT cache_key, expires FROM sb_cache WHERE cache_key LIKE %s", [f"%{part}%"])
        return dict(cursor.fetchall())


def _seconds_left(expires):
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    return (datetime.datetime.fromisoformat(str(expires)) - now).total_seconds()


def test_production_settings_use_the_database_cache_and_migrations_create_its_table(db):
    import ai_manager.settings as production
    from django.db import connection
    assert production.CACHES == DB_CACHE
    assert "sb_cache" in connection.introspection.table_names()


def test_login_failure_counters_are_shared_between_workers(client, user, password, settings, db_cache):
    """Security review: with the per-process cache two gunicorn workers doubled the limit."""
    from django.core.cache import caches
    settings.LOGIN_FAILS_PER_IP = 3
    for _ in range(3):
        assert client.post("/login/", {"username": "alice", "password": "wrong-password"}).status_code == 200
    other_worker = caches.create_connection("default")            # shares nothing with this one but the table
    assert other_worker.get("sb-login-ip:127.0.0.1") == 3 and other_worker.get("sb-login-user:alice") == 3
    assert client.post("/login/", {"username": "alice", "password": password}).status_code == 429
    rows = _cache_rows("sb-login-")
    assert len(rows) == 2
    for expires in rows.values():                  # LOGIN_FAIL_WINDOW (15 min), not the cache's default 5 min
        assert 600 < _seconds_left(expires) <= 900


def test_2fa_failure_counter_is_shared_too(vuser, db_cache):
    from core import twofa
    s = vuser.settings
    s.totp_enabled, s.totp_secret = True, twofa.new_secret()
    s.save()
    browser = Client()
    browser.post("/login/", {"username": vuser.username, "password": "Str0ng-Pass-123!"})
    browser.post("/login/2fa/", {"code": "000000"})
    rows = _cache_rows("sb-2fa-fail")
    assert len(rows) == 1 and 600 < _seconds_left(next(iter(rows.values()))) <= 900


def test_a_flood_of_other_keys_does_not_evict_live_counters(db_cache):
    """DatabaseCache drops a third of the keys (in key order) above MAX_ENTRIES — 300 by default, which
    junk logins from a few dozen addresses would reach, wiping the 2FA and per-account counters."""
    db_cache.set("sb-2fa-fail:1", 7, 900)
    db_cache.set("sb-login-user:alice", 5, 900)
    for i in range(400):
        db_cache.set(f"sb-login-ip:198.51.{i // 200}.{i % 200}", 1, 900)
    assert db_cache.get("sb-2fa-fail:1") == 7 and db_cache.get("sb-login-user:alice") == 5


# --------------------------------------------------------------------------- Б5 refused /mcp requests in the journal

@pytest.fixture
def knock(owner):
    """Send one request to the /mcp auth wrapper; returns what it answered. The SDK app behind it must not be reached."""
    from core import mcp_server
    from tests.test_mcp_connector import run_async
    [times.clear() for times in mcp_server._unauthorized_times.values()]

    def send_request(token="", cf_ip="203.0.113.5", peer="172.18.0.4", method="POST", path="/mcp"):
        sent = []

        async def inner(scope, receive, send):
            sent.append("reached the SDK")

        async def send(message):
            sent.append(message.get("status", message["type"]))
        headers = [(b"authorization", f"Bearer {token}".encode())] if token else []
        if cf_ip:
            headers.append((b"cf-connecting-ip", cf_ip.encode()))
        scope = {"type": "http", "method": method, "path": path, "headers": headers, "client": (peer, 50000)}
        run_async(mcp_server.BearerAuth(inner)(scope, None, send))
        return sent
    yield send_request
    [times.clear() for times in mcp_server._unauthorized_times.values()]


def refused_rows():
    from core.models import McpCallLog
    return list(McpCallLog.objects.filter(user__isnull=True).order_by("id"))


def test_refused_mcp_requests_are_journaled_without_secrets(knock):
    assert knock(token="sb_wrong-SECRET-token", path="/mcp/SECRET-in-the-path")[0] == 401
    assert knock(method="GET")[0] == 401
    wrong, missing = refused_rows()
    assert (wrong.tool, wrong.ok, wrong.note, wrong.detail) == ("unauthorized", False, "203.0.113.5 POST", "wrong token")
    assert (missing.note, missing.detail, missing.token, missing.user) == ("203.0.113.5 GET", "no token", None, None)
    stored = " ".join(f"{row.note} {row.detail} {row.tool}" for row in refused_rows())
    assert "SECRET" not in stored


def test_container_healthcheck_is_not_journaled_but_other_local_requests_are(knock):
    assert knock(cf_ip="", peer="127.0.0.1", method="GET")[0] == 401          # compose healthcheck: no row
    assert refused_rows() == []
    assert knock(cf_ip="", peer="127.0.0.1", token="sb_wrong")[0] == 401      # a wrong token is always worth a row
    assert knock(cf_ip="", peer="192.168.1.77")[0] == 401                     # the LAN, not through Cloudflare
    assert [row.note for row in refused_rows()] == ["127.0.0.1 POST", "192.168.1.77 POST"]


def test_token_guessing_cannot_fill_the_journal(knock, raw):
    from core import mcp_server
    for i in range(mcp_server.UNAUTHORIZED_PER_MINUTE + 15):
        assert knock(token=f"sb_guess{i}")[0] == 401
    assert len(refused_rows()) == mcp_server.UNAUTHORIZED_PER_MINUTE == 10
    assert knock(token=raw) == ["reached the SDK"] and len(refused_rows()) == 10     # a valid token is not a row


def test_requests_without_a_token_cannot_hide_token_guessing(knock):
    """Each kind has its own cap: a scanner sending bare requests does not use up the rows for wrong tokens."""
    for _ in range(25):
        knock()
    knock(token="sb_guess")
    assert [row.detail for row in refused_rows()] == ["no token"] * 10 + ["wrong token"]


def test_refused_rows_expire_with_the_journal(knock, settings):
    from core.models import McpCallLog
    knock(token="sb_old")
    McpCallLog.objects.filter(user__isnull=True).update(created_at=timezone.now() - datetime.timedelta(days=200))
    knock(token="sb_new")
    assert [row.detail for row in refused_rows()] == ["wrong token"] and len(refused_rows()) == 1
    assert (timezone.now() - refused_rows()[0].created_at).days == 0


def test_claude_log_shows_refused_requests_to_the_superuser_only(knock, owner, raw, client, django_user_model):
    from core import mcp_server
    from tests.test_mcp_connector import NOTE, Ctx
    mcp_server.read_note(NOTE, ctx=Ctx(raw))
    knock(token="sb_wrong")
    client.force_login(owner)                                  # an ordinary account: its own calls only
    html = client.get("/claude-log/").content.decode()
    assert "read_note" in html and "203.0.113.5" not in html and 'id="mcp-refused"' not in html
    root = django_user_model.objects.create_superuser(username="root", password="x-Long-Pass-123")
    client.force_login(root)
    html = client.get("/claude-log/").content.decode()
    assert 'id="mcp-refused"' in html and "203.0.113.5 POST" in html and "wrong token" in html
    assert html.count("badge-danger") >= 2 and NOTE not in html            # marked; the owner's calls stay private


def test_refused_request_over_real_http_is_journaled(server_url, owner):
    import httpx2
    from core import mcp_server
    [times.clear() for times in mcp_server._unauthorized_times.values()]
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"secret": "BODY-SECRET"}}
    assert httpx2.post(server_url, headers=headers, json=body).status_code == 401                # like the healthcheck
    assert refused_rows() == []
    assert httpx2.post(server_url, headers={**headers, "Authorization": "Bearer sb_nope"}, json=body).status_code == 401
    (row,) = refused_rows()
    assert (row.note, row.detail) == ("127.0.0.1 POST", "wrong token")


# --------------------------------------------------------------------------- Б6 NFD file names (R4.5)

NFC_NAME = "Йога и ёжик"                                   # «Й», «ё» are one code point each in NFC…
NFD_NAME = unicodedata.normalize("NFD", NFC_NAME)          # …and letter + combining mark in NFD
FOLDER = "03 - Resources/📥 Из ссылок"
DIGEST = "---\ntype: digest\nstatus: unread\nurl: https://example.com/a\ntags: [dev]\n---\n# Йога\nтекст\n"


def tree(remote):
    return vh.git(remote, "ls-tree", "-r", "--name-only", "main").stdout.splitlines()


@pytest.fixture
def nfd_note(remote, tmp_path):
    """A note that an iOS / isomorphic-git client pushed under a decomposed (NFD) file name."""
    assert NFD_NAME != NFC_NAME
    rel = f"{FOLDER}/{NFD_NAME}.md"
    vh.commit_and_push(vh.clone(remote, tmp_path / "ios"), rel, DIGEST)
    assert rel in tree(remote)
    return rel


def test_new_notes_get_nfc_names_whatever_the_client_sends(bot, vuser, remote):
    api = Api(ApiToken.create_for(vuser, name="all", scopes=["read", "write"])[1])
    made = api("post", "/api/v1/notes", {"folder": "05 - Fleeting", "title": NFD_NAME})
    assert made.status_code == 201 and made.json()["path"] == f"05 - Fleeting/{NFC_NAME}.md"
    assert f"05 - Fleeting/{NFC_NAME}.md" in tree(remote) and f"05 - Fleeting/{NFD_NAME}.md" not in tree(remote)
    assert api("get", note_url(made.json()["path"])).status_code == 200          # …and can be opened again


def test_site_editor_and_rename_also_write_nfc_names(vuser, remote):
    from core import notes_service
    assert notes_service.create_note(vuser, f"05 - Fleeting/{NFD_NAME}", NFD_NAME) == f"05 - Fleeting/{NFC_NAME}/{NFC_NAME}.md"
    notes_service.rename_note(vuser, "00 - Maps of content/Университет.md", f"00 - Maps of content/{NFD_NAME}.md")
    assert f"00 - Maps of content/{NFC_NAME}.md" in tree(remote)
    assert not [name for name in tree(remote) if NFD_NAME in name]


def test_note_stored_under_an_nfd_name_is_reachable_by_its_nfc_path(bot, nfd_note, remote, tmp_path):
    """Was: listed under the NFD path, but GET / PATCH / PUT / DELETE normalised it to NFC → 404."""
    api, url = Api(bot), note_url(f"{FOLDER}/{NFC_NAME}.md")
    got = api("get", url)
    assert got.status_code == 200 and got.json()["content"] == DIGEST
    assert api("get", note_url(nfd_note)).status_code == 200                      # the path from the listing
    patched = api("patch", url + "/frontmatter", {"set": {"status": "read"}, "if_sha": got.json()["sha"]})
    assert patched.status_code == 200 and patched.json()["commit"]
    assert "status: read" in vh.remote_file(remote, nfd_note, tmp_path)           # the stored file itself changed
    put = api("put", url, {"content": DIGEST.replace("текст", "новый текст"), "if_sha": patched.json()["sha"]})
    assert put.status_code == 200 and "новый текст" in vh.remote_file(remote, nfd_note, tmp_path)
    assert [name for name in tree(remote) if "ога" in name] == [nfd_note]         # no NFC twin next to it
    assert api("delete", url, if_sha=put.json()["sha"]).status_code == 204
    assert not [name for name in tree(remote) if "ога" in name]


def test_note_name_taken_by_an_nfd_twin_gets_a_number_not_a_lookalike(bot, nfd_note, remote):
    made = Api(bot)("post", "/api/v1/notes", {"folder": FOLDER, "name": NFC_NAME, "content": DIGEST})
    assert made.status_code == 201 and made.json()["name"] == f"{NFC_NAME} (2)"
    assert sorted(name for name in tree(remote) if "ога" in name) == sorted([nfd_note, f"{FOLDER}/{NFC_NAME} (2).md"])


def test_nfd_named_note_and_folder_through_the_service_layer(vuser, remote, tmp_path):
    """The same for the callers of notes_service (MCP tools, REST append, the site): append, edit, save, move —
    and a new note goes into the existing NFD-named folder instead of a look-alike folder next to it."""
    from core import notes_service
    stored = f"05 - Fleeting/{NFD_NAME}/{NFD_NAME}.md"
    vh.commit_and_push(vh.clone(remote, tmp_path / "ios"), stored, "# Йога\n\nтекст\n")
    asked = f"05 - Fleeting/{NFC_NAME}/{NFC_NAME}.md"
    note = notes_service.read_note(vuser, asked)
    assert note["content"] == "# Йога\n\nтекст\n"
    notes_service.append_to_note(vuser, asked, "- строка")
    sha = notes_service.read_note(vuser, asked)["sha"]
    sha = notes_service.edit_note(vuser, asked, [("текст", "правка")], sha)["sha"]
    notes_service.save_note(vuser, asked, "# Йога\n\nправка\n- строка\nконец\n", sha, queue_offline=False)
    assert vh.remote_file(remote, stored, tmp_path) == "# Йога\n\nправка\n- строка\nконец\n"
    assert notes_service.create_note(vuser, f"05 - Fleeting/{NFC_NAME}", "Сосед") == f"05 - Fleeting/{NFD_NAME}/Сосед.md"
    assert sorted(name for name in tree(remote) if "ога" in name) == sorted([stored, f"05 - Fleeting/{NFD_NAME}/Сосед.md"])
    moved = notes_service.rename_note(vuser, asked, "05 - Fleeting/Йога.md")
    assert moved["path"] == "05 - Fleeting/Йога.md" and stored not in tree(remote)
    notes_service.delete_note(vuser, f"05 - Fleeting/{NFC_NAME}/Сосед.md")
    assert [name for name in tree(remote) if "ога" in name] == ["05 - Fleeting/Йога.md"]


def test_links_in_either_spelling_follow_a_note_stored_under_an_nfd_name(vuser, remote, tmp_path):
    from core import notes_service
    ios = vh.clone(remote, tmp_path / "ios")
    vh.commit_and_push(ios, f"05 - Fleeting/{NFD_NAME}.md", "# Йога\n")
    vh.commit_and_push(ios, "05 - Fleeting/Ссылки.md",
                       f"[[{NFC_NAME}]] и [[{NFD_NAME}]] и [[05 - Fleeting/{NFD_NAME}|так]] и [[05 - fleeting/{NFC_NAME}]]\n")
    out = notes_service.rename_note(vuser, f"05 - Fleeting/{NFC_NAME}.md", "05 - Fleeting/Растяжка.md")
    assert out == {"path": "05 - Fleeting/Растяжка.md", "updated": ["05 - Fleeting/Ссылки.md"]}
    assert vh.remote_file(remote, "05 - Fleeting/Ссылки.md", tmp_path) == (
        "[[Растяжка]] и [[Растяжка]] и [[05 - Fleeting/Растяжка|так]] и [[05 - Fleeting/Растяжка]]\n")


def test_rest_folders_lists_a_folder_stored_under_an_nfd_name(bot, remote, tmp_path):
    inside = f"05 - Fleeting/{NFD_NAME}/Внутри.md"
    vh.commit_and_push(vh.clone(remote, tmp_path / "ios"), inside, "# x\n")
    listed = Api(bot)("get", "/api/v1/folders/", path=f"05 - Fleeting/{NFC_NAME}")
    assert listed.status_code == 200 and listed.json()["notes"] == [inside]
    assert Api(bot)("get", "/api/v1/folders/", path="нет такой").status_code == 404


def test_mcp_list_notes_finds_a_folder_stored_under_an_nfd_name(owner, raw, remote, tmp_path):
    from core import mcp_server
    from tests.test_mcp_connector import Ctx
    inside = f"05 - Fleeting/{NFD_NAME}/Внутри.md"
    vh.commit_and_push(vh.clone(remote, tmp_path / "ios"), inside, "# x\n")
    assert mcp_server.list_notes(ctx=Ctx(raw), folder=f"05 - fleeting/{NFC_NAME}")["notes"] == [inside]
    recent = mcp_server.list_notes(ctx=Ctx(raw), folder=f"05 - Fleeting/{NFC_NAME}", recent=True)
    assert [row["path"] for row in recent["recent"]] == [inside]
    assert "not found" in pytest.raises(mcp_server.ToolError, mcp_server.list_notes, ctx=Ctx(raw), folder="нет такой").value.args[0]


# --------------------------------------------------------------------------- Б7 Dataview: one time budget per note

BLOCK = "```dataview\nLIST FROM #planning\n```\n"


@pytest.fixture
def slow_blocks(monkeypatch):
    """A fake clock on which every executed Dataview block takes one second."""
    now = [1000.0]
    monkeypatch.setattr(dataview.time, "monotonic", lambda: now[0])
    real = dataview.execute

    def slow(*args, **kwargs):
        result = real(*args, **kwargs)
        now[0] += 1.0
        return result
    monkeypatch.setattr(dataview, "execute", slow)


def test_dataview_blocks_of_one_note_share_a_time_budget(slow_blocks, monkeypatch):
    """R5.5: the 2 s limit was per block, so a note with hundreds of blocks rendered for minutes.
    Blocks in callouts and in embedded notes count towards the same budget."""
    monkeypatch.setattr(dataview, "NOTE_TIME_LIMIT", 2.5)
    files = {**vh.FIXTURE_VAULT, "inner.md": "# inner\n\n" + BLOCK}
    text = (BLOCK + "\n> [!note] в callout\n> ```dataview\n> LIST FROM #planning\n> ```\n\n![[inner]]\n\n"
            + BLOCK + "\n" + BLOCK)
    html = render.render_note(".", "a.md", text, notes_from(files))["html"]
    assert html.count("dataview-list") == 3                       # started at 0 s, 1 s and 2 s
    assert html.count("Лимит времени Dataview на заметку") == 2   # the rest say why they are empty…
    assert html.count("LIST FROM #planning") == 2                 # …and show their query


@pytest.mark.parametrize("where", ["callout", "embed"])
def test_dataview_budget_also_covers_blocks_in_callouts_and_embedded_notes(slow_blocks, monkeypatch, where):
    """Found by the final review: blocks inside callouts ran without the note's deadline."""
    monkeypatch.setattr(dataview, "NOTE_TIME_LIMIT", 2.5)
    callout = "> [!note] блок\n> ```dataview\n> LIST FROM #planning\n> ```\n\n"
    files = {**vh.FIXTURE_VAULT, **{f"inner{i}.md": BLOCK for i in range(8)}}
    text = callout * 8 if where == "callout" else "".join(f"![[inner{i}]]\n\n" for i in range(8))
    html = render.render_note(".", "a.md", text, notes_from(files))["html"]
    assert html.count("dataview-list") == 3 and html.count("Лимит времени Dataview на заметку") == 5


def test_dataview_note_budget_does_not_touch_ordinary_notes(slow_blocks):
    html = render.render_note(".", "a.md", BLOCK * 3, notes_from(vh.FIXTURE_VAULT))["html"]
    assert html.count("dataview-list") == 3 and "Лимит времени" not in html


def test_dataview_block_limit_is_still_reported_as_a_slow_query(monkeypatch):
    monkeypatch.setattr(dataview, "TIME_LIMIT", -1)
    html = render.render_note(".", "a.md", BLOCK, notes_from(vh.FIXTURE_VAULT))["html"]
    assert "слишком долго" in html and "Лимит времени Dataview на заметку" not in html


# --------------------------------------------------------------------------- Б1 a retry after a push that landed (R5.5)

@pytest.fixture
def lost_answer(monkeypatch):
    """While ``lost_answer["on"]``: the push reaches the remote, but the site sees a timeout."""
    from core import vault_writer
    real, state = vault_writer.VaultRepo.push, {"on": False}

    def push(self):
        real(self)
        if state["on"]:
            raise vault_writer.VaultError("offline", "push timed out")
    monkeypatch.setattr(vault_writer.VaultRepo, "push", push)
    return state


def _lost_then_retry(lost_answer, call):
    lost_answer["on"] = True
    first = call()
    lost_answer["on"] = False
    return first, call()


def test_api_append_retry_after_a_push_that_landed_does_not_write_twice(bot, remote, tmp_path, lost_answer):
    api = Api(bot)
    rel = api("post", "/api/v1/notes", {"folder": FOLDER, "name": "Журнал", "content": DIGEST}).json()["path"]
    payload = {"path": rel, "text": "строка от бота"}
    first, again = _lost_then_retry(lost_answer, lambda: api("post", "/api/v1/notes/append/", payload, key="k-append"))
    assert first.status_code == 503 and first.json()["error"]["retryable"] is True
    assert again.status_code == 200 and again.json() == {"path": rel, "pushed": True}
    assert vh.remote_file(remote, rel, tmp_path).count("строка от бота") == 1
    assert api("post", "/api/v1/notes/append/", payload, key="k-append").headers["Idempotent-Replayed"] == "true"
    assert api("post", "/api/v1/notes/append/", payload, key="k-other").status_code == 200     # a new key is a new line
    assert vh.remote_file(remote, rel, tmp_path).count("строка от бота") == 2
    assert api("post", "/api/v1/notes/append/", payload).status_code == 200                    # no key: no memory
    assert vh.remote_file(remote, rel, tmp_path).count("строка от бота") == 3


def test_api_capture_retry_after_a_push_that_landed_does_not_write_twice(bot, remote, tmp_path, settings, lost_answer):
    api, payload = Api(bot), {"text": "идея от бота", "target": "inbox"}
    first, again = _lost_then_retry(lost_answer, lambda: api("post", "/api/v1/capture", payload, key="k-capture"))
    assert first.status_code == 503
    assert again.status_code == 201 and again.json()["path"] == settings.CAPTURE_INBOX_NOTE
    landed = vh.git(remote, "log", "-1", "--format=%h", "main").stdout.strip()
    assert again.json()["commit"] and landed.startswith(again.json()["commit"])               # the commit that landed
    assert vh.remote_file(remote, settings.CAPTURE_INBOX_NOTE, tmp_path).count("идея от бота") == 1
    # the same key with ANOTHER text after a lost answer is another request: it must be written, not swallowed
    lost_answer["on"] = True
    assert api("post", "/api/v1/capture", {"text": "первая", "target": "inbox"}, key="k-reused").status_code == 503
    lost_answer["on"] = False
    assert api("post", "/api/v1/capture", {"text": "вторая", "target": "inbox"}, key="k-reused").status_code == 201
    inbox = vh.remote_file(remote, settings.CAPTURE_INBOX_NOTE, tmp_path)
    assert inbox.count("первая") == 1 and inbox.count("вторая") == 1


def test_site_capture_retry_after_a_push_that_landed_does_not_write_twice(vclient, remote, tmp_path, settings, lost_answer):
    """The PWA resends a queued capture with the same client_id until it gets an answer."""
    send = lambda text="с телефона", cid="c-1": post(vclient, "/api/capture/", {"text": text, "client_id": cid})
    first, again = _lost_then_retry(lost_answer, send)
    assert first.status_code == 503 and again.status_code == 200 and again.json()["commit"]
    assert vh.remote_file(remote, settings.CAPTURE_INBOX_NOTE, tmp_path).count("с телефона") == 1
    assert send(cid="c-2").status_code == 200                                                   # another capture
    assert send(text="другое", cid="c-3").status_code == 200
    inbox = vh.remote_file(remote, settings.CAPTURE_INBOX_NOTE, tmp_path)
    assert inbox.count("с телефона") == 2 and inbox.count("другое") == 1
