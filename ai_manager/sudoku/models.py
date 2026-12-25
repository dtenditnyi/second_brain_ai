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
