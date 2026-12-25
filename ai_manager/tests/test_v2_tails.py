"""Phase Б of docs/specs/connector-v2-prompt.md: leftovers of the security review
(docs/security/REVIEW.md) and of the audit report (docs/audit/REPORT.md, R4.5 / R5.5)."""
import datetime

import pytest
from django.utils import timezone

from core import dataview, render, vault_index
from core.models import ApiCallLog, ApiToken
from tests import vault_helpers as vh
from tests.acceptance.test_round4 import real_git, remote, vuser  # noqa: F401
from tests.test_api_contract import Api, bot  # noqa: F401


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
