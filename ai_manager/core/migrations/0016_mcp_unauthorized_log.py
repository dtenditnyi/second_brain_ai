"""McpCallLog.user becomes optional: requests to /mcp refused for a missing or wrong token are
journaled without a user (connector-v2 Б5)."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def drop_refused_rows(apps, schema_editor):
    """Reverse step: rows without a user cannot exist once the column is NOT NULL again."""
    apps.get_model("core", "McpCallLog").objects.filter(user__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0015_cache_table'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name='mcpcalllog',
            name='user',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    related_name='mcp_calls', to=settings.AUTH_USER_MODEL),
        ),
        # listed after the field change, so that on a rollback it runs BEFORE the column is made NOT NULL
        migrations.RunPython(migrations.RunPython.noop, drop_refused_rows),
    ]
