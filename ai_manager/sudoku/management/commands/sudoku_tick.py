"""manage.py sudoku_tick — one round of the sudoku scheduler; safe to run as often as you like.

Loads the bundled puzzles into an empty database, tops the stock up (at most 10 s of generation a round),
analyses finished games that still wait for it, writes the weekly note when it is due.
The compose service `sudoku-scheduler` runs it with `--loop TASKS_SYNC_INTERVAL` as one long-lived process.
"""
import argparse
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from sudoku import pool, reports, services
from sudoku.models import SudokuPuzzle

GENERATE_SECONDS = 10


class Command(BaseCommand):
    help = "Sudoku: stock of puzzles, analyses, the weekly report."
    requires_system_checks = []          # the checks import the URLconf → core.views → the embedding model

    def add_arguments(self, parser):
        parser.add_argument("--loop", type=int, default=0, metavar="SECONDS", help="keep running, one round every SECONDS")
        parser.add_argument("--max-iterations", type=int, default=0, help=argparse.SUPPRESS)

    def handle(self, *args, **options):
        if not options["loop"]:
            return self._once()
        iteration = 0
        while True:
            close_old_connections()
            try:
                self._once()
            except Exception as error:   # keep the scheduler alive; the next round tries again
                self.stderr.write(f"sudoku round failed: {type(error).__name__}: {error}")
            iteration += 1
            if options["max_iterations"] and iteration >= options["max_iterations"]:
                return
            time.sleep(options["loop"])

    def _once(self):
        if not SudokuPuzzle.objects.exists():
            self.stdout.write(f"sudoku: loaded {pool.load_pool()} bundled puzzles")
        if any(count < pool.POOL_MIN for count in pool.free_counts().values()):
            self.stdout.write(f"sudoku: generated {pool.fill_pool(pool.POOL_MIN, GENERATE_SECONDS)}")
        services.ensure_analyses(limit=20)
        written = reports.run_reports(self.stderr.write)
        if written:
            self.stdout.write(f"sudoku: weekly notes written: {written}")
