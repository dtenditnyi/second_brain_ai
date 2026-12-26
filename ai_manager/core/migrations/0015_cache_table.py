"""Table of the shared database cache (settings.CACHES → ``sb_cache``): login / 2FA failure counters
and capture client ids must be common to every gunicorn worker (security review, connector-v2 Б4).

Created here, so ``migrate`` (entrypoint, update-all, start.ps1, tests) is the only deploy step.
The table name is explicit: the table exists whatever cache backend the current settings select.
"""
from django.core.management import call_command
from django.db import migrations

TABLE = "sb_cache"


def create(apps, schema_editor):
    call_command("createcachetable", TABLE, database=schema_editor.connection.alias, verbosity=0)


def drop(apps, schema_editor):
    schema_editor.execute(f"DROP TABLE IF EXISTS {schema_editor.quote_name(TABLE)}")


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0014_mcp_connector'),
    ]

    operations = [
        migrations.RunPython(create, drop),
    ]
