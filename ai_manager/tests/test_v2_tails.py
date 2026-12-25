"""Phase Б of docs/specs/connector-v2-prompt.md: leftovers of the security review
(docs/security/REVIEW.md) and of the audit report (docs/audit/REPORT.md, R4.5 / R5.5)."""
import datetime

import pytest
from django.utils import timezone

from core.models import ApiCallLog, ApiToken
from tests import vault_helpers as vh
from tests.acceptance.test_round4 import real_git, remote, vuser  # noqa: F401
from tests.test_api_contract import Api, bot  # noqa: F401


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
