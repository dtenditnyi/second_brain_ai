"""The engine is plain Python; the whole app never talks to git, the network or an AI directly."""
import ast
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "sudoku"
FORBIDDEN_EVERYWHERE = {"git", "subprocess", "requests", "httpx", "httpx2", "urllib", "socket", "anthropic", "google",
                        "ollama", "llama_index", "openai", "torch", "chromadb"}
FORBIDDEN_CORE = {"core.rag_engine", "core.ai_providers", "core.agent", "core.git_sync", "core.ai_models"}


def imports(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield 0, alias.name
        elif isinstance(node, ast.ImportFrom):
            yield node.level, node.module or ""


def test_engine_imports_only_the_standard_library():
    files = sorted((APP / "engine").glob("*.py"))
    assert len(files) >= 9
    for path in files:
        for level, module in imports(path):
            if level:
                assert level == 1, f"{path.name} imports from outside the engine: {'.' * level}{module}"
                continue                                                   # relative import inside the engine
            assert module.split(".")[0] in sys.stdlib_module_names, f"{path.name} imports {module}"
            assert module.split(".")[0] not in FORBIDDEN_EVERYWHERE, f"{path.name} imports {module}"


def test_app_has_no_direct_git_or_ai():
    files = sorted(APP.rglob("*.py"))
    assert files
    for path in files:
        for level, module in imports(path):
            assert module.split(".")[0] not in FORBIDDEN_EVERYWHERE, f"{path} imports {module}"
            assert not any(module == bad or module.startswith(bad + ".") for bad in FORBIDDEN_CORE), f"{path} imports {module}"
        if level_free := [m for lvl, m in imports(path) if lvl == 0 and m == "core"]:
            names = {a.name for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                     if isinstance(node, ast.ImportFrom) and node.module == "core" for a in node.names}
            assert not names & {"rag_engine", "ai_providers", "agent", "git_sync", "ai_models"}, f"{path}: {names}"
            assert level_free
