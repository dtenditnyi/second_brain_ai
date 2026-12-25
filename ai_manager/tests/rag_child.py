"""Helper for tests/test_rag_sync.py: «another process» (the MCP connector, the second gunicorn worker)
re-indexes notes of the same vault. usage: rag_child.py <base dir> <user id> <note.md> [...]"""
import os
import sys
import types

os.environ["DJANGO_SETTINGS_MODULE"] = "ai_manager.settings_test"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tests.conftest  # noqa: E402,F401  (installs the offline embedding stub)
import django  # noqa: E402

django.setup()

from core import paths, rag_engine  # noqa: E402

base = sys.argv[1]
rag_engine.BASE_DIR = paths.BASE_DIR = base
rag_engine.DB_DIR = os.path.join(base, "chroma_db")
print("reindexed", rag_engine.reindex_notes(types.SimpleNamespace(id=int(sys.argv[2])), changed=sys.argv[3:]))
