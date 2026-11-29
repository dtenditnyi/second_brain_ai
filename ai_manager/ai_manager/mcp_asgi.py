"""ASGI entry point of the MCP connector: ``uvicorn ai_manager.mcp_asgi:app`` (compose service ``mcp``)."""
import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ai_manager.settings')
django.setup()

from core.mcp_server import build_app  # noqa: E402

app = build_app()
