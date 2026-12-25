"""Phase Б of docs/specs/connector-v2-prompt.md: leftovers of the security review
(docs/security/REVIEW.md) and of the audit report (docs/audit/REPORT.md, R4.5 / R5.5)."""
import datetime
import unicodedata

import pytest
from django.utils import timezone

from core import dataview, render, vault_index
from core.models import ApiCallLog, ApiToken
from tests import vault_helpers as vh
from tests.acceptance.test_round4 import real_git, remote, vuser  # noqa: F401
from tests.test_api_contract import Api, bot, note_url  # noqa: F401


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


def test_dataview_note_budget_does_not_touch_ordinary_notes(slow_blocks):
    html = render.render_note(".", "a.md", BLOCK * 3, notes_from(vh.FIXTURE_VAULT))["html"]
    assert html.count("dataview-list") == 3 and "Лимит времени" not in html


def test_dataview_block_limit_is_still_reported_as_a_slow_query(monkeypatch):
    monkeypatch.setattr(dataview, "TIME_LIMIT", -1)
    html = render.render_note(".", "a.md", BLOCK, notes_from(vh.FIXTURE_VAULT))["html"]
    assert "слишком долго" in html and "Лимит времени Dataview на заметку" not in html
