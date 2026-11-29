"""Find vault URLs saved before the https-only check (security review S-1) and clean them up.

    manage.py check_vault_urls          list accounts with a bad URL (changes nothing)
    manage.py check_vault_urls --fix    clear those URLs, delete the local clone and the vector index

A bad URL (file://, a local path …) could have cloned ANOTHER user's vault into this account's folder.
"""
import os

from django.core.management.base import BaseCommand

from core.git_sync import validate_repo_url
from core.models import UserSettings
from core.paths import get_user_paths


class Command(BaseCommand):
    help = "List (and with --fix remove) vault URLs that are not plain https:// remotes."

    def add_arguments(self, parser):
        parser.add_argument("--fix", action="store_true", help="clear bad URLs, delete their clones and indexes")

    def handle(self, *args, fix=False, **options):
        bad = []
        for row in UserSettings.objects.select_related("user").exclude(github_repo_url=""):
            try:
                clean = validate_repo_url(row.github_repo_url)
            except ValueError:
                bad.append(row)
                continue
            if clean != row.github_repo_url:      # e.g. HTTPS://GitHub.com/… saved before the fix: token not attached
                self.stdout.write(f"NORMALISE: user={row.user.username} {row.github_repo_url!r} → {clean!r}")
                if fix:
                    UserSettings.objects.filter(pk=row.pk).update(github_repo_url=clean)
        if not bad:
            self.stdout.write("OK: every stored vault URL is an https:// remote.")
            return
        for row in bad:
            self.stdout.write(f"BAD: user={row.user.username} (id {row.user_id}) url={row.github_repo_url!r}")
            if not fix:
                continue
            paths = get_user_paths(row.user)
            if os.path.isdir(paths["notes_dir"]):
                from core.vault_writer import remove_tree
                remove_tree(paths["notes_dir"])
            try:
                import chromadb
                from core import rag_engine
                rag_engine.reset_chat_engine(row.user_id)
                chromadb.PersistentClient(path=rag_engine.DB_DIR).delete_collection(paths["collection_name"])
            except Exception as error:      # no collection yet is fine
                self.stdout.write(f"  index: {type(error).__name__}")
            UserSettings.objects.filter(pk=row.pk).update(github_repo_url="", tasks_last_sync=None)
            self.stdout.write("  fixed: URL cleared, local clone and index deleted.")
        if fix:
            self.stdout.write("Restart the site so its workers drop cached indexes: docker compose restart web mcp")
        else:
            self.stdout.write("Run with --fix to clean up. Also review whether these accounts should exist.")
