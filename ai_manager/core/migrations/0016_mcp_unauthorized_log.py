"""McpCallLog.user becomes optional: requests to /mcp refused for a missing or wrong token are
journaled without a user (connector-v2 Б5)."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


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
    ]
