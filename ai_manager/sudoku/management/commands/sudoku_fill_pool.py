"""manage.py sudoku_fill_pool — generate puzzles until every level has enough free ones.

    manage.py sudoku_fill_pool --min 30 --seconds 600
"""
from django.core.management.base import BaseCommand

from sudoku import pool


class Command(BaseCommand):
    help = "Generate sudoku puzzles up to the minimum stock per level."

    def add_arguments(self, parser):
        parser.add_argument("--min", type=int, default=pool.POOL_MIN, help="free puzzles to keep per level")
        parser.add_argument("--seconds", type=float, default=600, help="time budget for this run")

    def handle(self, *args, **options):
        added = pool.fill_pool(options["min"], options["seconds"])
        self.stdout.write(f"generated {added}; free per level: {pool.free_counts()}")
