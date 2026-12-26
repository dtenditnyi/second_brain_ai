"""Sudoku data (docs/specs/sudoku.md, section 6). Games and moves live in the site database."""
from django.db import models

LEVEL_CHOICES = [("easy", "Лёгкий"), ("medium", "Средний"), ("hard", "Сложный"), ("expert", "Эксперт"),
                 ("master", "Мастер")]


class SudokuPuzzle(models.Model):
    """A ready puzzle from the pool. `solution` never leaves the server while a game is unfinished."""
    givens = models.CharField(max_length=81, unique=True)
    solution = models.CharField(max_length=81)
    level = models.CharField(max_length=10, choices=LEVEL_CHOICES, db_index=True)
    rating = models.IntegerField(default=0)
    hardest_technique = models.CharField(max_length=40)
    technique_counts = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.get_level_display()} #{self.pk}"


class SudokuSettings(models.Model):
    """Hints are off by default: a kind works only when both the main switch and its own flag are on.
    The two conveniences at the end are on by default and do not depend on the main switch."""
    user = models.OneToOneField("auth.User", on_delete=models.CASCADE, related_name="sudoku_settings")
    hints_enabled = models.BooleanField(default=False)
    highlight_errors = models.BooleanField(default=False)
    check_board = models.BooleanField(default=False)
    reveal_cell = models.BooleanField(default=False)
    next_step = models.BooleanField(default=False)
    auto_notes = models.BooleanField(default=False)
    auto_remove_notes = models.BooleanField(default=True)
    auto_complete = models.BooleanField(default=True)


class SudokuGame(models.Model):
    STATUS_CHOICES = [("active", "Идёт"), ("paused", "Пауза"), ("completed", "Решена"), ("abandoned", "Брошена")]
    UNFINISHED = ("active", "paused")

    user = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="sudoku_games")
    puzzle = models.OneToOneField(SudokuPuzzle, on_delete=models.PROTECT)       # a puzzle is never given twice
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active", db_index=True)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True, db_index=True)
    active_ms = models.BigIntegerField(default=0)                               # play time without pauses
    state = models.JSONField(default=dict)                                      # always = replay of the events
    settings = models.JSONField(default=dict)                                   # hint flags at the start: history only
    assisted = models.BooleanField(default=False)                               # a hint was used
    last_seq = models.IntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user"], condition=models.Q(status__in=["active", "paused"]),
                                               name="sudoku_one_unfinished_game")]

    @property
    def finished(self):
        return self.status not in self.UNFINISHED


class SudokuEvent(models.Model):
    """One action of the player. Rows are only ever added."""
    game = models.ForeignKey(SudokuGame, on_delete=models.CASCADE, related_name="events")
    seq = models.IntegerField()
    t_ms = models.BigIntegerField()
    type = models.CharField(max_length=12)
    cell = models.SmallIntegerField(null=True, blank=True)
    digit = models.SmallIntegerField(null=True, blank=True)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["game", "seq"], name="sudoku_event_seq")]
        ordering = ["seq"]


class SudokuAnalysis(models.Model):
    """What `sudoku.analysis` found in a finished game; recomputed when the analyser gets a newer version."""
    game = models.OneToOneField(SudokuGame, on_delete=models.CASCADE, related_name="analysis")
    version = models.IntegerField()
    metrics = models.JSONField(default=dict)
    findings = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)


class SudokuWeeklyReport(models.Model):
    """The weekly note that was written to the user's vault, with the numbers it was written from."""
    user = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="sudoku_reports")
    week_start = models.DateField()
    metrics = models.JSONField(default=dict)
    note_path = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "week_start"], name="sudoku_report_week")]
        ordering = ["week_start"]
