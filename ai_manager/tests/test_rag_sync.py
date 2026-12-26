"""Connector-v2 Б8: the vector index follows the vault whoever changed it — the site, the REST API,
the MCP connector (another process), the tasks note, edits pulled from Obsidian — and never grows
duplicates. Real LlamaIndex + Chroma in a temp folder, offline embeddings (conftest), fake LLMs.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import chromadb
import pytest

from core import notes_service, rag_engine
from tests import vault_helpers as vh
from tests.acceptance.test_round4 import NOTE, real_git, remote, vuser  # noqa: F401
from tests.test_rag_engine import configured_user, fake_sync, llms, set_local_online  # noqa: F401

pytestmark = pytest.mark.django_db


def vectors(user):
    paths = rag_engine.get_user_paths(user)
    collection = rag_engine._collection(chromadb.PersistentClient(path=rag_engine.DB_DIR), paths["collection_name"])
    return collection.count()


def found(user, query="вопрос"):
    """{note path: indexed text} as the semantic search (MCP search_notes) sees it."""
    return {hit["path"]: hit["snippet"] for hit in rag_engine.semantic_search(user, query, top_k=50)}


def indexed(user):
    """{note path: whole indexed text} read from the collection (a search shows only 300 characters)."""
    paths = rag_engine.get_user_paths(user)
    root = Path(paths["notes_dir"]).resolve()
    data = rag_engine._collection(chromadb.PersistentClient(path=rag_engine.DB_DIR), paths["collection_name"]).get()
    texts = {}
    for text, meta in zip(data["documents"], data["metadatas"]):
        rel = Path(meta["file_path"]).resolve().relative_to(root).as_posix()
        texts[rel] = texts.get(rel, "") + text
    return texts


@pytest.fixture
def cloud(monkeypatch, llms, fake_sync):
    set_local_online(monkeypatch, False)


# --------------------------------------------------------------------------- no duplicates

def test_a_new_chat_session_does_not_insert_the_whole_vault_again(configured_user, cloud, note_writer):
    """Was: every new session (restart, provider change, any write) re-embedded and re-inserted every note."""
    note_writer(configured_user, "A", "alpha")
    note_writer(configured_user, "B", "beta")
    for _ in range(3):
        rag_engine.ask_second_brain("q", configured_user)
        assert vectors(configured_user) == 2
        rag_engine.reset_chat_engine(configured_user.id)


def test_an_index_built_before_the_manifest_is_rebuilt_once(configured_user, cloud, note_writer):
    """After the deploy the existing collection may hold duplicates and vectors of deleted notes."""
    note_writer(configured_user, "A", "alpha")
    note_writer(configured_user, "B", "beta")
    rag_engine.ask_second_brain("q", configured_user)
    paths = rag_engine.get_user_paths(configured_user)
    os.remove(rag_engine._manifest_file(paths))                       # the state of an old installation…
    rag_engine.reset_chat_engine()
    old = rag_engine._collection(chromadb.PersistentClient(path=rag_engine.DB_DIR), paths["collection_name"])
    from llama_index.core import SimpleDirectoryReader, VectorStoreIndex            # …with a duplicated note in it
    from llama_index.vector_stores.chroma import ChromaVectorStore
    index = VectorStoreIndex.from_vector_store(ChromaVectorStore(chroma_collection=old))
    for document in SimpleDirectoryReader(input_files=[os.path.join(paths["notes_dir"], "A.md")]).load_data():
        index.insert(document)
    assert vectors(configured_user) == 3
    assert rag_engine.sync_index(configured_user, limit=rag_engine.INDEX_SYNC_LIMIT) is None    # a search never rebuilds
    assert vectors(configured_user) == 3
    rag_engine.ask_second_brain("q", configured_user)                                            # the chat does, once
    assert vectors(configured_user) == 2 and rag_engine.sync_index(configured_user) == 0


# --------------------------------------------------------------------------- changes made outside the editor

def test_note_changed_on_disk_while_the_chat_session_is_alive(configured_user, cloud, note_writer):
    note_writer(configured_user, "A", "first version")
    note_writer(configured_user, "B", "beta stays")
    assert "first version" in rag_engine.ask_second_brain("q", configured_user)
    note_writer(configured_user, "A", "second version mentions Zanzibar")          # e.g. a pulled Obsidian edit
    os.remove(os.path.join(rag_engine.get_user_paths(configured_user)["notes_dir"], "B.md"))
    out = rag_engine.ask_second_brain("q", configured_user)
    assert "Zanzibar" in out and "first version" not in out and "beta stays" not in out
    assert vectors(configured_user) == 1


def test_edit_pushed_from_obsidian_reaches_the_index_after_any_pull(vuser, llms, monkeypatch, tmp_path, remote):
    """The scheduler (or any page) pulls; the chat session of the web worker is still cached."""
    set_local_online(monkeypatch, False)
    assert "Аудит" in rag_engine.ask_second_brain("что с аудитом?", vuser)
    phone = vh.clone(remote, tmp_path / "phone")
    vh.commit_and_push(phone, NOTE, vh.FIXTURE_VAULT[NOTE].replace("- [x] Аудит", "- [x] Ревизия Занзибара"))
    notes_service.read_note(vuser, "00 - Maps of content/Главная (Home).md")           # a pull, as the scheduler does
    out = rag_engine.ask_second_brain("что с аудитом?", vuser)
    assert "Ревизия Занзибара" in out and "- [x] Аудит" not in out
    assert "Ревизия Занзибара" in found(vuser)[NOTE]


def test_writes_of_the_site_api_and_tasks_are_searchable_at_once(vuser, llms, monkeypatch, remote):
    set_local_online(monkeypatch, False)
    rag_engine.ask_second_brain("q", vuser)                                              # the index exists
    before = vectors(vuser)
    raw = notes_service.read_note(vuser, NOTE)
    notes_service.save_note(vuser, NOTE, raw["content"] + "строка про Мадагаскар\n", raw["sha"])   # editor / REST / MCP
    assert NOTE in found(vuser) and "Мадагаскар" in indexed(vuser)[NOTE]
    from core import tasks_service
    tasks_service.add_task(vuser, "Купить билет на Мадейру")                             # tasks do not re-index themselves
    assert "Мадейру" not in indexed(vuser)[vh.TASKS_NOTE]
    assert vh.TASKS_NOTE in found(vuser) and "Мадейру" in indexed(vuser)[vh.TASKS_NOTE]   # the next search catches up
    notes_service.rename_note(vuser, NOTE, "05 - Fleeting/SB.md")
    hits = found(vuser)
    assert NOTE not in hits and "05 - Fleeting/SB.md" in hits and "Мадагаскар" in indexed(vuser)["05 - Fleeting/SB.md"]
    assert vectors(vuser) == before and rag_engine.sync_index(vuser) == 0                # in step, no duplicates


# --------------------------------------------------------------------------- the search path stays light

def test_search_catches_up_small_changes_only(configured_user, cloud, note_writer, monkeypatch):
    for name in ("A", "B", "C"):
        note_writer(configured_user, name, f"{name} old")
    assert found(configured_user) == {}                                    # no index yet: a search builds nothing
    rag_engine.ask_second_brain("q", configured_user)
    note_writer(configured_user, "A", "A new text")
    assert found(configured_user)["A.md"] == "A new text"
    monkeypatch.setattr(rag_engine, "INDEX_SYNC_LIMIT", 1)
    note_writer(configured_user, "B", "B new text")
    note_writer(configured_user, "C", "C new text")
    hits = found(configured_user)                                          # too much for a search: left to the chat
    assert hits["B.md"] == "B old" and hits["C.md"] == "C old"
    rag_engine.ask_second_brain("q", configured_user)
    assert found(configured_user) == {"A.md": "A new text", "B.md": "B new text", "C.md": "C new text"}


def test_manifest_is_tied_to_the_embedding_model(configured_user, cloud, note_writer, monkeypatch):
    note_writer(configured_user, "A", "alpha")
    rag_engine.ask_second_brain("q", configured_user)
    manifest = json.loads(Path(rag_engine._manifest_file(rag_engine.get_user_paths(configured_user))).read_text("utf-8"))
    assert manifest["model"] == rag_engine.EMBED_MODEL_NAME and list(manifest["files"]) == ["A.md"]
    monkeypatch.setattr(rag_engine, "EMBED_MODEL_NAME", "another/model")   # the collection is dropped and rebuilt…
    rag_engine.reset_chat_engine()
    rag_engine.ask_second_brain("q", configured_user)
    assert vectors(configured_user) == 1 and found(configured_user) == {"A.md": "alpha"}     # …and filled again


# --------------------------------------------------------------------------- several processes

def test_note_reindexed_by_another_process_is_visible_here(configured_user, cloud, note_writer, isolated_vault):
    """web ×2 workers and the MCP connector share one Chroma folder; a running process did not see
    what another one wrote until it was restarted."""
    note_writer(configured_user, "A", "first version")
    note_writer(configured_user, "B", "beta")
    assert "first version" in rag_engine.ask_second_brain("q", configured_user)          # this process holds a session
    note_writer(configured_user, "A", "written by the other process: Zanzibar")
    child = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("rag_child.py")), str(isolated_vault),
                            str(configured_user.id), "A.md"], capture_output=True, text=True, timeout=300,
                           cwd=Path(__file__).resolve().parents[1])
    assert "reindexed 1" in child.stdout, child.stderr[-2000:]
    assert found(configured_user) == {"A.md": "written by the other process: Zanzibar", "B.md": "beta"}
    out = rag_engine.ask_second_brain("q", configured_user)
    assert "Zanzibar" in out and "first version" not in out
    assert vectors(configured_user) == 2
