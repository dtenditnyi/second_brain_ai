"""manage.py sudoku_load_pool — load the puzzles shipped in sudoku/data/pool.json.

Safe to repeat: puzzles that are already in the database are skipped.

    manage.py sudoku_load_pool --replace

also removes the unplayed puzzles of an older stock first (those that do not fit the current rules of their
level, e.g. an «easy» grid with 24 givens). Puzzles that were given to a game, and the games, stay.
"""
from django.core.management.base import BaseCommand

from sudoku import pool


class Command(BaseCommand):
    help = "Load the bundled sudoku puzzles into the database."

    def add_arguments(self, parser):
        parser.add_argument("--replace", action="store_true", help="first delete unplayed puzzles that do not fit their level")

    def handle(self, *args, **options):
        if options["replace"]:
            self.stdout.write(f"removed {pool.drop_outdated()} outdated unplayed puzzle(s)")
        added = pool.load_pool()
        self.stdout.write(f"added {added} puzzle(s); free per level: {pool.free_counts()}")
