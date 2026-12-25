"""manage.py sudoku_load_pool — load the puzzles shipped in sudoku/data/pool.json.

Safe to repeat: puzzles that are already in the database are skipped.
"""
from django.core.management.base import BaseCommand

from sudoku import pool


class Command(BaseCommand):
    help = "Load the bundled sudoku puzzles into the database."

    def handle(self, *args, **options):
        added = pool.load_pool()
        self.stdout.write(f"added {added} puzzle(s); free per level: {pool.free_counts()}")
