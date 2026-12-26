"""MCP connector v2 (docs/specs/connector-v2-prompt.md, phase А): create_note with a ready header,
append_to_note before «🔗» / under a heading, edit_note, move_note, task_update.

Same set-up as test_mcp_connector.py: tool functions with a fake context for the details, the real
uvicorn server + ``mcp.Client`` for the end-to-end scenario; vaults are local bare git repositories.
"""
import asyncio
import unicodedata

import pytest
from django.utils import timezone

from core import mcp_server, notes_service
from core.models import ApiToken, McpCallLog
from tests import vault_helpers as vh
from tests.test_mcp_connector import (NOTE, Ctx, _session, ctx, owner, raw, real_git, remote,  # noqa: F401
                                      run_async, server_url, tool_error)

WEEK = "06 - Daily/2026 by weeks/Year 2 Semester 1/Fifth week of 2nd year.md"
HOME = "00 - Maps of content/Главная (Home).md"
DAILY = ("---\ntags: [planning]\ntype: daily\nstatus: active\ndate: 2026-12-25\naliases: []\n---\n"
         "# 2026-12-25\n\n## Сделано\n- утро\n\n## План\n- вечер\n\n🔗 [[Дневник (MOC)]]\n")


def files(remote):
    return vh.git(remote, "ls-tree", "-r", "--name-only", "main").stdout.splitlines()


def commits(remote):
    return len(vh.remote_log(remote))


def refused(fn, *args, **kwargs):
    message = tool_error(fn, *args, **kwargs)
    assert message and "Internal error" not in message, message
    return message


def push(remote, tmp_path, rel, text, name="phone"):
    repo = tmp_path / name
    if not repo.exists():
        vh.clone(remote, repo)
    vh.commit_and_push(repo, rel, text)


# --------------------------------------------------------------------------- А1 create_note

def test_create_note_with_ready_frontmatter_is_saved_as_is(owner, ctx, remote, tmp_path):
    made = mcp_server.create_note("2026-12-25", ctx=ctx, folder="06 - Daily", content=DAILY)
    assert made == {"path": "06 - Daily/2026-12-25.md", "created": True}
    assert vh.remote_file(remote, made["path"], tmp_path) == DAILY          # byte for byte, nothing added


@pytest.mark.parametrize("content,word", [
    ("---\ntags: [planning]\ntype: daily\n# нет закрывающей строки\n", "frontmatter"),
    ("---\ntags: [planning, nope]\n---\n# X\n", "nope"),
    ("---\ntags:\n  - nope\n---\n# X\n", "nope"),
    ("---\ntags: [planning, ai\ntype: daily\n---\n# X\n", "frontmatter"),          # broken YAML
    ("---\n- просто список\n---\n# X\n", "frontmatter"),
    ("---\ntags: [[ai, dev], planning]\n---\n# X\n", "tags"),                        # tags must be plain strings
    ("---\na: &a [x, x, x]\nb: &b [*a, *a, *a]\ntags: [*b, *b]\n---\n# X\n", "tags"),
    ("---\n\nэто была черта, а не шапка\n", "frontmatter"),
])
def test_create_note_checks_ready_frontmatter(owner, ctx, remote, content, word):
    before = files(remote)
    assert word in tool_error(mcp_server.create_note, "Черновик", ctx=ctx, folder="05 - Fleeting", content=content)
    assert files(remote) == before


@pytest.mark.parametrize("extra", [{"note_type": "daily"}, {"status": "done"}, {"moc": "Университет"}, {"aliases": ["x"]}])
def test_create_note_refuses_new_header_arguments_next_to_ready_frontmatter(owner, ctx, remote, extra):
    before = files(remote)
    assert "frontmatter" in tool_error(mcp_server.create_note, "Черновик", ctx=ctx, content=DAILY, **extra)
    assert files(remote) == before


def test_create_note_old_call_with_tags_and_ready_frontmatter_still_works(owner, ctx, remote, tmp_path):
    """The old argument stays usable: the note's own frontmatter wins and the answer says so."""
    made = mcp_server.create_note("2026-12-25", ctx=ctx, folder="06 - Daily", content=DAILY, tags=["ai"])
    assert made["created"] and "tags" in made["notice"]
    assert vh.remote_file(remote, made["path"], tmp_path) == DAILY
    assert "nope" in tool_error(mcp_server.create_note, "Другая", ctx=ctx, content=DAILY, tags=["nope"])


def test_create_note_header_arguments(owner, ctx, remote, tmp_path):
    made = mcp_server.create_note("2026-12-26", ctx=ctx, folder="06 - Daily", content="- план", tags=["planning"],
                                  note_type="daily", status="draft", moc="Дневник (MOC)", aliases=["Суббота", "a, b"])
    today = timezone.localdate().isoformat()
    assert vh.remote_file(remote, made["path"], tmp_path) == (
        f"---\ntags: [planning]\ntype: daily\nstatus: draft\ndate: {today}\naliases: [Суббота, \"a, b\"]\n---\n"
        "# 2026-12-26\n\n- план\n\n🔗 [[Дневник (MOC)]]\n")


@pytest.mark.parametrize("bad", [{"note_type": "daily\nstatus: x"}, {"status": "a: b"}, {"moc": "A]] [[B"},
                                 {"moc": "A\nB"}, {"aliases": ["ok", "bad\nline"]}, {"aliases": ["x"] * 11},
                                 {"aliases": ["Project [2026]"]}, {"aliases": ["x {y}"]}])
def test_create_note_rejects_header_values_that_would_break_the_note(owner, ctx, remote, bad):
    before = files(remote)
    assert refused(mcp_server.create_note, "Черновик", ctx=ctx, **bad)
    assert files(remote) == before


@pytest.mark.parametrize("aliases", [["Суббота", "a, b"], ["it's: fine", "#tag", "- dash", "true"]])
def test_create_note_header_is_always_valid_yaml(owner, ctx, remote, tmp_path, aliases):
    import yaml
    made = mcp_server.create_note("Черновик", ctx=ctx, tags=["ai"], note_type="daily", aliases=aliases)
    header = vh.remote_file(remote, made["path"], tmp_path).split("---\n")[1]
    assert yaml.safe_load(header)["aliases"] == aliases


def test_create_note_does_not_repeat_h1_and_moc_line(owner, ctx, remote, tmp_path):
    made = mcp_server.create_note("Конспект", ctx=ctx, folder="05 - Fleeting",
                                  content="# Свой заголовок\n\nтекст\n\n🔗 [[Университет]]\n")
    today = timezone.localdate().isoformat()
    assert vh.remote_file(remote, made["path"], tmp_path) == (
        f"---\ntags: []\ntype: note\nstatus: active\ndate: {today}\naliases: []\n---\n"
        "# Свой заголовок\n\nтекст\n\n🔗 [[Университет]]\n")


def test_create_note_keeps_a_later_heading_or_link_line_and_still_adds_its_own(owner, ctx, remote, tmp_path):
    """Only an H1 at the very top / a «🔗 [[…]]» line at the very end count as «already there»."""
    made = mcp_server.create_note("Конспект", ctx=ctx, content="вступление\n\n# Раздел\n\n🔗 [[Университет]]\n\nконец")
    text = vh.remote_file(remote, made["path"], tmp_path)
    assert "---\n# Конспект\n\nвступление\n" in text and text.endswith("конец\n\n🔗 [[Главная (Home)]]\n")
    made = mcp_server.create_note("Ссылка", ctx=ctx, content="текст\n\n🔗 https://example.com/page")
    assert vh.remote_file(remote, made["path"], tmp_path).endswith("🔗 https://example.com/page\n\n🔗 [[Главная (Home)]]\n")


def test_create_note_old_call_is_unchanged(owner, ctx, remote, tmp_path):
    made = mcp_server.create_note("Идея", ctx=ctx, folder="05 - Fleeting", content="Текст", tags=["ai"])
    today = timezone.localdate().isoformat()
    assert vh.remote_file(remote, made["path"], tmp_path) == (
        f"---\ntags: [ai]\ntype: note\nstatus: active\ndate: {today}\naliases: []\n---\n"
        "# Идея\n\nТекст\n\n🔗 [[Главная (Home)]]\n")


@pytest.mark.parametrize("content", ["----\nтекст", "--- черновик ---\nтекст", "---"])
def test_create_note_dashes_that_are_not_a_frontmatter_line_get_the_standard_header(owner, ctx, remote, tmp_path, content):
    """As on main: only a first line that is exactly «---» opens a ready frontmatter."""
    made = mcp_server.create_note("Черта", ctx=ctx, content=content)
    today = timezone.localdate().isoformat()
    assert vh.remote_file(remote, made["path"], tmp_path) == (
        f"---\ntags: []\ntype: note\nstatus: active\ndate: {today}\naliases: []\n---\n# Черта\n\n{content}\n\n"
        "🔗 [[Главная (Home)]]\n")


def test_create_note_ready_frontmatter_edge_cases(owner, ctx, remote, tmp_path):
    made = mcp_server.create_note("С отступом", ctx=ctx, content="\n\n" + DAILY)       # blank lines before «---»
    assert vh.remote_file(remote, made["path"], tmp_path) == DAILY
    empty = "---\n---\n# Пустая шапка\n"
    made = mcp_server.create_note("Пустая шапка", ctx=ctx, content=empty)
    assert vh.remote_file(remote, made["path"], tmp_path) == empty
    before = files(remote)
    for header in ("tag: nope", "Tags: [nope]", "TAGS:\n  - nope"):                    # Obsidian reads these as tags too
        assert "nope" in tool_error(mcp_server.create_note, "X", ctx=ctx, content=f"---\n{header}\n---\n# X\n")
    assert files(remote) == before


def test_create_note_as_is_still_respects_rights_and_names(owner, ctx, settings, remote):
    before = files(remote)
    assert "уже есть" in tool_error(mcp_server.create_note, "Second Brain", ctx=ctx,
                                    folder="01 - Projects/🚀 Активные", content=DAILY)
    assert refused(mcp_server.create_note, "a/b", ctx=ctx, content=DAILY)
    assert refused(mcp_server.create_note, "x", ctx=ctx, folder=".obsidian", content=DAILY)
    settings.MCP_READONLY_FOLDERS = ["06 - Daily"]
    assert "read-only" in tool_error(mcp_server.create_note, "2026-12-25", ctx=ctx, folder="06 - Daily", content=DAILY)
    assert files(remote) == before


# --------------------------------------------------------------------------- А2 append_to_note

def test_append_goes_before_the_trailing_moc_line(owner, ctx, remote, tmp_path):
    assert mcp_server.append_to_note(NOTE, "- новая строка\n", ctx=ctx) == {"path": NOTE, "appended": True}
    assert vh.remote_file(remote, NOTE, tmp_path).endswith(
        "- [x] Аудит\n- [/] Round 3\n- новая строка\n\n🔗 [[Проекты (MOC)]]\n")


def test_append_without_moc_line_goes_to_the_end(owner, ctx, remote, tmp_path):
    mcp_server.append_to_note(WEEK, "- строка", ctx=ctx)
    assert vh.remote_file(remote, WEEK, tmp_path).endswith("- [ ] Повторить DSA\n- строка\n")


SECTIONS = ("---\ntype: note\n# План\n---\n# Журнал\n\n## Сделано\n- a\n\n### Детали\n- d\n\n## План\n- b\n\n"      # «# План» in the frontmatter is a YAML comment
            "```\n## Сделано\n```\n\n🔗 [[Главная (Home)]]\n")


def test_append_under_heading_adds_to_the_end_of_that_section(owner, ctx, remote, tmp_path):
    rel = "05 - Fleeting/Журнал.md"
    push(remote, tmp_path, rel, SECTIONS)
    mcp_server.append_to_note(rel, "- новое", ctx=ctx, heading="Сделано")       # the section includes its ### part
    assert vh.remote_file(remote, rel, tmp_path) == SECTIONS.replace("- d\n\n## План", "- d\n- новое\n\n## План")
    mcp_server.append_to_note(rel, "- глубже", ctx=ctx, heading="### Детали")
    assert "### Детали\n- d\n- новое\n- глубже\n\n## План" in vh.remote_file(remote, rel, tmp_path)
    mcp_server.append_to_note(rel, "- в план", ctx=ctx, heading="План")         # last section: before «🔗»
    assert vh.remote_file(remote, rel, tmp_path).endswith("```\n## Сделано\n```\n- в план\n\n🔗 [[Главная (Home)]]\n")


@pytest.mark.parametrize("heading,word", [("Нет такого", "found 0 times"), ("Дубль", "found 2 times"),
                                          ("### Сделано", "found 0 times")])
def test_append_under_missing_or_repeated_heading_writes_nothing(owner, ctx, remote, tmp_path, heading, word):
    rel = "05 - Fleeting/Журнал.md"
    push(remote, tmp_path, rel, SECTIONS + "\n## Дубль\n\n## Дубль\n")
    before = commits(remote)
    message = tool_error(mcp_server.append_to_note, rel, "- x", ctx=ctx, heading=heading)
    assert "heading" in message.lower() and word in message
    assert commits(remote) == before


def test_append_under_heading_is_not_fooled_by_nested_fences_crlf_or_a_last_line_heading(owner, ctx, remote, tmp_path):
    rel = "05 - Fleeting/Код.md"
    nested = ("# Код\n\n## A\nF4md\nF3py\n## A\nF3\nT3\n## B\nF4\n\nT3\nF3\n## B\nT3\n\n"
              "## B\n- b\n\n## C#\n- c\n").replace("F4", "`" * 4).replace("F3", "`" * 3).replace("T3", "~" * 3)
    push(remote, tmp_path, rel, nested)
    mcp_server.append_to_note(rel, "- в A", ctx=ctx, heading="A")
    assert vh.remote_file(remote, rel, tmp_path) == nested.replace("~~~\n\n## B\n- b", "~~~\n- в A\n\n## B\n- b")
    mcp_server.append_to_note(rel, "- в C#", ctx=ctx, heading="C#")                    # «#» is part of this heading
    assert vh.remote_file(remote, rel, tmp_path).endswith("## C#\n- c\n- в C#\n")
    windows = vh.clone(remote, tmp_path / "windows")
    vh.git(windows, "config", "core.autocrlf", "false")                              # keep the CRLF bytes as they are
    vh.commit_and_push(windows, rel, "# Заметка\r\n\r\n## Лог\r\n- a\r\n\r\n## Конец")   # CRLF, heading is the last line
    mcp_server.append_to_note(rel, "- b", ctx=ctx, heading="Лог")
    mcp_server.append_to_note(rel, "- z", ctx=ctx, heading="Конец")
    assert vh.remote_file(remote, rel, tmp_path) == "# Заметка\r\n\r\n## Лог\r\n- a\n- b\n\n## Конец\n- z\n"


def test_rest_append_endpoint_still_writes_to_the_very_end(owner, client, remote, tmp_path):
    """The REST API is not changed by the connector: POST /notes/append/ keeps its place of insertion."""
    import json
    bot = ApiToken.create_for(owner, name="bot", scopes=["read", "write"])[1]
    r = client.post("/api/v1/notes/append/", data=json.dumps({"path": NOTE, "text": "хвост"}),
                    content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {bot}")
    assert r.status_code == 200
    assert vh.remote_file(remote, NOTE, tmp_path).endswith("🔗 [[Проекты (MOC)]]\nхвост\n")


# --------------------------------------------------------------------------- А3 edit_note

def test_edit_note_changes_one_line_of_a_big_note(owner, ctx, remote, tmp_path):
    rel = "03 - Resources/Большая.md"
    big = "---\ntype: note\n---\n# Большая\n\n" + "".join(f"- строка номер {i}\n" for i in range(2500))
    assert len(big.encode()) > 40_000
    push(remote, tmp_path, rel, big)
    base = mcp_server.read_note(rel, ctx=ctx)["sha"]
    out = mcp_server.edit_note(rel, [{"old_text": "- строка номер 1234\n", "new_text": "- исправлено\n"}], base, ctx=ctx)
    expected = big.replace("- строка номер 1234\n", "- исправлено\n")
    assert vh.remote_file(remote, rel, tmp_path) == expected
    assert out == {"path": rel, "sha": notes_service.sha(expected), "edited": 1}
    assert mcp_server.read_note(rel, ctx=ctx)["sha"] == out["sha"]
    assert McpCallLog.objects.filter(tool="edit_note", ok=True, note=rel).exists()


def test_edit_note_applies_edits_in_order(owner, ctx, remote, tmp_path):
    base = mcp_server.read_note(NOTE, ctx=ctx)["sha"]
    mcp_server.edit_note(NOTE, [{"old_text": "- [/] Round 3", "new_text": "- [x] Round 3\n- [/] Round 4"},
                                {"old_text": "Round 4", "new_text": "Round 5"}], base, ctx=ctx)       # sees the first edit
    assert "- [x] Аудит\n- [x] Round 3\n- [/] Round 5\n" in vh.remote_file(remote, NOTE, tmp_path)


@pytest.mark.parametrize("second,words", [
    ({"old_text": "нет такого текста", "new_text": "x"}, ("edit 2", "0 times")),
    ({"old_text": "- [", "new_text": "x"}, ("edit 2", "2 times")),
])
def test_edit_note_is_all_or_nothing(owner, ctx, remote, tmp_path, second, words):
    before, text = commits(remote), vh.remote_file(remote, NOTE, tmp_path)
    base = mcp_server.read_note(NOTE, ctx=ctx)["sha"]
    message = tool_error(mcp_server.edit_note, NOTE, [{"old_text": "Аудит", "new_text": "Проверка"}, second], base, ctx=ctx)
    assert all(word in message.lower() for word in words), message
    assert commits(remote) == before and vh.remote_file(remote, NOTE, tmp_path) == text     # the first edit is not applied


def test_edit_note_counts_overlapping_matches(owner, ctx, remote, tmp_path):
    rel = "05 - Fleeting/Повтор.md"
    push(remote, tmp_path, rel, "aaa\n")
    base = mcp_server.read_note(rel, ctx=ctx)["sha"]
    assert "2 times" in tool_error(mcp_server.edit_note, rel, [{"old_text": "aa", "new_text": "X"}], base, ctx=ctx)
    assert vh.remote_file(remote, rel, tmp_path) == "aaa\n"
    out = mcp_server.edit_note(rel, [{"old_text": "aaa", "new_text": ""}], base, ctx=ctx)     # new_text may be empty
    assert vh.remote_file(remote, rel, tmp_path) == "\n" and out["sha"] == notes_service.sha("\n")


@pytest.fixture
def obsidian_pushes_during_our_push(remote, tmp_path, monkeypatch):
    """The owner's Obsidian pushes right before our first push: it is rejected and the operation runs again."""
    from core import vault_writer
    real, pending = vault_writer.VaultRepo.push, []

    def push_after_obsidian(self):
        if pending:
            rel, text = pending.pop()
            push(remote, tmp_path, rel, text, name="obsidian")
        return real(self)
    monkeypatch.setattr(vault_writer.VaultRepo, "push", push_after_obsidian)
    return pending


def test_edit_note_rerun_after_a_rejected_push_keeps_the_obsidian_edit(owner, ctx, remote, tmp_path, obsidian_pushes_during_our_push):
    note = mcp_server.read_note(NOTE, ctx=ctx)
    edit = [{"old_text": "Аудит", "new_text": "Проверка"}]
    obsidian_pushes_during_our_push.append((WEEK, "другая заметка из Obsidian\n"))       # another note: both survive
    mcp_server.edit_note(NOTE, edit, note["sha"], ctx=ctx)
    assert "Проверка" in vh.remote_file(remote, NOTE, tmp_path)
    assert vh.remote_file(remote, WEEK, tmp_path) == "другая заметка из Obsidian\n"
    fresh = mcp_server.read_note(NOTE, ctx=ctx)
    obsidian_pushes_during_our_push.append((NOTE, fresh["content"] + "правка из Obsidian\n"))   # the same note: conflict
    message = tool_error(mcp_server.edit_note, NOTE, [{"old_text": "Проверка", "new_text": "Ревизия"}], fresh["sha"], ctx=ctx)
    assert "Conflict" in message
    text = vh.remote_file(remote, NOTE, tmp_path)
    assert "правка из Obsidian" in text and "Ревизия" not in text


def test_move_note_rerun_after_a_rejected_push_relinks_the_new_state(owner, ctx, remote, tmp_path, obsidian_pushes_during_our_push):
    obsidian_pushes_during_our_push.append(("05 - Fleeting/Новая.md", "см. [[Университет]]\n"))
    out = mcp_server.move_note("00 - Maps of content/Университет.md", "00 - Maps of content/Универ.md", ctx=ctx)
    assert out["links_updated"] == [HOME, "05 - Fleeting/Новая.md"]
    assert vh.remote_file(remote, "05 - Fleeting/Новая.md", tmp_path) == "см. [[Универ]]\n"
    assert "00 - Maps of content/Университет.md" not in files(remote)


def test_edit_note_refuses_to_overwrite_an_edit_from_obsidian(owner, ctx, remote, tmp_path):
    note = mcp_server.read_note(NOTE, ctx=ctx)
    push(remote, tmp_path, NOTE, note["content"] + "правка из Obsidian\n")
    message = tool_error(mcp_server.edit_note, NOTE, [{"old_text": "Аудит", "new_text": "Проверка"}], note["sha"], ctx=ctx)
    assert "Conflict" in message
    text = vh.remote_file(remote, NOTE, tmp_path)
    assert "правка из Obsidian" in text and "Аудит" in text and "Проверка" not in text


def test_edit_note_validates_arguments(owner, ctx, remote):
    before = commits(remote)
    sha = mcp_server.read_note(NOTE, ctx=ctx)["sha"]
    good = [{"old_text": "Аудит", "new_text": "Проверка"}]
    assert "base_sha" in tool_error(mcp_server.edit_note, NOTE, good, "", ctx=ctx)
    assert "base_sha" in tool_error(mcp_server.edit_note, NOTE, good, "nope", ctx=ctx)
    assert "edits" in tool_error(mcp_server.edit_note, NOTE, [], sha, ctx=ctx)
    assert "old_text" in tool_error(mcp_server.edit_note, NOTE, [{"old_text": "", "new_text": "x"}], sha, ctx=ctx)
    assert "old_text" in tool_error(mcp_server.edit_note, NOTE, [{"new_text": "x"}], sha, ctx=ctx)
    assert "edits" in tool_error(mcp_server.edit_note, NOTE, good * 51, sha, ctx=ctx)
    assert "не найдена" in tool_error(mcp_server.edit_note, "нет/такой.md", good, sha, ctx=ctx)
    assert refused(mcp_server.edit_note, ".obsidian/app.json", good, sha, ctx=ctx)
    assert commits(remote) == before


def test_edit_note_respects_write_rights(owner, ctx, settings, remote):
    before = commits(remote)
    sha = mcp_server.read_note(NOTE, ctx=ctx)["sha"]
    good = [{"old_text": "Аудит", "new_text": "Проверка"}]
    narrow = ApiToken.create_for(owner, name="c", scopes=["claude"], write_paths=["05 - Fleeting"])[1]
    assert "outside" in tool_error(mcp_server.edit_note, NOTE, good, sha, ctx=Ctx(narrow))
    settings.MCP_READONLY_FOLDERS = ["01 - Projects"]
    assert "read-only" in tool_error(mcp_server.edit_note, NOTE, good, sha, ctx=ctx)
    assert "read-only" in tool_error(mcp_server.edit_note, "01 - projects/🚀 Активные/Second Brain.md", good, sha, ctx=ctx)
    assert commits(remote) == before


# --------------------------------------------------------------------------- А4 move_note

def test_move_note_renames_and_updates_links_in_one_commit(owner, ctx, remote, tmp_path):
    before = commits(remote)
    out = mcp_server.move_note("00 - Maps of content/Университет.md", "02 - Areas/Учёба/Универ.md", ctx=ctx)
    assert out == {"path": "02 - Areas/Учёба/Универ.md", "moved_from": "00 - Maps of content/Университет.md",
                   "links_updated": [HOME]}
    assert "- [[Универ]]\n" in vh.remote_file(remote, HOME, tmp_path)
    assert "# 🎓 Университет" in vh.remote_file(remote, out["path"], tmp_path)
    assert "00 - Maps of content/Университет.md" not in files(remote)
    assert commits(remote) == before + 1


def test_move_note_never_overwrites_an_existing_note(owner, ctx, remote, tmp_path):
    before = commits(remote)
    assert "уже есть" in tool_error(mcp_server.move_note, "00 - Maps of content/Университет.md", NOTE, ctx=ctx)
    assert "same" in tool_error(mcp_server.move_note, NOTE, NOTE, ctx=ctx)
    assert commits(remote) == before and "# 🚀 Second Brain" in vh.remote_file(remote, NOTE, tmp_path)


@pytest.mark.parametrize("target", [".trash/x.md", ".obsidian/x.md", ".git/x.md", "a/.trash/x.md", "a/.GIT/x.md",
                                    "../x.md", "/abs.md", "a/b.txt", "a/b", "a\\b.md", "C:/x.md", ".hidden/x.md",
                                    "a/Плохое#имя.md", "a/.md", "a/x .md", "a/x.MD", "a//x.md", "a/./x.md"])
def test_move_note_refuses_service_folders_and_bad_targets(owner, ctx, remote, target):
    before = files(remote)
    assert refused(mcp_server.move_note, NOTE, target, ctx=ctx)
    assert files(remote) == before


@pytest.mark.parametrize("source", [".obsidian/app.json", ".git/config", "../x.md", "нет/такой.md"])
def test_move_note_refuses_bad_sources(owner, ctx, remote, source):
    before = files(remote)
    assert refused(mcp_server.move_note, source, "05 - Fleeting/X.md", ctx=ctx)
    assert files(remote) == before


def test_move_note_checks_write_rights_of_source_target_and_relinked_notes(owner, ctx, settings, remote, tmp_path):
    push(remote, tmp_path, "05 - Fleeting/Черновик.md", "# Черновик\n")
    push(remote, tmp_path, "02 - Areas/Финансы/Бюджет.md", "# Бюджет\n\nсм. [[05 - Fleeting/Черновик]]\n")
    before = files(remote)
    narrow = Ctx(ApiToken.create_for(owner, name="c", scopes=["claude"], write_paths=["05 - Fleeting"])[1])
    # out of the allowed folder, into it, and a note inside it whose links live outside
    assert "outside" in tool_error(mcp_server.move_note, "05 - Fleeting/Черновик.md", "01 - Projects/Черновик.md", ctx=narrow)
    assert "outside" in tool_error(mcp_server.move_note, NOTE, "05 - Fleeting/SB.md", ctx=narrow)
    assert "outside" in tool_error(mcp_server.move_note, "05 - Fleeting/Черновик.md", "05 - Fleeting/Чистовик.md", ctx=narrow)
    assert "outside" in tool_error(mcp_server.move_note, "05 - Fleeting/Черновик.md", "05 - Fleeting2/Черновик.md", ctx=narrow)
    settings.MCP_READONLY_FOLDERS = ["02 - Areas/Финансы"]
    assert "read-only" in tool_error(mcp_server.move_note, "05 - Fleeting/Черновик.md", "05 - Fleeting/Чистовик.md", ctx=ctx)
    assert "read-only" in tool_error(mcp_server.move_note, "05 - Fleeting/Черновик.md", "02 - Areas/Финансы/Ч.md", ctx=ctx)
    assert "read-only" in tool_error(mcp_server.move_note, "02 - Areas/Финансы/Бюджет.md", "05 - Fleeting/Б.md", ctx=ctx)
    assert "read-only" in tool_error(mcp_server.move_note, "02 - areas/ФИНАНСЫ/Бюджет.md", "05 - Fleeting/Б.md", ctx=ctx)
    assert files(remote) == before
    assert "[[05 - Fleeting/Черновик]]" in vh.remote_file(remote, "02 - Areas/Финансы/Бюджет.md", tmp_path)
    settings.MCP_READONLY_FOLDERS = []
    assert mcp_server.move_note("05 - Fleeting/Черновик.md", "05 - Fleeting/Чистовик.md", ctx=ctx)["links_updated"] == [
        "02 - Areas/Финансы/Бюджет.md"]


def test_move_note_rights_are_checked_on_the_state_that_is_written(owner, ctx, settings, remote, tmp_path, monkeypatch):
    """A link added in Obsidian between Claude's request and the write is still protected (no check-then-write gap)."""
    push(remote, tmp_path, "05 - Fleeting/Черновик.md", "# Черновик\n")
    settings.MCP_READONLY_FOLDERS = ["02 - Areas/Финансы"]
    real = notes_service.rename_note

    def obsidian_pushes_first(*args, **kwargs):
        if not kwargs.get("preview"):
            push(remote, tmp_path, "02 - Areas/Финансы/Бюджет.md", "# Бюджет\n\nсм. [[Черновик]]\n")
        return real(*args, **kwargs)

    monkeypatch.setattr(notes_service, "rename_note", obsidian_pushes_first)
    assert "read-only" in tool_error(mcp_server.move_note, "05 - Fleeting/Черновик.md", "05 - Fleeting/Чистовик.md", ctx=ctx)
    assert "[[Черновик]]" in vh.remote_file(remote, "02 - Areas/Финансы/Бюджет.md", tmp_path)
    assert "05 - Fleeting/Черновик.md" in files(remote)


def test_move_note_refuses_a_target_that_differs_from_an_existing_note_only_by_case(owner, ctx, remote):
    """On the Linux server both files would exist; in the owner's Windows clone they collide."""
    before = files(remote)
    assert "уже есть" in tool_error(mcp_server.move_note, "00 - Maps of content/Университет.md",
                                    "01 - Projects/🚀 Активные/second brain.md", ctx=ctx)
    assert "уже есть" in tool_error(mcp_server.move_note, "00 - Maps of content/Университет.md",
                                    "01 - projects/🚀 активные/SECOND BRAIN.md", ctx=ctx)
    assert files(remote) == before


def test_names_resolve_like_obsidian_whatever_the_file_system(tmp_path):
    """notes_service.disk_rel decides by the directory listing, not by the file system's own case rules:
    the Linux server must behave like the owner's Windows clone (where the tests run)."""
    (tmp_path / "Maps" / "Sub").mkdir(parents=True)
    (tmp_path / "Maps" / "Note.md").write_text("x", encoding="utf-8")
    nfd = unicodedata.normalize("NFD", "Йод.md")
    (tmp_path / "Maps" / nfd).write_text("x", encoding="utf-8")
    resolve = lambda rel: notes_service.disk_rel(tmp_path, rel)
    assert resolve("Maps/Note.md") == "Maps/Note.md"
    assert resolve("maps/NOTE.md") == "Maps/Note.md"                 # a «new» name that is an existing note
    assert resolve("MAPS/sub/New.md") == "Maps/Sub/New.md"           # a new note adopts the existing folders
    assert resolve("maps/йод.md") == f"Maps/{nfd}"                   # NFD on disk, other case in the request
    assert resolve("Other/New.md") == "Other/New.md"                 # really new: as given
    assert resolve("Maps/Note.md/x.md") == "Maps/Note.md/x.md"       # a file is not a folder


def test_create_and_move_cannot_make_a_case_twin_of_a_note_or_folder(owner, ctx, remote, tmp_path):
    """Round-2 review: `second brain.md` next to `Second Brain.md` is fine on the Linux server, but in the
    owner's Windows clone the pull would put the new text into the existing note."""
    before = files(remote)
    assert "уже есть" in tool_error(mcp_server.create_note, "second brain", ctx=ctx, folder="01 - Projects/🚀 Активные")
    assert "уже есть" in tool_error(mcp_server.create_note, "SECOND BRAIN", ctx=ctx, folder="01 - projects/🚀 активные",
                                    content=DAILY)
    assert files(remote) == before
    made = mcp_server.create_note("Новая", ctx=ctx, folder="01 - projects")
    assert made["path"] == "01 - Projects/Новая.md" and made["path"] in files(remote)
    moved = mcp_server.move_note(made["path"], "00 - maps of content/Новая.md", ctx=ctx)
    assert moved["path"] == "00 - Maps of content/Новая.md"
    narrow = Ctx(ApiToken.create_for(owner, name="c", scopes=["claude"], write_paths=["05 - Fleeting"])[1])
    mcp_server.create_note("Первая", ctx=narrow, folder="05 - Fleeting")
    assert mcp_server.create_note("Узкая", ctx=narrow, folder="05 - FLEETING")["path"] == "05 - Fleeting/Узкая.md"
    assert not [name for name in files(remote) if name.startswith(("01 - projects", "00 - maps", "05 - FLEETING"))]


SECRET = "02 - Areas/Счёт Йод"                  # «ё», «Й» differ between NFC and NFD


@pytest.mark.parametrize("spell", [lambda text: unicodedata.normalize("NFD", text), str.upper, str.lower,
                                   lambda text: unicodedata.normalize("NFD", text).upper()])
def test_read_only_folder_in_nfd_or_another_case(owner, ctx, settings, remote, tmp_path, spell):
    budget = f"{SECRET}/Бюджет.md"
    push(remote, tmp_path, budget, "# Бюджет\n\nзарплата\n")
    settings.MCP_READONLY_FOLDERS = [SECRET]
    sha, variant = notes_service.sha("# Бюджет\n\nзарплата\n"), spell(budget)[:-3] + ".md"
    assert variant != budget
    for attempt in (lambda: mcp_server.edit_note(variant, [{"old_text": "зарплата", "new_text": "x"}], sha, ctx=ctx),
                    lambda: mcp_server.append_to_note(variant, "x", ctx=ctx),
                    lambda: mcp_server.update_note(variant, "x", sha, ctx=ctx),
                    lambda: mcp_server.move_note(variant, "05 - Fleeting/Б.md", ctx=ctx),
                    lambda: mcp_server.move_note(NOTE, variant[:-3] + " 2.md", ctx=ctx),
                    lambda: mcp_server.archive_note(variant, ctx=ctx),
                    lambda: mcp_server.create_note("Новая", ctx=ctx, folder=spell(SECRET))):
        assert "read-only" in tool_error(attempt)
    assert [name for name in files(remote) if "Areas" in name] == [budget]
    assert vh.remote_file(remote, budget, tmp_path) == "# Бюджет\n\nзарплата\n"


def test_owner_queued_site_saves_are_not_blocked_by_claudes_rights(owner, ctx, settings, remote, tmp_path):
    """Task tools re-read the tasks note first; that sync also sends the OWNER's offline saves from the site.
    They are not Claude's writes: a read-only folder must neither block them nor fail the task tool."""
    from core.models import VaultOutbox
    mcp_server.tasks_list(ctx=ctx)
    settings.MCP_READONLY_FOLDERS = ["02 - Areas/Финансы"]
    VaultOutbox.objects.create(user=owner, kind="note", op={"op": "save", "path": "02 - Areas/Финансы/Бюджет.md",
                                                            "content": "сохранено владельцем офлайн\n", "base_sha": None})
    assert mcp_server.task_update("t7k2m9", ctx=ctx, priority="low")["task"]["priority"] == "low"
    assert vh.remote_file(remote, "02 - Areas/Финансы/Бюджет.md", tmp_path) == "сохранено владельцем офлайн\n"
    assert not VaultOutbox.objects.filter(user=owner).exists()
    assert "read-only" in tool_error(mcp_server.append_to_note, "02 - Areas/Финансы/Бюджет.md", "x", ctx=ctx)


def test_new_write_tools_are_rate_limited_and_journaled(owner, ctx, settings, remote):
    from core.models import McpCallLog
    sha = mcp_server.read_note(NOTE, ctx=ctx)["sha"]
    settings.MCP_RATE_LIMIT_PER_MINUTE = 1
    before = commits(remote)
    for attempt in (lambda: mcp_server.edit_note(NOTE, [{"old_text": "Аудит", "new_text": "x"}], sha, ctx=ctx),
                    lambda: mcp_server.move_note(NOTE, "05 - Fleeting/SB.md", ctx=ctx),
                    lambda: mcp_server.task_update("t7k2m9", ctx=ctx, status="done")):
        assert "Rate limit" in tool_error(attempt)
    assert commits(remote) == before
    assert sorted(McpCallLog.objects.filter(detail="rate_limited").values_list("tool", flat=True)) == [
        "edit_note", "move_note", "task_update"]


def test_edit_note_is_fast_on_a_big_note_with_a_long_fragment(owner, ctx, remote, tmp_path):
    """The match count was quadratic (23 s for this input) while the vault lock was held."""
    import time
    rel, text = "05 - Fleeting/Длинная.md", "a" * 300_000 + "\n"
    push(remote, tmp_path, rel, text)
    started = time.monotonic()
    message = tool_error(mcp_server.edit_note, rel, [{"old_text": "a" * 150_000 + "b", "new_text": "x"}],
                         notes_service.sha(text), ctx=ctx)
    assert "0 times" in message and time.monotonic() - started < 8


def test_file_system_errors_and_temporary_task_ids_get_a_usable_message(owner, ctx, remote):
    before = files(remote)
    message = refused(mcp_server.create_note, "Заметка", ctx=ctx, folder="a" * 300)
    assert "file system" in message or "Недопустим" in message
    assert files(remote) == before
    mcp_server.tasks_list(ctx=ctx)
    assert "tasks_list again" in tool_error(mcp_server.task_update, "db-999999", ctx=ctx, status="done")
    assert tool_error(mcp_server.task_complete, "nope00", ctx=ctx) == "Задачи nope00 нет."        # as on main


VARIANTS = ["02 - Areas/Финансы/Бюджет.md", "02 - areas/ФИНАНСЫ/Бюджет.md", " 02 - Areas/Финансы/Бюджет.md",
            "/02 - Areas/Финансы/Бюджет.md", "02 - Areas//Финансы/Бюджет.md", "02 - Areas/./Финансы/Бюджет.md",
            "02 - Areas\\Финансы\\Бюджет.md", "05 - Fleeting/../02 - Areas/Финансы/Бюджет.md",
            "02 - Areas/Финансы./Бюджет.md", "02 - Areas/Финансы /Бюджет.md", "02 - Areas/Финансы/Бюджет.md ",
            "02 - Areas/Финансы/Бюджет.MD", unicodedata.normalize("NFD", "02 - Areas/Финансы/Бюджет.md")]


@pytest.mark.parametrize("variant", VARIANTS)
def test_no_spelling_of_a_path_writes_into_a_read_only_folder(owner, ctx, settings, remote, tmp_path, variant):
    budget = "02 - Areas/Финансы/Бюджет.md"
    push(remote, tmp_path, budget, "# Бюджет\n\nзарплата\n")
    push(remote, tmp_path, "05 - Fleeting/Черновик.md", "# Черновик\n")
    settings.MCP_READONLY_FOLDERS = ["02 - Areas/Финансы"]
    sha, edit = notes_service.sha("# Бюджет\n\nзарплата\n"), [{"old_text": "зарплата", "new_text": "x"}]
    for attempt in (lambda: mcp_server.edit_note(variant, edit, sha, ctx=ctx),
                    lambda: mcp_server.append_to_note(variant, "x", ctx=ctx),
                    lambda: mcp_server.update_note(variant, "x", sha, ctx=ctx),
                    lambda: mcp_server.move_note(variant, "05 - Fleeting/Б.md", ctx=ctx),
                    lambda: mcp_server.move_note("05 - Fleeting/Черновик.md", variant, ctx=ctx),
                    lambda: mcp_server.archive_note(variant, ctx=ctx),
                    lambda: mcp_server.create_note("Новая", ctx=ctx, folder=variant.rsplit("Бюджет", 1)[0])):
        try:
            attempt()
        except mcp_server.ToolError as error:
            assert "Internal error" not in str(error)
    inside = sorted(name for name in files(remote)
                    if unicodedata.normalize("NFC", name).casefold().startswith("02 - areas/финансы/"))
    assert inside == [budget] and vh.remote_file(remote, budget, tmp_path) == "# Бюджет\n\nзарплата\n"


def test_write_rights_are_checked_again_on_the_paths_really_changed(owner, ctx, settings, remote, tmp_path, monkeypatch):
    """Last line of defence (vault_writer.CHANGE_GUARD): even if a tool's own check were fooled by some
    spelling of a path, nothing outside the token's rights is committed, and the clone stays clean."""
    budget = "02 - Areas/Финансы/Бюджет.md"
    push(remote, tmp_path, budget, "# Бюджет\n\nзарплата\n")
    settings.MCP_READONLY_FOLDERS = ["02 - Areas/Финансы"]
    before, real_clean = commits(remote), mcp_server._clean
    # simulate a normalisation bug: the request names a writable note, the service is handed the protected one
    monkeypatch.setattr(mcp_server, "_clean", lambda path, md=True: budget if md else "02 - Areas/Финансы")
    sha = notes_service.sha("# Бюджет\n\nзарплата\n")
    for attempt in (lambda: mcp_server.append_to_note(NOTE, "x", ctx=ctx),
                    lambda: mcp_server.update_note(NOTE, "x", sha, ctx=ctx),
                    lambda: mcp_server.edit_note(NOTE, [{"old_text": "зарплата", "new_text": "x"}], sha, ctx=ctx)):
        assert "read-only" in tool_error(attempt)
    assert commits(remote) == before and vh.remote_file(remote, budget, tmp_path) == "# Бюджет\n\nзарплата\n"
    from core.paths import get_user_paths
    clone = get_user_paths(owner)["notes_dir"]                     # the refused change was dropped from the clone too
    assert vh.git(clone, "status", "--porcelain").stdout.strip() == ""
    assert (tmp_path / "app" / "obsidian_data").exists() and str(tmp_path) in str(clone)


def test_move_note_with_base_sha_refuses_a_note_changed_meanwhile(owner, ctx, remote, tmp_path):
    note = mcp_server.read_note(NOTE, ctx=ctx)
    push(remote, tmp_path, NOTE, note["content"] + "правка из Obsidian\n")
    assert "Conflict" in tool_error(mcp_server.move_note, NOTE, "05 - Fleeting/SB.md", ctx=ctx, base_sha=note["sha"])
    assert "правка из Obsidian" in vh.remote_file(remote, NOTE, tmp_path)
    fresh = mcp_server.read_note(NOTE, ctx=ctx)["sha"]
    assert mcp_server.move_note(NOTE, "05 - Fleeting/SB.md", ctx=ctx, base_sha=fresh)["path"] == "05 - Fleeting/SB.md"
    assert "правка из Obsidian" in vh.remote_file(remote, "05 - Fleeting/SB.md", tmp_path)


def test_move_and_archive_refuse_the_tasks_note(owner, ctx, remote):
    """Moving it away would leave the site with an empty task list (archive_note did that on main)."""
    before = files(remote)
    assert "tasks note" in tool_error(mcp_server.move_note, vh.TASKS_NOTE, "05 - Fleeting/Задачи.md", ctx=ctx)
    assert "tasks note" in tool_error(mcp_server.archive_note, vh.TASKS_NOTE, ctx=ctx)
    assert files(remote) == before and len(mcp_server.tasks_list(ctx=ctx, status="all")["tasks"]) == 5


def test_offline_error_does_not_promise_a_queue(owner, ctx, monkeypatch):
    """The site's own text says «saved to the queue»; the connector queues nothing."""
    from core import vault_writer
    mcp_server.read_note(NOTE, ctx=ctx)

    def offline(self):
        raise vault_writer.VaultError("offline", "Нет связи с GitHub — изменение сохранено в очередь и будет отправлено позже.")
    monkeypatch.setattr(vault_writer.VaultRepo, "pull", offline)
    message = tool_error(mcp_server.append_to_note, NOTE, "x", ctx=ctx)
    assert "nothing was written" in message and "очеред" not in message


def test_archive_note_still_works_and_checks_relinked_notes_inside_the_lock(owner, ctx, settings, remote, tmp_path, monkeypatch):
    push(remote, tmp_path, "05 - Fleeting/Черновик.md", "# Черновик\n")
    settings.MCP_READONLY_FOLDERS = ["02 - Areas/Финансы"]
    real = notes_service.rename_note

    def obsidian_pushes_first(*args, **kwargs):
        if not kwargs.get("preview"):       # a path link: the archive keeps the name, so only such links are rewritten
            push(remote, tmp_path, "02 - Areas/Финансы/Бюджет.md", "# Бюджет\n\nсм. [[05 - Fleeting/Черновик]]\n")
        return real(*args, **kwargs)

    monkeypatch.setattr(notes_service, "rename_note", obsidian_pushes_first)
    assert "read-only" in tool_error(mcp_server.archive_note, "05 - Fleeting/Черновик.md", ctx=ctx)
    assert "05 - Fleeting/Черновик.md" in files(remote)
    assert "[[05 - Fleeting/Черновик]]" in vh.remote_file(remote, "02 - Areas/Финансы/Бюджет.md", tmp_path)
    monkeypatch.setattr(notes_service, "rename_note", real)
    settings.MCP_READONLY_FOLDERS = []
    out = mcp_server.archive_note("05 - Fleeting/Черновик.md", ctx=ctx)
    assert out == {"path": "07 - Archives/05 - Fleeting/Черновик.md", "archived_from": "05 - Fleeting/Черновик.md",
                   "links_updated": ["02 - Areas/Финансы/Бюджет.md"]}


# --------------------------------------------------------------------------- А5 task_update

def task_line(remote, tmp_path, task_id):
    return next(line for line in vh.remote_file(remote, vh.TASKS_NOTE, tmp_path).splitlines() if f"🆔 {task_id}" in line)


def test_task_update_changes_only_the_given_fields(owner, ctx, remote, tmp_path):
    mcp_server.tasks_list(ctx=ctx)
    assert task_line(remote, tmp_path, "t7k2m9") == "- [ ] Сдать лабу по физике 📅 2026-11-14 ⏫ #university ➕ 2026-11-11 🆔 t7k2m9"
    out = mcp_server.task_update("t7k2m9", ctx=ctx, due="2026-12-31")
    assert out["task"]["due"] == "2026-12-31" and out["task"]["text"] == "Сдать лабу по физике"
    assert task_line(remote, tmp_path, "t7k2m9") == "- [ ] Сдать лабу по физике 📅 2026-12-31 ⏫ #university ➕ 2026-11-11 🆔 t7k2m9"
    out = mcp_server.task_update("t7k2m9", ctx=ctx, due="")                                   # "" removes the due date
    assert out["task"]["due"] is None
    assert task_line(remote, tmp_path, "t7k2m9") == "- [ ] Сдать лабу по физике ⏫ #university ➕ 2026-11-11 🆔 t7k2m9"
    out = mcp_server.task_update("t7k2m9", ctx=ctx, text="Сдать  лабу по оптике", priority="low")
    assert (out["task"]["text"], out["task"]["priority"], out["task"]["status"]) == ("Сдать лабу по оптике", "low", "open")
    line = task_line(remote, tmp_path, "t7k2m9")
    assert line.startswith("- [ ] Сдать лабу по оптике ") and "⏫" not in line and "#university" in line and "📅" not in line
    assert "Личный текст владельца — не трогать." in vh.remote_file(remote, vh.TASKS_NOTE, tmp_path)


def test_task_update_closes_and_reopens(owner, ctx, remote, tmp_path):
    mcp_server.tasks_list(ctx=ctx)
    done = mcp_server.task_update("t7k2m9", ctx=ctx, status="done")
    assert done["task"]["status"] == "done" and task_line(remote, tmp_path, "t7k2m9").startswith("- [x] Сдать лабу")
    again = mcp_server.task_update("t7k2m9", ctx=ctx, status="open")
    assert again["task"]["status"] == "open" and again["task"]["state"] == "todo"
    line = task_line(remote, tmp_path, "t7k2m9")
    assert line.startswith("- [ ] Сдать лабу по физике 📅 2026-11-14") and "✅" not in line
    assert [t["id"] for t in mcp_server.tasks_list(ctx=ctx)["tasks"]].count("t7k2m9") == 1


def test_task_update_open_keeps_an_in_progress_task_as_it_is(owner, ctx, remote, tmp_path):
    mcp_server.tasks_list(ctx=ctx)
    before = commits(remote)
    out = mcp_server.task_update("a1b2c3", ctx=ctx, status="open")
    assert (out["task"]["status"], out["task"]["state"]) == ("open", "in_progress")
    assert task_line(remote, tmp_path, "a1b2c3").startswith("- [/] Дописать отчёт") and commits(remote) == before


def test_task_tools_decide_on_the_note_not_on_a_stale_cache(owner, ctx, remote, tmp_path):
    """The task was closed and re-dated in Obsidian after Claude listed it: the call must really re-open it."""
    mcp_server.tasks_list(ctx=ctx)
    tasks = vh.remote_file(remote, vh.TASKS_NOTE, tmp_path)
    old = "- [ ] Сдать лабу по физике 📅 2026-11-14 ⏫ #university ➕ 2026-11-11 🆔 t7k2m9"
    push(remote, tmp_path, vh.TASKS_NOTE, tasks.replace(old, old.replace("- [ ]", "- [x]").replace("11-14", "11-20")))
    out = mcp_server.task_update("t7k2m9", ctx=ctx, status="open", due="2026-11-14")
    assert (out["task"]["status"], out["task"]["due"]) == ("open", "2026-11-14")
    assert task_line(remote, tmp_path, "t7k2m9").startswith("- [ ] Сдать лабу по физике 📅 2026-11-14")
    tasks = vh.remote_file(remote, vh.TASKS_NOTE, tmp_path)                   # …and task_complete sees Obsidian's edit too
    push(remote, tmp_path, vh.TASKS_NOTE, tasks.replace("- [x] Купить книги", "- [ ] Купить книги"))
    assert mcp_server.task_complete("zz9yy8", ctx=ctx)["task"]["status"] == "done"
    assert task_line(remote, tmp_path, "zz9yy8").startswith("- [x] Купить книги")


def test_task_update_errors_write_nothing(owner, ctx, settings, remote):
    mcp_server.tasks_list(ctx=ctx)
    before = commits(remote)
    assert "nope00" in tool_error(mcp_server.task_update, "nope00", ctx=ctx, status="done")
    assert "YYYY-MM-DD" in tool_error(mcp_server.task_update, "t7k2m9", ctx=ctx, due="завтра")
    assert "Nothing" in tool_error(mcp_server.task_update, "t7k2m9", ctx=ctx)
    assert "text" in tool_error(mcp_server.task_update, "t7k2m9", ctx=ctx, text="  ")
    assert "text" in tool_error(mcp_server.task_update, "t7k2m9", ctx=ctx, text="x" * 256)
    assert "priority" in tool_error(mcp_server.task_update, "t7k2m9", ctx=ctx, priority="asap")
    assert "status" in tool_error(mcp_server.task_update, "t7k2m9", ctx=ctx, status="deleted")
    settings.MCP_READONLY_FOLDERS = ["01 - Projects"]
    assert "read-only" in tool_error(mcp_server.task_update, "t7k2m9", ctx=ctx, status="done")
    assert commits(remote) == before


# --------------------------------------------------------------------------- А6 journal page, instructions

def test_claude_log_page_shows_the_new_tools(owner, ctx, client, remote):
    mcp_server.tasks_list(ctx=ctx)
    sha = mcp_server.read_note(NOTE, ctx=ctx)["sha"]
    mcp_server.edit_note(NOTE, [{"old_text": "Аудит", "new_text": "Проверка"}], sha, ctx=ctx)
    mcp_server.move_note(NOTE, "05 - Fleeting/SB.md", ctx=ctx)
    mcp_server.task_update("t7k2m9", ctx=ctx, priority="low")
    client.force_login(owner)
    html = client.get("/claude-log/").content.decode()
    for tool in ("edit_note", "move_note", "task_update"):
        assert f"<code>{tool}</code>" in html
    assert "05 - Fleeting/SB.md" in html                          # where the note went


def test_instructions_and_docs_name_every_tool():
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[2] / "docs" / "CLAUDE_CONNECTOR.md").read_text(encoding="utf-8")
    for tool in TOOLS:
        assert f"`{tool}`" in doc, tool
    for tool in TOOLS:                                            # all 16, the sudoku ones too
        assert tool in mcp_server.INSTRUCTIONS, tool


TOOLS = ["search_notes", "read_note", "list_notes", "create_note", "append_to_note", "update_note", "edit_note",
         "move_note", "archive_note", "tasks_list", "task_add", "task_update", "task_complete",
         "sudoku_games", "sudoku_game", "sudoku_stats"]                    # the sudoku section (sudoku/mcp_tools.py)


# --------------------------------------------------------------------------- real server + SDK client

def test_tool_list_and_schemas_over_http(server_url, raw):
    async def scenario(client):
        return (await client.list_tools()).tools

    tools = {t.name: t for t in run_async(_session(server_url, raw, scenario))}
    assert sorted(tools) == sorted(TOOLS) and "delete_note" not in tools
    # old callers: the original required arguments did not change, every new argument is optional
    required = {name: sorted(tool.input_schema.get("required", [])) for name, tool in tools.items()}
    assert required == {
        "search_notes": ["query"], "read_note": ["path"], "list_notes": [], "create_note": ["title"],
        "append_to_note": ["path", "text"], "update_note": ["base_sha", "content", "path"], "archive_note": ["path"],
        "tasks_list": [], "task_add": ["text"], "task_complete": ["task_id"],
        "edit_note": ["base_sha", "edits", "path"], "move_note": ["new_path", "path"], "task_update": ["task_id"],
        "sudoku_games": [], "sudoku_game": ["game_id"], "sudoku_stats": []}
    # arguments of the 10 original tools as on main: all still there; only these optional ones were added
    old = {"search_notes": {"query", "limit"}, "read_note": {"path"}, "list_notes": {"folder", "recent", "limit"},
           "create_note": {"title", "folder", "content", "tags"}, "append_to_note": {"path", "text"},
           "update_note": {"path", "content", "base_sha"}, "archive_note": {"path", "base_sha"},
           "tasks_list": {"status", "limit"}, "task_add": {"text", "due", "priority", "tags"},
           "task_complete": {"task_id"}}
    added = {name: set(tools[name].input_schema["properties"]) - args for name, args in old.items()}
    assert all(args <= set(tools[name].input_schema["properties"]) for name, args in old.items())
    assert {name: extra for name, extra in added.items() if extra} == {
        "create_note": {"note_type", "status", "moc", "aliases"}, "append_to_note": {"heading"}}
    edit = tools["edit_note"].input_schema
    assert "old_text" in str(edit) and "new_text" in str(edit)           # the model sees the shape of one edit
    for tool in tools.values():
        assert tool.description and len(tool.description) < 600, tool.name


def test_full_scenario_over_http(server_url, raw, remote, tmp_path):
    """Part 4.3: every write tool in a row through the real SDK client; the vault history stays clean."""
    rel, renamed = "06 - Daily/2026-12-25.md", "06 - Daily/Дневник 2026-12-25.md"
    push(remote, tmp_path, "00 - Maps of content/Дневник (MOC).md", "# Дневник\n\n- [[2026-12-25]]\n")
    start = commits(remote)

    async def scenario(client):
        async def call(tool, **args):
            result = await client.call_tool(tool, args)
            assert not result.is_error, (tool, result.content)
            return result.structured_content

        out = {"create": await call("create_note", title="2026-12-25", folder="06 - Daily", content=DAILY)}
        out["append"] = await call("append_to_note", path=rel, text="- обед", heading="Сделано")
        sha = (await call("read_note", path=rel))["sha"]
        out["edit"] = await call("edit_note", path=rel, base_sha=sha,
                                 edits=[{"old_text": "- вечер", "new_text": "- вечер: отчёт"}])
        bad = await client.call_tool("edit_note", {"path": rel, "base_sha": sha, "edits": [{"old_text": "x", "new_text": "y"}]})
        out["stale_edit_is_error"] = bad.is_error and "Conflict" in str(bad.content)
        out["move"] = await call("move_note", path=rel, new_path=renamed, base_sha=out["edit"]["sha"])
        out["moc"] = (await call("read_note", path="00 - Maps of content/Дневник (MOC).md"))["content"]
        out["archive"] = await call("archive_note", path=renamed)
        out["task"] = (await call("task_add", text="Проверить коннектор v2", due="2026-12-26"))["task"]
        task_id = out["task"]["id"]
        out["due"] = (await call("task_update", task_id=task_id, due="2026-12-31"))["task"]
        out["done"] = (await call("task_complete", task_id=task_id))["task"]
        out["reopened"] = (await call("task_update", task_id=task_id, status="open"))["task"]
        out["open_ids"] = [t["id"] for t in (await call("tasks_list"))["tasks"]]
        return out

    out = run_async(_session(server_url, raw, scenario))
    archived = f"07 - Archives/{renamed}"
    assert out["create"]["path"] == rel and out["stale_edit_is_error"]
    assert out["move"] == {"path": renamed, "moved_from": rel, "links_updated": ["00 - Maps of content/Дневник (MOC).md"]}
    assert "[[Дневник 2026-12-25]]" in out["moc"]
    assert out["archive"]["path"] == archived
    assert vh.remote_file(remote, archived, tmp_path) == DAILY.replace("- утро\n", "- утро\n- обед\n").replace(
        "- вечер\n", "- вечер: отчёт\n")
    assert rel not in files(remote) and renamed not in files(remote)
    # the bare link follows the rename; the archive move keeps the name, so the link still resolves
    assert vh.remote_file(remote, "00 - Maps of content/Дневник (MOC).md", tmp_path) == "# Дневник\n\n- [[Дневник 2026-12-25]]\n"
    assert (out["due"]["due"], out["done"]["status"], out["reopened"]["status"]) == ("2026-12-31", "done", "open")
    assert out["open_ids"].count(out["task"]["id"]) == 1
    tasks = vh.remote_file(remote, vh.TASKS_NOTE, tmp_path)
    assert tasks.count("Проверить коннектор v2") == 1 and "- [ ] Проверить коннектор v2 📅 2026-12-31" in tasks
    # exactly one commit per write (the refused edit wrote nothing), all by the site's single writer
    log = vh.remote_log(remote)[: commits(remote) - start]
    task_id = out["task"]["id"]
    assert [subject for _author, subject in log] == [
        f"tasks: update {task_id}", f"tasks: update {task_id}", f"tasks: update {task_id}",
        "tasks: add Проверить коннектор v2",
        f"notes: rename {renamed} → {archived} via site", f"notes: rename {rel} → {renamed} via site",
        f"notes: edit {rel} via site", f"claude: append to {rel}", f"notes: create {rel} via site"]
    assert all(author == "Second Brain" for author, _subject in log)
    tools = list(McpCallLog.objects.order_by("id").values_list("tool", "ok"))
    assert ("edit_note", False) in tools and ("move_note", True) in tools and ("task_update", True) in tools
