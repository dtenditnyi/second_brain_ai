"""Conveniences: «Автоудаление заметок» is on by default and for everyone who already has settings; «Автозавершение» is new."""
from django.db import migrations, models


def turn_on(apps, schema_editor):
    apps.get_model("sudoku", "SudokuSettings").objects.update(auto_remove_notes=True)


class Migration(migrations.Migration):

    dependencies = [
        ('sudoku', '0004_weekly_report'),
    ]

    operations = [
        migrations.AddField(
            model_name='sudokusettings',
            name='auto_complete',
            field=models.BooleanField(default=True),
        ),
        migrations.AlterField(
            model_name='sudokusettings',
            name='auto_remove_notes',
            field=models.BooleanField(default=True),
        ),
        migrations.RunPython(turn_on, migrations.RunPython.noop),
    ]
